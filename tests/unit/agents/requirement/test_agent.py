"""Tests for the requirement agent's orchestration and write-back sequence."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import requests

import testbench_ai_service
from testbench_ai_service.agents.generate_test_ideas import agent as agent_module
from testbench_ai_service.agents.generate_test_ideas import utils as utils_module
from testbench_ai_service.agents.generate_test_ideas.agent import (
    GROUPING,
    IDEAS,
    RequirementAgent,
)
from testbench_ai_service.agents.generate_test_ideas.model import (
    ExtendedRequirement,
    IdeaGroup,
    RequirementAgentArgs,
    RequirementGroup,
    RequirementGrouping,
    TestIdea,
    TestIdeaResult,
)
from testbench_ai_service.jobs.handle import JobHandle, job_scope
from testbench_ai_service.jobs.store import JobStore
from testbench_ai_service.models.language import LanguageOption
from testbench_ai_service.models.testbench import (
    PermissionWithCode,
    Priority,
    RequirementAssignment,
    TestCaseSetNode,
    TestThemeNode,
)
from testbench_ai_service.utils.agent import MIN_TESTBENCH_VERSION
from testbench_ai_service.utils.i18n import get_translation, load_translations
from testbench_ai_service.utils.structured_output import StructuredOutputError


@pytest.fixture(autouse=True)
def _translations():
    # Warnings and the written ideas are translated; no test may rely on another
    # having loaded them first.
    load_translations()


def _context(user_key: str = "u1") -> SimpleNamespace:
    return SimpleNamespace(
        user_key=user_key,
        project_name="VSR-Dreamcar",
        project_key="10004",
        tov_key="42",
        cycle_key=None,
        root_uid="TT-1",
        filtering=None,
        language=LanguageOption.ENGLISH,
        llm_config=SimpleNamespace(model="gpt-4.1-mini", model_extra={}),
        prompt_config=SimpleNamespace(file="requirement/prompt.yaml", variant="Default"),
        templates_dir=Path(testbench_ai_service.__file__).parent / "templates",
    )


def _theme_node(locker_key: str | None = None) -> MagicMock:
    theme = MagicMock(spec=TestThemeNode)
    theme.base = SimpleNamespace(
        name="Discounts", key="k-s1", uniqueID="TT-1", path="/Platform/Discounts"
    )
    locker = SimpleNamespace(key=locker_key) if locker_key is not None else None
    theme.spec = SimpleNamespace(key="s1", locker=locker)
    return theme


def _requirement(extended_id: str = "ER_WHY299") -> RequirementAssignment:
    return RequirementAssignment(
        key="473",
        name="Automatic discount",
        id=extended_id,
        extendedId=extended_id,
        version="1",
        owner="someone",
        status="open",
        priority="high",
        repositoryId="MS Excel",
    )


def _test_case_set_node(key: str, name: str) -> TestCaseSetNode:
    return TestCaseSetNode.model_validate(
        {
            "elementType": "TestCaseSetNode",
            "base": {
                "key": key,
                "numbering": "1.1",
                "path": f"/Platform/Discounts/{name}",
                "parentKey": "k-s1",
                "name": name,
                "uniqueID": f"TC-{key}",
                "matchesFilter": True,
            },
        }
    )


def _theme_details(description: str = "Old", responsible=None) -> SimpleNamespace:
    return SimpleNamespace(
        spec=SimpleNamespace(
            key="s1",
            description=description,
            reviewComment="",
            responsible=responsible,
            priority=Priority.Undefined,
            tags=[],
            udfs=[],
        )
    )


class _Recorder:
    """Records which write-back patches were applied, in order."""

    def __init__(self):
        self.calls: list[str] = []
        self.kwargs: dict[str, dict] = {}
        self.failing: set[str] = set()

    def hook(self, label: str):
        async def _patch(*_args, **kwargs):
            self.calls.append(label)
            self.kwargs[label] = kwargs
            if label in self.failing:
                raise RuntimeError(f"{label} failed")

        return _patch


def _wire_test_case_sets(monkeypatch, state: SimpleNamespace) -> None:
    """Fake creating, describing, locking and deleting test case sets (TestBench 5.0)."""
    recorder = state.recorder

    def _create(_conn, _project_key, tov_key, parent_key, name, keep_locked=False):
        if state.create_error is not None and state.create_error[0] == state.created:
            raise state.create_error[1]
        state.created += 1
        key = f"new-{state.created}"
        recorder.calls.append(f"create:{name}")
        recorder.kwargs[f"create:{name}"] = {
            "tov_key": tov_key,
            "parent_key": parent_key,
            "keep_locked": keep_locked,
        }
        return SimpleNamespace(key=key, spec=SimpleNamespace(key=f"spec-{key}"))

    async def _patch_set(_conn, _project_key, spec_key, spec_update):
        body = spec_update.model_dump(exclude_unset=True)
        state.set_writes.append((spec_key, body))
        if "description" in body:
            recorder.calls.append(f"describe:{spec_key}")
            if "describe" in recorder.failing:
                raise RuntimeError("describe failed")
        else:
            recorder.calls.append(f"lock:{spec_key}")

    def _delete(_conn, _project_key, key):
        recorder.calls.append(f"delete:{key}")
        if "delete" in recorder.failing:
            raise RuntimeError("delete failed")

    monkeypatch.setattr(utils_module, "create_test_case_set", _create)
    monkeypatch.setattr(utils_module, "patch_test_structure_element_spec", _patch_set)
    monkeypatch.setattr(utils_module, "delete_test_case_set", _delete)


#: The positions the agent asks its steps at, as ``get_structured_ai_response`` gets them.
STEP_GROUPING = RequirementAgent.STEPS.index(GROUPING)
STEP_IDEAS = RequirementAgent.STEPS.index(IDEAS)


def _answer(state: SimpleNamespace, schema, agent_data, step):
    """What the faked model answers to a step of the prompt, named by its position."""
    if step == STEP_GROUPING:
        assert schema is RequirementGrouping
        state.grouping_calls.append(agent_data)
        if state.grouping_error is not None:
            raise state.grouping_error
        return state.grouping_result
    assert step == STEP_IDEAS
    assert schema is TestIdeaResult
    state.ai_calls.append(agent_data)
    if state.ai_error is not None:
        raise state.ai_error
    # A callable answers per group, from the group's rendered context.
    result = state.ai_result(agent_data) if callable(state.ai_result) else state.ai_result
    if isinstance(result, Exception):
        raise result
    return result.model_copy(deep=True)


@pytest.fixture
def wired(monkeypatch):
    """Wire the agent's collaborators to fakes and return the control surface."""
    recorder = _Recorder()
    state = SimpleNamespace(
        recorder=recorder,
        theme=_theme_node(),
        requirements=[_requirement()],
        load_error=None,
        ai_result=TestIdeaResult(
            groups=[
                IdeaGroup(
                    ideas=[
                        TestIdea(
                            title="Discount of 0%",
                            description="Checks the lower bound.",
                            covered_requirements=["ER_WHY299", "ER_OTHER"],
                        )
                    ]
                )
            ]
        ),
        ai_error=None,
        ai_calls=[],
        # The answer of the grouping step: by default the model groups nothing,
        # so every requirement ends up in a group of its own.
        grouping_result=RequirementGrouping(),
        grouping_error=None,
        grouping_calls=[],
        nodes=[],
        test_case_set_details={},
        theme_error=None,
        # How many reads of the theme succeed before ``theme_error`` is raised:
        # 0 fails the read in precheck, 1 only the one in run.
        theme_error_after=0,
        theme_reads=[],
        responsible=None,
        created=0,
        create_error=None,
        set_writes=[],
    )

    def _structure(**_kwargs):
        return SimpleNamespace(root=state.theme, nodes=state.nodes)

    def _theme_details_of(*_args, **_kwargs):
        # The patches applied so far, to tell whether the theme was read before
        # or after it was marked as in progress.
        state.theme_reads.append(list(recorder.calls))
        if state.theme_error is not None and len(state.theme_reads) > state.theme_error_after:
            raise state.theme_error
        return _theme_details(responsible=state.responsible)

    async def _load(*_args, **_kwargs):
        if state.load_error is not None:
            raise state.load_error
        return state.requirements

    async def _ai(self, llm_client, llm_config, prompt_config, schema, agent_data=None, step=None):
        return _answer(state, schema, agent_data, step)

    monkeypatch.setattr(agent_module, "post_project_tov_structure", _structure)
    monkeypatch.setattr(utils_module, "get_test_theme_details", _theme_details_of)
    monkeypatch.setattr(
        utils_module,
        "get_test_case_set_details",
        lambda _conn, _project_key, key: state.test_case_set_details[key],
    )
    monkeypatch.setattr(agent_module, "load_requirements", _load)
    monkeypatch.setattr(agent_module, "patch_generation_started", recorder.hook("started"))
    monkeypatch.setattr(agent_module, "patch_generated_test_ideas", recorder.hook("generated"))
    monkeypatch.setattr(agent_module, "patch_generation_failed", recorder.hook("failed"))
    monkeypatch.setattr(agent_module, "patch_previous_description", recorder.hook("restored"))
    monkeypatch.setattr(RequirementAgent, "get_structured_ai_response", _ai)

    _wire_test_case_sets(monkeypatch, state)
    return state


