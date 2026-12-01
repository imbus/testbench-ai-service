"""One block per set, found again by the ID of its wrapping ``div``."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from testbench_ai_service.utils.traceability import review_writer
from testbench_ai_service.utils.traceability.models import TestCaseSetDetail
from testbench_ai_service.utils.traceability.review_writer import (
    WriteOutcome,
    has_marked_block,
    remove_marked_block,
    remove_marked_review_block,
    render_block,
    render_marked_block,
    replace_marked_block,
    write_marked_review_block,
)

BLOCK_ID = "tb-ai-link-checker"
DISCLAIMER = "AI-generated responses may be inaccurate."


def _block(
    body="1 of 2 linked requirements are not fully tested", heading="AI Link Check", time="t1"
):
    return render_marked_block(BLOCK_ID, heading, body, DISCLAIMER, time)


#: The block of an agent that marks its block by heading only, as the coverage checker does.
OTHER_AGENT = render_block("AI Coverage", "REQ-42", "Proves A1 (full).", DISCLAIMER, "t0")

#: The block as TestBench may store it: double quotes, void ``<br>``, line breaks.
NORMALISED = (
    f'<div id="{BLOCK_ID}">\n<b>AI Link Check - t1</b>\n<br>\n'
    '<div style="white-space: pre-wrap">old</div>\n'
    '<div style="padding-top: 5px"><div style="border-top: 1px solid black">x</div></div>\n'
    "</div>"
)


def test_the_block_is_one_div_with_the_id_around_the_usual_block():
    block = _block(body="a < b")

    assert block.startswith(f"<div id='{BLOCK_ID}'><b>AI Link Check - t1</b><br/>")
    assert "a &lt; b" in block
    assert block.count("<div") == block.count("</div>")


class TestReplace:
    def test_an_empty_comment_becomes_the_block(self):
        assert replace_marked_block("<html><body></body></html>", BLOCK_ID, _block()) == _block()

    def test_the_block_goes_above_an_existing_comment(self):
        result = replace_marked_block("<p>Please check step 3</p>", BLOCK_ID, _block())

        assert result == f"{_block()}<br/><p>Please check step 3</p>"

    def test_a_rerun_replaces_its_own_block_in_place(self):
        old, new = _block(body="old"), _block(body="new", time="t2")

        result = replace_marked_block(f"<p>before</p>{old}<p>after</p>", BLOCK_ID, new)

        assert result == f"<p>before</p>{new}<p>after</p>"

    def test_a_block_written_in_the_other_language_is_replaced(self):
        german = _block(heading="KI-Link-Prüfung", body="alt")

        assert replace_marked_block(german, BLOCK_ID, _block()) == _block()

    def test_blocks_of_other_agents_stay_untouched(self):
        new = _block(body="new")

        result = replace_marked_block(f"{OTHER_AGENT}<br/>{_block(body='old')}", BLOCK_ID, new)

        assert result == f"{OTHER_AGENT}<br/>{new}"

    def test_html_normalised_by_testbench_is_still_recognised(self):
        new = _block(body="new")

        assert replace_marked_block(f"<p>a</p>{NORMALISED}<p>b</p>", BLOCK_ID, new) == (
            f"<p>a</p>{new}<p>b</p>"
        )

    def test_a_div_with_a_longer_id_is_another_block(self):
        other = f"<div id='{BLOCK_ID}-2'>other</div>"

        assert replace_marked_block(other, BLOCK_ID, _block()) == f"{_block()}<br/>{other}"

    def test_a_block_that_is_never_closed_is_replaced_to_the_end(self):
        broken = f"<p>a</p><div id='{BLOCK_ID}'><b>AI Link Check - t1</b><div>old"

        assert replace_marked_block(broken, BLOCK_ID, _block()) == f"<p>a</p>{_block()}"


class TestRemove:
    def test_the_block_and_its_separator_are_removed(self):
        comment = f"{_block()}<br/><p>Please check step 3</p>"

        assert remove_marked_block(comment, BLOCK_ID) == "<p>Please check step 3</p>"

    def test_a_comment_that_was_only_the_block_becomes_empty(self):
        assert remove_marked_block(f"<html><body>{_block()}</body></html>", BLOCK_ID) == ""

    def test_the_normalised_block_is_removed(self):
        assert remove_marked_block(f"<p>a</p>{NORMALISED}\n<br>\n<p>b</p>", BLOCK_ID) == (
            "<p>a</p>\n<p>b</p>"
        )

    def test_blocks_of_other_agents_stay(self):
        assert (
            remove_marked_block(f"{OTHER_AGENT}<br/>{_block()}", BLOCK_ID) == f"{OTHER_AGENT}<br/>"
        )

    def test_without_the_block_there_is_nothing_to_write(self):
        assert remove_marked_block(OTHER_AGENT, BLOCK_ID) is None


@pytest.mark.parametrize(
    ("comment", "found"),
    [(_block(), True), (NORMALISED, True), (OTHER_AGENT, False), ("", False), (None, False)],
)
def test_the_block_is_detected_in_a_comment(comment, found):
    assert has_marked_block(comment, BLOCK_ID) is found


SET = TestCaseSetDetail(
    key="s1",
    spec_key="spec-s1",
    unique_id="U-s1",
    title="Set s1",
    path="/Auth/s1",
    description="",
    spec_status="Released",
    test_cases=[],
)


class TestWriting:
    @pytest.fixture
    def testbench(self, monkeypatch):
        state = SimpleNamespace(locker=None, comment="<html><body><p>note</p></body></html>")
        conn = MagicMock()
        conn.server_url = "http://tb/api/"

        def _structure(*args):
            locker = SimpleNamespace(key=state.locker) if state.locker else None
            return SimpleNamespace(root=SimpleNamespace(spec=SimpleNamespace(locker=locker)))

        def _details(*args):
            spec = SimpleNamespace(key="spec-s1", reviewComment=state.comment)
            return SimpleNamespace(spec=spec)

        monkeypatch.setattr(review_writer, "post_project_tov_structure", _structure)
        monkeypatch.setattr(review_writer, "get_test_case_set_details", _details)
        state.conn = conn
        return state

    @staticmethod
    def _written(testbench):
        return testbench.conn.session.patch.call_args.kwargs["json"]["reviewComment"]["html"]

    async def test_the_block_is_patched_into_the_fresh_comment(self, testbench):
        outcome = await write_marked_review_block(
            testbench.conn, "7", "42", "me", SET, BLOCK_ID, _block()
        )

        assert outcome == WriteOutcome.WRITTEN
        assert self._written(testbench) == f"<html><body>{_block()}<br/><p>note</p></body></html>"

    async def test_a_set_locked_by_another_user_is_not_written(self, testbench):
        testbench.locker = "other"

        outcome = await write_marked_review_block(
            testbench.conn, "7", "42", "me", SET, BLOCK_ID, _block()
        )

        assert outcome == WriteOutcome.LOCKED
        testbench.conn.session.patch.assert_not_called()

    async def test_removing_patches_the_comment_without_the_block(self, testbench):
        testbench.comment = f"<html><body>{_block()}<br/><p>note</p></body></html>"

        outcome = await remove_marked_review_block(testbench.conn, "7", "42", "me", SET, BLOCK_ID)

        assert outcome == WriteOutcome.WRITTEN
        assert self._written(testbench) == "<html><body><p>note</p></body></html>"

    async def test_removing_from_a_comment_without_the_block_writes_nothing(self, testbench):
        outcome = await remove_marked_review_block(testbench.conn, "7", "42", "me", SET, BLOCK_ID)

        assert outcome == WriteOutcome.WRITTEN
        testbench.conn.session.patch.assert_not_called()
