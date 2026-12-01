"""The precheck refuses what cannot be checked and filters the sets of the scope."""

from types import SimpleNamespace

import pytest

from testbench_ai_service.agents.link_checker import agent as agent_module
from testbench_ai_service.agents.link_checker.agent import LinkChecker
from testbench_ai_service.agents.link_checker.formatting import BLOCK_ID
from testbench_ai_service.agents.link_checker.model import LinkCheckerArgs
from testbench_ai_service.models.agent import ElementType
from testbench_ai_service.models.language import LanguageOption
from testbench_ai_service.utils.i18n import load_translations

load_translations()

RM = {"rm_service_url": "http://rm/", "rm_username": "u", "rm_password": "p"}
OLD_BLOCK = f'<div id="{BLOCK_ID}"><b>AI Link Check - t</b><br><div>old</div></div>'


def _context(**overrides):
    values = {
        "project_key": "7",
        "tov_key": "42",
        "cycle_key": None,
        "root_key": None,
        "root_uid": "U-theme",
        "element_type": ElementType.TESTTHEME,
        "user_key": "me",
        "language": LanguageOption.ENGLISH,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _set(key, links=("473",), locker=None, responsible=None, review_comment=""):
    """A test case set as the structure tree and its details describe it."""
    return SimpleNamespace(
        node=SimpleNamespace(
            base=SimpleNamespace(uniqueID=f"U-{key}", key=key),
            spec=SimpleNamespace(locker=SimpleNamespace(key=locker) if locker else None),
        ),
        details=SimpleNamespace(
            spec=SimpleNamespace(
                responsible=SimpleNamespace(key=responsible, name="Ada") if responsible else None,
                requirements=[SimpleNamespace(key=link) for link in links],
                reviewComment=review_comment,
            )
        ),
    )


@pytest.fixture
def testbench(monkeypatch):
    state = SimpleNamespace(json_tov=True, sets=[_set("s1")], error=None, details_read=[])

    def _nodes(conn, context):
        if state.error:
            raise state.error
        return [test_case_set.node for test_case_set in state.sets]

    def _details(conn, project_key, key):
        state.details_read.append(key)
        return next(s.details for s in state.sets if s.node.base.key == key)

    monkeypatch.setattr(agent_module, "check_min_testbench_version", lambda *args: None)
    monkeypatch.setattr(agent_module, "is_json_based_tov", lambda *args: state.json_tov)
    monkeypatch.setattr(agent_module, "get_test_case_set_nodes", _nodes)
    monkeypatch.setattr(agent_module, "get_test_case_set_details", _details)
    return state


async def _precheck(context=None, **args):
    return await LinkChecker(LinkCheckerArgs(**RM, **args)).precheck(context or _context(), None)


async def test_a_linked_set_passes_as_item(testbench):
    result = await _precheck()

    assert (result.passed, result.items, result.warnings) == (True, ["U-s1"], [])


async def test_a_single_test_case_set_can_be_triggered(testbench):
    result = await _precheck(_context(element_type=ElementType.TESTCASESET, root_uid="U-s1"))

    assert result.items == ["U-s1"]


@pytest.mark.parametrize(
    "overrides",
    [{"element_type": ElementType.REQUIREMENT}, {"tov_key": None}, {"root_uid": None}],
)
async def test_anything_but_a_set_or_theme_of_a_tov_is_refused(testbench, overrides):
    result = await _precheck(_context(**overrides))

    assert result.passed is False
    assert "runs on a test case set or a test theme" in result.warnings[0]


async def test_without_an_rm_service_the_check_is_refused(testbench):
    result = await LinkChecker().precheck(_context(), None)

    assert result.passed is False
    assert "No RM service is configured" in result.warnings[0]


async def test_an_xml_tov_fails_the_precheck_with_a_warning(testbench):
    testbench.json_tov = False

    result = await _precheck()

    assert result.passed is False
    assert "cannot run" in result.warnings[0]
    assert "XML-based" in result.warnings[0]
    assert testbench.details_read == []


async def test_a_load_failure_is_refused(testbench):
    testbench.error = RuntimeError("TestBench down")

    result = await _precheck()

    assert result.passed is False
    assert "could not be loaded" in result.warnings[0]


async def test_a_scope_without_test_case_sets_is_refused(testbench):
    testbench.sets = []

    result = await _precheck()

    assert result.passed is False
    assert result.warnings == ["No test case set was found below the selected element."]


async def test_sets_without_links_are_filtered_with_one_warning(testbench):
    testbench.sets = [_set("s1"), _set("s2", links=()), _set("s3", links=())]

    result = await _precheck()

    assert (result.passed, result.items) == (True, ["U-s1"])
    assert result.warnings == [
        "2 test case set(s) without linked requirements are not checked (UID: U-s2, U-s3)."
    ]


async def test_a_set_locked_by_another_user_is_filtered_with_a_warning(testbench):
    testbench.sets = [_set("s1"), _set("s2", locker="other")]

    result = await _precheck()

    assert result.items == ["U-s1"]
    assert result.warnings == ["The specification is currently locked (UID: U-s2)."]
    assert testbench.details_read == ["s1"]


async def test_a_set_locked_by_the_user_is_checked(testbench):
    testbench.sets = [_set("s1", locker="me")]

    result = await _precheck()

    assert (result.items, result.warnings) == (["U-s1"], [])


async def test_a_set_another_user_is_responsible_for_is_filtered_with_a_warning(testbench):
    testbench.sets = [_set("s1"), _set("s2", responsible="other")]

    result = await _precheck()

    assert result.items == ["U-s1"]
    assert "'Ada' is entered as the responsible person (UID: U-s2)" in result.warnings[0]


async def test_a_set_the_user_is_responsible_for_is_checked(testbench):
    testbench.sets = [_set("s1", responsible="me")]

    result = await _precheck()

    assert (result.items, result.warnings) == (["U-s1"], [])


async def test_nothing_left_fails_the_precheck_and_keeps_the_reasons(testbench):
    testbench.sets = [_set("s1", links=()), _set("s2", locker="other")]

    result = await _precheck()

    assert result.passed is False
    assert result.items == []
    assert len(result.warnings) == 3
    assert result.warnings[-1] == "No test case set is left to check."


async def test_an_unlinked_set_with_an_old_block_passes_to_get_it_removed(testbench):
    testbench.sets = [_set("s1", links=(), review_comment=f"<p>note</p>{OLD_BLOCK}")]

    result = await _precheck()

    assert (result.passed, result.items) == (True, ["U-s1"])
    assert "without linked requirements" in result.warnings[0]


async def test_the_block_of_a_foreign_set_is_never_cleaned(testbench):
    testbench.sets = [_set("s1", links=(), responsible="other", review_comment=OLD_BLOCK)]

    result = await _precheck()

    assert (result.passed, result.items) == (False, [])


async def test_more_sets_than_allowed_are_refused(testbench):
    testbench.sets = [_set("s1"), _set("s2"), _set("s3", links=())]

    result = await _precheck(max_test_case_sets=1)

    assert result.passed is False
    assert result.warnings[-1].startswith("2 test case sets would have to be checked, more than")
    assert "max_test_case_sets" in result.warnings[-1]


async def test_more_distinct_requirements_than_allowed_are_refused(testbench):
    testbench.sets = [_set("s1", links=("1", "2")), _set("s2", links=("2", "3"))]

    result = await _precheck(max_requirements=2)

    assert result.passed is False
    assert result.warnings[-1].startswith("3 different requirements are linked")


async def test_a_requirement_linked_to_several_sets_counts_once(testbench):
    testbench.sets = [_set("s1", links=("1", "2")), _set("s2", links=("2", "1"))]

    result = await _precheck(max_requirements=2)

    assert result.passed is True
