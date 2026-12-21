"""The TestBench tools: reads a model may call in a tool loop (ADR 0006).

Every tool runs on the run's TestBench connection, so with the rights of the user
who started the agent. A refusal or a missing element is told to the model as the
tool's answer, so it can carry on; any other error ends the prompt step.
"""

import asyncio
import functools
import json
from collections.abc import Callable
from typing import Any, TypeVar

import requests
from pydantic_ai import RunContext
from pydantic_ai.toolsets import FunctionToolset

from testbench_ai_service.models.testbench import (
    RootNode,
    TestCaseNode,
    TestCaseSetDetails,
    TestStructureTree,
)
from testbench_ai_service.tools.run import ToolDeps
from testbench_ai_service.utils.html_utils import html_to_structured_text, strip_html_header
from testbench_ai_service.utils.testbench import (
    TEST_CASE_SET_UID,
    get_requirements,
    get_test_case_set_details,
    get_test_structure_tree,
    get_test_theme_details,
)

R = TypeVar("R")

_NOT_FOUND = 404
_REFUSED = frozenset({401, 403})


class _Answer(Exception):  # noqa: N818 - not an error: the tool's answer
    """Ends a tool early with *text* as its answer to the model."""

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.text = text


async def _testbench(ctx: RunContext[ToolDeps], what: str, call: Callable[[], R]) -> R:
    """Run the blocking TestBench *call* within the run's concurrency limit.

    Raises:
        _Answer: TestBench refused it or found nothing; *what* names what was asked for.
    """
    async with ctx.deps.run.semaphore:
        try:
            return await asyncio.to_thread(call)
        except requests.HTTPError as e:
            status = e.response.status_code if e.response is not None else None
            if status == _NOT_FOUND:
                raise _Answer(f"{what} was not found in TestBench.") from e
            if status in _REFUSED:
                raise _Answer(
                    f"TestBench refused to show {what}: the user who started the agent "
                    "lacks the permission."
                ) from e
            raise


def _answers(tool: Callable[..., Any]) -> Callable[..., Any]:
    """Turn an early :class:`_Answer` into the tool's result."""

    @functools.wraps(tool)
    async def wrapper(*args: Any, **kwargs: Any) -> str:
        try:
            return str(await tool(*args, **kwargs))
        except _Answer as answer:
            return answer.text

    return wrapper


def _json(data: object) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1)


def _text(html: str | None) -> str | None:
    """Rich text as plain text that keeps lists, tables and line breaks."""
    return html_to_structured_text(strip_html_header(html)) if html else html


def _require_item(ctx: RunContext[ToolDeps]) -> tuple[str, str]:
    item = ctx.deps.item
    if item.test_case_set_key is None or item.test_case_set_uid is None:
        raise _Answer("This tool needs a current test case set, and this run has none.")
    return item.test_case_set_key, item.test_case_set_uid


async def _details(ctx: RunContext[ToolDeps], key: str) -> TestCaseSetDetails:
    context = ctx.deps.run.context
    return await _testbench(
        ctx,
        f"Test case set '{key}'",
        lambda: get_test_case_set_details(ctx.deps.run.conn, context.project_key, key),
    )


async def _structure(ctx: RunContext[ToolDeps]) -> TestStructureTree:
    """The run's test structure, loaded by the first tool that needs it."""
    run = ctx.deps.run
    async with run.structure_lock:
        if run.structure is None:
            context = run.context
            run.structure = await _testbench(
                ctx,
                "The test structure",
                lambda: get_test_structure_tree(
                    run.conn, context.project_key, context.tov_key or "", context.cycle_key
                ),
            )
        return run.structure


def _elements(structure: TestStructureTree) -> list[Any]:
    """The themes and test case sets of *structure*, without the TOV or cycle root.

    Told apart by their unique ID, not their class: the nodes are an undiscriminated
    union, so a test theme can parse as a test case set node.
    """
    nodes = [structure.root, *structure.nodes]
    return [
        node
        for node in nodes
        if node is not None and not isinstance(node, (TestCaseNode, RootNode))
    ]


