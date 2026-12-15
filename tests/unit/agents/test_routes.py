import asyncio
import json as _json
import re
import tempfile
import zipfile
from types import SimpleNamespace
from typing import TypedDict
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import requests
from fastapi import HTTPException
from fastapi.testclient import TestClient
from testbench2robotframework.json_reader import TestBenchJsonReader

from testbench_ai_service.agents.routes import (
    _tracked_run_agent,
    validate_template_and_agent_vars,
)
from testbench_ai_service.agents.test_case_set_reviewer.agent import TestCaseSetReviewer
from testbench_ai_service.auth import AuthInfo, AuthType, validate_auth_token
from testbench_ai_service.config import AppConfig
from testbench_ai_service.dependencies import get_app_config, get_llm_factory, get_tb_connection
from testbench_ai_service.jobs.claims import RootClaims
from testbench_ai_service.jobs.store import JobStore
from testbench_ai_service.log import logger
from testbench_ai_service.main import create_app
from testbench_ai_service.models.agent import (
    ExecutionContext,
    PrecheckResult,
    TriggerAgentRequest,
)
from testbench_ai_service.models.config import ProjectAgentConfig, ProjectConfig
from testbench_ai_service.models.testbench import ProjectMember, ProjectRole
from tests.unit.helpers.data import get_test_data_path


def _make_auth_info():
    return AuthInfo(
        auth_type=AuthType.SESSION_TOKEN, token="test-token", user_key="1", conn=MagicMock()
    )


def _make_app_config():
    with patch("testbench_ai_service.config.validate_tb_server_url"):
        return AppConfig(tb_server_url="https://localhost:9443/api/")