NOT_A_THEME = "Trigger the test idea generator on a test theme of a test object version."


def _conn(server_version=MIN_TESTBENCH_VERSION) -> MagicMock:
    conn = MagicMock()
    conn.server_version = server_version
    return conn


async def _run(context=None, agent=None, server_version=MIN_TESTBENCH_VERSION):
    """Precheck, then run only if it passed -- the order the trigger route keeps."""
    agent = agent or RequirementAgent()
    context = context or _context()
    conn = _conn(server_version)
    result = await agent.precheck(context, conn)
    if result.passed:
        await agent.run(context, conn, MagicMock(), result.items)
    return result


class TestPrecheck:
    async def test_passes_for_a_theme_with_requirements(self, wired):
        result = await RequirementAgent().precheck(_context(), _conn())

        assert result.passed is True
        assert result.items == ["TT-1"]
        assert result.warnings == []

    async def test_refuses_an_unsupported_testbench_version(self, wired):
        result = await RequirementAgent().precheck(_context(), _conn(server_version=[4, 0]))

        assert result.passed is False

    async def test_refuses_a_trigger_without_a_test_theme(self, wired):
        context = _context()
        context.root_uid = None

        result = await RequirementAgent().precheck(context, _conn())

        assert result.passed is False
        assert result.warnings == [NOT_A_THEME]

    async def test_reads_the_structure_off_the_event_loop(self, wired, monkeypatch):
        # A blocking TestBench call on the loop thread stalls every other request.
        on_loop = []

        def _structure(**_kwargs):
            try:
                asyncio.get_running_loop()
                on_loop.append(True)
            except RuntimeError:
                on_loop.append(False)
            return SimpleNamespace(root=wired.theme, nodes=wired.nodes)

        monkeypatch.setattr(agent_module, "post_project_tov_structure", _structure)

        await RequirementAgent().precheck(_context(), _conn())

        assert on_loop == [False]

    async def test_run_refuses_without_a_passed_precheck(self):
        with pytest.raises(RuntimeError, match="passed precheck"):
            await RequirementAgent().run(_context(), _conn(), MagicMock(), [])


