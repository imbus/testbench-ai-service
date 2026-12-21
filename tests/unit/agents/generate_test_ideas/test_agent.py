"""Tests for the test idea agent's orchestration and write-back sequence."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import requests

import testbench_ai_service
from testbench_ai_service.agents.generate_test_ideas import agent as agent_module
from testbench_ai_service.agents.generate_test_ideas import loading as loading_module
from testbench_ai_service.agents.generate_test_ideas import utils as utils_module
from testbench_ai_service.agents.generate_test_ideas.agent import RequirementAgent
from testbench_ai_service.agents.generate_test_ideas.model import (
    ExtendedRequirement,
    IdeaGroup,
    RequirementAgentArgs,
    TestIdea,
    TestIdeaResult,
)
from testbench_ai_service.agents.generate_test_ideas.utils import (
    AGENT_KEY,
    ThemeWriteBack,
    WriteTarget,
)
from testbench_ai_service.jobs.handle import JobHandle, current_job, job_scope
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
from testbench_ai_service.utils.html_utils import strip_html_body_tags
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
        agent_key="generate_test_ideas",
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
        async def _patch(write_back: ThemeWriteBack, **kwargs):
            self.calls.append(label)
            self.kwargs[label] = {
                "keep_locked": write_back.keep_locked,
                "previous_description": write_back.previous_description,
                "agent_key": write_back.target.agent_key,
                **kwargs,
            }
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


def _answer(state: SimpleNamespace, schema, agent_data):
    """What the faked step chain answers: the answer of its last step."""
    assert schema is TestIdeaResult
    state.ai_calls.append(agent_data)
    if state.ai_error is not None:
        raise state.ai_error
    # A callable answers from the rendered context.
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
        description="Old",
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
        return _theme_details(state.description, responsible=state.responsible)

    async def _load(*_args, **_kwargs):
        if state.load_error is not None:
            raise state.load_error
        return state.requirements

    async def _ai(
        self, llm_client, llm_config, prompt_config, schema, agent_data=None, *, chain_steps=None
    ):
        # Runs the chain's job steps the way Agent._run_chain does.
        if chain_steps is not None:
            await current_job().step(chain_steps.title("grouping"))
            current_job().log("info", chain_steps.answer, details=["Group: login"])
            await current_job().step(chain_steps.title("test_ideas"))
        answer = _answer(state, schema, agent_data)
        if chain_steps is not None and chain_steps.log_last is not None:
            chain_steps.log_last(answer)
        return answer

    monkeypatch.setattr(loading_module, "post_project_tov_structure", _structure)
    monkeypatch.setattr(loading_module, "get_test_theme_details", _theme_details_of)
    monkeypatch.setattr(
        loading_module,
        "get_test_case_set_details",
        lambda _conn, _project_key, key: state.test_case_set_details[key],
    )
    monkeypatch.setattr(agent_module, "load_requirements", _load)
    monkeypatch.setattr(ThemeWriteBack, "started", recorder.hook("started"))
    monkeypatch.setattr(ThemeWriteBack, "ideas", recorder.hook("generated"))
    monkeypatch.setattr(ThemeWriteBack, "failed", recorder.hook("failed"))
    monkeypatch.setattr(ThemeWriteBack, "previous", recorder.hook("restored"))
    monkeypatch.setattr(RequirementAgent, "get_structured_ai_response", _ai)
    monkeypatch.setattr(
        RequirementAgent, "prompt_chain", staticmethod(lambda _config: ["grouping", "test_ideas"])
    )

    _wire_test_case_sets(monkeypatch, state)
    return state


NOT_A_THEME = "Trigger the test idea generator on a test theme."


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

        monkeypatch.setattr(loading_module, "post_project_tov_structure", _structure)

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


class TestOneRunPerTheme:
    def test_a_second_start_on_a_theme_waits_for_the_first_run(self):
        # Two runs on one theme would both see it empty and create duplicate sets.
        assert RequirementAgent.ONE_RUN_PER_ROOT is True


class TestHappyPath:
    async def test_patches_started_then_the_generated_ideas(self, wired):
        await _run()

        assert wired.recorder.calls == ["started", "generated"]

    async def test_finds_its_templates_under_any_registered_key(self, wired):
        # A built-in ships its templates in templates/<lang>/generate_test_ideas/ only.
        context = _context()
        context.agent_key = "my_test_ideas"

        await _run(context=context)

        assert wired.recorder.kwargs["generated"]["agent_key"] == "generate_test_ideas"

    async def test_asks_the_chain_once_for_all_requirements(self, wired):
        wired.requirements = [_requirement("ER_1"), _requirement("ER_2"), _requirement("ER_3")]

        await _run()

        (agent_data,) = wired.ai_calls
        assert [entry.splitlines()[0] for entry in agent_data["requirements"]] == [
            "- ER_1: Automatic discount",
            "- ER_2: Automatic discount",
            "- ER_3: Automatic discount",
        ]
        assert "Test theme: Discounts" in agent_data["existing_tests"]

    async def test_the_tools_start_from_the_triggered_theme(self, wired, monkeypatch):
        """A tool loop's tools read the theme and the test case sets below it (ADR 0006)."""
        from testbench_ai_service.tools import run as tool_run_module  # noqa: PLC0415

        ask = RequirementAgent.get_structured_ai_response
        seen = []

        async def watching(self, *args, **kwargs):
            seen.append(tool_run_module._item.get())
            return await ask(self, *args, **kwargs)

        monkeypatch.setattr(RequirementAgent, "get_structured_ai_response", watching)

        await _run()

        assert [(item.test_theme_key, item.test_theme_uid) for item in seen] == [("k-s1", "TT-1")]
        assert seen[0].test_case_set_key is None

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


