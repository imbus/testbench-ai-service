import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import requests

from testbench_ai_service.agents.defect_explainer.agent import DefectExplainer
from testbench_ai_service.jobs.handle import JobHandle, job_scope
from testbench_ai_service.jobs.store import JobStore
from testbench_ai_service.llm.base import LLMProvider
from testbench_ai_service.models.agent import AgentResult, ExecutionContext
from testbench_ai_service.models.config import LLMConfig, PromptConfig
from testbench_ai_service.models.language import LanguageOption
from testbench_ai_service.models.testbench import (
    ActivityStatus,
    ExecStatus,
    TestCaseSetNode,
    TestStructureItemBaseInformation,
    TestStructureItemExecution,
    UserReference,
    VerdictStatus,
)
from testbench_ai_service.tools.run import ToolItem
from testbench_ai_service.utils.agent import MIN_TESTBENCH_VERSION
from testbench_ai_service.utils.i18n import load_translations
from testbench_ai_service.utils.rm_service import RmServiceArgs
from tests.unit.jobs.test_store import _create


def _make_context(**overrides):
    defaults = {
        "agent_key": "test_agent",
        "user_key": "U1",
        "project_key": "P1",
        "project_name": "Project",
        "tov_key": "T1",
        "cycle_key": "C1",
        "root_uid": None,
        "language": LanguageOption.ENGLISH,
        "llm_config": LLMConfig(provider=LLMProvider.OPENAI, model="gpt-4o"),
        "prompt_config": PromptConfig(file="prompts/test.yaml"),
        "templates_dir": "templates",
    }
    defaults.update(overrides)
    return ExecutionContext(**defaults)


def _make_conn(server_version=None):
    """TestBench connection mock reporting a supported server version by default."""
    conn = MagicMock()
    conn.server_version = list(server_version or MIN_TESTBENCH_VERSION)
    return conn


def _make_tc_node(
    uid="iTB-TC-1",
    verdict=VerdictStatus.ToVerify,
    status=ActivityStatus.Performed,
    exec_is_none=False,
    locker_key=None,
):
    locker = UserReference(key=locker_key, name="locker") if locker_key else None
    exec_ = (
        None
        if exec_is_none
        else TestStructureItemExecution(
            key="E1",
            status=status,
            execStatus=ExecStatus.NotBlocked,
            verdict=verdict,
            locker=locker,
        )
    )
    return TestCaseSetNode(
        base=TestStructureItemBaseInformation(
            key="K1",
            numbering="1",
            path="",
            parentKey="P1",
            name="TC 1",
            uniqueID=uid,
            matchesFilter=True,
        ),
        exec=exec_,
    )


def _make_tcs(uid="TCS1", key="K1", spec_key="SK1", exec_key="EK1"):
    tcs = MagicMock()
    tcs.details.uniqueID = uid
    tcs.details.key = key
    tcs.details.name = f"Set {uid}"
    tcs.details.spec.key = spec_key
    tcs.details.exec.key = exec_key
    tcs.details.exec.comments = "<html><body></body></html>"
    return tcs


_AGENT_MODULE = "testbench_ai_service.agents.defect_explainer.agent"

load_translations()


class TestDefectExplainerPrecheckOffLoop:
    async def test_asks_testbench_off_the_event_loop(self):
        # On the loop thread each of these requests would stall every other request.
        calls = []

        def _record(name, result):
            def _call(*_args, **_kwargs):
                try:
                    asyncio.get_running_loop()
                    calls.append((name, "loop"))
                except RuntimeError:
                    calls.append((name, "worker"))
                return result

            return _call

        module = "testbench_ai_service.agents.defect_explainer.agent"
        with (
            patch(f"{module}.get_tov_details", _record("tov", MagicMock())),
            patch(f"{module}.is_json_based_tov", _record("format", True)),
            patch(f"{module}.get_test_case_set_nodes", _record("nodes", [])),
        ):
            await DefectExplainer().precheck(_make_context(), _make_conn())

        assert calls == [("tov", "worker"), ("format", "worker"), ("nodes", "worker")]


