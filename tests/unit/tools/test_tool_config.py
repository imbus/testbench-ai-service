"""The operator allows tools and MCP servers per agent; the config checks them (ADR 0006)."""

import shutil
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml
from pydantic import ValidationError

from testbench_ai_service.config import AppConfig
from testbench_ai_service.models.config import (
    DEFAULT_MAX_REQUESTS,
    McpServerConfig,
    ProjectMcpServerConfig,
    merge_mcp_server,
)
from testbench_ai_service.models.prompt import PromptDefinition, check_step_tools
from testbench_ai_service.utils.config import get_agent_config, get_tool_settings

PROMPTS_DIR = Path(__file__).parents[3] / "testbench_ai_service" / "prompts"
REVIEWER = "test_case_set_reviewer"
JIRA = {"url": "https://mcp.example/jira", "allowed_tools": ["get_issue"]}


def _config(**kwargs) -> AppConfig:
    with patch("testbench_ai_service.config.validate_tb_server_url"):
        return AppConfig(tb_server_url="https://localhost:9443/api/", **kwargs)


class TestAllowedTools:
    def test_an_agent_allows_nothing_by_default(self):
        settings = get_tool_settings(REVIEWER, _config())

        assert settings.allowed == frozenset()
        assert settings.max_requests == DEFAULT_MAX_REQUESTS

    def test_the_agent_block_allows_tools_and_servers(self):
        config = _config(
            agents={REVIEWER: {"tools": ["read_requirement"], "mcp_servers": ["jira"]}},
            mcp_servers={"jira": JIRA},
        )

        settings = get_tool_settings(REVIEWER, config)

        assert settings.allowed == {"read_requirement", "jira"}
        assert settings.mcp_servers["jira"].allowed_tools == ["get_issue"]

    def test_a_project_list_replaces_the_global_one(self):
        config = _config(
            agents={REVIEWER: {"tools": ["read_requirement", "read_test_theme"]}},
            projects={"P": {"agents": {REVIEWER: {"tools": ["read_test_case_set"]}}}},
        )

        assert get_tool_settings(REVIEWER, config, "P").tools == ["read_test_case_set"]
        assert get_tool_settings(REVIEWER, config, "Q").tools == [
            "read_requirement",
            "read_test_theme",
        ]

    def test_a_project_overrides_the_limits(self):
        config = _config(
            agents={REVIEWER: {"max_requests": 4}},
            projects={"P": {"agents": {REVIEWER: {"max_tool_calls": 3}}}},
        )

        agent = get_agent_config(REVIEWER, config, "P")

        assert (agent.max_requests, agent.max_tool_calls) == (4, 3)

    def test_a_project_overrides_server_fields(self):
        config = _config(
            agents={REVIEWER: {"mcp_servers": ["jira"]}},
            mcp_servers={"jira": JIRA},
            projects={"P": {"mcp_servers": {"jira": {"url": "https://mcp.example/jira-p"}}}},
        )

        server = get_tool_settings(REVIEWER, config, "P").mcp_servers["jira"]

        assert server.url == "https://mcp.example/jira-p"
        assert server.allowed_tools == ["get_issue"]

    def test_a_project_may_define_and_allow_its_own_server(self):
        config = _config(
            projects={
                "P": {
                    "mcp_servers": {"wiki": {"url": "https://mcp.example/wiki"}},
                    "agents": {REVIEWER: {"mcp_servers": ["wiki"]}},
                }
            },
        )

        assert set(get_tool_settings(REVIEWER, config, "P").mcp_servers) == {"wiki"}


class TestRefused:
    def test_an_unknown_tool(self):
        with pytest.raises(ValidationError, match="Unknown tools: read_everything"):
            _config(agents={REVIEWER: {"tools": ["read_everything"]}})

    def test_a_server_that_is_not_configured(self):
        with pytest.raises(ValidationError, match="No MCP server is configured as jira"):
            _config(agents={REVIEWER: {"mcp_servers": ["jira"]}})

    def test_a_project_server_without_a_url(self):
        with pytest.raises(ValidationError, match="needs a 'url'"):
            _config(projects={"P": {"mcp_servers": {"wiki": {"allowed_tools": ["x"]}}}})

    def test_a_server_of_another_project(self):
        with pytest.raises(ValidationError, match="No MCP server is configured as wiki"):
            _config(
                projects={
                    "P": {"mcp_servers": {"wiki": {"url": "https://mcp.example/wiki"}}},
                    "Q": {"agents": {REVIEWER: {"mcp_servers": ["wiki"]}}},
                }
            )

    @pytest.mark.parametrize("url", ["server.py", "file:///srv/mcp", "npx mcp-server", "https://"])
    def test_anything_but_an_http_url(self, url):
        """A path or command would make the MCP client start a process (ADR 0006)."""
        with pytest.raises(ValidationError, match="not an http"):
            McpServerConfig(url=url)
        with pytest.raises(ValidationError, match="not an http"):
            ProjectMcpServerConfig(url=url)

    @pytest.mark.parametrize("name", ["Jira", "my-jira", "1jira", "read_requirement"])
    def test_a_server_name_unfit_for_tool_and_variable_names(self, name):
        with pytest.raises(ValidationError, match="MCP server name"):
            _config(mcp_servers={name: JIRA})


class TestMergeMcpServer:
    def test_project_fields_win(self):
        merged = merge_mcp_server(
            McpServerConfig(**JIRA), ProjectMcpServerConfig(allowed_tools=["search"], timeout=5)
        )

        assert (merged.url, merged.allowed_tools, merged.timeout) == (
            JIRA["url"],
            ["search"],
            5,
        )


class TestStepTools:
    def _definition(self, tools: list[str]) -> PromptDefinition:
        return PromptDefinition.model_validate(
            {
                "name": "A",
                "endpoint_path": "/a",
                "class_path": "x.Y",
                "default_model": "m",
                "default_variant": "v",
                "variants": [
                    {
                        "name": "v",
                        "steps": [{"name": "s", "tools": tools, "messages": [{"text": "hi"}]}],
                    }
                ],
            }
        )

    def test_known_names_pass(self):
        check_step_tools(
            self._definition(["read_requirement", "jira"]),
            frozenset({"read_requirement", "jira"}),
            "a.yaml",
        )

    def test_an_unknown_name_is_refused_with_step_and_variant(self):
        with pytest.raises(ValueError, match="step 's' of variant 'v' names unknown tools: jria"):
            check_step_tools(self._definition(["jria"]), frozenset({"jira"}), "a.yaml")

    def test_a_tool_named_twice_is_refused(self):
        with pytest.raises(ValidationError, match="names tools twice: jira"):
            self._definition(["jira", "jira"])

    def test_the_config_refuses_an_agent_definition_with_an_unknown_tool(self, tmp_path):
        for language in ("de", "en"):
            shutil.copytree(PROMPTS_DIR / language, tmp_path / language)
        reviewer = tmp_path / "de" / REVIEWER / "agent.yaml"
        data = yaml.safe_load(reviewer.read_text(encoding="utf-8"))
        data["variants"][-1]["steps"][0]["tools"] = ["read_requirment"]
        reviewer.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")

        with pytest.raises(ValidationError, match="unknown tools: read_requirment"):
            _config(prompts_dir=tmp_path)

    def test_the_built_in_definitions_name_only_known_tools(self):
        """The reviewer's variant with tools loads without any tool being allowed."""
        config = _config()

        assert config.agents[REVIEWER].enabled