#: A theme description after an earlier run in text mode.
DESCRIPTION_WITH_IDEAS = (
    "<html><body><p>Old</p><br/><br/>"
    "<b>AI Test Ideas - 2026-12-01 10:00:00</b><br/>"
    "<div style='white-space: pre-wrap;'>1 Test case: Discount of 0%</div>"
    "<div style='padding-top: 5px;'><div style='font-size: 10px;'>"
    "AI-generated responses may be inaccurate.</div></div>"
    "</body></html>"
)


class TestEarlierIdeas:
    """Earlier idea blocks count as existing ideas only when the ideas are written as text."""

    async def test_text_mode_tells_the_model_the_earlier_ideas(self, wired):
        wired.description = DESCRIPTION_WITH_IDEAS
        agent = RequirementAgent(RequirementAgentArgs(create_test_case_sets=False))

        await _run(agent=agent, server_version=TB_5)

        (agent_data,) = wired.ai_calls
        existing = agent_data["existing_tests"]
        assert "Current description: Old" in existing
        assert "- AI Test Ideas - 2026-12-01 10:00:00" in existing
        assert "    1 Test case: Discount of 0%" in existing

    async def test_text_mode_before_testbench_5_tells_the_model_the_earlier_ideas(self, wired):
        wired.description = DESCRIPTION_WITH_IDEAS

        await _run(server_version=[4, 1])

        (agent_data,) = wired.ai_calls
        assert "Discount of 0%" in agent_data["existing_tests"]

    async def test_leaves_the_earlier_ideas_out_when_creating_test_case_sets(self, wired):
        wired.description = DESCRIPTION_WITH_IDEAS

        await _run(server_version=TB_5)

        (agent_data,) = wired.ai_calls
        assert "Discount of 0%" not in agent_data["existing_tests"]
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


