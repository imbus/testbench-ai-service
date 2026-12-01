"""The block the link checker writes into a set's review comment."""

from html import escape

from testbench_ai_service.agents.link_checker.model import RequirementFinding, SetResult
from testbench_ai_service.models.language import LanguageOption
from testbench_ai_service.utils.i18n import get_translation
from testbench_ai_service.utils.traceability.review_writer import render_marked_html_block

#: Marks the block in the review comment. Fixed and the same in every language, so a
#: rerun finds the block whatever language wrote it.
BLOCK_ID = "tb-ai-link-checker"


def _text(key: str, language: LanguageOption, **values) -> str:
    text: str = get_translation(f"link_checker.{key}", language, **values)
    return text


#: Colour of each verdict and of each state of an open aspect in the review comment.
_VERDICT_COLORS = {
    "covered": "#2e7d32",
    "partial": "#b26a00",
    "not_covered": "#c62828",
    "not_assessable": "#616161",
}
_ASPECT_COLORS = {"partial": "#b26a00", "missing": "#c62828"}


def _colored(text: str, color: str, *, bold: bool = False) -> str:
    """*text* escaped and in *color*, optionally bold."""
    inner = f"<b>{escape(text)}</b>" if bold else escape(text)
    return f"<span style='color: {color};'>{inner}</span>"


#: The table is styled with HTML attributes: TestBench renders rich text with Swing,
#: which ignores most CSS on tables.
_TABLE_OPEN = "<table border='1' cellspacing='0' cellpadding='4' width='100%'>"
_HEADER_BACKGROUND = "#eeeeee"
_COLUMNS = ("requirement", "verdict", "open", "suggestion")


def _cell(content: str, **attributes: str) -> str:
    extra = "".join(f" {name}='{value}'" for name, value in attributes.items())
    return f"<td valign='top'{extra}>{content}</td>"


def _header_row(language: LanguageOption) -> str:
    cells = "".join(
        _cell(f"<b>{escape(_text(f'block.column.{column}', language))}</b>") for column in _COLUMNS
    )
    return f"<tr bgcolor='{_HEADER_BACKGROUND}'>{cells}</tr>"


def _open_aspects_html(finding: RequirementFinding, language: LanguageOption) -> str:
    """One line per aspect the set does not fully prove."""
    lines = []
    for open_aspect in finding.open_aspects:
        key = open_aspect.strength or "missing"
        state = _colored(_text(f"aspect.{key}", language), _ASPECT_COLORS.get(key, "#616161"))
        aspect = open_aspect.aspect
        lines.append(
            _text(
                "block.aspect",
                language,
                id=f"<b>{escape(aspect.id)}</b>",
                statement=escape(aspect.statement),
                state=state,
            )
        )
    return "<br/>".join(lines)


def _finding_row(finding: RequirementFinding, language: LanguageOption) -> str:
    """One table row: the requirement, its verdict, what is open and how to close it."""
    name = f"{finding.requirement_ref} {finding.title}".strip()
    verdict = _colored(
        _text(f"verdict.{finding.verdict}", language),
        _VERDICT_COLORS.get(finding.verdict, "#616161"),
        bold=True,
    )
    cells = [_cell(f"<b>{escape(name)}</b>"), _cell(verdict)]
    if finding.reason is not None:
        reason = escape(_text(f"reason.{finding.reason}", language))
        cells.append(_cell(f"<i>{reason}</i>", colspan="2"))
    else:
        cells.append(_cell(_open_aspects_html(finding, language)))
        cells.append(_cell(escape(finding.suggestion or "")))
    return f"<tr>{''.join(cells)}</tr>"


def block_body(result: SetResult, language: LanguageOption) -> str:
    """The HTML body of a set's block: a table of the requirements with a finding.

    A set whose linked requirements are all covered gets one line saying so. Every
    value is escaped here; the translations are trusted text.
    """
    open_findings = [finding for finding in result.findings if finding.verdict != "covered"]
    if not open_findings:
        return _colored(
            _text("block.all_covered", language, count=len(result.findings)),
            _VERDICT_COLORS["covered"],
        )
    rows = "".join(_finding_row(finding, language) for finding in open_findings)
    return f"{_TABLE_OPEN}{_header_row(language)}{rows}</table>"


def render_set_block(result: SetResult, language: LanguageOption, timestamp: str) -> str:
    return render_marked_html_block(
        block_id=BLOCK_ID,
        heading=_text("block.heading", language),
        body_html=block_body(result, language),
        disclaimer=get_translation("shared.run.disclaimer", language),
        timestamp=timestamp,
    )


def render_report(results: list[SetResult]) -> str:
    """Every set's findings as readable log lines."""
    lines = []
    for result in results:
        lines.append(f"Links of {result.path}:")
        for finding in result.findings:
            status = finding.verdict + (f" ({finding.reason})" if finding.reason else "")
            lines.append(f"  {finding.requirement_ref}: {status}")
            lines.extend(
                f"    {verdict.aspect.id} {verdict.strength or 'missing'}: "
                f"{verdict.aspect.statement}"
                for verdict in finding.aspects
            )
            if finding.suggestion:
                lines.append(f"    suggestion: {finding.suggestion}")
    return "\n".join(lines)
