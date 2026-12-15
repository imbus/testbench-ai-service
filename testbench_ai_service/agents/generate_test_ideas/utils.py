"""What the agent writes to TestBench: the theme's description and the test case sets."""

import asyncio
import re
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path

from requests import HTTPError
from testbench_cli_reporter.testbench import Connection as TBConnection

from testbench_ai_service.agents.generate_test_ideas.context import GENERATED_IDEAS_BLOCK
from testbench_ai_service.agents.generate_test_ideas.description import description_blocks
from testbench_ai_service.agents.generate_test_ideas.model import (
    Requirement,
    TestIdea,
    TestIdeaResult,
)
from testbench_ai_service.log import logger
from testbench_ai_service.models.language import LanguageOption
from testbench_ai_service.models.testbench import (
    OptionalUser,
    RichTextInfo,
    SpecificationDetailsForUpdate,
)
from testbench_ai_service.utils.html_utils import (
    add_html_body_tags,
    escape_html,
    has_visible_text,
)
from testbench_ai_service.utils.i18n import get_translation
from testbench_ai_service.utils.template_utils import render_template, resolve_template_path
from testbench_ai_service.utils.testbench import (
    create_test_case_set,
    delete_test_case_set,
    patch_test_structure_element_spec,
)
from testbench_ai_service.utils.time_utils import current_time

#: Folder of the write-back templates below ``templates/<language>/``. A built-in
#: agent ships its templates there, so they are found whatever key the agent is
#: registered under; ``ExecutionContext.agent_key`` would only fit an agent package,
#: whose templates are copied to its key.
AGENT_KEY = "generate_test_ideas"
CREATE_TEST_CASE_SETS_MIN_VERSION = [5, 0]
FORBIDDEN_NAME_CHARS = re.compile(r"[/.,'<;>&]")
NAME_MAX_CHARS = 255
#: A generated block together with the two line breaks the templates put before it.
GENERATED_BLOCK_WITH_BREAKS = re.compile(
    r"(?:\s*<br\s*/?>){0,2}\s*" + GENERATED_IDEAS_BLOCK.pattern, GENERATED_IDEAS_BLOCK.flags
)


#: Line breaks at the start of a description, left when a notice at the top is removed.
LEADING_BREAKS = re.compile(r"^(?:\s*<br\s*/?>)+")


def _failure_notice(language: LanguageOption) -> re.Pattern[str]:
    """The notice ``failed.jinja`` writes, with the line breaks it put before it.

    The heading is ``generate_test_ideas.run.failed`` followed by the time; the hint
    below it is the plain text up to the next tag.
    """
    heading = re.escape(escape_html(get_translation("generate_test_ideas.run.failed", language)))
    return re.compile(
        r"(?:\s*<br\s*/?>){0,2}\s*<b>\s*" + heading + r"\s+[-\u2013][^<]*</b>\s*<br\s*/?>[^<]*",
        re.IGNORECASE,
    )


def without_run_notices(html: str) -> str:
    """Remove the notices earlier runs wrote into a description.

    Two notices are removed: the "no new test ideas" blocks, recognised by the
    layout of ``template.jinja`` and the notice, and the notice of a failed run,
    recognised by the heading of ``failed.jinja``. Either is found in any language,
    so a run in English also replaces a German one. The line breaks a template put
    before a notice go with it. Blocks with ideas are left alone.

    Args:
        html: A theme description without body tags.

    Returns:
        The description without such notices and without surrounding whitespace.
    """
    notices = [
        escape_html(get_translation("generate_test_ideas.run.no_ideas", language))
        for language in LanguageOption
    ]

    def _drop(match: re.Match[str]) -> str:
        return "" if any(notice in match.group() for notice in notices) else match.group()

    html = GENERATED_BLOCK_WITH_BREAKS.sub(_drop, html)
    for language in LanguageOption:
        html = _failure_notice(language).sub("", html)
    return LEADING_BREAKS.sub("", html).strip()


@dataclass(frozen=True)
class WriteTarget:
    """Where write-back goes and on whose behalf: the project and TOV, the user, the templates."""

    conn: TBConnection
    project_key: str
    tov_key: str
    user_key: str
    language: LanguageOption
    templates_dir: Path
    agent_key: str

    def render(self, template_name: str, values: dict[str, object]) -> str:
        """Render one of the agent's write-back templates, with ``current_time`` added."""
        template_path = resolve_template_path(
            template_name,
            templates_dir=self.templates_dir,
            language=self.language,
            agent_key=self.agent_key,
        )
        return render_template(template_path, {"current_time": current_time(), **values})