class TestTakenSincePrecheck:
    """Someone took the theme between the 202 and the run: the job fails, nothing is written."""

    @pytest.fixture
    def job(self, tmp_path):
        store = JobStore(tmp_path / "usage.sqlite")
        store.create(
            "j1",
            agent_key="generate_test_ideas",
            user_key="u1",
            project_key="10004",
            project_name="VSR-Dreamcar",
            root_key="TT-1",
            item_ids=["TT-1"],
            warnings=[],
        )
        return SimpleNamespace(store=store, handle=JobHandle("j1", store))

    async def _precheck_then_run(self, wired, job, change):
        agent, context, conn = RequirementAgent(), _context(), _conn()
        result = await agent.precheck(context, conn)
        assert result.passed
        change(wired)
        with job_scope(job.handle):
            await agent.run(context, conn, MagicMock(), result.items)
        return job.store.get("j1", "u1")

    async def test_fails_when_another_user_locked_the_theme(self, wired, job):
        def _lock(state):
            state.theme = _theme_node(locker_key="someone-else")

        detail = await self._precheck_then_run(wired, job, _lock)

        assert detail.status == "failed"
        assert detail.error == "Test theme 'Discounts' is locked by another user."
        assert wired.recorder.calls == []
        assert wired.ai_calls == []

    async def test_fails_when_another_user_became_responsible(self, wired, job):
        def _take(state):
            state.responsible = SimpleNamespace(key="someone-else", name="Erika Mustermann")

        detail = await self._precheck_then_run(wired, job, _take)

        assert detail.status == "failed"
        assert "'Erika Mustermann'" in detail.error
        assert wired.recorder.calls == []

    async def test_keeps_the_lock_the_user_took_in_the_meantime(self, wired, job):
        def _lock(state):
            state.theme = _theme_node(locker_key="u1")

        detail = await self._precheck_then_run(wired, job, _lock)

        assert detail.status != "failed"
        assert wired.recorder.kwargs["generated"]["keep_locked"] is True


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

    @staticmethod
    def _write_back(keep_locked: bool, previous_description: str = "") -> ThemeWriteBack:
        context = _context()
        return ThemeWriteBack(
            target=WriteTarget(
                conn=MagicMock(),
                project_key="10004",
                tov_key="42",
                user_key="u1",
                language=LanguageOption.ENGLISH,
                templates_dir=context.templates_dir,
                agent_key=AGENT_KEY,
            ),
            spec_key="s1",
            previous_description=previous_description,
            keep_locked=keep_locked,
        )

    @pytest.mark.parametrize(("keep_locked", "locker"), [(True, "u1"), (False, None)])
    @pytest.mark.parametrize("write", ["ideas", "failed"])
    async def test_sets_the_given_locker(self, bodies, write, keep_locked, locker):
        kwargs = {"test_ideas": "Idea"} if write == "ideas" else {}

        await getattr(self._write_back(keep_locked), write)(**kwargs)

        (body,) = bodies
        assert body["locker"] == {"optional": locker}
        assert body["reviewer"] == {"optional": "u1"}

    @pytest.mark.parametrize("keep_locked", [True, False])
    async def test_started_always_locks_the_theme(self, bodies, keep_locked):
        await self._write_back(keep_locked).started()

        (body,) = bodies
        assert body["locker"] == {"optional": "u1"}

    @pytest.mark.parametrize(("keep_locked", "locker"), [(True, "u1"), (False, None)])
    async def test_restores_exactly_the_previous_description(self, bodies, keep_locked, locker):
        await self._write_back(keep_locked, "<p>Old</p>").previous()

        (body,) = bodies
        assert body["description"]["html"] == "<html><body><p>Old</p></body></html>"
        assert body["locker"] == {"optional": locker}
        assert body["reviewer"] == {"optional": "u1"}


