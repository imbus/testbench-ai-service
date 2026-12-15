"""Reading what the agent needs from TestBench: the theme, its requirements, what is below it."""

import asyncio

from testbench_cli_reporter.testbench import Connection as TBConnection

from testbench_ai_service.agents.generate_test_ideas.context import earlier_ideas, html_text
from testbench_ai_service.agents.generate_test_ideas.model import (
    ExistingTestCaseSet,
    Requirement,
    Theme,
    ThemeContext,
)
from testbench_ai_service.log import logger
from testbench_ai_service.models.testbench import (
    FilteringOptions,
    Priority,
    RequirementAssignment,
    TestCaseSetNode,
    TestStructureTree,
    TestThemeNode,
    TestThemeSpecification,
)
from testbench_ai_service.utils.testbench import (
    get_requirements,
    get_test_case_set_details,
    get_test_theme_details,
    post_project_tov_structure,
)

TB_MAX_CONCURRENT_REQUESTS = 4
DESCRIPTION_SHORT_MAX_CHARS = 300


async def load_tree(
    conn: TBConnection, project_key: str, tov_key: str, root_uid: str
) -> TestStructureTree:
    """Load the test structure tree below ``root_uid``, the root node included.

    The root node carries the theme's lock; its details do not.

    Args:
        conn: The active TestBench connection.
        project_key: Key of the project owning the TOV.
        tov_key: Key of the TOV the tree belongs to.
        root_uid: Unique ID of the tree root.

    Returns:
        The tree, with ``root_uid`` as its root.
    """
    return await asyncio.to_thread(
        post_project_tov_structure,
        conn=conn,
        project_key=project_key,
        tov_key=tov_key,
        root_uid=root_uid,
    )


async def load_requirements(
    conn: TBConnection,
    project_key: str,
    root_uid: str,
    tov_key: str,
    *,
    cycle_key: str | None = None,
    filtering: FilteringOptions | None = None,
) -> list[RequirementAssignment]:
    """Load the requirements assigned below a tree root of a TOV or cycle.

    Args:
        conn: The active TestBench connection.
        project_key: Key of the project owning the TOV.
        root_uid: Unique ID of the tree root the requirements are limited to.
        tov_key: Key of the TOV whose requirements are loaded.
        cycle_key: Key of a cycle to load the requirements of instead of the TOV's.
        filtering: Optional filters applied when loading the requirements.

    Returns:
        The requirements assigned below ``root_uid``.
    """
    logger.debug("Loading requirements of TOV '%s' (cycle '%s')", tov_key, cycle_key)
    return await asyncio.to_thread(
        get_requirements,
        conn,
        project_key,
        root_uid,
        tov_key,
        cycle_key=cycle_key,
        filtering=filtering,
    )


async def get_theme_spec(
    conn: TBConnection, project_key: str, theme: TestThemeNode
) -> TestThemeSpecification:
    """Read a test theme's specification.

    Read before the theme is marked as in progress: afterwards its description is
    the progress marker and its locker the triggering user.

    Args:
        conn: The active TestBench connection.
        project_key: Key of the project owning the theme.
        theme: The theme to read.

    Returns:
        The theme's specification as it stands.
    """
    details = await asyncio.to_thread(get_test_theme_details, conn, project_key, theme.base.key)
    return details.spec


async def gather_theme_context(
    *,
    conn: TBConnection,
    project_key: str,
    tree: TestStructureTree,
    theme: TestThemeNode,
    spec: TestThemeSpecification,
    requirements: list[Requirement],
    include_earlier_ideas: bool = False,
) -> ThemeContext:
    """Gather what the target theme and everything below it already contain.

    The tree nodes carry names only, so each test case set's details are read to
    learn its description and the requirements it is linked to.

    Args:
        conn: The active TestBench connection.
        project_key: Key of the project owning the theme.
        tree: The test structure tree loaded below the theme.
        theme: The target theme, the root of ``tree``.
        spec: The theme's specification, as read by :func:`get_theme_spec` before
            generation started.
        requirements: The theme's requirements.
        include_earlier_ideas: Whether the idea blocks earlier runs wrote into the
            description count as existing ideas. Set when this run writes its ideas
            as text: there are no test case sets to stand in for them then.

    Returns:
        The theme's context for the prompt.
    """
    subthemes: list[str] = []
    test_case_set_nodes: list[TestCaseSetNode] = []
    for node in tree.nodes:
        if isinstance(node, TestThemeNode) and node.base.key != theme.base.key:
            subthemes.append(_relative_path(node, theme))
        elif isinstance(node, TestCaseSetNode):
            test_case_set_nodes.append(node)

    semaphore = asyncio.Semaphore(TB_MAX_CONCURRENT_REQUESTS)

    async def _existing(node: TestCaseSetNode) -> ExistingTestCaseSet:
        async with semaphore:
            tcs = await asyncio.to_thread(
                get_test_case_set_details, conn, project_key, node.base.key
            )
        return ExistingTestCaseSet(
            path=_relative_path(node, theme),
            description_short=_shorten(html_text(tcs.spec.description)),
            requirement_keys=[reference.key for reference in tcs.spec.requirements],
        )

    existing_test_case_sets = await asyncio.gather(
        *(_existing(node) for node in test_case_set_nodes)
    )

    return ThemeContext(
        theme=Theme(
            key=theme.base.key,
            title=theme.base.name,
            description=spec.description,
            review_comment=spec.reviewComment,
            path=[segment for segment in theme.base.path.split("/") if segment],
            priority=None if spec.priority == Priority.Undefined else spec.priority.value,
            tags=[tag.name for tag in spec.tags],
            udfs={udf.name: udf.value for udf in spec.udfs if udf.value.strip()},
        ),
        requirements=requirements,
        existing_subthemes=subthemes,
        existing_test_case_sets=list(existing_test_case_sets),
        earlier_ideas=earlier_ideas(spec.description) if include_earlier_ideas else [],
    )


def _relative_path(node: TestThemeNode | TestCaseSetNode, theme: TestThemeNode) -> str:
    """Return a node's path below the theme, e.g. ``Subtheme/Test case set``."""
    return node.base.path.removeprefix(f"{theme.base.path}/")


def _shorten(text: str, limit: int = DESCRIPTION_SHORT_MAX_CHARS) -> str:
    """Collapse whitespace and cut the text to ``limit`` characters."""
    text = " ".join(text.split())
    return text if len(text) <= limit else f"{text[: limit - 1].rstrip()}…"