def _is_test_case_set(node: Any) -> bool:
    return TEST_CASE_SET_UID.search(node.base.uniqueID) is not None


async def _own_node(ctx: RunContext[ToolDeps]) -> tuple[Any, list[Any]]:
    _, uid = _require_item(ctx)
    elements = _elements(await _structure(ctx))
    for node in elements:
        if node.base.uniqueID == uid:
            return node, elements
    raise _Answer("The current test case set is not in the test structure.")


@_answers
async def read_test_case_set(ctx: RunContext[ToolDeps], key: str | None = None) -> str:
    """Read a test case set of this project: its specification, test cases, parameters,
    test sequence and the keys of its linked requirements.

    Args:
        key: The test case set's key, e.g. from list_sibling_test_case_sets or from the
            task. Leave it out for the test case set the task is about.
    """
    if key is None:
        if ctx.deps.item.test_case_set_key is None:
            return "The task is not about one test case set: give the key of a test case set."
        key, _ = _require_item(ctx)
    details = await _details(ctx, key)
    data = details.model_dump(
        mode="json", exclude_none=True, exclude={"exec": True, "testCases": {"__all__": {"exec"}}}
    )
    spec = data["spec"]
    for field in ("description", "reviewComment"):
        spec[field] = _text(spec.get(field))
    return _json(data)


@_answers
async def list_sibling_test_case_sets(ctx: RunContext[ToolDeps]) -> str:
    """List the other test case sets of the same test theme, with their keys, numbering
    and names, to compare the test case set the task is about with them."""
    own, elements = await _own_node(ctx)
    siblings = [
        {"key": node.base.key, "numbering": node.base.numbering, "name": node.base.name}
        for node in elements
        if _is_test_case_set(node)
        and node.base.parentKey == own.base.parentKey
        and node.base.uniqueID != own.base.uniqueID
    ]
    if not siblings:
        return "The test theme has no other test case sets."
    return _json(siblings)


async def _theme_node(ctx: RunContext[ToolDeps]) -> Any:
    """The task's own test theme, or the one that contains its test case set."""
    item = ctx.deps.item
    if item.test_theme_uid is not None:
        elements = _elements(await _structure(ctx))
        theme = next((n for n in elements if n.base.uniqueID == item.test_theme_uid), None)
        if theme is None:
            raise _Answer("The current test theme is not in the test structure.")
        return theme
    own, elements = await _own_node(ctx)
    theme = next(
        (
            node
            for node in elements
            if node.base.key == own.base.parentKey and not _is_test_case_set(node)
        ),
        None,
    )
    if theme is None:
        raise _Answer("The current test case set is not inside a test theme.")
    return theme


@_answers
async def read_test_theme(ctx: RunContext[ToolDeps]) -> str:
    """Read the test theme the task is about, or the one that contains the test case set
    the task is about: its name, numbering and specification."""
    theme = await _theme_node(ctx)
    context = ctx.deps.run.context
    details = await _testbench(
        ctx,
        f"Test theme '{theme.base.name}'",
        lambda: get_test_theme_details(ctx.deps.run.conn, context.project_key, theme.base.key),
    )
    spec = details.spec.model_dump(mode="json", exclude_none=True)
    spec["description"] = _text(spec.get("description"))
    spec["reviewComment"] = _text(spec.get("reviewComment"))
    return _json(
        {"key": theme.base.key, "numbering": theme.base.numbering, "name": theme.base.name}
        | {"spec": spec}
    )