class TestNoIdeasNotice:
    """At most one "no new test ideas" block stays in the theme's description.

    Each run is fed the description the run before wrote, read back the way the
    agent reads it: without the body tags.
    """

    NO_IDEAS = "Test ideas for:\nER_1: Discount\n\nNo new test ideas were generated."
    NO_IDEAS_DE = "Testideen für:\nER_1: Rabatt\n\nEs wurden keine neuen Testideen erzeugt."

    @pytest.fixture
    def bodies(self, monkeypatch):
        bodies: list[str] = []

        async def _patch(_conn, _project_key, _spec_key, spec_update):
            bodies.append(spec_update.description.html)

        monkeypatch.setattr(utils_module, "patch_test_structure_element_spec", _patch)
        return bodies

    @staticmethod
    def _write_back(
        previous_html: str, language: LanguageOption = LanguageOption.ENGLISH
    ) -> ThemeWriteBack:
        context = _context()
        return ThemeWriteBack(
            target=WriteTarget(
                conn=MagicMock(),
                project_key="10004",
                tov_key="42",
                user_key="u1",
                language=language,
                templates_dir=context.templates_dir,
                agent_key=AGENT_KEY,
            ),
            spec_key="s1",
            previous_description=strip_html_body_tags(previous_html),
        )

    async def _no_ideas_run(self, bodies, previous_html, **kwargs) -> str:
        await self._write_back(previous_html, **kwargs).ideas(test_ideas=self.NO_IDEAS)
        return bodies[-1]

    async def test_repeated_runs_without_ideas_leave_one_notice(self, bodies):
        html = "<html><body><p>Old</p></body></html>"
        for _ in range(4):
            html = await self._no_ideas_run(bodies, html)

        assert html.count("No new test ideas were generated.") == 1
        assert html.count("AI Test Ideas - ") == 1
        assert "<p>Old</p>" in html

    async def test_the_notice_follows_the_kept_description(self, bodies):
        html = await self._no_ideas_run(bodies, "<html><body><p>Old</p></body></html>")
        html = await self._no_ideas_run(bodies, html)

        assert html.index("<p>Old</p>") < html.index("No new test ideas were generated.")

    async def test_a_notice_alone_is_replaced_without_leftover_breaks(self, bodies):
        first = await self._no_ideas_run(bodies, "")
        second = await self._no_ideas_run(bodies, first)

        assert second.count("No new test ideas were generated.") == 1
        body = second.split("<body>", 1)[1]
        assert body.lstrip().startswith("<b>AI Test Ideas - ")

    async def test_a_german_notice_is_replaced_by_an_english_run(self, bodies):
        await self._write_back("<p>Alt</p>", LanguageOption.GERMAN).ideas(
            test_ideas=self.NO_IDEAS_DE
        )
        html = await self._no_ideas_run(bodies, bodies[-1])

        assert "Es wurden keine neuen Testideen erzeugt." not in html
        assert "KI-Testideen" not in html
        assert html.count("No new test ideas were generated.") == 1
        assert "<p>Alt</p>" in html

    async def test_created_test_case_sets_remove_the_notice(self, bodies):
        html = await self._no_ideas_run(bodies, "<html><body><p>Old</p></body></html>")
        html = await self._no_ideas_run(bodies, html)

        await self._write_back(html).previous()

        assert bodies[-1] == "<html><body><p>Old</p></body></html>"

    async def test_written_ideas_replace_the_notice(self, bodies):
        html = await self._no_ideas_run(bodies, "<html><body><p>Old</p></body></html>")

        await self._write_back(html).ideas(test_ideas="Test ideas for:\n\n1 Test case: Edge")

        assert "No new test ideas were generated." not in bodies[-1]
        assert "1 Test case: Edge" in bodies[-1]
        assert "<p>Old</p>" in bodies[-1]

    async def test_earlier_written_ideas_stay(self, bodies):
        await self._write_back("<p>Old</p>").ideas(
            test_ideas="Test ideas for:\n\n1 Test case: Edge"
        )
        html = await self._no_ideas_run(bodies, bodies[-1])

        assert "1 Test case: Edge" in html
        assert html.count("No new test ideas were generated.") == 1

    async def test_a_failed_run_keeps_the_notice(self, bodies):
        html = await self._no_ideas_run(bodies, "<html><body><p>Old</p></body></html>")

        await self._write_back(html).failed()

        assert "No new test ideas were generated." in bodies[-1]


