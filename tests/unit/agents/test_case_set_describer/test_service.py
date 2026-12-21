from contextlib import ExitStack
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import requests

from testbench_ai_service.agents.test_case_set_describer.agent import TestCaseSetDescriber
from testbench_ai_service.auth import AuthInfo, AuthType
from testbench_ai_service.jobs.handle import JobHandle, job_scope
from testbench_ai_service.jobs.store import JobStore
from testbench_ai_service.llm.base import LLMProvider
from testbench_ai_service.models.agent import AgentResult, ExecutionContext
from testbench_ai_service.models.config import LLMConfig, PromptConfig
from testbench_ai_service.models.language import LanguageOption
from testbench_ai_service.utils.agent import MIN_TESTBENCH_VERSION
from testbench_ai_service.utils.i18n import load_translations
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


def _make_auth_info(auth_type=AuthType.SESSION_TOKEN, token="tok", user_key="U1"):
    return AuthInfo(auth_type=auth_type, token=token, user_key=user_key, conn=MagicMock())


def _make_conn(server_version=None):
    """TestBench connection mock reporting a supported server version by default."""
    conn = MagicMock()
    conn.server_version = list(server_version or MIN_TESTBENCH_VERSION)
    return conn


def _make_node(uid="TCS-1", key="K1"):
    node = MagicMock()
    node.base.uniqueID = uid
    node.base.key = key
    node.spec = None  # no lock info; set node.spec.locker explicitly for locked-node tests
    return node


def _make_tcs(uid="TCS1", key="K1", spec_key="SK1"):
    tcs = MagicMock()
    tcs.details.uniqueID = uid
    tcs.details.key = key
    tcs.details.name = f"Set {uid}"
    tcs.details.spec.key = spec_key
    return tcs


load_translations()

_AGENT_MODULE = "testbench_ai_service.agents.test_case_set_describer.agent"
_JOB_MODULE = "testbench_ai_service.agents.test_case_set_job"


class TestTestCaseSetDescriberPrecheck:
    @pytest.fixture(autouse=True)
    def setup(self):
        load_translations()
        self.service = TestCaseSetDescriber()
        with patch(f"{_AGENT_MODULE}.get_test_case_set_details") as self.mock_details:
            self.mock_details.return_value.spec.responsible = None
            yield

    async def test_outdated_testbench_version_fails_before_any_lookup(self):
        context = _make_context()
        conn = _make_conn(server_version=[4, 0, 9])

        with patch(f"{_AGENT_MODULE}.get_test_case_set_nodes") as mock_nodes:
            result = await self.service.precheck(context, conn)

        assert not result.passed
        assert "4.0.9" in result.warnings[0]
        mock_nodes.assert_not_called()

    async def test_tcs_with_other_responsible_user_adds_warning_and_is_excluded(self):
        context = _make_context()
        conn = _make_conn()
        node = _make_node("TCS-1", "K1")
        responsible = self.mock_details.return_value.spec.responsible = MagicMock()
        responsible.key = "OTHER_USER"
        responsible.name = "Jane Doe"

        with patch(f"{_AGENT_MODULE}.get_test_case_set_nodes", return_value=[node]):
            result = await self.service.precheck(context, conn)

        assert not result.passed
        assert not result.items
        assert len(result.warnings) == 1
        assert "'Jane Doe' is entered as the responsible person (UID: TCS-1)" in result.warnings[0]

    async def test_tcs_with_own_user_as_responsible_passes(self):
        context = _make_context()
        conn = _make_conn()
        node = _make_node("TCS-1", "K1")
        self.mock_details.return_value.spec.responsible = MagicMock(key="U1")

        with patch(f"{_AGENT_MODULE}.get_test_case_set_nodes", return_value=[node]):
            result = await self.service.precheck(context, conn)

        assert result.passed
        assert result.items == ["TCS-1"]

    async def test_unlocked_tcs_passes_and_uid_is_included(self):
        context = _make_context()
        conn = _make_conn()
        node = _make_node("TCS-1", "K1")  # node.spec = None → not locked

        with patch(f"{_AGENT_MODULE}.get_test_case_set_nodes", return_value=[node]):
            result = await self.service.precheck(context, conn)

        assert result.passed
        assert "TCS-1" in result.items

    async def test_locked_tcs_adds_warning_and_is_excluded(self):
        context = _make_context()
        conn = _make_conn()
        node = _make_node("TCS-1", "K1")
        node.spec = MagicMock()
        node.spec.locker = MagicMock()
        node.spec.locker.key = "OTHER_USER"  # != context.user_key ("U1")

        with patch(f"{_AGENT_MODULE}.get_test_case_set_nodes", return_value=[node]):
            result = await self.service.precheck(context, conn)

        assert not (result.passed)
        assert not (result.items)
        assert len(result.warnings) == 1

    async def test_empty_nodes_returns_passed_false(self):
        context = _make_context()
        conn = _make_conn()

        with patch(f"{_AGENT_MODULE}.get_test_case_set_nodes", return_value=[]):
            result = await self.service.precheck(context, conn)

        assert not (result.passed)