class TestPermissions:
    def test_covers_every_endpoint_the_agent_calls(self):
        # Structure, requirements, theme details, test case sets, and the spec
        # PATCH including its locker and reviewer.
        needed = {
            PermissionWithCode.ReadTestThemeTree,
            PermissionWithCode.ReadTovRequirements,
            PermissionWithCode.ReadTestThemeDetails,
            PermissionWithCode.ReadTestCaseSetDetails,
            PermissionWithCode.ModifySpecifications,
            PermissionWithCode.ModifySpecManagementInfo,
        }

        assert needed <= RequirementAgent.REQUIRED_PERMISSIONS

    def test_does_not_require_the_permission_to_create_test_case_sets(self):
        # TestBench before 5.0 has no such permission, so a token there can never
        # carry it; without it the agent falls back to writing text only.
        assert (
            PermissionWithCode.ModifyTestStructureElements
            not in RequirementAgent.REQUIRED_PERMISSIONS
        )


class TestHappyPath:
    async def test_patches_started_then_the_generated_ideas(self, wired):
        await _run()

        assert wired.recorder.calls == ["started", "generated"]

    async def test_asks_once_for_requirements_grouped_together(self, wired):
        wired.requirements = [_requirement("ER_1"), _requirement("ER_2")]
        wired.grouping_result = _grouping(["ER_1", "ER_2"])

        await _run()

        (agent_data,) = wired.ai_calls
        assert len(agent_data["requirements"]) == 2
        assert "ER_1" in agent_data["requirements"][0]
        assert agent_data["other_requirements"] == ""
        assert "Test theme: Discounts" in agent_data["existing_tests"]

    async def test_tells_the_model_which_test_case_sets_cover_a_requirement(self, wired):
        wired.nodes = [_test_case_set_node("tcs-1", "Rebate")]
        wired.test_case_set_details = {
            "tcs-1": SimpleNamespace(
                spec=SimpleNamespace(
                    description="<html><body>Checks the rebate</body></html>",
                    requirements=[SimpleNamespace(key="473")],
                )
            )
        }

        await _run()

        (agent_data,) = wired.ai_calls
        assert agent_data["requirements"][0].splitlines()[-1] == (
            "  existing test case sets: Rebate"
        )
        assert "- Rebate: Checks the rebate" in agent_data["existing_tests"]

    async def test_shortens_a_test_case_set_description_without_its_header(self, wired):
        wired.nodes = [_test_case_set_node("tcs-1", "Rebate")]
        wired.test_case_set_details = {
            "tcs-1": SimpleNamespace(
                spec=SimpleNamespace(
                    description=(
                        f"<html><body><header>{'Title ' * 100}</header>"
                        f"{'rebate ' * 100}</body></html>"
                    ),
                    requirements=[],
                )
            )
        }

        await _run()

        (agent_data,) = wired.ai_calls
        (entry,) = [line for line in agent_data["existing_tests"].splitlines() if "Rebate" in line]
        assert entry.startswith("- Rebate: rebate rebate")
        assert "Title" not in entry
        assert entry.endswith("…")


class TestWrittenIdeas:
    async def test_writes_the_rendered_ideas(self, wired):
        await _run()

        written = wired.recorder.kwargs["generated"]["test_ideas"]
        assert written == (
            "Test ideas for:\n"
            "ER_WHY299: Automatic discount\n"
            "\n"
            "1 Test case: Discount of 0%\n"
            "   Checks the lower bound.\n"
            "   Covers: ER_WHY299"
        )

    async def test_drops_requirement_keys_outside_the_theme(self, wired):
        await _run()

        written = wired.recorder.kwargs["generated"]["test_ideas"]
        assert "ER_OTHER" not in written

    async def test_writes_a_notice_when_no_ideas_remain(self, wired):
        wired.ai_result = TestIdeaResult(groups=[])

        await _run()

        assert wired.recorder.calls == ["started", "generated"]
        written = wired.recorder.kwargs["generated"]["test_ideas"]
        assert written.endswith("No new test ideas were generated.")

    async def test_caps_the_ideas_at_max_ideas_per_theme(self, wired):
        wired.ai_result = TestIdeaResult(
            groups=[IdeaGroup(ideas=[TestIdea(title=f"Idea {n}") for n in range(5)])]
        )
        agent = RequirementAgent(RequirementAgentArgs(max_ideas_per_theme=2))

        await _run(agent=agent)

        written = wired.recorder.kwargs["generated"]["test_ideas"]
        assert "Idea 1" in written
        assert "Idea 2" not in written