class TestFailureNotice:
    """A run that ends well removes the failure notice an earlier run wrote."""

    FAILED = "AI Test Ideas failed - "
    FAILED_DE = "KI-Testideen fehlgeschlagen - "
    HINT = "Please contact the system administrator for further details."

    bodies = TestNoIdeasNotice.bodies
    _write_back = staticmethod(TestNoIdeasNotice._write_back)

    async def _failed_run(self, bodies, previous_html, **kwargs) -> str:
        await self._write_back(previous_html, **kwargs).failed()
        return bodies[-1]

    async def test_created_test_case_sets_remove_the_notice(self, bodies):
        html = await self._failed_run(bodies, "<html><body><p>Old</p></body></html>")

        await self._write_back(html).previous()

        assert bodies[-1] == "<html><body><p>Old</p></body></html>"

    async def test_a_notice_alone_leaves_an_empty_description(self, bodies):
        html = await self._failed_run(bodies, "")

        await self._write_back(html).previous()

        assert bodies[-1] == "<html><body></body></html>"

    async def test_written_ideas_replace_the_notice(self, bodies):
        html = await self._failed_run(bodies, "<html><body><p>Old</p></body></html>")

        await self._write_back(html).ideas(test_ideas="Test ideas for:\n\n1 Test case: Edge")

        assert self.FAILED not in bodies[-1]
        assert self.HINT not in bodies[-1]
        assert "1 Test case: Edge" in bodies[-1]
        assert "<p>Old</p>" in bodies[-1]

    async def test_repeated_failures_are_all_removed(self, bodies):
        html = "<html><body><p>Old</p></body></html>"
        for _ in range(3):
            html = await self._failed_run(bodies, html)

        await self._write_back(html).previous()

        assert bodies[-1] == "<html><body><p>Old</p></body></html>"

    async def test_a_notice_at_the_top_goes_without_leftover_breaks(self, bodies):
        html = await self._failed_run(bodies, "")
        html = html.replace("</body>", "<br/><br/><p>Later</p></body>")

        await self._write_back(html).previous()

        assert bodies[-1] == "<html><body><p>Later</p></body></html>"

    async def test_a_german_notice_is_removed_by_an_english_run(self, bodies):
        html = await self._failed_run(bodies, "<p>Alt</p>", language=LanguageOption.GERMAN)
        assert self.FAILED_DE in html

        await self._write_back(html).previous()

        assert bodies[-1] == "<html><body><p>Alt</p></body></html>"

    async def test_a_failed_run_keeps_the_earlier_notice(self, bodies):
        html = await self._failed_run(bodies, "<html><body><p>Old</p></body></html>")

        html = await self._failed_run(bodies, html)

        assert html.count(self.FAILED) == 2

    async def test_text_like_the_notice_written_by_the_user_stays(self, bodies):
        user_text = "<p>AI Test Ideas failed - says the log</p>"

        await self._write_back(user_text).previous()

        assert bodies[-1] == f"<html><body>{user_text}</body></html>"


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
            agent_key="generate_test_ideas",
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
            "generate_test_ideas.job.theme_unreadable", LanguageOption.ENGLISH, theme="Discounts"
        )

    async def test_a_failed_generation_fails_the_job(self, wired, job):
        wired.ai_error = RuntimeError("upstream refused")

        detail = await self._run(job)

        assert wired.recorder.calls == ["started", "failed"]
        assert detail.status == "failed"
        assert detail.error == get_translation(
            "generate_test_ideas.job.generation_failed", LanguageOption.ENGLISH, theme="Discounts"
        )