class TestDefectExplainerPrecheck:
    @pytest.fixture(autouse=True)
    def setup(self):
        load_translations()
        self.service = DefectExplainer()
        with (
            patch(
                f"{_AGENT_MODULE}.get_tov_details",
                return_value=MagicMock(exchangeFormat="JSON"),
            ),
            patch(f"{_AGENT_MODULE}.is_json_based_tov", return_value=True) as self.mock_is_json_tov,
        ):
            yield

    async def test_outdated_testbench_version_fails_before_any_lookup(self):
        context = _make_context()
        conn = _make_conn(server_version=[4, 0, 9])

        with patch(f"{_AGENT_MODULE}.get_test_case_set_nodes") as mock_nodes:
            result = await self.service.precheck(context, conn)

        assert not result.passed
        assert "4.0.9" in result.warnings[0]
        mock_nodes.assert_not_called()

    async def test_returns_failed_when_no_nodes_found(self):
        context = _make_context()
        conn = _make_conn()

        with patch(f"{_AGENT_MODULE}.get_test_case_set_nodes", return_value=[]):
            result = await self.service.precheck(context, conn)

        assert not result.passed
        assert result.items == []

    async def test_valid_node_passes_and_uid_is_included(self):
        context = _make_context()
        conn = _make_conn()
        node = _make_tc_node("iTB-TC-1")

        with patch(f"{_AGENT_MODULE}.get_test_case_set_nodes", return_value=[node]):
            result = await self.service.precheck(context, conn)

        assert result.passed
        assert "iTB-TC-1" in result.items

    async def test_root_exec_is_none_adds_warning_and_excludes(self):
        context = _make_context()
        conn = _make_conn()
        node = _make_tc_node("iTB-TC-1", exec_is_none=True)

        with patch(f"{_AGENT_MODULE}.get_test_case_set_nodes", return_value=[node]):
            result = await self.service.precheck(context, conn)

        assert not result.passed
        assert len(result.warnings) == 1
        assert "no execution data" in result.warnings[0]

    async def test_xml_based_tov_fails_before_structure_lookup(self):
        context = _make_context()
        conn = _make_conn()
        self.mock_is_json_tov.return_value = False

        with patch(f"{_AGENT_MODULE}.get_test_case_set_nodes") as mock_nodes:
            result = await self.service.precheck(context, conn)

        assert not result.passed
        assert len(result.warnings) == 1
        assert "XML-based" in result.warnings[0]
        mock_nodes.assert_not_called()

    @pytest.mark.parametrize("verdict", [VerdictStatus.ToVerify, VerdictStatus.Fail])
    async def test_to_verify_and_fail_verdicts_are_accepted(self, verdict):
        context = _make_context()
        conn = _make_conn()
        node = _make_tc_node("iTB-TC-1", verdict=verdict)

        with patch(f"{_AGENT_MODULE}.get_test_case_set_nodes", return_value=[node]):
            result = await self.service.precheck(context, conn)

        assert result.passed
        assert result.items == ["iTB-TC-1"]
        assert result.warnings == []

    @pytest.mark.parametrize("verdict", [VerdictStatus.Pass, VerdictStatus.Undefined])
    async def test_unsupported_verdict_adds_warning_and_excludes(self, verdict):
        context = _make_context()
        conn = _make_conn()
        node = _make_tc_node("iTB-TC-1", verdict=verdict)

        with patch(f"{_AGENT_MODULE}.get_test_case_set_nodes", return_value=[node]):
            result = await self.service.precheck(context, conn)

        assert not result.passed
        assert len(result.warnings) == 1
        assert "'To Verify' or 'Fail'" in result.warnings[0]

    async def test_status_not_performed_adds_warning_and_excludes(self):
        context = _make_context()
        conn = _make_conn()
        node = _make_tc_node("iTB-TC-1", status=ActivityStatus.Running)

        with patch(f"{_AGENT_MODULE}.get_test_case_set_nodes", return_value=[node]):
            result = await self.service.precheck(context, conn)

        assert not result.passed
        assert len(result.warnings) == 1
        assert "Performed" in result.warnings[0]

    async def test_locked_node_adds_warning_and_is_excluded(self):
        context = _make_context(user_key="U1")
        conn = _make_conn()
        node = _make_tc_node("iTB-TC-1", locker_key="OTHER_USER")

        with patch(f"{_AGENT_MODULE}.get_test_case_set_nodes", return_value=[node]):
            result = await self.service.precheck(context, conn)

        assert not result.passed
        assert not result.items
        assert len(result.warnings) == 1
        assert "locked" in result.warnings[0]