@dataclass(frozen=True)
class ThemeWriteBack:
    """Writes the run's states into one test theme's specification.

    Every write records the triggering user as reviewer. :meth:`started` locks the
    theme; the other writes leave it locked the way it was before the run: by the
    user when ``keep_locked``, otherwise not at all -- the ``keep_locked`` variant of
    the three-state pattern.

    A run that ends well removes the notices of earlier runs -- "no new test ideas"
    and "failed" (see :func:`without_run_notices`) --, so the theme carries at most
    one "no new test ideas" notice and none of a failure that a later run made
    wrong. The writes while running or after a failure keep the description as it
    was.

    Attributes:
        target: Project, user and templates.
        spec_key: The theme specification to patch.
        previous_description: The description from before the run, without body tags.
        keep_locked: The user held the theme's lock before the run.
    """

    target: WriteTarget
    spec_key: str
    previous_description: str
    keep_locked: bool = False

    async def started(self) -> None:
        """Mark the theme as having test idea generation in progress, and lock it."""
        await self._patch(self._render("started.jinja"), locker=self.target.user_key)

    async def ideas(self, test_ideas: str) -> None:
        """Write the rendered test ideas above the previous description.

        Args:
            test_ideas: The ideas as plain text, see :func:`render_test_ideas`;
                escaped here.
        """
        await self._patch(
            self._render(
                "template.jinja",
                previous=self._previous_without_notices,
                description=escape_html(test_ideas),
            ),
            locker=self._locker_after_run,
        )

    async def previous(self) -> None:
        """Put back the previous description, without any test ideas.

        Used when the ideas became test case sets: they live in the sets, so the
        theme keeps only what it said before the run, less the "no new test ideas"
        or failure notices of earlier runs that the new sets have made wrong.
        """
        await self._patch(
            add_html_body_tags(self._previous_without_notices), locker=self._locker_after_run
        )

    async def failed(self) -> None:
        """Write the failure notice above the previous description."""
        await self._patch(self._render("failed.jinja"), locker=self._locker_after_run)

    @property
    def _locker_after_run(self) -> str | None:
        return self.target.user_key if self.keep_locked else None

    @property
    def _previous_without_notices(self) -> str:
        return without_run_notices(self.previous_description)

    def _render(self, template_name: str, previous: str | None = None, **values: object) -> str:
        if previous is None:
            previous = self.previous_description
        return self.target.render(
            template_name,
            {"previous_description": previous if has_visible_text(previous) else None, **values},
        )

    async def _patch(self, description_html: str, *, locker: str | None) -> None:
        target = self.target
        await patch_test_structure_element_spec(
            target.conn,
            target.project_key,
            self.spec_key,
            SpecificationDetailsForUpdate(
                reviewer=OptionalUser(optional=target.user_key),
                locker=OptionalUser(optional=locker),
                description=RichTextInfo(html=description_html, images=[]),
            ),
        )


def covers_line(idea: TestIdea, language: LanguageOption) -> str | None:
    """The line naming the requirements an idea covers, or ``None`` if it names none."""
    if not idea.covered_requirements:
        return None
    covers = get_translation("generate_test_ideas.run.covers", language)
    return f"{covers}: {', '.join(idea.covered_requirements)}"


def render_idea_body(idea: TestIdea, language: LanguageOption) -> list[str]:
    """An idea's description lines, followed by the requirements it covers, if any."""
    lines = idea.description.splitlines()
    if covers := covers_line(idea, language):
        lines.append(covers)
    return lines


def render_test_ideas(
    result: TestIdeaResult, requirements: list[Requirement], language: LanguageOption
) -> str:
    """Render the validated test ideas as the plain text written into the theme.

    A header lists the theme's requirements, followed by the numbered subthemes
    with their ideas and then the ideas directly under the theme. An empty result
    renders the header and a notice that no ideas were generated.

    Args:
        result: The test ideas after :func:`apply_guardrails`.
        requirements: The theme's requirements, for the header.
        language: Language of the labels.

    Returns:
        The rendered text, unescaped.
    """
    test_theme = get_translation("generate_test_ideas.run.test_theme", language)
    test_case = get_translation("generate_test_ideas.run.test_case", language)

    def _idea(number: str, idea: TestIdea, indent: str) -> list[str]:
        lines = [f"{indent}{number} {test_case}: {idea.title}"]
        lines.extend(
            f"{indent}   {line}" if line.strip() else ""
            for line in render_idea_body(idea, language)
        )
        return lines

    header = [get_translation("generate_test_ideas.run.ideas_for", language)]
    header.extend(f"{requirement.identifier}: {requirement.title}" for requirement in requirements)
    entries: list[list[str]] = []
    number = 0
    for group in result.groups:
        if group.theme_name is None:
            for idea in group.ideas:
                number += 1
                entries.append(_idea(str(number), idea, ""))
            continue
        number += 1
        entry = [f"{number} {test_theme}: {group.theme_name}"]
        for index, idea in enumerate(group.ideas, start=1):
            entry.append("")
            entry.extend(_idea(f"{number}.{index}", idea, "   "))
        entries.append(entry)
    if not entries:
        entries.append([get_translation("generate_test_ideas.run.no_ideas", language)])

    return "\n\n".join("\n".join(block) for block in [header, *entries])


