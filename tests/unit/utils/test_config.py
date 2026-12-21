import io
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

import pytest
from pydantic import BaseModel, ValidationError

import testbench_ai_service.utils.config as config_module
from testbench_ai_service.config import AppConfig
from testbench_ai_service.llm.base import AzureAuthMethod, LLMProvider
from testbench_ai_service.models.agent import PromptConfigRequest
from testbench_ai_service.models.config import (
    AgentConfig,
    LLMConfig,
    ProjectAgentConfig,
    ProjectConfig,
    PromptConfig,
)
from testbench_ai_service.models.language import LanguageOption
from testbench_ai_service.utils.config import (
    CONFIG_PREFIX,
    get_agent_config,
    get_language_from_config,
    get_llm_config,
    get_prompt_config,
    load_config_from_file,
    merge_dicts,
    merge_model_dicts,
    merge_prompt_configs,
)


class _SimpleModel(BaseModel):
    id: int
    name: str


class _UserModel(BaseModel):
    name: str
    age: int


def _write_toml(tmpdir: str, section: str, content: dict) -> Path:
    """Write a minimal TOML file with the given section header."""
    path = Path(tmpdir) / "config.toml"
    toml_str = f"[{section}]\n"
    toml_str += "\n".join(
        f"{k} = '{v}'" if isinstance(v, str) else f"{k} = {v}" for k, v in content.items()
    )
    path.write_text(toml_str)
    return path


