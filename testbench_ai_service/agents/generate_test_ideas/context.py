"""Rendering of the context sent to the model.

The requirements endpoint already returns exactly the requirements assigned below
the triggering test theme, so no selection or trimming happens here: every target
is rendered in full, followed by what the theme already contains.
"""

import re
from collections.abc import Callable

from testbench_ai_service.agents.generate_test_ideas.model import Requirement, ThemeContext
from testbench_ai_service.models.agent import AgentData
from testbench_ai_service.utils.html_utils import (
    html_to_structured_text,
    strip_html_header,
    visible_text,
)


class RequirementAgentData(AgentData):
    """Template variables the requirement agent exposes as ``{{ agent.<key> }}``.

    Sections with nothing to show are empty strings rather than missing keys,
    because ``validate_template_and_agent_vars`` matches these names against the
    prompt template at request time.
    """

    requirements: list[str]
    existing_tests: str


#: Requirement attributes rendered on the detail line, in order.
DETAIL_ATTRIBUTES: tuple[tuple[str, Callable[[Requirement], str | None]], ...] = (
    ("version", lambda requirement: requirement.version),
    ("status", lambda requirement: requirement.status),
    ("priority", lambda requirement: requirement.priority),
    ("owner", lambda requirement: requirement.owner),
)

GENERATED_IDEAS_BLOCK = re.compile(
    r"<b>[^<]*</b>\s*<br\s*/?>\s*"
    r"<div style=[\"']white-space:\s*pre-wrap;?[\"']>.*?</div>\s*"
    r"<div style=[\"']padding-top:\s*5px;?[\"']>\s*<div[^>]*>.*?</div>\s*</div>",
    re.DOTALL | re.IGNORECASE,
)


def html_text(html: str) -> str:
    """Return the visible text of an HTML document or fragment, whitespace collapsed.

    ``<head>`` and ``<header>`` are left out, so shortening the text keeps the
    description proper.
    """
    return visible_text(strip_html_header(html))


def strip_generated_ideas(html: str) -> str:
    """Remove the test idea blocks earlier runs wrote into a description.

    Fed back to the model, its own earlier output would read as existing coverage
    and be repeated rather than complemented.
    """
    return GENERATED_IDEAS_BLOCK.sub("", html)


def render_requirement(requirement: Requirement, covered_by: list[str] | None = None) -> str:
    """Render a requirement as its identifier and title, its attributes, its description
    and the test case sets already linked to it.

    The description comes from the requirement service as HTML and is rendered as
    plain text that keeps its line breaks, lists and tables. Attributes that are
    unset and a description without visible text are omitted rather than rendered
    empty.

    Args:
        requirement: The requirement to render.
        covered_by: Paths of the test case sets linked to the requirement, or
            ``None`` to leave the coverage line out.

    Returns:
        The rendered lines, without a trailing newline.
    """
    lines = [f"- {requirement_identifier(requirement)}: {requirement.title}"]
    attributes = [
        f"{label}: {value}"
        for label, value_of in DETAIL_ATTRIBUTES
        if (value := value_of(requirement))
    ]
    if attributes:
        lines.append("  " + " | ".join(attributes))
    description = html_to_structured_text(strip_html_header(requirement.description or ""))
    if description:
        lines.append("  description:")
        lines.extend(f"    {line}" if line else "" for line in description.splitlines())
    if covered_by is not None:
        lines.append(f"  existing test case sets: {', '.join(covered_by) or 'none'}")
    return "\n".join(lines)


def render_existing_tests(theme_context: ThemeContext) -> str:
    """Render the target theme's own attributes and what is already below it."""
    theme = theme_context.theme
    lines = [f"Test theme: {theme.title}"]
    if theme.path:
        lines.append(f"Path: {' / '.join(theme.path)}")
    if theme.priority:
        lines.append(f"Priority: {theme.priority}")
    if theme.tags:
        lines.append(f"Tags: {', '.join(theme.tags)}")
    lines.extend(f"{name}: {value}" for name, value in theme.udfs.items())
    if description := html_text(strip_generated_ideas(theme.description)):
        lines.append(f"Current description: {description}")
    if review_comment := html_text(theme.review_comment):
        lines.append(f"Review comment: {review_comment}")
    if theme_context.existing_subthemes:
        lines.append("Test themes already below this theme:")
        lines.extend(f"- {path}" for path in theme_context.existing_subthemes)
    if theme_context.existing_test_case_sets:
        lines.append("Test case sets already below this theme:")
        lines.extend(render_existing_test_case_sets(theme_context))
    return "\n".join(lines)


def render_existing_test_case_sets(theme_context: ThemeContext) -> list[str]:
    """One entry per test case set below the theme: its path, short description and links."""
    identifiers = {
        requirement.key: requirement_identifier(requirement)
        for requirement in theme_context.requirements
    }
    lines = []
    for test_case_set in theme_context.existing_test_case_sets:
        entry = f"- {test_case_set.path}"
        if test_case_set.description_short:
            entry += f": {test_case_set.description_short}"
        lines.append(entry)
        if linked := render_linked_requirements(test_case_set.requirement_keys, identifiers):
            lines.append(f"  linked requirements: {linked}")
    return lines


def render_linked_requirements(keys: list[str], identifiers: dict[str, str]) -> str:
    """Name the requirements a test case set is linked to, as the model knows them.

    Requirements of the theme are named by their identifier; the others are only
    counted, since the model knows nothing else about them.

    Args:
        keys: TestBench keys of the requirements the set is linked to.
        identifiers: Identifier of each requirement of the theme, by its key.

    Returns:
        E.g. ``ER_1, ER_2, 1 outside this theme``; empty for a set without links.
    """
    inside = [identifiers[key] for key in keys if key in identifiers]
    outside = len(keys) - len(inside)
    parts = [*inside, f"{outside} outside this theme"] if outside else inside
    return ", ".join(parts)


def requirement_identifier(requirement: Requirement) -> str:
    """The identifier a requirement is shown to the model with, and named by in its answers."""
    return requirement.external_ref or requirement.key


def assemble_context(theme_context: ThemeContext) -> RequirementAgentData:
    """Assemble the prompt context: every requirement of the theme and its existing tests.

    Every step of the prompt's chain is rendered with this same context.

    Args:
        theme_context: The target theme, its requirements and what is below it.

    Returns:
        The rendered template variables.
    """
    coverage = theme_context.coverage()
    return {
        "requirements": [
            render_requirement(requirement, coverage[requirement.key])
            for requirement in theme_context.requirements
        ],
        "existing_tests": render_existing_tests(theme_context),
    }