class TestOrdering:
    async def test_reads_the_theme_only_before_marking_it_in_progress(self, wired):
        # Once in precheck (responsible person), once in run (description to keep).
        await _run()

        assert wired.theme_reads == [[], []]

    async def test_marks_the_theme_in_progress_before_the_rm_lookup(self, wired, monkeypatch):
        seen_by_lookup = []

        async def _fetch(_conn, _args, _tov_key, assignments):
            seen_by_lookup.append(list(wired.recorder.calls))
            return [ExtendedRequirement.from_assignment(a) for a in assignments]

        monkeypatch.setattr(agent_module, "fetch_requirement_details", _fetch)

        await _run()

        assert seen_by_lookup == [["started"]]

    async def test_tells_the_model_the_description_from_before_the_marker(self, wired):
        await _run()

        (agent_data,) = wired.ai_calls
        assert "Current description: Old" in agent_data["existing_tests"]


class TestNothingToDo:
    async def test_writes_nothing_when_the_root_is_not_a_test_theme(self, wired):
        wired.theme = SimpleNamespace(base=SimpleNamespace(key="k"))

        result = await _run()

        assert result.warnings == [NOT_A_THEME]
        assert wired.recorder.calls == []
        assert wired.ai_calls == []

    async def test_writes_nothing_when_the_requirements_cannot_be_loaded(self, wired):
        # Raised from precheck, so the route answers with TestBench's own status.
        wired.load_error = RuntimeError("404")

        with pytest.raises(RuntimeError, match="404"):
            await _run()

        assert wired.recorder.calls == []

    async def test_writes_nothing_when_the_theme_cannot_be_read(self, wired):
        # Raised from precheck, so the route answers with TestBench's own status.
        wired.theme_error = RuntimeError("403")

        with pytest.raises(RuntimeError, match="403"):
            await _run()

        assert wired.recorder.calls == []
        assert wired.ai_calls == []

    async def test_writes_nothing_when_the_theme_cannot_be_read_in_the_run(self, wired):
        wired.theme_error = RuntimeError("403")
        wired.theme_error_after = 1

        await _run()

        assert wired.recorder.calls == []
        assert wired.ai_calls == []

    async def test_writes_nothing_when_no_requirements_are_assigned(self, wired):
        wired.requirements = []

        result = await _run()

        assert result.warnings == ["No requirements are assigned below test theme 'Discounts'."]

        assert wired.recorder.calls == []
        assert wired.ai_calls == []

    async def test_skips_a_theme_locked_by_another_user(self, wired):
        wired.theme = _theme_node(locker_key="someone-else")

        result = await _run()

        assert result.warnings == ["Test theme 'Discounts' is locked by another user."]

        assert wired.recorder.calls == []

    async def test_still_writes_a_theme_locked_by_the_triggering_user(self, wired):
        wired.theme = _theme_node(locker_key="u1")

        await _run()

        assert wired.recorder.calls == ["started", "generated"]

    async def test_skips_a_theme_another_user_is_responsible_for(self, wired):
        wired.responsible = SimpleNamespace(key="someone-else", name="Erika Mustermann")

        result = await _run()

        assert result.passed is False
        assert result.warnings == [
            (
                "The AI agent cannot process test theme 'Discounts' because "
                "'Erika Mustermann' is entered as the responsible person."
            )
        ]
        assert wired.recorder.calls == []
        assert wired.ai_calls == []

    async def test_skips_a_theme_with_an_unnamed_other_responsible(self, wired):
        wired.responsible = SimpleNamespace(key="someone-else", name=" ")

        result = await _run()

        assert result.warnings == [
            (
                "The AI agent cannot process test theme 'Discounts' because someone else "
                "is entered as the responsible person."
            )
        ]
        assert wired.recorder.calls == []

    async def test_still_writes_a_theme_the_triggering_user_is_responsible_for(self, wired):
        wired.responsible = SimpleNamespace(key="u1", name="Me")

        await _run()

        assert wired.recorder.calls == ["started", "generated"]

    async def test_a_locked_theme_is_refused_without_reading_its_details(self, wired):
        wired.theme = _theme_node(locker_key="someone-else")

        await _run()

        assert wired.theme_reads == []


class TestThemeLock:
    """The theme ends the run locked the way it was before: by the user, or not at all."""

    async def test_unlocks_a_theme_that_was_not_locked(self, wired):
        await _run()

        assert wired.recorder.kwargs["generated"]["keep_locked"] is False

    async def test_keeps_a_theme_locked_by_the_triggering_user(self, wired):
        wired.theme = _theme_node(locker_key="u1")

        await _run()

        assert wired.recorder.kwargs["generated"]["keep_locked"] is True

    async def test_keeps_the_lock_when_the_generation_fails(self, wired):
        wired.theme = _theme_node(locker_key="u1")
        wired.ai_error = RuntimeError("upstream refused")

        await _run()

        assert wired.recorder.kwargs["failed"]["keep_locked"] is True

    async def test_unlocks_after_a_failure_when_it_was_not_locked(self, wired):
        wired.ai_error = RuntimeError("upstream refused")

        await _run()

        assert wired.recorder.kwargs["failed"]["keep_locked"] is False


