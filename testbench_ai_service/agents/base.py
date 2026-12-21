from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, ClassVar, TypeVar, cast

from pydantic import BaseModel
from testbench_cli_reporter.testbench import Connection as TBConnection

from testbench_ai_service.agents.test_case_set_job import text_lines
from testbench_ai_service.jobs.handle import current_job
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
from testbench_ai_service.tools.run import StepTools, step_tools, tool_run_active
from testbench_ai_service.utils.build_prompt_utils import build_prompt
from testbench_ai_service.utils.prompt_utils import (
    get_prompt_definition,
    get_prompt_variant,
    pretty_messages,
)
from testbench_ai_service.utils.structured_output import query_structured

T = TypeVar("T", bound=BaseModel)
R = TypeVar("R")


@dataclass(frozen=True)
class ChainSteps:
    """Shows each step of a prompt chain as a step of the running job.

    The job step is started before the step's request is sent, and the step's
    answer becomes a log line whose details fold out on the job page. Only for
    an agent that runs one chain at a time: the job has one running step, so
    chains run side by side would start each other's steps.
    """

    #: The job step's name for a chain step; ``None`` names a single prompt.
    title: Callable[[str | None], str]
    #: The message of the log line that folds out a step's answer.
    answer: str
    #: Logs the last step's answer in place of the plain line, e.g. a structured
    #: answer item by item.
    log_last: Callable[[Any], None] | None = None


class Agent(ABC):
    AGENT_DATA_CLASS: ClassVar[type[AgentData]]
    REQUIRED_PERMISSIONS: ClassVar[frozenset[PermissionWithCode]] = frozenset()
    ALLOWED_ROLES: ClassVar[frozenset[GlobalHumanRole | ProjectRole] | None] = None
    ARGS_CLASS: ClassVar[type[AgentArgs]] = AgentArgs
    USES_LLM: ClassVar[bool] = True
    #: Refuse a start (409) while a run of this agent on the same root is still
    #: going, e.g. because the run writes the root and two runs would not see
    #: each other's changes.
    ONE_RUN_PER_ROOT: ClassVar[bool] = False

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

        async def answer(model: str, messages: list[Message], tools: StepTools | None) -> str:
            return await _ask_text(llm_client, llm_config, model, messages, tools)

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
        *,
        chain_steps: ChainSteps | None = None,
    ) -> T:
        """Runs the variant's step chain and returns the last step's answer validated
        against ``schema``.

        The last step's prompt must ask for JSON matching ``schema``. An invalid
        reply is sent back once for repair, see :func:`query_structured`.

        *chain_steps* shows every step of the chain as a job step with its answer.

        Raises:
            StructuredOutputError: The reply failed validation after the repair retry.
        """

        async def answer(model: str, messages: list[Message], tools: StepTools | None) -> T:
            extra = llm_config.model_extra or {}
            if tools is None:
                return await query_structured(llm_client, model, messages, schema, **extra)
            result = await llm_client.run_tool_loop(
                model,
                messages,
                toolsets=tools.toolsets,
                deps=tools.deps,
                limits=tools.limits,
                output_type=schema,
                **extra,
            )
            return cast(T, result.output)

        return await self._run_chain(
            llm_client,
            llm_config,
            prompt_config,
            agent_data,
            purpose=schema.__name__,
            answer=answer,
            chain_steps=chain_steps,
        )

    async def _run_chain(
        self,
        llm_client: LLMClient,
        llm_config: LLMConfig,
        prompt_config: PromptConfig,
        agent_data: AgentData | None,
        *,
        purpose: str,
        answer: Callable[[str, list[Message], StepTools | None], Awaitable[R]],
        chain_steps: ChainSteps | None = None,
    ) -> R:
        """Run the prompt steps of the variant in order and let *answer* ask the last one.

        Every step before the last is asked for text, which later steps read as
        ``steps.<name>``. Whatever a step raises ends the chain: no answer exists
        for the item then, so the caller writes nothing half-finished back.
        With *chain_steps*, each step runs as a job step that shows its answer.
        A step that names tools runs as a tool loop (ADR 0006).
        """
        *earlier, last = self.prompt_chain(prompt_config)
        outputs: dict[str, str] = {}
        for step in earlier:
            assert step is not None  # only a single prompt has an unnamed step
            await _start_chain_step(chain_steps, step)
            model, messages = self._prepare_prompt(
                llm_config, prompt_config, agent_data, step, outputs
            )
            tools = self._step_tools(prompt_config, step)
            with llm_purpose(f"{purpose} · step {step}"):
                outputs[step] = await _ask_text(llm_client, llm_config, model, messages, tools)
            _log_chain_answer(chain_steps, outputs[step], last=False)
        await _start_chain_step(chain_steps, last)
        model, messages = self._prepare_prompt(llm_config, prompt_config, agent_data, last, outputs)
        tools = self._step_tools(prompt_config, last)
        with llm_purpose(purpose if last is None else f"{purpose} · step {last}"):
            result = await answer(model, messages, tools)
        _log_chain_answer(chain_steps, result, last=True)
        return result

    @staticmethod
    def prompt_chain(prompt_config: PromptConfig) -> list[str | None]:
        """The names of the prompt steps the configured variant runs; ``[None]`` for one prompt."""
        variant = get_prompt_variant(
            get_prompt_definition(prompt_config.file), prompt_config.variant
        )
        return variant.chain()

    @classmethod
    def _step_tools(cls, prompt_config: PromptConfig, step: str | None) -> StepTools | None:
        """The tools of the step named *step*; ``None`` runs it as a plain call.

        Outside a tool run the agent definition is not read for them at all.
        """
        if step is None or not tool_run_active():
            return None
        return step_tools(cls.step_tool_names(prompt_config, step))

    @staticmethod
    def step_tool_names(prompt_config: PromptConfig, step: str | None) -> list[str]:
        """The tools the step named *step* of the configured variant names."""
        variant = get_prompt_variant(
            get_prompt_definition(prompt_config.file), prompt_config.variant
        )
        return variant.tools_for(step)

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


async def _ask_text(
    llm_client: LLMClient,
    llm_config: LLMConfig,
    model: str,
    messages: list[Message],
    tools: StepTools | None,
) -> str:
    """Ask for a text answer: one call, or a tool loop when the step has tools."""
    extra = llm_config.model_extra or {}
    if tools is None:
        return await llm_client.query_llm(model=model, messages=messages, **extra)
    result = await llm_client.run_tool_loop(
        model, messages, toolsets=tools.toolsets, deps=tools.deps, limits=tools.limits, **extra
    )
    return str(result.output)


async def _start_chain_step(chain_steps: ChainSteps | None, step: str | None) -> None:
    """Start the job step of chain step *step*, if the chain is shown as job steps."""
    if chain_steps is not None:
        await current_job().step(chain_steps.title(step))


def _log_chain_answer(chain_steps: ChainSteps | None, result: object, *, last: bool) -> None:
    """Log a chain step's answer with its text folding out, if the chain is shown as job steps."""
    if chain_steps is None:
        return
    if last and chain_steps.log_last is not None:
        chain_steps.log_last(result)
        return
    text = result.model_dump_json(indent=2) if isinstance(result, BaseModel) else str(result)
    current_job().log("info", chain_steps.answer, details=text_lines(text))