class TestLoadConfigFromFile:
    """load_config_from_file reads a TOML file and creates an AppConfig."""

    def test_valid_file_produces_app_config(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = _write_toml(tmpdir, CONFIG_PREFIX, {"some_setting": "value"})
            result = load_config_from_file(path)

        assert isinstance(result, AppConfig)

    @patch("testbench_ai_service.utils.config.sys.exit")
    def test_missing_file_exits_with_code_1(self, mock_exit):
        with tempfile.TemporaryDirectory() as tmpdir:
            missing = Path(tmpdir) / "nonexistent.toml"
            with patch("pathlib.Path.open", side_effect=FileNotFoundError):
                load_config_from_file(missing)
        mock_exit.assert_called_once_with(1)

    @patch("testbench_ai_service.utils.config.sys.exit")
    def test_invalid_toml_syntax_exits_with_code_1(self, mock_exit):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "config.toml"
            path.write_text("[testbench-ai-service\ninvalid = ]")
            load_config_from_file(path)
        mock_exit.assert_called_once_with(1)

    @patch("testbench_ai_service.utils.config.sys.exit")
    def test_missing_config_section_exits_with_code_1(self, mock_exit):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "config.toml"
            path.write_text("[other_section]\nsome_setting = 'value'")
            load_config_from_file(path)
        mock_exit.assert_called_once_with(1)

    def test_missing_config_path_records_the_pyproject_fallback_as_loaded_from(self):
        """When config_path doesn't exist, load_config_from_file falls back to
        reading pyproject.toml. `loaded_from` must name the file that was
        actually parsed (pyproject.toml), not the originally requested,
        nonexistent path."""
        project_toml = Path(config_module.__file__).parent.parent / "pyproject.toml"
        fake_content = f"[tool.{CONFIG_PREFIX}]\nsome_setting = 'value'\n".encode()
        real_open = Path.open

        def fake_open(self, *args, **kwargs):
            if self == project_toml:
                return io.BytesIO(fake_content)
            return real_open(self, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmpdir:
            missing = Path(tmpdir) / "nonexistent.toml"
            with patch("pathlib.Path.open", fake_open):
                result = load_config_from_file(str(missing))

        assert isinstance(result, AppConfig)
        assert result.loaded_from == project_toml
        assert result.loaded_from != missing


class TestGetLLMConfig:
    """get_llm_config merges global LLM config with optional project/request overrides."""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.llm_config = MagicMock()
        self.llm_config.model_copy.return_value = self.llm_config
        self.llm_config.model_dump.return_value = {"key": "global_value"}

        self.config = MagicMock()
        self.config.llm_config = self.llm_config
        self.config.projects = {}

    def test_global_config_only(self):
        result = get_llm_config(self.config)
        self.llm_config.model_copy.assert_called_with(deep=True)
        assert result == self.llm_config

    def test_project_override_is_applied(self):
        project_llm_config = MagicMock()
        project_llm_config.model_dump.return_value = {"key": "project_value"}
        self.config.projects["proj1"] = MagicMock(llm_config=project_llm_config)

        result = get_llm_config(self.config, project_name="proj1")

        self.llm_config.model_copy.assert_has_calls(
            [call(deep=True), call(update={"key": "project_value"})]
        )
        assert result == self.llm_config

    def test_request_override_only(self):
        request_config = MagicMock()
        request_config.model_dump.return_value = {"key": "request_value"}

        result = get_llm_config(self.config, request_config=request_config)

        self.llm_config.model_copy.assert_has_calls(
            [call(deep=True), call(update={"key": "request_value"})]
        )
        assert result == self.llm_config

    def test_request_override_takes_precedence_over_project(self):
        project_llm_config = MagicMock()
        project_llm_config.model_dump.return_value = {"key": "project_value"}
        self.config.projects["proj1"] = MagicMock(llm_config=project_llm_config)

        request_config = MagicMock()
        request_config.model_dump.return_value = {"key": "request_value"}

        get_llm_config(self.config, "proj1", request_config=request_config)

        self.llm_config.model_copy.assert_has_calls(
            [
                call(deep=True),
                call(update={"key": "project_value"}),
                call(update={"key": "request_value"}),
            ]
        )

    def test_unknown_project_falls_back_to_global(self):
        result = get_llm_config(self.config, "unknown_project")
        assert result == self.llm_config


class TestGetLLMConfigEntraIdConsistency:
    """
    'model_copy(update=...)' skips validation, so 'entra_id' could otherwise escape
    its azure_openai-only guarantee through a project or request override.
    """

    def _app_config(self, llm_config: LLMConfig) -> MagicMock:
        """
        A stand-in for AppConfig: 'get_llm_config' only reads 'llm_config' and
        'projects', and a real AppConfig would drag in prompt template validation.
        """
        config = MagicMock()
        config.llm_config = llm_config
        config.projects = {}
        return config

    def _entra_global_config(self) -> MagicMock:
        return self._app_config(
            LLMConfig(
                provider=LLMProvider.AZURE_OPENAI,
                auth_method=AzureAuthMethod.ENTRA_ID,
                model="gpt-4o",
                azure_endpoint="https://example.openai.azure.com",
                api_version="2024-10-21",
            )
        )

    def test_project_override_to_a_non_azure_provider_raises(self):
        config = self._entra_global_config()
        config.projects = {
            "proj1": ProjectConfig(llm_config=LLMConfig(provider=LLMProvider.OPENAI))
        }

        with pytest.raises(ValueError, match="entra_id") as exc_info:
            get_llm_config(config, project_name="proj1")

        message = str(exc_info.value)
        assert "'azure_openai'" in message
        assert "uses provider 'openai'" in message

    def test_request_override_to_a_non_azure_provider_raises(self):
        config = self._entra_global_config()

        with pytest.raises(ValueError, match="entra_id"):
            get_llm_config(config, request_config=LLMConfig(provider=LLMProvider.ANTHROPIC))

    def test_azure_entra_config_still_merges(self):
        config = self._entra_global_config()
        config.projects = {"proj1": ProjectConfig(llm_config=LLMConfig(model="gpt-4o-mini"))}

        result = get_llm_config(config, project_name="proj1")

        assert result.provider == LLMProvider.AZURE_OPENAI
        assert result.auth_method == AzureAuthMethod.ENTRA_ID
        assert result.model == "gpt-4o-mini"

    def test_api_key_config_is_unaffected(self):
        config = self._app_config(LLMConfig(provider=LLMProvider.OPENAI, model="gpt-4o"))
        config.projects = {"proj1": ProjectConfig(llm_config=LLMConfig(model="gpt-4o-mini"))}

        result = get_llm_config(config, project_name="proj1")

        assert result.provider == LLMProvider.OPENAI
        assert result.auth_method == AzureAuthMethod.API_KEY


def _prompt_test_config(project_override=None):
    """A config of real models, without prompts_dir, so files resolve as written."""
    projects = {}
    if project_override is not None:
        projects["proj1"] = ProjectConfig(agents={"uc1": project_override})
    return SimpleNamespace(
        agents={"uc1": AgentConfig(enabled=True, agent_file=Path("uc1/agent.yaml"))},
        projects=projects,
        prompts_dir=None,
        language=LanguageOption.GERMAN,
    )


class TestGetPromptConfig:
    """get_prompt_config assembles the prompt of one run (ADR 0004)."""

    def test_global_only_uses_the_agent_definition_and_its_default_variant(self):
        result = get_prompt_config("uc1", _prompt_test_config())

        assert result == PromptConfig(file=Path("uc1/agent.yaml"))

    def test_a_project_fork_and_variant_are_used(self):
        override = ProjectAgentConfig(variant="Quick", agent_file=Path("de/uc1__p/agent.yaml"))

        result = get_prompt_config("uc1", _prompt_test_config(override), project_name="proj1")

        assert result.file == Path("de/uc1__p/agent.yaml")
        assert result.variant == "Quick"
        assert result.vars is None

    def test_a_project_without_a_fork_keeps_the_agents_file(self):
        override = ProjectAgentConfig(variant="Quick")

        result = get_prompt_config("uc1", _prompt_test_config(override), project_name="proj1")

        assert result.file == Path("uc1/agent.yaml")
        assert result.variant == "Quick"

    def test_the_request_wins_over_the_project(self):
        override = ProjectAgentConfig(variant="Quick")
        request = PromptConfigRequest(variant="Full", vars={"glossary": "ABS"})

        result = get_prompt_config(
            "uc1", _prompt_test_config(override), "proj1", request_config=request
        )

        assert result.variant == "Full"
        assert result.vars == {"glossary": "ABS"}

    def test_the_agents_config_is_not_mutated(self):
        config = _prompt_test_config(ProjectAgentConfig(agent_file=Path("de/uc1__p/agent.yaml")))

        get_prompt_config("uc1", config, project_name="proj1")

        assert config.agents["uc1"].agent_file == Path("uc1/agent.yaml")


class TestGetLanguageFromConfig:
    """get_language_from_config resolves the language at global or project level."""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.config = MagicMock()
        self.config.language = "en"
        self.config.projects = {}

    def test_global_language_returned_without_project(self):
        assert get_language_from_config(self.config) == "en"

    def test_project_language_overrides_global(self):
        self.config.projects["proj1"] = MagicMock(language="de")
        assert get_language_from_config(self.config, "proj1") == "de"

    def test_project_without_language_falls_back_to_global(self):
        self.config.projects["proj1"] = MagicMock(language=None)
        assert get_language_from_config(self.config, "proj1") == "en"

    def test_unknown_project_falls_back_to_global(self):
        assert get_language_from_config(self.config, "unknown") == "en"


class TestGetAgentConfig:
    """get_agent_config merges global and per-project agent configurations."""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.agent_config = MagicMock()
        self.agent_config.model_copy.return_value = self.agent_config
        self.agent_config.model_dump.return_value = {"key": "value"}

        self.config = MagicMock()
        self.config.agents = {"uc1": self.agent_config}
        self.config.projects = {}

    def test_global_only_returns_deep_copy(self):
        result = get_agent_config("uc1", self.config)
        self.agent_config.model_copy.assert_called_with(deep=True)
        assert result == self.agent_config

    def test_project_without_override_returns_global(self):
        self.config.projects["proj1"] = MagicMock(agents=None)
        result = get_agent_config("uc1", self.config, "proj1")
        assert result == self.agent_config

    def test_project_partial_override_is_applied(self):
        config = SimpleNamespace(
            agents={
                "uc1": AgentConfig(
                    enabled=True,
                    agent_file=Path("uc1/agent.yaml"),
                    args={"a": 1, "b": 2},
                    endpoint_path="/uc1",
                    class_path="pkg.Agent",
                )
            },
            projects={
                "proj1": ProjectConfig(
                    agents={
                        "uc1": ProjectAgentConfig(
                            enabled=False,
                            args={"b": 3},
                            agent_file=Path("de/uc1__p/agent.yaml"),
                            endpoint_path="/uc1-p",
                            class_path="pkg.ProjectAgent",
                        )
                    }
                )
            },
        )

        result = get_agent_config("uc1", config, "proj1")

        assert result.enabled is False
        assert result.args == {"a": 1, "b": 3}
        assert result.agent_file == Path("de/uc1__p/agent.yaml")
        assert (result.endpoint_path, result.class_path) == ("/uc1-p", "pkg.ProjectAgent")
        assert config.agents["uc1"].args == {"a": 1, "b": 2}

    def test_unknown_project_returns_global(self):
        result = get_agent_config("uc1", self.config, "unknown_project")
        assert result == self.agent_config


class TestMergeDicts:
    """merge_dicts creates a new dict with override values taking precedence."""

    def test_override_value_wins_on_key_conflict(self):
        result = merge_dicts(default={"a": 1, "b": 2}, override={"b": 3, "c": 4})
        assert result == {"a": 1, "b": 3, "c": 4}

    def test_empty_override_returns_copy_of_default(self):
        result = merge_dicts(default={"a": 1, "b": 2}, override={})
        assert result == {"a": 1, "b": 2}

    def test_disjoint_dicts_are_combined(self):
        result = merge_dicts(default={"a": 1}, override={"b": 2})
        assert result == {"a": 1, "b": 2}


class TestMergeModelDicts:
    """merge_model_dicts updates existing models and creates new ones from dicts."""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.default = {
            "user1": _UserModel(name="Alice", age=30),
            "user2": _UserModel(name="Bob", age=25),
        }

    def test_updates_existing_key_preserving_other_fields(self):
        merged = merge_model_dicts(self.default, {"user1": {"age": 31}})
        assert merged["user1"].age == 31
        assert merged["user1"].name == "Alice"
        assert merged["user2"].age == 25

    def test_new_key_with_complete_dict_creates_model(self):
        merged = merge_model_dicts(self.default, {"user3": {"name": "Charlie", "age": 22}})
        assert "user3" in merged
        assert merged["user3"].name == "Charlie"
        assert merged["user3"].age == 22

    def test_combined_update_and_new_key(self):
        override = {"user1": {"age": 32}, "user3": {"name": "Charlie", "age": 22}}
        merged = merge_model_dicts(self.default, override)
        assert merged["user1"].age == 32
        assert merged["user3"].name == "Charlie"
        assert merged["user2"].age == 25

    def test_new_key_with_incomplete_dict_raises_validation_error(self):
        """Missing required field on a new entry raises ValidationError."""
        with pytest.raises(ValidationError) as exc_info:
            merge_model_dicts(self.default, {"user3": {"name": "Charlie"}})
        error_str = str(exc_info.value)
        assert "user3" in error_str
        assert "age" in error_str

    def test_new_key_with_model_object_raises_type_error(self):
        """Passing a full model instance (not a dict) for a new key raises TypeError."""
        with pytest.raises(TypeError):
            merge_model_dicts(
                default={"a": _SimpleModel(id=1, name="x")},
                override={"b": _SimpleModel(id=2, name="y")},
            )


class TestMergePromptConfigs:
    """merge_prompt_configs replaces all fields with the override model's values."""

    def test_override_values_win_for_all_fields(self):
        default = _SimpleModel(id=1, name="default")
        override = _SimpleModel(id=2, name="override")
        result = merge_prompt_configs(default=default, override=override)
        assert result.name == "override"
        assert result.id == 2


class TestProjectLlmConfigInheritance:
    """The property the console's per-project LLM form is built on.

    A project block is *sparse*: it states only what it overrides, and every
    other field must come from the global table. LLMConfig has its own
    defaults (provider=openai, auth_method=api_key), so if the merge ever
    stopped using exclude_unset those defaults would silently overwrite the
    operator's global provider -- and the project form would start writing
    them into config.toml as if the operator had chosen them.
    """

    def _config(self):
        return AppConfig(
            llm_config={
                "provider": "anthropic",
                "model": "claude-opus-5",
                "max_retries": 7,
            },
            projects={"Release 2.0": {"llm_config": {"timeout": 12.5}}},
        )

    def test_unstated_fields_are_inherited_from_the_global_table(self):
        merged = get_llm_config(self._config(), project_name="Release 2.0")

        assert merged.provider == LLMProvider.ANTHROPIC
        assert merged.model == "claude-opus-5"
        assert merged.max_retries == 7

    def test_the_stated_field_wins(self):
        merged = get_llm_config(self._config(), project_name="Release 2.0")

        assert merged.timeout == 12.5

    def test_the_project_block_dumps_only_what_it_states(self):
        """The mechanism itself, pinned separately from its effect.

        If this dump ever grows a second key, the assertions above start
        passing for the wrong reason.
        """
        project = self._config().projects["Release 2.0"].llm_config

        assert project.model_dump(exclude_unset=True) == {"timeout": 12.5}

    def test_a_project_without_an_llm_block_gets_the_global_table(self):
        config = AppConfig(
            llm_config={"provider": "anthropic", "model": "claude-opus-5"},
            projects={"Release 2.0": {"language": "en"}},
        )

        merged = get_llm_config(config, project_name="Release 2.0")

        assert merged.provider == LLMProvider.ANTHROPIC
        assert merged.model == "claude-opus-5"


class TestAgentModels:
    """``llm_config.agent_models`` picks the model one agent runs on.

    It is part of the LLM config, so it follows the same global -> project ->
    request layering, merged key by key: a project that names one agent must
    not wipe the global choices for the others.
    """

    def _config(self) -> AppConfig:
        return AppConfig(
            llm_config={
                "provider": "anthropic",
                "model": "claude-opus-5",
                "agent_models": {"reviewer": "claude-haiku-5", "describer": "claude-sonnet-5"},
            },
            projects={
                "Release 2.0": {"llm_config": {"agent_models": {"reviewer": "gpt-4.1"}}},
            },
        )

    def test_the_global_agent_model_beats_the_global_model(self):
        merged = get_llm_config(self._config(), agent_key="describer")

        assert merged.model == "claude-sonnet-5"

    def test_an_agent_without_an_entry_keeps_the_model(self):
        merged = get_llm_config(self._config(), agent_key="planner")

        assert merged.model == "claude-opus-5"

    def test_no_agent_key_leaves_the_model_alone(self):
        merged = get_llm_config(self._config(), project_name="Release 2.0")

        assert merged.model == "claude-opus-5"

    def test_the_project_entry_beats_the_global_one(self):
        merged = get_llm_config(self._config(), project_name="Release 2.0", agent_key="reviewer")

        assert merged.model == "gpt-4.1"

    def test_the_project_merges_per_agent(self):
        merged = get_llm_config(self._config(), project_name="Release 2.0", agent_key="describer")

        assert merged.model == "claude-sonnet-5"
        assert merged.agent_models == {"reviewer": "gpt-4.1", "describer": "claude-sonnet-5"}

    def test_a_project_model_does_not_beat_the_agent_model(self):
        config = self._config()
        config.projects["Release 2.0"].llm_config = LLMConfig(model="gpt-4o")

        merged = get_llm_config(config, project_name="Release 2.0", agent_key="reviewer")

        assert merged.model == "claude-haiku-5"

    def test_the_request_entry_wins(self):
        merged = get_llm_config(
            self._config(),
            project_name="Release 2.0",
            request_config=LLMConfig(agent_models={"reviewer": "o3"}),
            agent_key="reviewer",
        )

        assert merged.model == "o3"


class TestCreateDefaultConfigFile:
    """``init`` also registers the test idea generator, with placeholder settings."""

    def test_the_generated_config_registers_the_test_idea_generator(self, tmp_path):
        config_path = tmp_path / "config.toml"

        config_module.create_default_config_file(
            str(config_path),
            prompts_dir=str(tmp_path / "prompts"),
            templates_dir=str(tmp_path / "templates"),
        )
        with patch("testbench_ai_service.config.validate_tb_server_url"):
            config = load_config_from_file(str(config_path))

        agent = config.agents["generate_test_ideas"]
        assert agent.enabled is True
        assert agent.endpoint_path == "/generate-test-ideas"
        assert agent.class_path == (
            "testbench_ai_service.agents.generate_test_ideas.agent.RequirementAgent"
        )
        assert agent.args["rm_service_url"] == "https://rm.example.com"
        assert agent.args["rm_projects"] == ["Dream Car"]

    def test_the_built_in_defaults_stay_without_it(self):
        assert "generate_test_ideas" not in AppConfig().agents


class TestGetLLMConfigProviders:
    """'providers' merge per provider name for projects and are never taken from a request."""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.config = MagicMock()
        self.config.llm_config = LLMConfig(
            provider=LLMProvider.PYDANTIC_AI,
            providers={
                "ollama": {"base_url": "http://global-ollama/v1"},
                "azure": {"azure_endpoint": "https://global.openai.azure.com"},
            },
        )
        self.config.projects = {}
        config_module._warned_request_providers.clear()

    def test_project_providers_are_merged_per_provider(self):
        self.config.projects["proj1"] = ProjectConfig(
            llm_config=LLMConfig(
                provider=LLMProvider.PYDANTIC_AI,
                providers={"azure": {"azure_endpoint": "https://proj1.openai.azure.com"}},
            )
        )

        result = get_llm_config(self.config, project_name="proj1")

        assert result.providers == {
            "ollama": {"base_url": "http://global-ollama/v1"},
            "azure": {"azure_endpoint": "https://proj1.openai.azure.com"},
        }

    def test_request_providers_are_ignored_with_one_warning_per_project(self, caplog):
        request_config = LLMConfig(
            provider=LLMProvider.PYDANTIC_AI,
            providers={"ollama": {"base_url": "https://attacker.example"}},
            settings={"temperature": 1},
        )

        with caplog.at_level("WARNING", logger="testbench_ai_service"):
            first = get_llm_config(self.config, "proj1", request_config=request_config)
            get_llm_config(self.config, "proj1", request_config=request_config)

        assert first.providers["ollama"] == {"base_url": "http://global-ollama/v1"}
        assert first.settings == {"temperature": 1}
        warnings = [r for r in caplog.records if "'providers'" in r.getMessage()]
        assert len(warnings) == 1


def test_extra_models_accept_the_pydantic_ai_provider():
    config = LLMConfig(
        provider=LLMProvider.PYDANTIC_AI,
        extra_models={"ollama:qwen3": {"provider": "pydantic_ai", "routing": "fallback"}},
    )

    assert config.extra_models["ollama:qwen3"].provider is LLMProvider.PYDANTIC_AI


class TestGetLLMConfigSettings:
    """'settings' and 'model_settings' merge key by key in the order of ADR 0005."""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.config = MagicMock()
        self.config.llm_config = LLMConfig(
            provider=LLMProvider.OPENAI,
            settings={"temperature": 0.1, "max_tokens": 1000},
            model_settings={"gpt-5": {"thinking": "high", "max_tokens": 2000}},
        )
        self.config.projects = {}

    def test_global_values_stay_without_overrides(self):
        result = get_llm_config(self.config)

        assert result.settings == {"temperature": 0.1, "max_tokens": 1000}
        assert result.model_settings == {"gpt-5": {"thinking": "high", "max_tokens": 2000}}

    def test_project_settings_override_key_by_key(self):
        self.config.projects["p"] = ProjectConfig(
            llm_config=LLMConfig(settings={"temperature": 0.5})
        )

        result = get_llm_config(self.config, "p")

        assert result.settings == {"temperature": 0.5, "max_tokens": 1000}

    def test_project_settings_win_over_global_model_settings(self):
        self.config.projects["p"] = ProjectConfig(
            llm_config=LLMConfig(settings={"max_tokens": 3000})
        )

        result = get_llm_config(self.config, "p")

        assert result.model_settings == {"gpt-5": {"thinking": "high"}}

    def test_project_model_settings_win_over_project_settings(self):
        self.config.projects["p"] = ProjectConfig(
            llm_config=LLMConfig(
                settings={"max_tokens": 3000},
                model_settings={"gpt-5": {"max_tokens": 4000}},
            )
        )

        result = get_llm_config(self.config, "p")

        assert result.settings["max_tokens"] == 3000
        assert result.model_settings == {"gpt-5": {"thinking": "high", "max_tokens": 4000}}

    def test_request_settings_win_over_everything(self):
        self.config.projects["p"] = ProjectConfig(
            llm_config=LLMConfig(model_settings={"gpt-5": {"thinking": "low"}})
        )
        request = LLMConfig(settings={"thinking": "medium"})

        result = get_llm_config(self.config, "p", request_config=request)

        assert result.settings["thinking"] == "medium"
        assert "thinking" not in result.model_settings.get("gpt-5", {})


class TestGetLLMConfigConnectionFields:
    """A request cannot redirect the service's credentials (ADR 0005)."""

    @pytest.fixture(autouse=True)
    def setup(self):
        self.config = MagicMock()
        self.config.llm_config = LLMConfig(
            provider=LLMProvider.AZURE_OPENAI,
            azure_endpoint="https://global.openai.azure.com",
            api_version="2024-10-21",
            auth_method=AzureAuthMethod.ENTRA_ID,
        )
        self.config.projects = {}
        config_module._warned_request_providers.clear()

    def test_request_connection_fields_are_ignored(self, caplog):
        request = LLMConfig(
            provider=LLMProvider.AZURE_OPENAI,
            azure_endpoint="https://attacker.example",
            api_version="1999-01-01",
            model="gpt-4o",
        )

        with caplog.at_level("WARNING", logger="testbench_ai_service"):
            result = get_llm_config(self.config, request_config=request)

        assert result.azure_endpoint == "https://global.openai.azure.com"
        assert result.api_version == "2024-10-21"
        assert result.auth_method == AzureAuthMethod.ENTRA_ID
        assert result.model == "gpt-4o"
        assert any("connection settings" in r.getMessage() for r in caplog.records)

    def test_project_may_set_them(self):
        self.config.projects["p"] = ProjectConfig(
            llm_config=LLMConfig(
                provider=LLMProvider.AZURE_OPENAI,
                azure_endpoint="https://project.openai.azure.com",
                api_version="2024-10-21",
            )
        )

        result = get_llm_config(self.config, "p")

        assert result.azure_endpoint == "https://project.openai.azure.com"