class TestThemeLockPatch:
    """The PATCH body carries the locker it is given."""

    @pytest.fixture
    def bodies(self, monkeypatch):
        bodies: list[dict] = []

        async def _patch(_conn, _project_key, _spec_key, spec_update):
            bodies.append(spec_update.model_dump(exclude_unset=True))

        monkeypatch.setattr(utils_module, "patch_test_structure_element_spec", _patch)
        return bodies

    @pytest.mark.parametrize(("keep_locked", "locker"), [(True, "u1"), (False, None)])
    @pytest.mark.parametrize(
        "patch_name", ["patch_generated_test_ideas", "patch_generation_failed"]
    )
    async def test_sets_the_given_locker(self, bodies, patch_name, keep_locked, locker):
        kwargs = {"test_ideas": "Idea"} if patch_name == "patch_generated_test_ideas" else {}

        await getattr(utils_module, patch_name)(
            conn=MagicMock(),
            project_key="10004",
            spec_key="s1",
            previous_description="",
            language=LanguageOption.ENGLISH,
            user_key="u1",
            templates_dir=_context().templates_dir,
            keep_locked=keep_locked,
            **kwargs,
        )

        (body,) = bodies
        assert body["locker"] == {"optional": locker}
        assert body["reviewer"] == {"optional": "u1"}

    @pytest.mark.parametrize(("keep_locked", "locker"), [(True, "u1"), (False, None)])
    async def test_restores_exactly_the_previous_description(self, bodies, keep_locked, locker):
        await utils_module.patch_previous_description(
            conn=MagicMock(),
            project_key="10004",
            spec_key="s1",
            previous_description="<p>Old</p>",
            user_key="u1",
            keep_locked=keep_locked,
        )

        (body,) = bodies
        assert body["description"]["html"] == "<html><body><p>Old</p></body></html>"
        assert body["locker"] == {"optional": locker}
        assert body["reviewer"] == {"optional": "u1"}


class TestMaxRequirements:
    async def test_skips_a_theme_with_more_requirements_than_allowed(self, wired):
        wired.requirements = [_requirement("ER_1"), _requirement("ER_2"), _requirement("ER_3")]
        agent = RequirementAgent(RequirementAgentArgs(max_requirements=2))

        result = await _run(agent=agent)

        assert result.warnings == [
            "Test theme 'Discounts' has 3 requirements, more than the 2 allowed."
        ]
        assert wired.recorder.calls == []
        assert wired.ai_calls == []

    async def test_skips_the_rm_lookup_for_a_theme_over_the_limit(self, wired, monkeypatch):
        fetched = []

        async def _fetch(*args, **_kwargs):
            fetched.append(args)
            return []

        monkeypatch.setattr(agent_module, "fetch_requirement_details", _fetch)
        wired.requirements = [_requirement("ER_1"), _requirement("ER_2"), _requirement("ER_3")]
        agent = RequirementAgent(RequirementAgentArgs(max_requirements=2))

        await _run(agent=agent)

        assert fetched == []

    async def test_generates_when_the_requirements_are_within_the_limit(self, wired):
        wired.requirements = [_requirement("ER_1"), _requirement("ER_2")]
        agent = RequirementAgent(RequirementAgentArgs(max_requirements=2))

        await _run(agent=agent)

        assert wired.recorder.calls == ["started", "generated"]


class TestFailureHandling:
    async def test_rolls_back_when_generation_fails(self, wired):
        wired.ai_error = RuntimeError("upstream refused")

        await _run()

        assert wired.recorder.calls == ["started", "failed"]

    async def test_rolls_back_when_the_answer_cannot_be_parsed(self, wired):
        wired.ai_error = StructuredOutputError("not JSON", raw_response="nope")

        await _run()

        assert wired.recorder.calls == ["started", "failed"]

    async def test_rolls_back_when_writing_the_ideas_fails(self, wired):
        wired.recorder.failing = {"generated"}

        await _run()

        assert wired.recorder.calls == ["started", "generated", "failed"]

    async def test_rolls_back_when_the_rm_lookup_fails(self, wired, monkeypatch):
        async def _fetch(*_args, **_kwargs):
            raise RuntimeError("RM service down")

        monkeypatch.setattr(agent_module, "fetch_requirement_details", _fetch)

        await _run()

        assert wired.recorder.calls == ["started", "failed"]
        assert wired.ai_calls == []

    async def test_rolls_back_when_a_test_case_set_cannot_be_read(self, wired):
        wired.nodes = [_test_case_set_node("tcs-1", "Rebate")]
        wired.test_case_set_details = {}

        await _run()

        assert wired.recorder.calls == ["started", "failed"]
        assert wired.ai_calls == []

    async def test_a_failing_rollback_does_not_escape_the_run(self, wired):
        wired.ai_error = RuntimeError("upstream refused")
        wired.recorder.failing = {"failed"}

        await _run()

        assert wired.recorder.calls == ["started", "failed"]


