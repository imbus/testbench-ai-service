"""The agent definition owns the endpoint and the class (ADR 0004)."""

import re
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from testbench_ai_service.agents.routes import get_agent_routers, trigger_agent_execution
from testbench_ai_service.config import PROMPTS_DIR, AppConfig, project_endpoints
from testbench_ai_service.utils.config import get_agent_config

REVIEWER_CLASS = "testbench_ai_service.agents.test_case_set_reviewer.agent.TestCaseSetReviewer"


@pytest.fixture
def prompts_dir(tmp_path: Path) -> Path:
    target = tmp_path / "prompts"
    shutil.copytree(PROMPTS_DIR, target)
    return target


def _set(path: Path, key: str, value: str) -> None:
    text = path.read_text(encoding="utf-8")
    path.write_text(re.sub(rf"^{key}:.*$", f'{key}: "{value}"', text, flags=re.M), "utf-8")


def _fork(prompts_dir: Path, lang: str = "de", name: str = "test_case_set_reviewer__car") -> Path:
    target = prompts_dir / lang / name
    shutil.copytree(prompts_dir / lang / "test_case_set_reviewer", target)
    return target / "agent.yaml"


def _config(prompts_dir: Path, **kwargs) -> AppConfig:
    with patch("testbench_ai_service.config.validate_tb_server_url"):
        return AppConfig(prompts_dir=prompts_dir, **kwargs)


def _car(agent_file: str = "de/test_case_set_reviewer__car/agent.yaml", **override) -> dict:
    return {"Car": {"agents": {"test_case_set_reviewer": {"agent_file": agent_file, **override}}}}


class TestLanguages:
    def test_languages_that_disagree_on_the_endpoint_stop_startup(self, prompts_dir):
        _set(prompts_dir / "en/test_case_set_reviewer/agent.yaml", "endpoint_path", "/other")

        with pytest.raises(ValidationError, match="differs between the languages"):
            _config(prompts_dir)

    def test_languages_that_disagree_on_the_class_stop_startup(self, prompts_dir):
        _set(prompts_dir / "en/test_case_set_reviewer/agent.yaml", "class_path", "x.Y")

        with pytest.raises(ValidationError, match="class_path"):
            _config(prompts_dir)

    def test_a_definition_without_endpoint_is_refused(self, prompts_dir):
        path = prompts_dir / "de/test_case_set_reviewer/agent.yaml"
        text = re.sub(r"^endpoint_path:.*\n", "", path.read_text(encoding="utf-8"), flags=re.M)
        path.write_text(text, encoding="utf-8")

        with pytest.raises(ValidationError) as excinfo:
            _config(prompts_dir)

        assert excinfo.value.errors()[0]["loc"] == (
            "agents",
            "test_case_set_reviewer",
            "agent_file",
        )


class TestEndpoints:
    def test_two_agents_on_one_endpoint_stop_startup(self, prompts_dir):
        for lang in ("de", "en"):
            _set(
                prompts_dir / lang / "defect_explainer/agent.yaml",
                "endpoint_path",
                "/test-case-set-reviews",
            )

        with pytest.raises(ValidationError, match="is used by both"):
            _config(prompts_dir)

    def test_a_fork_that_keeps_the_endpoint_gets_no_route(self, prompts_dir):
        _fork(prompts_dir)
        config = _config(prompts_dir, projects=_car())

        assert project_endpoints(config, "Car") == {}
        paths = [r.path for router in get_agent_routers(config) for r in router.routes]
        assert paths.count("/test-case-set-reviews") == 1

    def test_a_fork_with_its_own_endpoint_gets_a_route(self, prompts_dir):
        _set(_fork(prompts_dir), "endpoint_path", "/car-reviews")
        config = _config(prompts_dir, projects=_car())

        assert project_endpoints(config, "Car") == {"test_case_set_reviewer": "/car-reviews"}
        paths = {r.path for router in get_agent_routers(config) for r in router.routes}
        assert {"/test-case-set-reviews", "/car-reviews"} <= paths

    def test_a_disabled_fork_gets_no_route(self, prompts_dir):
        _set(_fork(prompts_dir), "endpoint_path", "/car-reviews")
        config = _config(prompts_dir, projects=_car(enabled=False))

        assert project_endpoints(config, "Car") == {}

    def test_a_fork_on_another_agents_endpoint_stops_startup(self, prompts_dir):
        _set(_fork(prompts_dir), "endpoint_path", "/defect-explanations")

        with pytest.raises(ValidationError, match="is used by both"):
            _config(prompts_dir, projects=_car())

    async def test_a_forks_endpoint_answers_404_to_another_project(self):
        context = SimpleNamespace(project_name="Other")
        with (
            patch(
                "testbench_ai_service.agents.routes.build_execution_context",
                return_value=context,
            ),
            pytest.raises(HTTPException) as excinfo,
        ):
            await trigger_agent_execution(
                agent_key="test_case_set_reviewer",
                trigger_request=MagicMock(),
                background_tasks=MagicMock(),
                conn=MagicMock(),
                llm_factory=MagicMock(),
                app_config=MagicMock(),
                auth_info=MagicMock(),
                registry=MagicMock(),
                usage_store=MagicMock(),
                job_store=MagicMock(),
                root_claims=MagicMock(),
                only_project="Car",
            )

        assert excinfo.value.status_code == 404


class TestForkClass:
    def test_a_fork_with_its_own_class_runs_it_for_its_project(self, prompts_dir):
        own = "testbench_ai_service.agents.test_case_set_describer.agent.TestCaseSetDescriber"
        fork = _fork(prompts_dir)
        _set(fork, "class_path", own)
        # The describer's agent data has no test_case_set_description; keep the templates valid.
        describer = prompts_dir / "de/test_case_set_describer"
        shutil.rmtree(fork.parent)
        shutil.copytree(describer, fork.parent)
        _set(fork, "endpoint_path", "/test-case-set-reviews")

        config = _config(prompts_dir, projects=_car())

        assert get_agent_config("test_case_set_reviewer", config, "Car").class_path == own
        assert get_agent_config("test_case_set_reviewer", config).class_path == REVIEWER_CLASS

    def test_a_fork_class_that_cannot_be_imported_stops_startup(self, prompts_dir):
        _set(_fork(prompts_dir), "class_path", "no.such.Agent")

        with pytest.raises(ValidationError) as excinfo:
            _config(prompts_dir, projects=_car())

        assert excinfo.value.errors()[0]["loc"][:4] == (
            "projects",
            "Car",
            "agents",
            "test_case_set_reviewer",
        )