class TestTriggerTestCaseSetReviews:
    mock_tb_connection: MagicMock
    """HTTP-level tests for POST /test-case-set-reviews."""

    @pytest.fixture(autouse=True, scope="class")
    def class_setup(self, request, tmp_path_factory):
        # Class-scoped, so the per-test usage-file patch is not active yet.
        app_config = _make_app_config()
        app_config.usage_file = tmp_path_factory.mktemp("usage") / "usage.sqlite"
        with patch("testbench_ai_service.main.LLMFactory") as mock_factory_cls:
            mock_factory = MagicMock()
            mock_factory.init_clients = MagicMock()
            mock_factory.close_clients = AsyncMock()
            mock_factory_cls.return_value = mock_factory
            app = create_app(app_config)
        client = TestClient(app)
        client.__enter__()

        mock_tb_connection = MagicMock()
        mock_tb_connection.server_url = app_config.tb_server_url
        mock_llm_factory = MagicMock()

        app.dependency_overrides[validate_auth_token] = _make_auth_info
        app.dependency_overrides[get_tb_connection] = lambda: mock_tb_connection
        app.dependency_overrides[get_llm_factory] = lambda: mock_llm_factory

        request.cls.app_config = app_config
        request.cls.app = app
        request.cls.client = client
        request.cls.mock_tb_connection = mock_tb_connection
        request.cls.mock_llm_factory = mock_llm_factory

        yield

        app.dependency_overrides.clear()
        client.__exit__(None, None, None)

    @pytest.fixture(autouse=True)
    def method_setup(self):
        self.mock_tb_connection.session.get.side_effect = self._tb_session_get_side_effect
        self.mock_tb_connection.session.post.side_effect = self._tb_session_post_side_effect
        self.mock_tb_connection.get_project_key_new_play.side_effect = (
            self._tb_get_project_key_side_effect
        )
        self.mock_tb_connection.get_tov_key_new_play.side_effect = self._tb_get_tov_key_side_effect
        self.mock_tb_connection.get_cycle_key_new_play.side_effect = (
            self._tb_get_cycle_key_side_effect
        )

        self.user_key = "1"
        self.project_key = "1"
        self.tov_key = "2"
        self.cycle_key = "3"
        self.project_name = "Car Configurator"

        self.mock_tb_connection.get_project.return_value = {"name": self.project_name}
        # The CLI reporter exposes the server version as a list[int], e.g. [4, 2, 1].
        self.mock_tb_connection.server_version = [4, 2, 0]

        reviewer_patcher = patch(
            "testbench_ai_service.agents.test_case_set_reviewer.agent.TestCaseSetReviewer"
        )
        self.mock_reviewer_class = reviewer_patcher.start()
        self.mock_reviewer = AsyncMock()
        self.mock_reviewer.ALLOWED_ROLES = TestCaseSetReviewer.ALLOWED_ROLES
        # The route validates the prompt's ``agent.*`` variables against this class.
        self.mock_reviewer.AGENT_DATA_CLASS = TestCaseSetReviewer.AGENT_DATA_CLASS
        self.mock_reviewer.precheck.return_value = PrecheckResult(passed=True)
        self.mock_reviewer.ONE_RUN_PER_ROOT = False
        self.app.state.root_claims = RootClaims()
        self.mock_reviewer_class.__name__ = "TestCaseSetReviewer"
        self.mock_reviewer_class.return_value = self.mock_reviewer

        self.valid_request = TriggerAgentRequest(
            project_key=self.project_key,
            tov_key=self.tov_key,
            cycle_key=self.cycle_key,
            root_uid="iTB-TT-4091",
            language="de",
        )

        self.global_roles: list = []
        self.project_roles: list = [ProjectRole.TestDesigner]

        with tempfile.TemporaryDirectory() as report_dir:
            report_zip = zipfile.ZipFile(get_test_data_path("cycle_report.zip"))
            report_zip.extractall(report_dir)
            reader = TestBenchJsonReader(report_dir)
            tcs_catalog = reader.get_test_case_set_catalog()
            self.test_case_sets = list(tcs_catalog.values())

        yield

        reviewer_patcher.stop()

    # ── Happy path ────────────────────────────────────────────────────────────

    def test_valid_request_returns_202_accepted(self):
        payload = self.valid_request.model_dump()
        with (
            patch("fastapi.BackgroundTasks.add_task") as mock_add_task,
            patch("testbench_ai_service.agents.routes.validate_template_and_agent_vars"),
        ):
            response = self.client.post("/test-case-set-reviews", json=payload)

        assert response.status_code == 202
        body = response.json()
        assert body["status"] == "accepted"
        assert body["warnings"] == []
        assert re.fullmatch(r"[0-9a-f]{32}", body["job_id"])
        mock_add_task.assert_called_once()
        call_kwargs = mock_add_task.call_args.kwargs
        assert call_kwargs["agent"] is self.mock_reviewer
        assert call_kwargs["conn"] is self.mock_tb_connection
        assert call_kwargs["llm_factory"] is self.mock_llm_factory
        assert isinstance(call_kwargs["context"], ExecutionContext)

    def test_trigger_creates_running_job_for_caller(self):
        with (
            patch("fastapi.BackgroundTasks.add_task"),
            patch("testbench_ai_service.agents.routes.validate_template_and_agent_vars"),
        ):
            response = self.client.post(
                "/test-case-set-reviews", json=self.valid_request.model_dump()
            )

        job = self.app.state.job_store.get(response.json()["job_id"], "1")
        assert job is not None
        assert job.status in ("running", "succeeded")
        assert job.agent_key == "test_case_set_reviewer"
        assert job.root_uid == "iTB-TT-4091"

    def test_the_job_starts_with_what_the_precheck_logged(self):
        async def precheck(context, conn):
            logger.info("Found 3 test case sets")
            return PrecheckResult(passed=True, items=["iTB-TC-1"])

        self.mock_reviewer.precheck.side_effect = precheck
        with (
            patch("fastapi.BackgroundTasks.add_task") as mock_add_task,
            patch("testbench_ai_service.agents.routes.validate_template_and_agent_vars"),
        ):
            response = self.client.post(
                "/test-case-set-reviews", json=self.valid_request.model_dump()
            )

        (step,) = self.app.state.job_store.get(response.json()["job_id"], "1").steps
        messages = [line.message for line in step.lines]
        assert (step.name, step.status) == ("Precheck", "succeeded")
        assert "Found 3 test case sets" in messages
        assert messages[-1].startswith("Precheck passed in ")
        assert messages[-1].endswith(" s: 1 items to process, 0 warnings")
        assert mock_add_task.call_args.kwargs["precheck_steps"][0]["name"] == "Precheck"

    def test_failed_precheck_creates_no_job(self):
        self.mock_reviewer.precheck.return_value = PrecheckResult(passed=False, warnings=["no"])
        before = len(self.app.state.job_store.list_for_user("1"))

        with patch("testbench_ai_service.agents.routes.validate_template_and_agent_vars"):
            response = self.client.post(
                "/test-case-set-reviews", json=self.valid_request.model_dump()
            )

        assert response.status_code == 409
        assert len(self.app.state.job_store.list_for_user("1")) == before

    def test_trigger_still_202_when_job_store_unwritable(self, tmp_path):
        blocker = tmp_path / "file"
        blocker.write_text("x")
        original = self.app.state.job_store
        self.app.state.job_store = JobStore(blocker / "x.sqlite")
        try:
            with (
                patch("fastapi.BackgroundTasks.add_task"),
                patch("testbench_ai_service.agents.routes.validate_template_and_agent_vars"),
            ):
                response = self.client.post(
                    "/test-case-set-reviews", json=self.valid_request.model_dump()
                )
        finally:
            self.app.state.job_store = original

        assert response.status_code == 202
        assert response.json()["job_id"]

    def test_logs_precheck_completion_and_duration(self):
        with (
            patch("testbench_ai_service.agents.routes.logger") as mock_logger,
            patch("testbench_ai_service.agents.routes.validate_template_and_agent_vars"),
        ):
            self.client.post("/test-case-set-reviews", json=self.valid_request.model_dump())

        log_messages = [call.args[0] for call in mock_logger.debug.call_args_list]
        assert any("Precheck completed for agent" in message for message in log_messages)

    # ── One run per root ──────────────────────────────────────────────────────

    def _post_twice(self, second_request=None):
        second = second_request or self.valid_request
        with (
            patch("fastapi.BackgroundTasks.add_task") as mock_add_task,
            patch("testbench_ai_service.agents.routes.validate_template_and_agent_vars"),
        ):
            first = self.client.post("/test-case-set-reviews", json=self.valid_request.model_dump())
            again = self.client.post("/test-case-set-reviews", json=second.model_dump())
        return first, again, mock_add_task

    def test_a_second_start_on_a_busy_root_is_refused(self):
        self.mock_reviewer.ONE_RUN_PER_ROOT = True
        jobs_before = len(self.app.state.job_store.list_for_user("1"))

        first, again, mock_add_task = self._post_twice()

        assert first.status_code == 202
        assert again.status_code == 409
        assert again.json()["detail"] == (
            "Der KI-Agent läuft bereits auf diesem Element. "
            "Warten Sie, bis er fertig ist, und starten Sie ihn dann erneut."
        )
        assert mock_add_task.call_count == 1
        assert self.mock_reviewer.precheck.await_count == 1
        assert len(self.app.state.job_store.list_for_user("1")) == jobs_before + 1

    def test_an_agent_without_the_flag_may_run_twice_on_a_root(self):
        first, again, mock_add_task = self._post_twice()

        assert (first.status_code, again.status_code) == (202, 202)
        assert mock_add_task.call_count == 2

    def test_another_root_is_not_blocked(self):
        self.mock_reviewer.ONE_RUN_PER_ROOT = True
        other = self.valid_request.model_copy(update={"root_uid": "iTB-TT-1"})

        first, again, _ = self._post_twice(other)

        assert (first.status_code, again.status_code) == (202, 202)

    def test_a_failed_precheck_frees_the_root(self):
        self.mock_reviewer.ONE_RUN_PER_ROOT = True
        self.mock_reviewer.precheck.return_value = PrecheckResult(passed=False, warnings=["no"])

        first, again, _ = self._post_twice()

        assert (first.status_code, again.status_code) == (409, 409)
        assert self.mock_reviewer.precheck.await_count == 2
        assert self.app.state.root_claims.held() == set()

    def test_the_scheduled_run_holds_the_root_until_it_ends(self):
        self.mock_reviewer.ONE_RUN_PER_ROOT = True
        with (
            patch("fastapi.BackgroundTasks.add_task") as mock_add_task,
            patch("testbench_ai_service.agents.routes.validate_template_and_agent_vars"),
        ):
            self.client.post("/test-case-set-reviews", json=self.valid_request.model_dump())
        held = {("test_case_set_reviewer", self.project_key, "iTB-TT-4091")}
        assert self.app.state.root_claims.held() == held

        func, registry, claim = mock_add_task.call_args.args
        assert func is _tracked_run_agent
        with (
            patch(
                "testbench_ai_service.agents.routes.run_agent",
                AsyncMock(side_effect=RuntimeError("boom")),
            ),
            pytest.raises(RuntimeError),
        ):
            asyncio.run(func(registry, claim, **mock_add_task.call_args.kwargs))

        assert self.app.state.root_claims.held() == set()

    # ── Payload validation ────────────────────────────────────────────────────

    def test_empty_payload_returns_422(self):
        assert self.client.post("/test-case-set-reviews", json={}).status_code == 422

    def test_missing_required_field_returns_422(self):
        payload = {"tov_key": "V1.0", "root_uid": "UID"}
        assert self.client.post("/test-case-set-reviews", json=payload).status_code == 422

    def test_wrong_field_type_returns_422(self):
        payload = {"project_key": True, "tov_key": "V1.0", "root_uid": "UID"}
        assert self.client.post("/test-case-set-reviews", json=payload).status_code == 422

    # ── Authentication ────────────────────────────────────────────────────────

    def test_missing_auth_token_returns_401(self):
        self.app.dependency_overrides.pop(validate_auth_token, None)
        try:
            response = self.client.post(
                "/test-case-set-reviews", json={"project_key": "P", "tov_key": "T", "root_uid": "R"}
            )
            assert response.status_code == 401
        finally:
            self.app.dependency_overrides[validate_auth_token] = _make_auth_info

    def test_invalid_auth_token_returns_401(self):
        self.app.dependency_overrides.pop(validate_auth_token, None)
        try:
            with patch("testbench_ai_service.auth._validate_token") as mock_validate:
                mock_validate.side_effect = HTTPException(
                    status_code=401, detail="Invalid authorization token"
                )
                response = self.client.post(
                    "/test-case-set-reviews",
                    json={"project_key": "P", "tov_key": "T", "root_uid": "R"},
                    headers={"Authorization": "INVALID"},
                )
            assert response.status_code == 401
        finally:
            self.app.dependency_overrides[validate_auth_token] = _make_auth_info

    # ── Feature flags ─────────────────────────────────────────────────────────

    def test_globally_disabled_feature_returns_404(self):
        config = self.app_config.model_copy(deep=True)
        config.agents["test_case_set_reviewer"].enabled = False
        self.app.dependency_overrides[get_app_config] = lambda: config
        try:
            response = self.client.post(
                "/test-case-set-reviews", json=self.valid_request.model_dump()
            )
            assert response.status_code == 404
        finally:
            self.app.dependency_overrides.pop(get_app_config, None)

    def test_per_project_disabled_feature_returns_404(self):
        config = self.app_config.model_copy(deep=True)
        config.projects[self.project_name] = ProjectConfig(
            agents={"test_case_set_reviewer": ProjectAgentConfig(enabled=False)}
        )
        self.app.dependency_overrides[get_app_config] = lambda: config
        try:
            response = self.client.post(
                "/test-case-set-reviews", json=self.valid_request.model_dump()
            )
            assert response.status_code == 404
        finally:
            self.app.dependency_overrides.pop(get_app_config, None)

    # ── Authorisation ─────────────────────────────────────────────────────────

    def test_insufficient_role_fails_returns_403(self):
        self.project_roles = []
        response = self.client.post("/test-case-set-reviews", json=self.valid_request.model_dump())
        assert response.status_code == 403

    def test_read_only_role_fails_and_returns_403(self):
        self.project_roles = [ProjectRole.ReadOnlyDesigner]
        response = self.client.post("/test-case-set-reviews", json=self.valid_request.model_dump())
        assert response.status_code == 403

    def test_unsupported_testbench_version_returns_409(self):
        """The version check is part of the agent's precheck, so it surfaces as a conflict."""
        self.mock_tb_connection.server_version = [4, 0, 3]
        self.mock_reviewer.precheck = TestCaseSetReviewer().precheck

        response = self.client.post("/test-case-set-reviews", json=self.valid_request.model_dump())

        assert response.status_code == 409
        assert response.json()["detail"] == (
            "Die Vorabprüfung ist fehlgeschlagen:\n"
            "Ihre aktuelle TestBench-Version 4.0.3 wird nicht unterstützt. "
            "Für den KI-Agenten ist Version 4.1 erforderlich."
        )

    def test_double_digit_minor_version_is_supported(self):
        self.mock_tb_connection.server_version = [4, 10, 0]

        with patch("fastapi.BackgroundTasks.add_task"):
            response = self.client.post(
                "/test-case-set-reviews", json=self.valid_request.model_dump()
            )

        assert response.status_code == 202

    def test_precheck_lock_lookup_http_403_returns_403(self):
        self.mock_reviewer.precheck = AsyncMock(
            side_effect=HTTPException(status_code=403, detail="Forbidden")
        )
        response = self.client.post("/test-case-set-reviews", json=self.valid_request.model_dump())
        assert response.status_code == 403

    def _post_with_precheck_error(self, error: Exception):
        """Drive the request as far as ``precheck``, which then fails with *error*.

        ``validate_template_and_agent_vars`` runs against the mocked agent class and is
        stubbed out here; it is unrelated to the transport error handling under test.
        """
        self.mock_reviewer.precheck = AsyncMock(side_effect=error)
        with patch("testbench_ai_service.agents.routes.validate_template_and_agent_vars"):
            return self.client.post("/test-case-set-reviews", json=self.valid_request.model_dump())

    def test_precheck_connection_error_returns_502(self):
        response = self._post_with_precheck_error(
            requests.exceptions.ConnectionError("Connection refused")
        )
        assert response.status_code == 502

    def test_precheck_read_timeout_returns_502(self):
        """A stalled TestBench read must not escape as an unhandled 500."""
        response = self._post_with_precheck_error(
            requests.exceptions.ReadTimeout("Read timed out.")
        )
        assert response.status_code == 502

    # ── Side-effect helpers ───────────────────────────────────────────────────

    def _tb_session_get_side_effect(self, url: str):
        base = self.mock_tb_connection.server_url
        if url == f"{base}2/login/session":
            r = MagicMock()
            r.json.return_value = {"userKey": self.user_key}
            return r
        if url == f"{base}2/users/self/globalRoles":
            r = MagicMock()
            r.json.return_value = self.global_roles
            return r
        if url == f"{base}2/users/self/projectRoles":
            r = MagicMock()
            r.json.return_value = [
                ProjectMember(
                    userKey=self.user_key,
                    userLogin="",
                    userName="",
                    projectKey=self.project_key,
                    projectName=self.project_name,
                    roles=self.project_roles,
                ).model_dump()
            ]
            return r
        return None

    def _tb_get_project_key_side_effect(self, project_name: str):
        return self.project_key if project_name == self.valid_request.project_name else None

    def _tb_get_tov_key_side_effect(self, project_key: str, tov_name: str):
        if project_key == self.project_key and tov_name == self.valid_request.tov_name:
            return self.tov_key
        return None

    def _tb_get_cycle_key_side_effect(self, project_key: str, tov_key: str, cycle_name: str):
        if (
            project_key == self.project_key
            and tov_key == self.tov_key
            and cycle_name == self.valid_request.cycle_name
        ):
            return self.cycle_key
        return None

    def _tb_session_post_side_effect(self, url: str, json: dict):
        base = self.mock_tb_connection.server_url
        structure_url = f"{base}2/projects/{self.project_key}/cycles/{self.cycle_key}/structure"
        if url == structure_url and json["treeRootUID"] == self.valid_request.root_uid:
            with (
                zipfile.ZipFile(get_test_data_path("cycle_report.zip"), "r") as zf,
                zf.open("cycle_structure.json") as f,
            ):
                structure = _json.load(f)
            r = MagicMock()
            r.json.return_value = structure
            return r
        return None