class TestJobReporting:
    """A run that writes no ideas fails its job, so the job matches what TestBench shows."""

    @pytest.fixture
    def job(self, tmp_path):
        store = JobStore(tmp_path / "usage.sqlite")
        store.create(
            "j1",
            agent_key="requirement",
            user_key="u1",
            project_key="10004",
            project_name="VSR-Dreamcar",
            root_key="TT-1",
            item_ids=["TT-1"],
            warnings=[],
        )
        return SimpleNamespace(store=store, handle=JobHandle("j1", store))

    async def _run(self, job):
        with job_scope(job.handle):
            await _run()
        return job.store.get("j1", "u1")

    async def test_a_written_result_leaves_the_job_alone(self, wired, job):
        await self._run(job)

        assert job.handle.failed is False

    async def test_an_unreadable_theme_fails_the_job(self, wired, job):
        wired.theme_error = RuntimeError("403")
        wired.theme_error_after = 1

        detail = await self._run(job)

        assert detail.status == "failed"
        assert detail.error == get_translation(
            "requirement.job.theme_unreadable", LanguageOption.ENGLISH, theme="Discounts"
        )

    async def test_a_failed_generation_fails_the_job(self, wired, job):
        wired.ai_error = RuntimeError("upstream refused")

        detail = await self._run(job)

        assert wired.recorder.calls == ["started", "failed"]
        assert detail.status == "failed"
        assert detail.error == get_translation(
            "requirement.job.generation_failed", LanguageOption.ENGLISH, theme="Discounts"
        )


def _grouping(*groups: list[str]) -> RequirementGrouping:
    return RequirementGrouping(groups=[RequirementGroup(requirements=group) for group in groups])


def _idea_for(agent_data) -> TestIdeaResult:
    """One idea per group, titled and linked after the group's first requirement."""
    identifier = agent_data["requirements"][0].split(":")[0].removeprefix("- ")
    return TestIdeaResult(
        groups=[
            IdeaGroup(
                ideas=[
                    TestIdea(
                        title=f"Idea for {identifier}",
                        description="Checks it.",
                        covered_requirements=[identifier, "ER_FOREIGN"],
                    )
                ]
            )
        ]
    )


class TestGrouping:
    """The model groups the requirements first; each group is then asked on its own."""

    async def test_a_single_requirement_is_not_grouped_by_the_model(self, wired):
        await _run()

        assert wired.grouping_calls == []
        assert len(wired.ai_calls) == 1

    async def test_shows_the_model_every_requirement_to_group(self, wired):
        wired.requirements = [_requirement("ER_1"), _requirement("ER_2"), _requirement("ER_3")]

        await _run()

        (agent_data,) = wired.grouping_calls
        assert [entry.splitlines()[0] for entry in agent_data["requirements"]] == [
            "- ER_1: Automatic discount",
            "- ER_2: Automatic discount",
            "- ER_3: Automatic discount",
        ]

    async def test_asks_for_ideas_once_per_group(self, wired):
        wired.requirements = [_requirement("ER_1"), _requirement("ER_2"), _requirement("ER_3")]
        wired.grouping_result = _grouping(["ER_1", "ER_3"], ["ER_2"])

        await _run()

        asked = sorted(
            [entry.splitlines()[0] for entry in agent_data["requirements"]]
            for agent_data in wired.ai_calls
        )
        assert asked == [
            ["- ER_1: Automatic discount", "- ER_3: Automatic discount"],
            ["- ER_2: Automatic discount"],
        ]

    async def test_names_the_requirements_of_the_other_groups_by_title_only(self, wired):
        wired.requirements = [_requirement("ER_1"), _requirement("ER_2")]

        await _run()

        by_target = {
            agent_data["requirements"][0].splitlines()[0]: agent_data["other_requirements"]
            for agent_data in wired.ai_calls
        }
        assert by_target == {
            "- ER_1: Automatic discount": "- ER_2: Automatic discount",
            "- ER_2: Automatic discount": "- ER_1: Automatic discount",
        }

    async def test_a_requirement_the_model_left_out_gets_its_own_group(self, wired):
        wired.requirements = [_requirement("ER_1"), _requirement("ER_2"), _requirement("ER_3")]
        wired.grouping_result = _grouping(["ER_1", "ER_UNKNOWN"], ["ER_1", "ER_2"])

        await _run()

        asked = sorted(len(agent_data["requirements"]) for agent_data in wired.ai_calls)
        assert asked == [1, 1, 1]

    async def test_writes_the_ideas_of_all_groups_in_group_order(self, wired):
        wired.requirements = [_requirement("ER_1"), _requirement("ER_2")]
        wired.ai_result = _idea_for

        await _run()

        written = wired.recorder.kwargs["generated"]["test_ideas"]
        assert written.index("Idea for ER_1") < written.index("Idea for ER_2")
        assert "ER_FOREIGN" not in written

    async def test_an_idea_covers_requirements_of_its_own_group_only(self, wired):
        wired.requirements = [_requirement("ER_1"), _requirement("ER_2")]

        def _claims_the_other_group(agent_data) -> TestIdeaResult:
            result = _idea_for(agent_data)
            result.ideas[0].covered_requirements = ["ER_1", "ER_2"]
            return result

        wired.ai_result = _claims_the_other_group

        await _run()

        written = wired.recorder.kwargs["generated"]["test_ideas"]
        assert "Covers: ER_1\n" in written
        assert written.rstrip().endswith("Covers: ER_2")

    async def test_asks_the_groups_in_parallel(self, wired, monkeypatch):
        wired.requirements = [_requirement("ER_1"), _requirement("ER_2"), _requirement("ER_3")]
        running = 0
        most_at_once = 0

        async def _slow(self, llm_client, llm_config, prompt_config, schema, agent_data, step):
            nonlocal running, most_at_once
            if step == STEP_GROUPING:
                return RequirementGrouping()
            running += 1
            most_at_once = max(most_at_once, running)
            await asyncio.sleep(0)
            running -= 1
            return _idea_for(agent_data)

        monkeypatch.setattr(RequirementAgent, "get_structured_ai_response", _slow)

        await _run(agent=RequirementAgent(RequirementAgentArgs(max_parallel_groups=2)))

        assert most_at_once == 2

    async def test_a_failed_grouping_rolls_back(self, wired):
        wired.requirements = [_requirement("ER_1"), _requirement("ER_2")]
        wired.grouping_error = StructuredOutputError("not JSON", raw_response="nope")

        await _run()

        assert wired.recorder.calls == ["started", "failed"]
        assert wired.ai_calls == []


