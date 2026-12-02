from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import Any, ClassVar, TypeVar

from pydantic import BaseModel
from testbench_cli_reporter.testbench import Connection as TBConnection

from testbench_ai_service.llm.base import LLMClient
from testbench_ai_service.llm.job_log import llm_purpose
from testbench_ai_service.log import logger
from testbench_ai_service.models.agent import (
    AgentArgs,
    AgentData,
    AgentResult,
    ExecutionContext,
    PrecheckResult,
    Step,
)
from testbench_ai_service.models.config import LLMConfig, PromptConfig
from testbench_ai_service.models.prompt import Message
from testbench_ai_service.models.testbench import GlobalHumanRole, PermissionWithCode, ProjectRole
from testbench_ai_service.utils.build_prompt_utils import build_prompt
from testbench_ai_service.utils.fan_out import OnDone, fan_out
from testbench_ai_service.utils.prompt_utils import pretty_messages
from testbench_ai_service.utils.structured_output import query_structured

T = TypeVar("T", bound=BaseModel)


class Agent(ABC):
    AGENT_DATA_CLASS: ClassVar[type[AgentData]]
    STEPS: ClassVar[tuple[Step[Any], ...]] = ()
    REQUIRED_PERMISSIONS: ClassVar[frozenset[PermissionWithCode]] = frozenset()
    ALLOWED_ROLES: ClassVar[frozenset[GlobalHumanRole | ProjectRole] | None] = None
    ARGS_CLASS: ClassVar[type[AgentArgs]] = AgentArgs
    USES_LLM: ClassVar[bool] = True

    def __init__(self, args: AgentArgs | None = None):
        """
        Args:
            args: The validated ``args`` config table of this agent. Defaults to
                  ``ARGS_CLASS()``, which only works if it has no required fields.
        """
        self.args = args if args is not None else self.ARGS_CLASS()

    async def ask_step(
        self,
        step: Step[T],
        agent_data: AgentData,
        *,
        context: ExecutionContext,
        llm_client: LLMClient,
    ) -> T:
        """Ask the model one of the agent's ``STEPS`` and return its validated answer.

        Renders the messages the prompt variant has at the position *step* has in
        ``STEPS``. To hand the asking to a helper, bind the run's arguments:
        ``functools.partial(self.ask_step, context=context, llm_client=llm_client)``.

        Args:
            step: One of the agent's ``STEPS``.
            agent_data: The step's template variables.
            context: The resolved execution context.
            llm_client: Initialised LLM client.

        Raises:
            ValueError: *step* is not in ``STEPS``.
            StructuredOutputError: The reply failed validation after the repair retry.
        """
        try:
            position = self.STEPS.index(step)
        except ValueError:
            raise ValueError(f"{type(self).__name__} does not declare this step in STEPS") from None
        return await self.get_structured_ai_response(
            llm_client,
            context.llm_config,
            context.prompt_config,
            step.answer,
            agent_data,
            step=position,
        )

    async def ask_many(
        self,
        step: Step[T],
        inputs: Sequence[AgentData],
        *,
        context: ExecutionContext,
        llm_client: LLMClient,
        max_parallel: int,
        on_done: OnDone | None = None,
    ) -> list[T | Exception]:
        """Ask the model one of the agent's ``STEPS`` once per entry of *inputs*, in parallel.

        A request that fails does not stop the others: its exception takes the
        place of its answer, so the caller decides whether the run goes on.

        Args:
            step: One of the agent's ``STEPS``.
            inputs: The step's template variables, one entry per request.
            context: The resolved execution context.
            llm_client: Initialised LLM client.
            max_parallel: Most requests sent at the same time.
            on_done: Awaited after each request, failed or not, with the number of
                finished requests and the total, e.g. to report the job's progress.

        Returns:
            One entry per input, in the order of *inputs*: the validated answer,
            or the ``Exception`` its request raised.
        """

        async def ask(agent_data: AgentData) -> T:
            return await self.ask_step(step, agent_data, context=context, llm_client=llm_client)

        return await fan_out(inputs, ask, max_parallel=max_parallel, on_done=on_done)

    @abstractmethod
    async def precheck(
        self,
        context: ExecutionContext,
        conn: TBConnection,
    ) -> PrecheckResult:
        """
        Validates prerequisites and collects the items ready for processing.

        Implementations fetch all domain-specific data (e.g. test case sets from
        TestBench), determine which items pass validation, and return them together
        with the aggregated summary.

        If no items pass validation, ``PrecheckResult.passed`` must be ``False``,
        which causes the router to return 409.  Per-item failure reasons should be
        collected in ``PrecheckResult.warnings``.

        Args:
            context: Fully-resolved execution context (project info, language,
                     LLM config, prompt config, …).
            conn:    TestBench connection for retrieving data.

        Returns:
            PrecheckResult containing the passed status, validated item IDs, and warnings.
        """

    @abstractmethod
    async def run(
        self,
        context: ExecutionContext,
        conn: TBConnection,
        llm_client: LLMClient,
        item_ids: list[str],
    ) -> None:
        """
        Executes the agent for all items that passed ``precheck()``.

        Implementations process each item (concurrently where appropriate).
        All domain-specific logic—prompt building, LLM calls, and TestBench
        write-back—lives here.

        Args:
            context:    Fully-resolved execution context.
            conn:       TestBench connection for retrieving and updating data.
            llm_client: Initialised LLM client ready to accept queries.
            item_ids:   The validated item IDs returned by ``precheck()``.
        """

    async def get_ai_response(
        self,
        llm_client: LLMClient,
        llm_config: LLMConfig,
        prompt_config: PromptConfig,
        agent_data: AgentData | None = None,
        *,
        purpose: str | None = None,
    ) -> AgentResult:
        """Sends the prompt to the LLM and returns the result.

        *purpose* names the call in the job log, e.g. the item it is about.
        """
        model, messages = self._prepare_prompt(llm_config, prompt_config, agent_data)
        with llm_purpose(purpose or "text answer"):
            result = await llm_client.query_llm(
                model=model, messages=messages, **(llm_config.model_extra or {})
            )

        return AgentResult(result=result)

    async def get_structured_ai_response(
        self,
        llm_client: LLMClient,
        llm_config: LLMConfig,
        prompt_config: PromptConfig,
        schema: type[T],
        agent_data: AgentData | None = None,
        step: int | None = None,
    ) -> T:
        """Sends the prompt to the LLM and returns its reply validated against ``schema``.

        The prompt must ask for JSON matching ``schema``. An invalid reply is sent
        back once for repair, see :func:`query_structured`. With *step*, the
        messages of the step at that zero-based position of the prompt variant
        are sent. Multi-step agents use :meth:`ask_step` instead.

        Raises:
            StructuredOutputError: The reply failed validation after the repair retry.
        """
        model, messages = self._prepare_prompt(llm_config, prompt_config, agent_data, step)
        purpose = schema.__name__ if step is None else f"step {step + 1}: {schema.__name__}"
        with llm_purpose(purpose):
            return await query_structured(
                llm_client, model, messages, schema, **(llm_config.model_extra or {})
            )

    @staticmethod
    def _prepare_prompt(
        llm_config: LLMConfig,
        prompt_config: PromptConfig,
        agent_data: AgentData | None,
        step: int | None = None,
    ) -> tuple[str, list[Message]]:
        """Build the prompt and resolve the model to send it to."""
        prompt = build_prompt(prompt_config, agent_data=agent_data, step=step)

        model = llm_config.model if llm_config.model is not None else prompt.model_name
        messages = prompt.messages

        logger.debug("Using model '%s'.", model)
        logger.debug(
            "Sending the following messages to the LLM: %s",
            pretty_messages(messages),
        )
        return model, messages