class TestProgress:
    @pytest.fixture
    def job(self, tmp_path):
        store = JobStore(tmp_path / "usage.sqlite")
        store.create(
            "j1",
            agent_key="generate_test_ideas",
            user_key="u1",
            project_key="10004",
            project_name="VSR-Dreamcar",
            root_key="TT-1",
            item_ids=["TT-1"],
            warnings=[],
        )
        return SimpleNamespace(store=store, handle=JobHandle("j1", store))

    async def test_reports_the_one_request_as_progress(self, wired, job):
        wired.requirements = [_requirement("ER_1"), _requirement("ER_2")]

        with job_scope(job.handle):
            await _run()
        detail = job.store.get("j1", "u1")

        assert (detail.progress.done, detail.progress.total) == (1, 1)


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
            agent_key="generate_test_ideas",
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
            get_translation(
                "generate_test_ideas.job.test_case_sets_not_permitted", LanguageOption.ENGLISH
            )
        ]

    async def test_a_later_forbidden_set_rolls_back(self, wired):
        wired.ai_result = _two_ideas()
        wired.create_error = (1, _http_error(403))

        await _run(server_version=TB_5)

        assert _deletes(wired.recorder.calls) == ["delete:new-1"]
        assert wired.recorder.calls[-1] == "failed"


class TestJobSteps:
    """Every part of the run is its own job step; the AI's answers fold out below it."""

    @pytest.fixture
    def job(self, tmp_path):
        store = JobStore(tmp_path / "usage.sqlite")
        store.create(
            "j1",
            agent_key="generate_test_ideas",
            user_key="u1",
            project_key="10004",
            project_name="VSR-Dreamcar",
            root_key="TT-1",
            item_ids=["TT-1"],
            warnings=[],
        )
        return SimpleNamespace(store=store, handle=JobHandle("j1", store))

    async def _run(self, job, conn):
        agent, context = RequirementAgent(), _context()
        result = await agent.precheck(context, conn)
        assert result.passed
        with job_scope(job.handle):
            await agent.run(context, conn, MagicMock(), result.items)
            await job.handle.end("failed" if job.handle.failed else "succeeded")
        return job.store.get("j1", "u1").steps

    async def test_each_prompt_step_and_the_write_back_is_its_own_step(self, wired, job):
        steps = await self._run(job, _conn(server_version=TB_5))

        assert [(step.name, step.status) for step in steps] == [
            ("Loading the requirements", "succeeded"),
            ("Collecting the context", "succeeded"),
            ("Grouping the requirements", "succeeded"),
            ("Generating test ideas", "succeeded"),
            ("Checking the test ideas", "succeeded"),
            ("Writing back to TestBench", "succeeded"),
        ]

    async def test_the_answers_of_the_ai_fold_out_in_their_steps(self, wired, job):
        steps = {step.name: step for step in await self._run(job, _conn())}

        grouping = {line.message: line.details for line in steps["Grouping the requirements"].lines}
        assert grouping["Answer of the AI"] == ["Group: login"]
        ideas = {line.message: line.details for line in steps["Generating test ideas"].lines}
        assert "The AI suggested 1 test ideas" in ideas
        assert ideas["Discount of 0% (ER_WHY299, ER_OTHER)"] == ["Checks the lower bound."]
        checked = {line.message: line.details for line in steps["Checking the test ideas"].lines}
        assert checked["1 of 1 test ideas kept"] == ["Discount of 0%"]

    async def test_the_test_case_sets_are_created_in_the_write_back_step(self, wired, job):
        steps = await self._run(job, _conn(server_version=TB_5))

        write = steps[-1]
        assert write.name == "Writing back to TestBench"
        assert "1 test case sets created" in [line.message for line in write.lines]

    async def test_before_testbench_5_the_write_back_creates_no_test_case_sets(self, wired, job):
        steps = await self._run(job, _conn())

        write = steps[-1]
        assert write.name == "Writing back to TestBench"
        assert not [line for line in write.lines if "test case sets created" in line.message]