class _NoData(TypedDict, total=False):
    pass


class _StepData(TypedDict, total=False):
    requirement: str


class TestValidateStepChain:
    @staticmethod
    def _prompt(tmp_path, second_text):
        path = tmp_path / "prompt.yaml"
        path.write_text(
            f"""name: "x"
endpoint_path: "/x"
class_path: "testbench_ai_service.agents.test_case_set_reviewer.agent.TestCaseSetReviewer"
default_model: "m"
default_variant: "A"
variants:
  - name: "A"
    steps:
      - name: "aspects"
        messages:
          - role: "user"
            text: "{{{{ agent.requirement }}}}"
      - name: "gaps"
        messages:
          - role: "user"
            text: "{second_text}"
""",
            encoding="utf-8",
        )
        return path

    def _context(self, prompt_file):
        return SimpleNamespace(prompt_config=SimpleNamespace(file=prompt_file, variant=None))

    def test_a_chain_reading_declared_variables_and_earlier_steps_passes(self, tmp_path):
        prompt_file = self._prompt(tmp_path, "{{ steps.aspects }}")
        agent = SimpleNamespace(AGENT_DATA_CLASS=_StepData)

        validate_template_and_agent_vars(self._context(prompt_file), agent)

    def test_every_step_is_checked_against_the_agent_data(self, tmp_path):
        prompt_file = self._prompt(tmp_path, "{{ steps.aspects }}")
        agent = SimpleNamespace(AGENT_DATA_CLASS=_NoData)

        with pytest.raises(HTTPException) as caught:
            validate_template_and_agent_vars(self._context(prompt_file), agent)

        assert caught.value.status_code == 422
        assert "agent.requirement" in caught.value.detail

    def test_a_step_reading_a_later_step_is_a_422(self, tmp_path):
        prompt_file = self._prompt(tmp_path, "{{ steps.final }}")
        agent = SimpleNamespace(AGENT_DATA_CLASS=_StepData)

        with pytest.raises(HTTPException) as caught:
            validate_template_and_agent_vars(self._context(prompt_file), agent)

        assert caught.value.status_code == 422
        assert "steps.final" in caught.value.detail
