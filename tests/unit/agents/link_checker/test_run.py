import logging

"""The link check end to end, with the model, TestBench and the RM service replaced."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from testbench_ai_service.agents.link_checker import agent as agent_module
from testbench_ai_service.agents.link_checker.agent import LinkChecker
from testbench_ai_service.agents.link_checker.formatting import BLOCK_ID
from testbench_ai_service.agents.link_checker.model import (
    LinkCheckerArgs,
    Suggestion,
    SuggestionList,
)
from testbench_ai_service.jobs.handle import JobHandle, job_scope
from testbench_ai_service.jobs.store import JobStore
from testbench_ai_service.models.language import LanguageOption
from testbench_ai_service.models.testbench import RequirementAssignment
from testbench_ai_service.utils.i18n import get_translation, load_translations
from testbench_ai_service.utils.rm_service import ExtendedRequirement
from testbench_ai_service.utils.structured_output import StructuredOutputError
from testbench_ai_service.utils.traceability.models import (
    Aspect,
    AspectEvidence,
    AspectList,
    SetInterpretation,
)
from testbench_ai_service.utils.traceability.review_writer import WriteOutcome
from tests.unit.utils.traceability.fakes import call, case, test_case_set

load_translations()

ARGS = LinkCheckerArgs(rm_service_url="http://rm/", rm_username="u", rm_password="p")
LOGIN = "<p>A user can log in. After 3 failed attempts the account is locked.</p>"
EXPORT = "<p>The report can be exported as PDF.</p>"

LOGIN_ASPECTS = AspectList(
    aspects=[
        Aspect(
            id="x", statement="Login succeeds", kind="happy_path", source_quote="a user can log in"
        ),
        Aspect(
            id="y",
            statement="Lock after 3 failures",
            kind="boundary",
            source_quote="after 3 failed attempts",
        ),
    ]
)
EXPORT_ASPECTS = AspectList(
    aspects=[
        Aspect(
            id="x",
            statement="PDF export works",
            kind="happy_path",
            source_quote="exported as PDF",
        )
    ]
)


def _context(**overrides):
    values = {
        "project_key": "7",
        "tov_key": "42",
        "cycle_key": None,
        "root_key": None,
        "root_uid": "U-theme",
        "filtering": None,
        "user_key": "me",
        "language": LanguageOption.ENGLISH,
        "llm_config": SimpleNamespace(model="m", model_extra={}),
        "prompt_config": SimpleNamespace(file="link_checker/prompt.yaml", variant=None, vars=None),
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _assignment(key, name, external):
    return RequirementAssignment(
        key=key,
        name=name,
        id=external,
        extendedId=external,
        version="1",
        owner="o",
        status="s",
        priority="p",
        repositoryId="r",
    )


def _steps():
    return [call("Log in", user="ada"), call("Check dashboard", check=True)]


def _set(key, links=("473",), description="<p>Checks the login</p>", sequence=None):
    return test_case_set(
        key,
        f"/Auth/{key}",
        links=links,
        cases=[case(f"TC-{key}")],
        sequence=_steps() if sequence is None else sequence,
        description=description,
    )


def _evidence(test_case, *pairs):
    return SetInterpretation(
        evidence=[
            AspectEvidence(
                aspect_id=aspect, test_case_key=test_case, strength=strength, evidence="e"
            )
            for aspect, strength in pairs
        ]
    )


def _answer(state, step, agent_data):
    """What the model answers to a step, recorded with the set and requirement it was asked for."""
    name = ("aspects", "interpretation", "findings")[step]  # the order of prompt.yaml
    ref = agent_data.get("requirement", "").split(":")[0]
    key = agent_data.get("test_case_set", "").split(" (")[0].removeprefix("Set ")
    if name == "aspects":
        state.steps.append((name, ref))
        return state.aspects[ref]
    if name == "interpretation":
        state.steps.append((name, key, ref))
        return state.interpretations[key, ref]
    state.steps.append((name, key))
    return state.suggestions


@pytest.fixture
def world(monkeypatch):
    """Replaces TestBench, the RM service and the model; tests fill in the answers."""
    state = SimpleNamespace(
        sets=[_set("s1"), _set("s2", links=("473", "474"))],
        assignments=[_assignment("473", "Login", "REQ-42"), _assignment("474", "Export", "REQ-43")],
        descriptions={"473": LOGIN, "474": EXPORT},
        aspects={"REQ-42": LOGIN_ASPECTS, "REQ-43": EXPORT_ASPECTS},
        # (set key, requirement ref) -> what the interpretation step answers
        interpretations={
            ("s1", "REQ-42"): _evidence("TC-s1", ("A1", "full"), ("A2", "full")),
            ("s2", "REQ-42"): _evidence("TC-s2", ("A1", "full")),
            ("s2", "REQ-43"): SetInterpretation(evidence=[]),
        },
        suggestions=SuggestionList(
            suggestions=[
                Suggestion(requirement="REQ-42", suggestion="Add a test that fails three times."),
                Suggestion(
                    requirement="REQ-43", suggestion="Remove the link or add an export test."
                ),
            ]
        ),
        steps=[],
        writes={},
        removed=[],
        locked=set(),
        catalog_error=None,
        catalog_args=None,
    )

    def _catalog(*args):
        state.catalog_args = args
        if state.catalog_error:
            raise state.catalog_error
        return {tcs.details.key: tcs for tcs in state.sets}

    async def _details(conn, rm_args, tov_key, assignments):
        return [
            ExtendedRequirement.from_assignment(assignment).model_copy(
                update={"description": state.descriptions.get(assignment.key)}
            )
            for assignment in assignments
        ]

    async def _ai(self, llm_client, llm_config, prompt_config, schema, agent_data=None, step=None):
        answer = _answer(state, step, agent_data)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def _write(conn, project_key, tov_key, user_key, test_case_set, block_id, block):
        assert block_id == BLOCK_ID
        if test_case_set.key in state.locked:
            return WriteOutcome.LOCKED
        state.writes[test_case_set.key] = block
        return WriteOutcome.WRITTEN

    async def _remove(conn, project_key, tov_key, user_key, test_case_set, block_id):
        assert block_id == BLOCK_ID
        state.removed.append(test_case_set.key)
        return WriteOutcome.WRITTEN

    monkeypatch.setattr(agent_module, "get_test_case_set_catalog", _catalog)
    monkeypatch.setattr(agent_module, "get_requirements", lambda *args: state.assignments)
    monkeypatch.setattr(agent_module, "fetch_requirement_details", _details)
    monkeypatch.setattr(agent_module, "write_marked_review_block", _write)
    monkeypatch.setattr(agent_module, "remove_marked_review_block", _remove)
    monkeypatch.setattr(LinkChecker, "get_structured_ai_response", _ai)
    return state


ALL = ["U-s1", "U-s2"]


async def _check(item_ids=None, context=None):
    return await LinkChecker(ARGS).check_links(
        context or _context(), None, None, ALL if item_ids is None else item_ids
    )


def _verdicts(results):
    return {
        result.set_key: [(f.requirement_ref, f.verdict, f.reason) for f in result.findings]
        for result in results
    }


async def test_every_set_gets_its_verdicts_and_its_block(world):
    results = await _check()

    assert _verdicts(results) == {
        "s1": [("REQ-42", "covered", None)],
        "s2": [("REQ-42", "partial", None), ("REQ-43", "not_covered", None)],
    }
    assert "All 1 linked requirements are tested" in world.writes["s1"]
    assert world.writes["s2"].count("<tr>") == 2
    assert (
        "<b>A2</b> Lock after 3 failures (<span style='color: #c62828;'>not tested</span>)"
        in world.writes["s2"]
    )
    assert ">Add a test that fails three times.</td>" in world.writes["s2"]
    assert ">Remove the link or add an export test.</td>" in world.writes["s2"]
    assert world.removed == []


async def test_a_requirement_linked_to_several_sets_is_split_only_once(world):
    await _check()

    assert sorted(step for step in world.steps if step[0] == "aspects") == [
        ("aspects", "REQ-42"),
        ("aspects", "REQ-43"),
    ]


async def test_a_fully_covered_set_asks_for_no_suggestion(world):
    await _check(["U-s1"])

    assert [step[0] for step in world.steps] == ["aspects", "interpretation"]


async def test_the_report_is_loaded_for_the_triggered_node_also_in_a_cycle(world):
    await _check(context=_context(cycle_key="9"))

    assert world.catalog_args[1:] == ("7", "42", "9", "U-theme", None)


async def test_only_sets_that_passed_the_precheck_are_touched(world):
    await _check(["U-s1"])

    assert set(world.writes) == {"s1"}


async def test_a_requirement_without_description_is_not_assessable(world):
    world.descriptions["474"] = None

    results = await _check()

    assert _verdicts(results)["s2"][1] == ("REQ-43", "not_assessable", "no_requirement_text")
    assert ("aspects", "REQ-43") not in world.steps
    assert "has no description" in world.writes["s2"]


async def test_a_requirement_without_derivable_aspects_is_not_assessable(world):
    world.aspects["REQ-43"] = AspectList(
        aspects=[Aspect(id="x", statement="Invented", kind="negative", source_quote="not in text")]
    )

    results = await _check()

    assert _verdicts(results)["s2"][1] == ("REQ-43", "not_assessable", "no_aspects")
    assert ("interpretation", "s2", "REQ-43") not in world.steps


async def test_a_requirement_whose_split_fails_is_not_assessable_in_this_run(world):
    world.aspects["REQ-43"] = StructuredOutputError("bad", raw_response="?")

    results = await _check()

    assert _verdicts(results)["s2"][1] == ("REQ-43", "not_assessable", "aspects_failed")


async def test_a_linked_requirement_the_tov_does_not_know_is_not_assessable(world):
    world.sets = [_set("s1", links=("473", "999"))]

    results = await _check(["U-s1"])

    assert _verdicts(results)["s1"] == [
        ("REQ-42", "covered", None),
        ("999", "not_assessable", "requirement_unknown"),
    ]


async def test_a_set_without_description_and_steps_is_not_assessable(world):
    world.sets = [_set("s1", description="", sequence=[])]
    world.sets[0].details.testSequence = []

    results = await _check(["U-s1"])

    assert _verdicts(results)["s1"] == [("REQ-42", "not_assessable", "empty_test_case_set")]
    assert [step[0] for step in world.steps] == ["aspects"]
    assert "neither a description nor test steps" in world.writes["s1"]


async def test_a_set_with_only_a_description_is_still_read(world):
    world.sets = [_set("s1", sequence=[])]
    world.sets[0].details.testSequence = []
    world.interpretations["s1", "REQ-42"] = SetInterpretation(evidence=[])

    results = await _check(["U-s1"])

    assert _verdicts(results)["s1"] == [("REQ-42", "not_covered", None)]


async def test_a_failed_suggestion_step_still_writes_the_findings(world):
    world.suggestions = StructuredOutputError("bad", raw_response="?")

    results = await _check()

    assert _verdicts(results)["s2"][0] == ("REQ-42", "partial", None)
    assert "Suggestion:" not in world.writes["s2"]
    assert (
        "<b>A2</b> Lock after 3 failures (<span style='color: #c62828;'>not tested</span>)"
        in world.writes["s2"]
    )


async def test_a_set_without_links_only_loses_its_old_block(world):
    world.sets = [_set("s1"), _set("s2", links=())]

    results = await _check()

    assert [result.set_key for result in results] == ["s1"]
    assert world.removed == ["s2"]
    assert set(world.writes) == {"s1"}


async def test_only_cleaning_needs_neither_requirements_nor_the_model(world):
    world.sets = [_set("s2", links=())]

    results = await _check(["U-s2"])

    assert (results, world.removed, world.steps) == ([], ["s2"], [])


async def test_run_logs_the_findings(world, monkeypatch):
    logger = MagicMock()
    monkeypatch.setattr(agent_module, "logger", logger)

    await LinkChecker(ARGS).run(_context(), None, None, ALL)

    message = logger.info.call_args.args[0] % logger.info.call_args.args[1:]
    assert "Links of /Auth/s2:" in message
    assert "REQ-43: not_covered" in message
    dump = logger.debug.call_args.args[0]
    assert '"requirement_ref": "REQ-42"' in dump


class TestJobReporting:
    @pytest.fixture
    def job(self, tmp_path):
        store = JobStore(tmp_path / "usage.sqlite")
        store.create(
            "j1",
            agent_key="link_checker",
            user_key="me",
            project_key="7",
            project_name="P",
            root_key="U-theme",
            item_ids=ALL,
            warnings=[],
        )
        return SimpleNamespace(store=store, handle=JobHandle("j1", store))

    @staticmethod
    def _text(key, **values):
        return get_translation(f"link_checker.job.{key}", LanguageOption.ENGLISH, **values)

    async def _run(self, job):
        with job_scope(job.handle):
            await LinkChecker(ARGS).run(_context(), None, None, ALL)
        return job.store.get("j1", "me")

    async def test_a_successful_run_has_no_warning_and_no_report(self, world, job):
        detail = await self._run(job)

        assert job.handle.failed is False
        assert (detail.warnings, detail.report) == ([], None)
        assert (detail.progress.done, detail.progress.total) == (2, 2)
        assert detail.progress.text == self._text("progress.sets")

    async def test_the_job_log_shows_each_step_and_what_happened(self, world, job, caplog):
        caplog.set_level(logging.INFO, logger="testbench_ai_service")
        await job.handle.step("start")

        await self._run(job)
        await job.handle.end("succeeded")
        detail = job.store.get("j1", "me")

        steps = {step.name: [line.message for line in step.lines] for step in detail.steps}
        assert [step.name for step in detail.steps][1:] == [
            self._text("progress.load_sets"),
            self._text("progress.load_requirements"),
            self._text("progress.aspects"),
            self._text("progress.sets"),
            self._text("progress.summary"),
        ]
        loaded = steps[self._text("progress.load_sets")]
        assert loaded[0] == (
            "Loaded 2 test case sets: 2 with requirement links to check, 0 without links"
        )
        assert any(
            line.startswith("Requirement 'REQ-42' split into")
            for line in steps[self._text("progress.aspects")]
        )
        checked = steps[self._text("progress.sets")]
        assert "Checking '/Auth/s2' against REQ-42, REQ-43" in checked
        assert "Wrote the review comment of '/Auth/s1'" in checked
        summary = steps[self._text("progress.summary")]
        assert summary[0] == "Checked 2 of 2 test case sets; 0 review comments not written"

    async def test_a_set_that_cannot_be_read_warns_and_leaves_the_others(self, world, job):
        world.interpretations["s2", "REQ-42"] = StructuredOutputError("bad", raw_response="?")

        detail = await self._run(job)

        assert job.handle.failed is False
        assert detail.warnings == [self._text("set_failed", test_case_set="/Auth/s2")]
        assert set(world.writes) == {"s1"}

    async def test_a_locked_set_warns(self, world, job):
        world.locked = {"s2"}

        detail = await self._run(job)

        assert job.handle.failed is False
        assert detail.warnings == [self._text("comment_locked", test_case_set="/Auth/s2")]

    async def test_all_sets_failing_fails_the_job(self, world, job):
        for key in world.interpretations:
            world.interpretations[key] = StructuredOutputError("bad", raw_response="?")

        detail = await self._run(job)

        assert detail.status == "failed"
        assert detail.error == self._text("all_sets_failed")

    async def test_a_report_that_cannot_be_loaded_fails_the_job(self, world, job):
        world.catalog_error = RuntimeError("down")

        detail = await self._run(job)

        assert detail.error == self._text("load_failed")
        assert world.writes == {}

    async def test_an_rm_service_without_any_description_fails_the_job(self, world, job):
        # The RM lookups never raise: an RM service that is down delivers no description.
        world.descriptions = {}

        detail = await self._run(job)

        assert detail.status == "failed"
        assert detail.error == self._text("no_requirement_texts")
        assert (world.writes, world.steps) == ({}, [])

    async def test_requirements_that_cannot_be_loaded_fail_the_job(self, world, job, monkeypatch):
        def _boom(*args):
            raise RuntimeError("down")

        monkeypatch.setattr(agent_module, "get_requirements", _boom)

        detail = await self._run(job)

        assert detail.error == self._text("requirements_failed")
        assert world.writes == {}
