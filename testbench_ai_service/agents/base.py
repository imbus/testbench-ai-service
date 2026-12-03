from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from typing import ClassVar, TypeVar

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
)
from testbench_ai_service.models.config import LLMConfig, PromptConfig
from testbench_ai_service.models.prompt import Message
from testbench_ai_service.models.testbench import GlobalHumanRole, PermissionWithCode, ProjectRole
from testbench_ai_service.utils.build_prompt_utils import build_prompt
from testbench_ai_service.utils.prompt_utils import (
    get_prompt_definition,
    get_prompt_variant,
    pretty_messages,
)
from testbench_ai_service.utils.structured_output import query_structured

T = TypeVar("T", bound=BaseModel)
R = TypeVar("R")


class Agent(ABC):
    AGENT_DATA_CLASS: ClassVar[type[AgentData]]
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
        """Runs the variant's step chain and returns the last step's text answer.

        A single prompt is a chain of one step. *purpose* names the call in the
        job log, e.g. the item it is about.
        """

        async def answer(model: str, messages: list[Message]) -> str:
            return await llm_client.query_llm(
                model=model, messages=messages, **(llm_config.model_extra or {})
            )

        result = await self._run_chain(
            llm_client,
            llm_config,
            prompt_config,
            agent_data,
            purpose=purpose or "text answer",
            answer=answer,
        )
        return AgentResult(result=result)

    async def get_structured_ai_response(
        self,
        llm_client: LLMClient,
        llm_config: LLMConfig,
        prompt_config: PromptConfig,
        schema: type[T],
        agent_data: AgentData | None = None,
    ) -> T:
        """Runs the variant's step chain and returns the last step's answer validated
        against ``schema``.

        The last step's prompt must ask for JSON matching ``schema``. An invalid
        reply is sent back once for repair, see :func:`query_structured`.

        Raises:
            StructuredOutputError: The reply failed validation after the repair retry.
        """

        async def answer(model: str, messages: list[Message]) -> T:
            return await query_structured(
                llm_client, model, messages, schema, **(llm_config.model_extra or {})
            )

        return await self._run_chain(
            llm_client,
            llm_config,
            prompt_config,
            agent_data,
            purpose=schema.__name__,
            answer=answer,
        )

    async def _run_chain(
        self,
        llm_client: LLMClient,
        llm_config: LLMConfig,
        prompt_config: PromptConfig,
        agent_data: AgentData | None,
        *,
        purpose: str,
        answer: Callable[[str, list[Message]], Awaitable[R]],
    ) -> R:
        """Run the prompt steps of the variant in order and let *answer* ask the last one.

        Every step before the last is asked for text, which later steps read as
        ``steps.<name>``. Whatever a step raises ends the chain: no answer exists
        for the item then, so the caller writes nothing half-finished back.
        """
        variant = get_prompt_variant(
            get_prompt_definition(prompt_config.file), prompt_config.variant
        )
        *earlier, last = variant.chain()
        outputs: dict[str, str] = {}
        for step in earlier:
            assert step is not None  # only a single prompt has an unnamed step
            model, messages = self._prepare_prompt(
                llm_config, prompt_config, agent_data, step, outputs
            )
            with llm_purpose(f"{purpose} · step {step}"):
                outputs[step] = await llm_client.query_llm(
                    model=model, messages=messages, **(llm_config.model_extra or {})
                )
        model, messages = self._prepare_prompt(llm_config, prompt_config, agent_data, last, outputs)
        with llm_purpose(purpose if last is None else f"{purpose} · step {last}"):
            return await answer(model, messages)

    @staticmethod
    def _prepare_prompt(
        llm_config: LLMConfig,
        prompt_config: PromptConfig,
        agent_data: AgentData | None,
        step: str | None = None,
        step_outputs: dict[str, str] | None = None,
    ) -> tuple[str, list[Message]]:
        """Build the prompt of one step and resolve the model to send it to.

        A model set in the configuration wins over the one the prompt names, for
        every step alike.
        """
        prompt = build_prompt(
            prompt_config, agent_data=agent_data, step=step, step_outputs=step_outputs
        )

        model = llm_config.model if llm_config.model is not None else prompt.model_name
        messages = prompt.messages

        logger.debug("Using model '%s'.", model)
        logger.debug(
            "Sending the following messages to the LLM: %s",
            pretty_messages(messages),
        )
        return model, messages
