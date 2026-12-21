"""What the job page shows of an agent that works on test case sets.

The reviewer, the describer and the defect explainer run in the same three
job steps: load the test case sets, ask the AI, write the results to
TestBench. This module names the steps and words the lines they log, in the
language of the run.
"""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from testbench2robotframework.json_reader import TestCaseSet
from testbench_cli_reporter.testbench import Connection as TBConnection

from testbench_ai_service.jobs.handle import current_job
from testbench_ai_service.jobs.items import each, report_failures
from testbench_ai_service.llm.base import LLMClient
from testbench_ai_service.log import logger
from testbench_ai_service.models.agent import AgentData, ExecutionContext
from testbench_ai_service.tools.run import ToolItem, tool_item
from testbench_ai_service.utils.i18n import get_translation
from testbench_ai_service.utils.testbench import get_test_case_set_details

if TYPE_CHECKING:
    from testbench_ai_service.agents.base import Agent


def job_text(context: ExecutionContext, key: str, **values: object) -> str:
    """The job page text *key* of the ``jobs.tcs`` namespace."""
    return get_translation(f"jobs.tcs.{key}", context.language, **values)


def step_names(context: ExecutionContext) -> tuple[str, str, str]:
    """The names of the steps load, ask the AI and write to TestBench."""
    return (
        job_text(context, "step.load"),
        job_text(context, "step.ai"),
        job_text(context, "step.write"),
    )


async def plan_steps(context: ExecutionContext) -> None:
    """Announce the three steps and start loading."""
    load, ai, write = step_names(context)
    job = current_job()
    await job.plan([load, ai, write])
    await job.step(load)


def tcs_label(test_case_set: TestCaseSet) -> str:
    """The test case set as the job page names it: its UID and name."""
    details = test_case_set.details
    return f"{details.uniqueID} {details.name}".strip()


def tcs_summary(context: ExecutionContext, test_case_set: TestCaseSet, *notes: str) -> str:
    """One line on what the AI gets to see of *test_case_set*, followed by *notes*."""
    details = test_case_set.details
    parts = [
        job_text(
            context,
            "summary",
            test_cases=len(details.testCases or []),
            steps=len(details.testSequence or []),
            parameters=len(details.parameters or []),
        ),
        *notes,
    ]
    return f"{tcs_label(test_case_set)}: " + ", ".join(parts)


def lock_note(context: ExecutionContext, keep_locked: bool) -> str:
    """What happens to the specification lock after writing."""
    return job_text(context, "lock_kept" if keep_locked else "lock_released")


def text_lines(text: str) -> list[str]:
    """*text* as the lines that fold out below a log line; empty lines are left out."""
    return [line.rstrip() for line in text.splitlines() if line.strip()]


@dataclass
class PreparedSpec:
    """A test case set whose specification the agent locked and marked as started."""

    test_case_set: TestCaseSet
    spec_key: str
    #: The text the agent replaces, as it was before the run; restored when the AI fails.
    previous_text: str
    #: The specification was locked before the run and stays locked after it.
    keep_locked: bool


@dataclass
class SpecTextSteps:
    """How an agent that writes one text into a specification does its three steps.

    *texts* is the namespace of its job page texts: ``marked``, ``answer``,
    ``written`` and ``restored``.
    """

    texts: str
    previous_text: Callable[[Any], str]
    mark_started: Callable[[PreparedSpec], Awaitable[object]]
    write_text: Callable[[PreparedSpec, str], Awaitable[object]]
    restore: Callable[[PreparedSpec], Awaitable[object]]
    build_agent_data: Callable[[TestCaseSet], AgentData]
    summary_notes: Callable[[TestCaseSet], list[str]] = field(default=lambda _: [])


async def run_spec_text_steps(
    agent: "Agent",
    steps: SpecTextSteps,
    context: ExecutionContext,
    *,
    conn: TBConnection,
    llm_client: LLMClient,
    test_case_sets: Sequence[TestCaseSet],
    locked_before_run: set[str],
) -> None:
    """Load, ask the AI and write the text of every test case set, each as one job step.

    The steps run for all test case sets at once. A test case set that fails
    leaves the run; its specification gets its previous text back when it was
    marked as started already, and the job a warning, or fails when no test
    case set is left.
    """
    run = _SpecTextRun(agent, steps, context, conn, llm_client, locked_before_run)
    prepared = await run.load(test_case_sets)
    if prepared:
        answers = await run.ask(prepared)
        await run.write(prepared, answers)
    await report_failures(run.failures, len(test_case_sets), context.language)