class TestGroupFailure:
    """A group that cannot be answered costs its own ideas, not those of the others."""

    @pytest.fixture
    def job(self, tmp_path):
        store = JobStore(tmp_path / "usage.sqlite")
        store.create(
            "j1",
            agent_key="requirement",
            user_key="u1",
            project_key="10004",
            project_name="VSR-Dreamcar",
            root_key="TT-1",
            item_ids=["TT-1"],
            warnings=[],
        )
        return SimpleNamespace(store=store, handle=JobHandle("j1", store))

    @staticmethod
    def _fails_for(identifier: str):
        def _answer(agent_data):
            if identifier in agent_data["requirements"][0]:
                return RuntimeError("upstream refused")
            return _idea_for(agent_data)

        return _answer

    async def test_writes_the_ideas_of_the_other_groups_and_warns(self, wired, job):
        wired.requirements = [_requirement("ER_1"), _requirement("ER_2")]
        wired.ai_result = self._fails_for("ER_2")

        with job_scope(job.handle):
            await _run()
        detail = job.store.get("j1", "u1")

        assert wired.recorder.calls == ["started", "generated"]
        assert "Idea for ER_1" in wired.recorder.kwargs["generated"]["test_ideas"]
        assert job.handle.failed is False
        assert detail.warnings == [
            get_translation(
                "requirement.job.group_failed", LanguageOption.ENGLISH, requirements="ER_2"
            )
        ]

    async def test_fails_the_run_when_no_group_could_be_answered(self, wired, job):
        wired.requirements = [_requirement("ER_1"), _requirement("ER_2")]
        wired.ai_error = RuntimeError("upstream refused")

        with job_scope(job.handle):
            await _run()
        detail = job.store.get("j1", "u1")

        assert wired.recorder.calls == ["started", "failed"]
        assert detail.status == "failed"
        assert detail.warnings == []

    async def test_reports_the_groups_as_progress(self, wired, job):
        wired.requirements = [_requirement("ER_1"), _requirement("ER_2")]

        with job_scope(job.handle):
            await _run()
        detail = job.store.get("j1", "u1")

        assert (detail.progress.done, detail.progress.total) == (2, 2)


TB_5 = [5, 0]


def _two_ideas() -> TestIdeaResult:
    return TestIdeaResult(
        groups=[
            IdeaGroup(
                theme_name="Thresholds",
                ideas=[
                    TestIdea(
                        title="Discount of 0.5%",
                        description="Checks the lower bound.",
                        covered_requirements=["ER_WHY299"],
                    ),
                    TestIdea(title="Discount at the maximum"),
                ],
            )
        ]
    )


def _deletes(calls: list[str]) -> list[str]:
    return [call for call in calls if call.startswith("delete:")]