@_answers
async def read_requirement(ctx: RunContext[ToolDeps], key: str) -> str:
    """Read a requirement linked to the test case set the task is about: its name,
    version, status and, where available, its text.

    Args:
        key: The requirement's key, ID or extended ID, as read_test_case_set lists it.
    """
    tcs_key, uid = _require_item(ctx)
    run = ctx.deps.run
    context = run.context
    details = await _details(ctx, tcs_key)
    linked = {reference.key for reference in details.spec.requirements} | {
        reference.key for case in details.testCases for reference in case.spec.requirements
    }
    # What TestBench shows the user as assigned under the test case set: the rights gate.
    assignments = await _testbench(
        ctx,
        "The requirements of the test case set",
        lambda: get_requirements(
            run.conn, context.project_key, uid, context.tov_key or "", context.cycle_key
        ),
    )
    match = next(
        (
            assignment
            for assignment in assignments
            if key in {assignment.key, assignment.id, assignment.extendedId}
            and assignment.key in linked
        ),
        None,
    )
    if match is None:
        return (
            f"Requirement '{key}' is not linked to the current test case set, "
            "or the user who started the agent cannot see it in TestBench."
        )
    data: dict[str, Any] = match.model_dump(
        include={"key", "id", "extendedId", "name", "version", "status", "priority", "owner"}
    )
    rm_service = run.rm_service
    if rm_service is not None and rm_service.rm_service_url and context.tov_key:
        # Imported here: the RM client is only needed where one is configured.
        from testbench_ai_service.utils.rm_service import (  # noqa: PLC0415
            fetch_requirement_details,
        )

        async with run.semaphore:
            extended = (
                await fetch_requirement_details(run.conn, rm_service, context.tov_key, [match])
            )[0]
        data["description"] = _text(extended.description)
        if extended.documents:
            data["documents"] = extended.documents
    return _json(data)


@_answers
async def list_theme_test_case_sets(ctx: RunContext[ToolDeps]) -> str:
    """List every test case set below the test theme the task is about, also in its
    sub-themes, with key, numbering and name; read one with read_test_case_set."""
    theme = await _theme_node(ctx)
    elements = _elements(await _structure(ctx))
    by_key = {node.base.key: node for node in elements}

    def below_theme(node: Any) -> bool:
        parent = by_key.get(node.base.parentKey)
        while parent is not None:
            if parent.base.key == theme.base.key:
                return True
            parent = by_key.get(parent.base.parentKey)
        return False

    found = [
        {"key": node.base.key, "numbering": node.base.numbering, "name": node.base.name}
        for node in elements
        if _is_test_case_set(node) and below_theme(node)
    ]
    if not found:
        return "The test theme has no test case sets below it."
    return _json(found)


@_answers
async def read_execution_results(ctx: RunContext[ToolDeps]) -> str:
    """Read how every test case of the test case set the task is about was executed in
    this test cycle: verdict, execution status, tester, defects and execution comment.
    The test case the task is about is marked as current."""
    key, _ = _require_item(ctx)
    item = ctx.deps.item
    if item.execution_key is None:
        return "The task is not about an execution in a test cycle, so there are no results."
    context = ctx.deps.run.context
    details = await _testbench(
        ctx,
        f"The execution of test case set '{key}'",
        lambda: get_test_case_set_details(
            ctx.deps.run.conn, context.project_key, key, execution_key=item.execution_key
        ),
    )
    results = []
    for case in details.testCases:
        entry: dict[str, Any] = {"uniqueID": case.uniqueID, "index": case.index}
        if case.uniqueID == item.test_case_uid:
            entry["current"] = True
        if case.exec is None:
            entry["executed"] = False
        else:
            entry |= {
                "verdict": case.exec.verdict,
                "execStatus": case.exec.execStatus,
                "status": case.exec.status,
                "tester": case.exec.tester.name if case.exec.tester else None,
                "defects": case.exec.defects,
                "comment": _text(case.exec.comments),
            }
        results.append(entry)
    data: dict[str, Any] = {"testCases": results}
    if details.exec is not None and details.exec.comments:
        data["comment"] = _text(details.exec.comments)
    return _json(data)


#: Every TestBench tool, by its function name; ``names.TESTBENCH_TOOLS`` lists the same.
TESTBENCH_TOOLSET: FunctionToolset[ToolDeps] = FunctionToolset(
    [
        read_test_case_set,
        list_sibling_test_case_sets,
        read_test_theme,
        read_requirement,
        read_execution_results,
        list_theme_test_case_sets,
    ],
    docstring_format="google",
)
