"""What the tools of a tool loop work with: the run, the item, and their dependencies.

``run_agent`` opens a :func:`tool_run` around an agent's run; an agent opens a
:func:`tool_item` around the work on one item. A prompt step that names tools
then gets its toolsets and their ``deps`` from :func:`step_tools` (ADR 0006).
"""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from testbench_ai_service.llm.base import ToolLimits
from testbench_ai_service.log import logger
from testbench_ai_service.models.config import ToolSettings

if TYPE_CHECKING:
    from testbench_cli_reporter.testbench import Connection as TBConnection

    from testbench_ai_service.models.agent import ExecutionContext
    from testbench_ai_service.models.testbench import TestStructureTree
    from testbench_ai_service.utils.rm_service import RmServiceArgs

#: TestBench requests all tool loops of one run may have in flight together.
MAX_CONCURRENT_TESTBENCH_CALLS = 4


@dataclass
class ToolRun:
    """One agent run as its tools see it: the user's connection and the run's settings."""

    context: "ExecutionContext"
    conn: "TBConnection"
    #: The agent's RM service args, when it has them; requirement texts come from there.
    rm_service: "RmServiceArgs | None" = None
    #: Shared by every tool call of the run, so parallel items do not flood TestBench.
    semaphore: asyncio.Semaphore = field(
        default_factory=lambda: asyncio.Semaphore(MAX_CONCURRENT_TESTBENCH_CALLS)
    )
    #: The test structure, loaded once per run by the first tool that needs it.
    structure: "TestStructureTree | None" = None
    structure_lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def settings(self) -> ToolSettings:
        return self.context.tools


@dataclass(frozen=True)
class ToolItem:
    """The item an agent is working on, which tools such as ``read_test_theme`` start from.

    A test case set (describer, reviewer), a failed test case in its test case set with
    the execution of the cycle (defect explainer), or a test theme (test idea generator).
    A tool that needs what the item lacks tells the model so.
    """

    test_case_set_key: str | None = None
    test_case_set_uid: str | None = None
    #: The test case set's execution in the run's cycle, for its results.
    execution_key: str | None = None
    #: The test case the task is about, inside the test case set.
    test_case_uid: str | None = None
    test_theme_key: str | None = None
    test_theme_uid: str | None = None


@dataclass(frozen=True)
class ToolDeps:
    """What every tool gets as ``ctx.deps``."""

    run: ToolRun
    item: ToolItem


@dataclass(frozen=True)
class StepTools:
    """The toolsets of one prompt step, with their ``deps`` and the loop's limits."""

    names: tuple[str, ...]
    toolsets: list[Any]
    deps: ToolDeps
    limits: ToolLimits


_run: ContextVar[ToolRun | None] = ContextVar("tool_run", default=None)
_item: ContextVar[ToolItem] = ContextVar("tool_item", default=ToolItem())  # noqa: B039 - frozen

#: (agent, project, tool) combinations already warned about as not allowed.
_warned: set[tuple[str, str, str]] = set()


@contextmanager
def tool_run(run: ToolRun) -> Iterator[None]:
    """Let prompt steps inside the block use the tools *run* allows."""
    token = _run.set(run)
    try:
        yield
    finally:
        _run.reset(token)


@contextmanager
def tool_item(item: ToolItem) -> Iterator[None]:
    """Name the item the tools inside the block start from."""
    token = _item.set(item)
    try:
        yield
    finally:
        _item.reset(token)


def available_step_tools(names: list[str], run: ToolRun) -> tuple[str, ...]:
    """The tools of *names* this project can reach; the others are dropped with one warning.

    Loading the agent definition checked every name against the TestBench tools and all
    configured MCP servers, so only a server another project defines can be missing here.
    """
    available = run.settings.available
    dropped = [name for name in names if name not in available]
    for name in dropped:
        key = (run.context.agent_key, run.context.project_name, name)
        if key not in _warned:
            _warned.add(key)
            logger.warning(
                "Agent '%s' in project '%s': a prompt step names the MCP server '%s', which "
                "is not configured for this project; the step runs without it.",
                *key,
            )
    return tuple(name for name in names if name in available)


def tool_run_active() -> bool:
    """Whether prompt steps can get tools here: inside a :func:`tool_run`."""
    return _run.get() is not None


def step_tools(names: list[str]) -> StepTools | None:
    """The tools a prompt step naming *names* gets, or ``None`` to run it as a plain call.

    Outside a tool run -- the console's prompt test, or an agent started without one --
    and when none of the names is reachable in the project, the step runs without tools.
    """
    run = _run.get()
    if not names or run is None:
        return None
    allowed = available_step_tools(names, run)
    if not allowed:
        return None
    # Imported here: the toolsets pull in the TestBench and MCP clients.
    from testbench_ai_service.tools.toolsets import build_toolsets  # noqa: PLC0415

    settings = run.settings
    return StepTools(
        names=allowed,
        toolsets=build_toolsets(allowed, run),
        deps=ToolDeps(run=run, item=_item.get()),
        limits=ToolLimits(
            max_requests=settings.max_requests, max_tool_calls=settings.max_tool_calls
        ),
    )