class TestDefectExplainerRun:
    """The run as job steps: find failed test cases, AI requests, import into TestBench."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path):
        self.service = DefectExplainer()
        self.store = JobStore(tmp_path / "jobs.sqlite")
        _create(self.store)
        self.handle = JobHandle("j1", self.store)
        self.update = AsyncMock()

    async def _run(self, item_ids, failed, answers):
        """*failed* maps a test case set UID to its failed test cases, or to an exception."""
        catalog = {uid: _make_tcs(uid=uid, key=f"K{uid}") for uid in ("TCS1", "TCS2")}

        def extract(test_case_set):
            found = failed.get(test_case_set.details.uniqueID, {})
            if isinstance(found, Exception):
                raise found
            return found

        with (
            job_scope(self.handle),
            patch(f"{_AGENT_MODULE}.get_test_case_set_catalog", return_value=catalog),
            patch(f"{_AGENT_MODULE}.extract_failed_test_cases", side_effect=extract),
            patch(f"{_AGENT_MODULE}.update_description", self.update),
            patch(
                f"{_AGENT_MODULE}.add_explanations_to_comment",
                side_effect=lambda comment, results, language: f"explained {len(results)}",
            ),
            patch(
                f"{_AGENT_MODULE}.add_error_message",
                side_effect=lambda comment, language: "error note",
            ),
            patch.object(self.service, "_build_agent_data", return_value={}),
            patch.object(self.service, "get_ai_response", AsyncMock(side_effect=answers)) as ai,
        ):
            await self.service.run(_make_context(), MagicMock(), MagicMock(), item_ids)
            await self.handle.end("failed" if self.handle.failed else "succeeded")
        return ai, self.store.get("j1", "u1")

    async def test_the_tools_start_from_the_failed_test_case_and_its_execution(self):
        """A tool loop's tools read the failed test case's set and execution (ADR 0006)."""
        from testbench_ai_service.tools import run as tool_run_module  # noqa: PLC0415

        seen = []

        async def answer(*_args, **_kwargs):
            seen.append(tool_run_module._item.get())
            return AgentResult(result="Cause.")

        failed = {"TCS1": {"TC1": {"status": VerdictStatus.Fail, "error": "boom"}}}
        await self._run(["TCS1"], failed, answer)

        assert seen == [
            ToolItem(
                test_case_set_key="KTCS1",
                test_case_set_uid="TCS1",
                execution_key="EK1",
                test_case_uid="TC1",
            )
        ]

    def test_accepts_the_rm_service_args_for_requirement_texts(self):
        assert DefectExplainer.ARGS_CLASS is RmServiceArgs

    async def test_explains_each_failed_test_case_in_three_steps(self):
        failed = {
            "TCS1": {
                "TC1": {"status": VerdictStatus.Fail, "error": "<p>Expected 3<br/>got 4</p>"},
                "TC2": {"status": VerdictStatus.ToVerify, "error": "timeout"},
            }
        }
        ai, job = await self._run(
            ["TCS1", "TCS2"],
            failed,
            [AgentResult(result="Cause one.\nFix it."), AgentResult(result="Cause two.")],
        )

        assert [(step.name, step.status) for step in job.steps] == [
            ("Load test case sets", "succeeded"),
            ("AI requests", "succeeded"),
            ("Write to TestBench", "succeeded"),
        ]
        load, ask, write = job.steps
        assert load.lines[0].message == "2 test case sets loaded, 2 failed test cases"
        details = load.lines[0].details
        assert details[0].startswith("TCS1")
        assert details[0].endswith("2 failed test cases")
        assert any("TC1 (" in line and line.endswith("Expected 3") for line in details)
        assert any(line.startswith("TCS2") and "skipped" in line for line in details)
        assert (ask.done, ask.total, ask.detail) == (2, 2, "2 requests")
        received = {line.message: line.details for line in ask.lines}
        assert set(received) == {
            "TCS1 / TC1: explanation received",
            "TCS1 / TC2: explanation received",
        }
        assert {"TCS1 / TC1", "TCS1 / TC2"} == {
            call.kwargs["purpose"] for call in ai.await_args_list
        }
        assert write.lines[-1].message.endswith(
            "2 AI explanations imported into the execution comment"
        )
        self.update.assert_awaited_once()
        assert self.update.await_args.args[0] == "explained 2"

    async def test_failed_explanation_imports_an_error_note(self):
        failed = {
            "TCS1": {"TC1": {"status": VerdictStatus.Fail, "error": "x"}},
            "TCS2": {"TC9": {"status": VerdictStatus.Fail, "error": "y"}},
        }

        _, job = await self._run(
            ["TCS1", "TCS2"], failed, [RuntimeError("kaputt"), AgentResult(result="ok")]
        )

        assert sorted(call.args[0] for call in self.update.await_args_list) == [
            "error note",
            "explained 1",
        ]
        assert any("kaputt" in warning for warning in job.warnings)
        assert any(line.level == "warning" for line in job.steps[2].lines)
        assert job.status == "running"  # run_agent marks it succeeded afterwards

    async def test_unreadable_test_case_set_gets_an_error_note_without_ai(self):
        ai, job = await self._run(["TCS1"], {"TCS1": ValueError("no test case")}, [])

        ai.assert_not_awaited()
        assert self.update.await_args.args[0] == "error note"
        assert job.status == "failed"
        assert [step.status for step in job.steps] == ["succeeded", "skipped", "failed"]

    async def test_no_failed_test_cases_writes_nothing(self):
        ai, job = await self._run(["TCS1"], {}, [])

        ai.assert_not_awaited()
        self.update.assert_not_awaited()
        assert [step.status for step in job.steps] == ["succeeded", "skipped", "skipped"]

    async def test_run_with_none_items_is_noop(self):
        ai, _ = await self._run(None, {}, [])
        ai.assert_not_awaited()

    async def test_run_with_empty_items_is_noop(self):
        ai, _ = await self._run([], {}, [])
        ai.assert_not_awaited()

    async def test_http_error_from_catalog_is_handled(self):
        with (
            patch(
                f"{_AGENT_MODULE}.get_test_case_set_catalog",
                side_effect=requests.exceptions.HTTPError("404"),
            ),
            patch(f"{_AGENT_MODULE}.handle_requests_http_error") as mock_handler,
        ):
            await self.service.run(_make_context(), MagicMock(), MagicMock(), ["TCS1"])

        mock_handler.assert_called_once()


class TestBuildAgentData:
    @pytest.fixture(autouse=True)
    def setup(self):
        self.service = DefectExplainer()

    def test_contains_failed_test_case_and_error_message(self):
        tcs = _make_tcs()
        error = {"error": "NullPointerException at line 42"}

        with patch(
            "testbench_ai_service.agents.defect_explainer.agent.test_case_execution_as_str",
            return_value="test case text",
        ):
            data = self.service._build_agent_data(tcs, "TC1", error)

        assert "failed_test_case" in data
        assert "error_message" in data
        assert data["error_message"] == "NullPointerException at line 42"


class TestGetAiResponse:
    @pytest.fixture(autouse=True)
    def setup(self):
        self.service = DefectExplainer()
        # A variant with a single prompt; the prompt itself is mocked per test.
        with patch.object(DefectExplainer, "prompt_chain", return_value=[None]):
            yield

    async def test_wraps_llm_output_in_use_case_result(self):
        llm_client = MagicMock()
        llm_client.query_llm = AsyncMock(return_value="The defect is caused by X")
        llm_config = LLMConfig(provider=LLMProvider.OPENAI, model="gpt-4o")
        prompt_config = PromptConfig(file="prompts/test.yaml")

        with patch("testbench_ai_service.agents.base.build_prompt") as mock_build:
            mock_prompt = MagicMock()
            mock_prompt.model_name = "gpt-4o"
            mock_prompt.messages = []
            mock_build.return_value = mock_prompt

            result = await self.service.get_ai_response(llm_client, llm_config, prompt_config)

        assert isinstance(result, AgentResult)
        assert result.result == "The defect is caused by X"

    async def test_falls_back_to_prompt_model_when_config_model_is_none(self):
        llm_client = MagicMock()
        llm_client.query_llm = AsyncMock(return_value="explanation")
        llm_config = LLMConfig(provider=LLMProvider.OPENAI, model=None)
        prompt_config = PromptConfig(file="prompts/test.yaml")

        with patch("testbench_ai_service.agents.base.build_prompt") as mock_build:
            mock_prompt = MagicMock()
            mock_prompt.model_name = "o1-from-prompt"
            mock_prompt.messages = []
            mock_build.return_value = mock_prompt

            await self.service.get_ai_response(llm_client, llm_config, prompt_config)

        call_kwargs = llm_client.query_llm.call_args
        used_model = call_kwargs.kwargs.get("model") or call_kwargs.args[0]
        assert used_model == "o1-from-prompt"