class TestCaseSetCreationForbiddenError(Exception):
    """TestBench refused to create the first test case set with 403.

    Typically a JWT without ``ModifyTestStructureElements``. Nothing was created.
    """


@dataclass(frozen=True)
class CreatedTestCaseSet:
    """A test case set created by the agent, kept for the rollback."""

    key: str
    spec_key: str


def test_case_set_name(title: str, number: int, language: LanguageOption) -> str:
    """Turn an idea's title into a name TestBench accepts for a test case set.

    Characters TestBench rejects become spaces, whitespace is collapsed and the
    name is cut to :data:`NAME_MAX_CHARS`. A title with nothing left falls back to
    the translated "Test case <number>".

    Args:
        title: The idea's title.
        number: Position of the idea, for the fallback name.
        language: Language of the fallback name.

    Returns:
        A non-empty name of at most :data:`NAME_MAX_CHARS` characters.
    """
    name = " ".join(FORBIDDEN_NAME_CHARS.sub(" ", title).split())[:NAME_MAX_CHARS].rstrip()
    return name or f"{get_translation('generate_test_ideas.run.test_case', language)} {number}"


def render_test_case_set_description(idea: TestIdea, target: WriteTarget) -> str:
    """Render the HTML description of the test case set created for an idea.

    Args:
        idea: The idea after :func:`apply_guardrails`.
        target: Language and templates of the write-back.

    The description is read into headings, lines and lists with its parameters
    marked (see :mod:`.description`); the template formats and escapes them.

    Returns:
        A full ``<html><body>`` document with the escaped idea.
    """
    body = idea.description
    if covers := covers_line(idea, target.language):
        body = f"{body}\n\n{covers}"
    return target.render("test_case_set.jinja", {"blocks": description_blocks(body)})


async def create_test_case_sets(
    target: WriteTarget,
    theme_key: str,
    result: TestIdeaResult,
    created: list[CreatedTestCaseSet],
) -> None:
    """Create one test case set per idea, flat below the theme, in the ideas' order.

    TestBench cannot create test themes, so the subtheme grouping of the ideas is
    dropped. Each set is created locked, given the idea as its description and
    unlocked again. Every created set is appended to ``created`` right away, so the
    caller can roll back what exists when a later step fails.

    Args:
        target: Project, TOV, language and templates of the write-back.
        theme_key: Element key of the theme the sets are created under.
        result: The ideas after :func:`apply_guardrails`.
        created: Receives every set created, in order.

    Raises:
        TestCaseSetCreationForbiddenError: TestBench answered the first creation with 403.
        Exception: Any other TestBench error; ``created`` lists what exists.
    """
    for number, idea in enumerate(result.ideas, start=1):
        name = test_case_set_name(idea.title, number, target.language)
        try:
            details = await asyncio.to_thread(
                create_test_case_set,
                target.conn,
                target.project_key,
                target.tov_key,
                theme_key,
                name,
                keep_locked=True,
            )
        except HTTPError as error:
            status = error.response.status_code if error.response is not None else None
            if status == HTTPStatus.FORBIDDEN and not created:
                body = error.response.text.strip() if error.response is not None else ""
                raise TestCaseSetCreationForbiddenError(body or str(error)) from error
            raise
        created.append(CreatedTestCaseSet(key=details.key, spec_key=details.spec.key))
        await patch_test_structure_element_spec(
            target.conn,
            target.project_key,
            details.spec.key,
            SpecificationDetailsForUpdate(
                locker=OptionalUser(optional=None),
                description=RichTextInfo(
                    html=render_test_case_set_description(idea, target),
                    images=[],
                ),
            ),
        )


async def delete_test_case_sets(target: WriteTarget, created: list[CreatedTestCaseSet]) -> None:
    """Delete the test case sets the agent created, newest first, as far as possible.

    TestBench deletes a set only while the caller holds the lock on it (and on the
    parent theme, which the run holds until the end), so each set is locked first.
    A set that cannot be deleted is logged and left; the others are still tried.

    Args:
        target: Project and user; the user takes the lock.
        created: The sets to delete.
    """
    for test_case_set in reversed(created):
        try:
            await patch_test_structure_element_spec(
                target.conn,
                target.project_key,
                test_case_set.spec_key,
                SpecificationDetailsForUpdate(locker=OptionalUser(optional=target.user_key)),
            )
            await asyncio.to_thread(
                delete_test_case_set, target.conn, target.project_key, test_case_set.key
            )
        except Exception as error:
            logger.error(
                "Could not delete the created test case set '%s': %r", test_case_set.key, error
            )