class TestTestCaseSetDescriberRun:
    """The run as job steps: load, AI requests, write to TestBench."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path):
        self.service = TestCaseSetDescriber()
        self.store = JobStore(tmp_path / "jobs.sqlite")
        _create(self.store)
        self.handle = JobHandle("j1", self.store)
        self.patches = {
            name: AsyncMock()
            for name in (
                "patch_description_generation_started_for_test_structure_element",
                "patch_generated_description_for_test_structure_element",
                "patch_previous_description_for_test_structure_element",
            )
        }

    async def _run(self, item_ids, answers):
        catalog = {
            "TCS1": _make_tcs(uid="TCS1", key="K1", spec_key="SK1"),
            "TCS2": _make_tcs(uid="TCS2", key="K2", spec_key="SK2"),
        }
        details = MagicMock()
        details.spec.key = "SK"
        details.spec.description = "<html><body>old text</body></html>"
        with ExitStack() as stack:
            stack.enter_context(job_scope(self.handle))
            stack.enter_context(patch(f"{_AGENT_MODULE}.get_locked_spec_uids", return_value=set()))
            stack.enter_context(
                patch(f"{_AGENT_MODULE}.get_test_case_set_catalog", return_value=catalog)
            )
            stack.enter_context(
                patch(f"{_JOB_MODULE}.get_test_case_set_details", return_value=details)
            )
            for name, mock in self.patches.items():
                stack.enter_context(patch(f"{_AGENT_MODULE}.{name}", mock))
            ai = stack.enter_context(
                patch.object(self.service, "get_ai_response", AsyncMock(side_effect=answers))
            )
            await self.service.run(_make_context(), MagicMock(), MagicMock(), item_ids)
            await self.handle.end("failed" if self.handle.failed else "succeeded")
        return ai, self.store.get("j1", "u1")

    async def test_writes_the_descriptions_in_three_steps(self):
        _, job = await self._run(
            ["TCS1", "TCS2"], [AgentResult(result="Checks A."), AgentResult(result="Checks B.")]
        )

        assert [(step.name, step.status) for step in job.steps] == [
            ("Load test case sets", "succeeded"),
            ("AI requests", "succeeded"),
            ("Write to TestBench", "succeeded"),
        ]
        assert any(line.message.endswith("description received") for line in job.steps[1].lines)
        assert [line.message.split(": ", 1)[1] for line in job.steps[2].lines] == [
            "description written, lock released"
        ] * 2
        written = self.patches["patch_generated_description_for_test_structure_element"]
        assert {call.kwargs["description"] for call in written.await_args_list} == {
            "Checks A.",
            "Checks B.",
        }

    async def test_failed_ai_request_restores_the_previous_description(self):
        _, job = await self._run(
            ["TCS1", "TCS2"], [RuntimeError("kaputt"), AgentResult(result="Checks B.")]
        )

        restore = self.patches["patch_previous_description_for_test_structure_element"]
        assert restore.await_args.kwargs["previous_description"] == "old text"
        assert any("kaputt" in warning for warning in job.warnings)
        assert job.status == "running"  # run_agent marks it succeeded afterwards

    async def test_all_items_failing_fails_the_job(self):
        _, job = await self._run(["TCS1", "TCS2"], [RuntimeError("kaputt")] * 2)

        assert job.status == "failed"
        assert job.error == "None of the 2 items could be processed."

    async def test_run_with_none_items_is_noop(self):
        ai, _ = await self._run(None, [])
        ai.assert_not_awaited()

    async def test_run_with_empty_items_is_noop(self):
        ai, _ = await self._run([], [])
        ai.assert_not_awaited()

    async def test_http_error_from_catalog_is_handled(self):
        with (
            patch(f"{_AGENT_MODULE}.get_locked_spec_uids", return_value=set()),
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
        self.service = TestCaseSetDescriber()

    def test_contains_expected_keys(self):
        tcs = _make_tcs()

        with (
            patch(
                "testbench_ai_service.agents.test_case_set_describer.agent.test_case_set_as_str",
                return_value="steps",
            ),
            patch(
                "testbench_ai_service.agents.test_case_set_describer.agent.parameter_combinations_as_str",
                return_value="| col | val |",
            ),
        ):
            data = self.service._build_agent_data(tcs)

        assert "test_case_set" in data
        assert "parameter_combinations" in data
        assert "test_case_set_obj" in data
        assert data["test_case_set_obj"] is tcs


class TestGetAiResponse:
    @pytest.fixture(autouse=True)
    def setup(self):
        self.service = TestCaseSetDescriber()
        # A variant with a single prompt; the prompt itself is mocked per test.
        with patch.object(TestCaseSetDescriber, "prompt_chain", return_value=[None]):
            yield

    async def test_wraps_llm_output_in_use_case_result(self):
        llm_client = MagicMock()
        llm_client.query_llm = AsyncMock(return_value="Generated description")
        llm_config = LLMConfig(provider=LLMProvider.OPENAI, model="gpt-4o")
        prompt_config = PromptConfig(file="prompts/test.yaml")

        with patch("testbench_ai_service.agents.base.build_prompt") as mock_build:
            mock_prompt = MagicMock()
            mock_prompt.model_name = "gpt-4o"
            mock_prompt.messages = []
            mock_build.return_value = mock_prompt

            result = await self.service.get_ai_response(llm_client, llm_config, prompt_config)

        assert isinstance(result, AgentResult)
        assert result.result == "Generated description"

    async def test_falls_back_to_prompt_model_when_config_model_is_none(self):
        llm_client = MagicMock()
        llm_client.query_llm = AsyncMock(return_value="desc")
        llm_config = LLMConfig(provider=LLMProvider.OPENAI, model=None)
        prompt_config = PromptConfig(file="prompts/test.yaml")

        with patch("testbench_ai_service.agents.base.build_prompt") as mock_build:
            mock_prompt = MagicMock()
            mock_prompt.model_name = "fallback-model"
            mock_prompt.messages = []
            mock_build.return_value = mock_prompt

            await self.service.get_ai_response(llm_client, llm_config, prompt_config)

        call_kwargs = llm_client.query_llm.call_args
        used_model = call_kwargs.kwargs.get("model") or call_kwargs.args[0]
        assert used_model == "fallback-model"


def test_accepts_the_rm_service_args_for_requirement_texts():
    """Only read_requirement of the variant with context uses them (ADR 0006)."""
    from testbench_ai_service.utils.rm_service import RmServiceArgs  # noqa: PLC0415

    assert TestCaseSetDescriber.ARGS_CLASS is RmServiceArgs
