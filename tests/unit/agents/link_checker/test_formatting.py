"""The review block lists only the requirements with a finding."""

from testbench_ai_service.agents.link_checker.formatting import (
    BLOCK_ID,
    block_body,
    render_set_block,
)
from testbench_ai_service.agents.link_checker.model import (
    AspectVerdict,
    RequirementFinding,
    SetResult,
)
from testbench_ai_service.models.language import LanguageOption
from testbench_ai_service.utils.i18n import load_translations
from testbench_ai_service.utils.traceability.models import Aspect
from testbench_ai_service.utils.traceability.review_writer import (
    has_marked_block,
    remove_marked_block,
)

load_translations()

EN = LanguageOption.ENGLISH
DE = LanguageOption.GERMAN


def _aspect(aspect_id, statement, strength):
    return AspectVerdict(
        aspect=Aspect(id=aspect_id, statement=statement, kind="happy_path", source_quote="q"),
        strength=strength,
    )


def _finding(ref, verdict, **fields):
    values = {"requirement_key": ref, "requirement_ref": ref, "title": "Login", "verdict": verdict}
    return RequirementFinding(**values, **fields)


COVERED = _finding("REQ-1", "covered", aspects=[_aspect("A1", "Login succeeds", "full")])
PARTIAL = _finding(
    "REQ-2",
    "partial",
    aspects=[
        _aspect("A1", "Login succeeds", "full"),
        _aspect("A2", "Lock after 3 failures", None),
        _aspect("A3", "Error message shown", "partial"),
    ],
    suggestion="Add a test case that fails three times.",
)
NOT_COVERED = _finding("REQ-3", "not_covered", aspects=[_aspect("A1", "Export works", None)])
NO_TEXT = _finding("REQ-4", "not_assessable", reason="no_requirement_text")


def _result(*findings):
    return SetResult(set_key="s1", path="/Auth/s1", findings=list(findings))


def test_a_set_without_findings_says_all_requirements_are_tested():
    assert block_body(_result(COVERED, COVERED), EN) == (
        "<span style='color: #2e7d32;'>"
        "All 2 linked requirements are tested by this test case set.</span>"
    )


HEADER_EN = (
    "<tr bgcolor='#eeeeee'>"
    "<td valign='top'><b>Requirement</b></td>"
    "<td valign='top'><b>Result</b></td>"
    "<td valign='top'><b>Open aspects</b></td>"
    "<td valign='top'><b>Suggestion</b></td>"
    "</tr>"
)


def test_the_findings_are_a_table_with_a_header_row():
    body = block_body(_result(PARTIAL), EN)

    assert body.startswith(
        "<table border='1' cellspacing='0' cellpadding='4' width='100%'>" + HEADER_EN
    )
    assert body.endswith("</table>")


def test_covered_requirements_are_left_out_of_the_findings():
    body = block_body(_result(COVERED, PARTIAL), EN)

    assert "REQ-1" not in body
    assert body.count("<tr>") == 1


def test_a_partial_requirement_lists_its_open_aspects_and_the_suggestion():
    assert block_body(_result(PARTIAL), EN).split(HEADER_EN, 1)[1] == (
        "<tr>"
        "<td valign='top'><b>REQ-2 Login</b></td>"
        "<td valign='top'><span style='color: #b26a00;'><b>partially covered</b></span></td>"
        "<td valign='top'>"
        "<b>A2</b> Lock after 3 failures (<span style='color: #c62828;'>not tested</span>)<br/>"
        "<b>A3</b> Error message shown (<span style='color: #b26a00;'>result not checked</span>)"
        "</td>"
        "<td valign='top'>Add a test case that fails three times.</td>"
        "</tr></table>"
    )


def test_a_requirement_without_suggestion_leaves_the_suggestion_cell_empty():
    body = block_body(_result(NOT_COVERED), EN)

    assert "<span style='color: #c62828;'><b>not covered</b></span>" in body
    assert (
        "<td valign='top'><b>A1</b> Export works "
        "(<span style='color: #c62828;'>not tested</span>)</td><td valign='top'></td></tr>"
    ) in body


def test_a_requirement_that_cannot_be_assessed_gives_the_reason_across_both_columns():
    body = block_body(_result(NO_TEXT), EN)

    assert "<span style='color: #616161;'><b>not assessable</b></span>" in body
    assert (
        "<td valign='top' colspan='2'><i>"
        "The requirement has no description to check the test case set against.</i></td>"
    ) in body


def test_the_block_is_written_in_the_run_language():
    body = block_body(_result(NO_TEXT), DE)

    assert "nicht beurteilbar" in body
    assert "<b>Anforderung</b>" in body


def test_the_block_is_wrapped_in_the_marked_div_and_escapes_its_text():
    finding = _finding(
        "REQ-<5>",
        "not_covered",
        aspects=[_aspect("A&1", "x < y", None)],
        suggestion="Check <b>all</b> & more",
    )

    block = render_set_block(_result(finding), EN, "2026-11-27 10:00")

    assert block.startswith(f"<div id='{BLOCK_ID}'><b>AI Link Check - 2026-11-27 10:00</b>")
    assert block.endswith("</div>")
    assert "REQ-&lt;5&gt; Login" in block
    assert "<b>A&amp;1</b> x &lt; y" in block
    assert "Check &lt;b&gt;all&lt;/b&gt; &amp; more" in block
    assert "AI-generated responses may be inaccurate." in block


def test_the_block_is_found_again_by_its_id():
    block = render_set_block(_result(PARTIAL), EN, "2026-11-27 10:00")
    comment = f"<html><body>{block}<br/>Human note</body></html>"

    assert has_marked_block(comment, BLOCK_ID)
    assert remove_marked_block(comment, BLOCK_ID) == "Human note"