class _SpecTextRun:
    """The three steps of ``run_spec_text_steps``; collects the failed test case sets."""

    def __init__(  # noqa: PLR0917 - private, called once
        self,
        agent: "Agent",
        steps: SpecTextSteps,
        context: ExecutionContext,
        conn: TBConnection,
        llm_client: LLMClient,
        locked_before_run: set[str],
    ) -> None:
        self.agent = agent
        self.steps = steps
        self.context = context
        self.conn = conn
        self.llm_client = llm_client
        self.locked_before_run = locked_before_run
        self.failures: list[tuple[str, Exception]] = []
        self.job = current_job()

    def _text(self, key: str, **values: object) -> str:
        return get_translation(f"{self.steps.texts}.{key}", self.context.language, **values)

    async def _prepare(self, test_case_set: TestCaseSet) -> PreparedSpec:
        details = await asyncio.to_thread(
            get_test_case_set_details,
            self.conn,
            self.context.project_key,
            test_case_set.details.key,
        )
        prepared = PreparedSpec(
            test_case_set=test_case_set,
            spec_key=details.spec.key,
            previous_text=self.steps.previous_text(details),
            keep_locked=test_case_set.details.uniqueID in self.locked_before_run,
        )
        try:
            await self.steps.mark_started(prepared)
        except Exception:
            await self.steps.restore(prepared)
            raise
        return prepared

    async def load(self, test_case_sets: Sequence[TestCaseSet]) -> list[PreparedSpec]:
        """Read each specification, lock it and mark it as started; in the running step."""
        prepared: list[PreparedSpec] = []
        results = await each(test_case_sets, self._prepare)
        for test_case_set, result in zip(test_case_sets, results, strict=True):
            if isinstance(result, Exception):
                logger.error("%s: could not be prepared: %r", tcs_label(test_case_set), result)
                self.failures.append((tcs_label(test_case_set), result))
            else:
                prepared.append(result)
        context = self.context
        self.job.log(
            "info",
            job_text(context, "loaded", count=len(prepared)),
            details=[
                tcs_summary(
                    context,
                    item.test_case_set,
                    *self.steps.summary_notes(item.test_case_set),
                    *([job_text(context, "was_locked")] if item.keep_locked else []),
                )
                for item in prepared
            ],
        )
        if prepared:
            self.job.log("info", self._text("marked", count=len(prepared)))
        return prepared

    async def _ask_one(self, item: PreparedSpec) -> str:
        details = item.test_case_set.details
        # The test case set the tools of a tool loop start from (ADR 0006).
        with tool_item(ToolItem(test_case_set_key=details.key, test_case_set_uid=details.uniqueID)):
            response = await self.agent.get_ai_response(
                self.llm_client,
                self.context.llm_config,
                self.context.prompt_config,
                self.steps.build_agent_data(item.test_case_set),
                purpose=details.uniqueID,
            )
        self.job.log(
            "info",
            self._text("answer", label=tcs_label(item.test_case_set)),
            details=text_lines(response.result),
        )
        return response.result

    async def ask(self, prepared: list[PreparedSpec]) -> list[str | Exception]:
        """The AI step: one request per test case set, with the answers to fold out."""
        _, ai_step, _ = step_names(self.context)
        await self.job.progress(0, len(prepared), ai_step)
        self.job.describe(job_text(self.context, "ai_detail", count=len(prepared)))

        async def on_done(done: int, total: int) -> None:
            await self.job.progress(done, total, ai_step)

        return await each(prepared, self._ask_one, on_done=on_done)

    async def _write_one(self, pair: tuple[PreparedSpec, str | Exception]) -> None:
        item, answer = pair
        label = tcs_label(item.test_case_set)
        if isinstance(answer, Exception):
            logger.error("%s: the AI request failed: %r", label, answer)
            await self.steps.restore(item)
            self.job.log("warning", self._text("restored", label=label))
            raise answer
        await self.steps.write_text(item, answer)
        lock = lock_note(self.context, item.keep_locked)
        self.job.log("info", self._text("written", label=label, lock=lock))

    async def write(self, prepared: list[PreparedSpec], answers: list[str | Exception]) -> None:
        """The write step: each answer into TestBench, or the previous text back."""
        _, _, write_step = step_names(self.context)
        await self.job.step(write_step)
        pairs = list(zip(prepared, answers, strict=True))
        for (item, _), result in zip(pairs, await each(pairs, self._write_one), strict=True):
            if isinstance(result, Exception):
                self.failures.append((tcs_label(item.test_case_set), result))