class TestCreatesTestCaseSets:
    """From TestBench 5.0 every idea also becomes a test case set below the theme."""

    async def test_creates_one_set_per_idea_before_writing_the_theme(self, wired):
        wired.ai_result = _two_ideas()

        await _run(server_version=TB_5)

        assert wired.recorder.calls == [
            "started",
            "create:Discount of 0 5%",
            "describe:spec-new-1",
            "create:Discount at the maximum",
            "describe:spec-new-2",
            "restored",
        ]

    async def test_creates_the_sets_flat_below_the_triggered_theme(self, wired):
        await _run(server_version=TB_5)

        assert wired.recorder.kwargs["create:Discount of 0%"] == {
            "tov_key": "42",
            "parent_key": "k-s1",
            "keep_locked": True,
        }

    async def test_writes_the_idea_into_the_set_and_unlocks_it(self, wired):
        await _run(server_version=TB_5)

        ((spec_key, body),) = wired.set_writes
        assert spec_key == "spec-new-1"
        assert body["locker"] == {"optional": None}
        html = body["description"]["html"]
        assert html.startswith("<html>")
        assert "Checks the lower bound." in html
        assert "Covers: ER_WHY299" in html

    async def test_escapes_the_idea_in_the_set_description(self, wired):
        wired.ai_result = TestIdeaResult(
            groups=[IdeaGroup(ideas=[TestIdea(title="X", description="<script>1</script>")])]
        )

        await _run(server_version=TB_5)

        ((_spec_key, body),) = wired.set_writes
        assert "<script>" not in body["description"]["html"]
        assert "&lt;script&gt;" in body["description"]["html"]

    async def test_writes_only_the_previous_description_back_into_the_theme(self, wired):
        await _run(server_version=TB_5)

        assert "generated" not in wired.recorder.calls
        restored = wired.recorder.kwargs["restored"]
        assert restored["previous_description"] == "Old"
        assert restored["keep_locked"] is False

    async def test_keeps_the_users_lock_on_the_theme(self, wired):
        wired.theme = _theme_node(locker_key="u1")

        await _run(server_version=TB_5)

        assert wired.recorder.kwargs["restored"]["keep_locked"] is True

    async def test_creates_nothing_before_testbench_5(self, wired):
        await _run(server_version=[4, 1])

        assert wired.recorder.calls == ["started", "generated"]

    async def test_creates_nothing_when_switched_off(self, wired):
        agent = RequirementAgent(RequirementAgentArgs(create_test_case_sets=False))

        await _run(agent=agent, server_version=TB_5)

        assert wired.recorder.calls == ["started", "generated"]

    async def test_creates_nothing_without_ideas(self, wired):
        wired.ai_result = TestIdeaResult(groups=[])

        await _run(server_version=TB_5)

        assert wired.recorder.calls == ["started", "generated"]


class TestTestCaseSetRollback:
    """Creating the sets is all or nothing: a failure deletes the ones already created."""

    async def test_deletes_the_created_sets_when_a_later_one_fails(self, wired):
        wired.ai_result = _two_ideas()
        wired.create_error = (1, RuntimeError("409"))

        await _run(server_version=TB_5)

        assert wired.recorder.calls == [
            "started",
            "create:Discount of 0 5%",
            "describe:spec-new-1",
            "lock:spec-new-1",
            "delete:new-1",
            "failed",
        ]

    async def test_deletes_the_created_sets_when_writing_the_theme_fails(self, wired):
        wired.ai_result = _two_ideas()
        wired.recorder.failing = {"restored"}

        await _run(server_version=TB_5)

        assert wired.recorder.calls[-5:] == [
            "lock:spec-new-2",
            "delete:new-2",
            "lock:spec-new-1",
            "delete:new-1",
            "failed",
        ]

    async def test_deletes_a_set_whose_description_could_not_be_written(self, wired):
        wired.recorder.failing = {"describe"}

        await _run(server_version=TB_5)

        assert _deletes(wired.recorder.calls) == ["delete:new-1"]
        assert wired.recorder.calls[-1] == "failed"

    async def test_locks_a_set_before_deleting_it(self, wired):
        wired.recorder.failing = {"restored"}

        await _run(server_version=TB_5)

        lock_bodies = [body for _spec, body in wired.set_writes if "description" not in body]
        assert lock_bodies == [{"locker": {"optional": "u1"}}]

    async def test_a_failing_delete_still_restores_the_theme(self, wired):
        wired.ai_result = _two_ideas()
        wired.recorder.failing = {"restored", "delete"}

        await _run(server_version=TB_5)

        assert _deletes(wired.recorder.calls) == ["delete:new-2", "delete:new-1"]
        assert wired.recorder.calls[-1] == "failed"


def _http_error(status: int) -> requests.HTTPError:
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(f"{status}", response=response)


class TestTestCaseSetCreationForbiddenError:
    """A token without ModifyTestStructureElements gets the ideas as text only."""

    async def test_writes_the_text_when_the_first_set_is_forbidden(self, wired):
        wired.create_error = (0, _http_error(403))

        await _run(server_version=TB_5)

        assert wired.recorder.calls == ["started", "generated"]
        assert "Discount of 0%" in wired.recorder.kwargs["generated"]["test_ideas"]

    async def test_warns_on_the_job(self, wired, tmp_path):
        wired.create_error = (0, _http_error(403))
        store = JobStore(tmp_path / "usage.sqlite")
        store.create(
            "j1",
            agent_key="requirement",
            user_key="u1",
            project_key="10004",
            project_name="VSR-Dreamcar",
            root_key="TT-1",
            item_ids=["TT-1"],
            warnings=[],
        )

        with job_scope(JobHandle("j1", store)):
            await _run(server_version=TB_5)

        detail = store.get("j1", "u1")
        assert detail.warnings == [
            get_translation("requirement.job.test_case_sets_not_permitted", LanguageOption.ENGLISH)
        ]

    async def test_a_later_forbidden_set_rolls_back(self, wired):
        wired.ai_result = _two_ideas()
        wired.create_error = (1, _http_error(403))

        await _run(server_version=TB_5)

        assert _deletes(wired.recorder.calls) == ["delete:new-1"]
        assert wired.recorder.calls[-1] == "failed"
