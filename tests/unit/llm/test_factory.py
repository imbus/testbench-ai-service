from typing import ClassVar
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest

from testbench_ai_service.llm.azure_auth import EntraIdCredentials
from testbench_ai_service.llm.base import AzureAuthMethod, LLMProvider, RoutingFamily
from testbench_ai_service.llm.factory import LLMFactory
from testbench_ai_service.llm.pydantic_ai import PydanticAIClient
from testbench_ai_service.models.config import LLMConfig


def _make_llm_config(
    provider=LLMProvider.OPENAI,
    model="gpt-4o",
    auth_method=AzureAuthMethod.API_KEY,
):
    config = MagicMock()
    config.provider = provider
    config.model = model
    config.model_extra = {}
    config.azure_endpoint = None
    config.api_version = None
    config.auth_method = auth_method
    config.timeout = None
    config.max_retries = None
    config.providers = None
    config.settings = None
    return config


def _make_azure_entra_config():
    config = _make_llm_config(
        provider=LLMProvider.AZURE_OPENAI,
        model="gpt-4o",
        auth_method=AzureAuthMethod.ENTRA_ID,
    )
    config.azure_endpoint = "https://example.openai.azure.com"
    config.api_version = "2024-10-21"
    return config


class TestLLMFactoryGetClient:
    """Tests for ``LLMFactory.get_client``."""

    @patch.object(LLMFactory, "_create_client")
    @patch.object(LLMFactory, "_get_api_key", return_value="test-key")
    def test_returns_global_client_for_known_provider(self, mock_key, mock_create):
        mock_key.return_value = "test-key"
        mock_client = MagicMock()
        mock_create.return_value = mock_client
        factory = LLMFactory()
        config = _make_llm_config()
        result = factory.get_client(config)
        assert result is mock_client

    @patch.object(LLMFactory, "_create_client")
    @patch.object(LLMFactory, "_get_api_key", return_value="test-key")
    def test_same_instance_returned_on_second_call(self, mock_key, mock_create):
        mock_key.return_value = "test-key"
        mock_client = MagicMock()
        mock_create.return_value = mock_client
        factory = LLMFactory()
        config = _make_llm_config()
        first = factory.get_client(config)
        second = factory.get_client(config)
        assert first is second
        mock_create.assert_called_once()

    @patch.object(LLMFactory, "_create_client")
    @patch.object(LLMFactory, "_get_project_api_key", return_value="proj-key")
    @patch.object(LLMFactory, "_get_api_key", return_value="global-key")
    def test_creates_project_specific_client_when_project_key_exists(
        self, mock_global_key, mock_proj_key, mock_create
    ):
        mock_global_key.return_value = "global-key"
        mock_proj_key.return_value = "proj-key"
        project_client = MagicMock()
        mock_create.return_value = project_client
        factory = LLMFactory()
        config = _make_llm_config()
        result = factory.get_client(config, project_name="ProjectAlpha")
        assert result is project_client

    @patch.object(LLMFactory, "_create_client")
    @patch.object(LLMFactory, "_get_project_api_key")
    @patch.object(LLMFactory, "_get_api_key")
    def test_falls_back_to_global_client_when_no_project_key(
        self, mock_global_key, mock_proj_key, mock_create
    ):
        mock_global_key.return_value = "global-key"
        mock_proj_key.return_value = None
        global_client = MagicMock()
        mock_create.return_value = global_client
        factory = LLMFactory()
        config = _make_llm_config()
        result = factory.get_client(config, project_name="Unknown")
        assert result is global_client


class TestLLMFactoryInitClients:
    """Tests for ``LLMFactory.init_clients``."""

    @patch.object(LLMFactory, "get_client")
    def test_calls_get_client_for_each_config(self, mock_get_client):
        factory = LLMFactory()
        configs = [_make_llm_config(), _make_llm_config(provider=LLMProvider.CUSTOM)]
        factory.init_clients(configs)
        assert mock_get_client.call_count == len(configs)


class TestLLMFactoryCloseClients:
    """Tests for ``LLMFactory.close_clients``."""

    async def test_closes_all_cached_clients(self):
        factory = LLMFactory()
        client_a = AsyncMock()
        client_b = AsyncMock()
        factory._clients[(LLMProvider.OPENAI, AzureAuthMethod.API_KEY)] = client_a
        factory._project_clients[("ProjectA", LLMProvider.OPENAI)] = client_b
        await factory.close_clients()
        client_a.close.assert_awaited_once()
        client_b.close.assert_awaited_once()


class TestLLMFactoryCreateClient:
    @patch("testbench_ai_service.llm.factory.AzureOpenAIClient")
    def test_creates_azure_openai_client(self, mock_azure_client_class):
        config = _make_llm_config(provider=LLMProvider.AZURE_OPENAI)
        config.azure_endpoint = "https://example.openai.azure.com"
        config.api_version = "2024-10-21"
        config.model_extra = {
            "deployment_mapping": {"azure-gpt-4o-prod": "gpt-4o"},
        }

        factory = LLMFactory()
        client = factory._create_client(LLMProvider.AZURE_OPENAI, config, "azure-key")

        assert client is mock_azure_client_class.return_value
        mock_azure_client_class.assert_called_once_with(
            api_key="azure-key",
            azure_endpoint="https://example.openai.azure.com",
            api_version="2024-10-21",
            deployment_mapping={"azure-gpt-4o-prod": "gpt-4o"},
            azure_ad_token_provider=None,
            credential=None,
        )

    def test_invalid_deployment_mapping_raises_value_error(self):
        config = _make_llm_config(provider=LLMProvider.AZURE_OPENAI)
        config.azure_endpoint = "https://example.openai.azure.com"
        config.api_version = "2024-10-21"
        config.model_extra = {"deployment_mapping": ["invalid"]}

        factory = LLMFactory()

        with pytest.raises(ValueError, match=r"'deployment_mapping' must be a dictionary"):
            factory._create_client(LLMProvider.AZURE_OPENAI, config, "azure-key")


class TestLLMFactoryResolveProvider:
    """Tests for ``LLMFactory._resolve_provider``."""

    def _make_config(self, provider: LLMProvider):
        config = MagicMock()
        config.provider = provider
        return config

    def test_gpt_model_with_openai_config_returns_openai(self):
        factory = LLMFactory()
        config = self._make_config(LLMProvider.OPENAI)
        assert factory._resolve_provider(config, "gpt-4o") == LLMProvider.OPENAI

    def test_gpt_model_with_azure_config_returns_azure(self):
        factory = LLMFactory()
        config = self._make_config(LLMProvider.AZURE_OPENAI)
        assert factory._resolve_provider(config, "gpt-4o") == LLMProvider.AZURE_OPENAI

    @pytest.mark.parametrize("model", ["o1", "o3", "o4-mini", "o1-preview", "o3-deep-research"])
    def test_o_series_model_with_openai_config_returns_openai(self, model):
        factory = LLMFactory()
        config = self._make_config(LLMProvider.OPENAI)
        assert factory._resolve_provider(config, model) == LLMProvider.OPENAI

    @pytest.mark.parametrize("model", ["o1", "o4-mini"])
    def test_o_series_model_with_azure_config_returns_azure(self, model):
        factory = LLMFactory()
        config = self._make_config(LLMProvider.AZURE_OPENAI)
        assert factory._resolve_provider(config, model) == LLMProvider.AZURE_OPENAI

    def test_claude_model_returns_anthropic(self):
        factory = LLMFactory()
        config = self._make_config(LLMProvider.OPENAI)
        assert factory._resolve_provider(config, "claude-3-sonnet") == LLMProvider.ANTHROPIC

    def test_none_model_returns_config_provider(self):
        factory = LLMFactory()
        config = self._make_config(LLMProvider.ANTHROPIC)
        assert factory._resolve_provider(config, None) == LLMProvider.ANTHROPIC

    def test_openai_model_with_non_openai_config_falls_back_to_openai(self):
        factory = LLMFactory()
        config = self._make_config(LLMProvider.ANTHROPIC)
        assert factory._resolve_provider(config, "gpt-4o") == LLMProvider.OPENAI

    @pytest.mark.parametrize("provider", [LLMProvider.CUSTOM, "azure", "openai_compat"])
    def test_only_azure_openai_keeps_an_openai_model(self, provider):
        # A membership test against a bare string would accept any substring
        # of "azure_openai", so a provider named "azure" would keep the model.
        factory = LLMFactory()
        config = self._make_config(provider)
        assert factory._resolve_provider(config, "gpt-4o") == LLMProvider.OPENAI

    @pytest.mark.parametrize("model", ["ollama-llama3", "openhermes"])
    def test_non_openai_model_names_not_matched_as_openai(self, model):
        factory = LLMFactory()
        assert not factory._is_openai_model(model)


class TestLLMFactoryEntraIdDispatch:
    """Entra ID mode must bypass the API key lookup entirely."""

    @patch.object(LLMFactory, "_create_client")
    @patch(
        "testbench_ai_service.llm.factory.resolve_entra_credentials",
        return_value=EntraIdCredentials(tenant_id="t", client_id="c", client_secret="s"),
    )
    @patch.object(LLMFactory, "_get_api_key", side_effect=AssertionError("must not be called"))
    def test_global_entra_client_does_not_look_up_an_api_key(
        self, mock_api_key, mock_resolve, mock_create
    ):
        factory = LLMFactory()
        config = _make_azure_entra_config()

        factory.get_client(config)

        mock_api_key.assert_not_called()
        mock_resolve.assert_called_once_with(None)
        assert mock_create.call_args.args[2] == EntraIdCredentials(
            tenant_id="t", client_id="c", client_secret="s"
        )

    @patch.object(LLMFactory, "_create_client")
    @patch("testbench_ai_service.llm.factory.resolve_entra_credentials")
    def test_project_principal_takes_precedence_over_global(self, mock_resolve, mock_create):
        project_credentials = EntraIdCredentials(tenant_id="tp", client_id="cp", client_secret="sp")
        mock_resolve.return_value = project_credentials
        project_client = MagicMock()
        mock_create.return_value = project_client
        factory = LLMFactory()
        config = _make_azure_entra_config()

        result = factory.get_client(config, project_name="Car Configurator")

        assert result is project_client
        mock_resolve.assert_called_once_with("Car Configurator")
        assert mock_create.call_args.args[2] == project_credentials

    @patch.object(LLMFactory, "_create_client")
    @patch("testbench_ai_service.llm.factory.resolve_entra_credentials")
    def test_project_without_principal_falls_back_to_global_client(self, mock_resolve, mock_create):
        global_credentials = EntraIdCredentials(tenant_id="t", client_id="c", client_secret="s")
        # First call is the project lookup (None), second is the global lookup.
        mock_resolve.side_effect = [None, global_credentials]
        global_client = MagicMock()
        mock_create.return_value = global_client
        factory = LLMFactory()
        config = _make_azure_entra_config()

        result = factory.get_client(config, project_name="Car Configurator")

        assert result is global_client
        assert mock_resolve.call_args_list == [call("Car Configurator"), call(None)]
        mock_create.assert_called_once()
        assert mock_create.call_args.args[2] == global_credentials

    @patch.object(LLMFactory, "_create_client")
    @patch("testbench_ai_service.llm.factory.resolve_entra_credentials")
    @patch.object(LLMFactory, "_get_api_key", return_value="azure-key")
    def test_entra_project_does_not_reuse_the_global_api_key_client(
        self, mock_api_key, mock_resolve, mock_create
    ):
        """
        A project may override only 'auth_method'. Without the auth method in the
        global cache key it would silently get the API-key client built at startup.
        """
        api_key_client = MagicMock(name="api-key-client")
        entra_client = MagicMock(name="entra-client")
        mock_create.side_effect = [api_key_client, entra_client]
        # The project has no principal of its own, so it falls back to the global one.
        mock_resolve.side_effect = [
            None,
            EntraIdCredentials(tenant_id="t", client_id="c", client_secret="s"),
        ]
        factory = LLMFactory()

        api_key_config = _make_llm_config(provider=LLMProvider.AZURE_OPENAI)
        api_key_config.azure_endpoint = "https://example.openai.azure.com"
        api_key_config.api_version = "2024-10-21"
        factory.init_clients([api_key_config])

        entra_config = _make_azure_entra_config()
        result = factory.get_client(entra_config, project_name="Car Configurator")

        assert result is not api_key_client
        assert result is entra_client
        assert mock_create.call_args.args[2] == EntraIdCredentials(
            tenant_id="t", client_id="c", client_secret="s"
        )

    @patch.object(LLMFactory, "_create_client")
    @patch.object(LLMFactory, "_get_api_key", return_value="azure-key")
    @patch("testbench_ai_service.llm.factory.resolve_entra_credentials")
    def test_api_key_mode_does_not_resolve_entra_credentials(
        self, mock_resolve, mock_api_key, mock_create
    ):
        factory = LLMFactory()
        config = _make_llm_config(provider=LLMProvider.AZURE_OPENAI)
        config.azure_endpoint = "https://example.openai.azure.com"
        config.api_version = "2024-10-21"

        factory.get_client(config)

        mock_resolve.assert_not_called()
        mock_api_key.assert_called_once()


class TestLLMFactoryCreateAzureClient:
    @patch("testbench_ai_service.llm.factory.create_token_provider")
    @patch("testbench_ai_service.llm.factory.AzureOpenAIClient")
    def test_entra_credentials_produce_a_token_provider_client(
        self, mock_client_class, mock_token_provider
    ):
        credential = MagicMock(name="credential")
        provider_callable = MagicMock(name="provider")
        mock_token_provider.return_value = (credential, provider_callable)
        factory = LLMFactory()
        config = _make_azure_entra_config()

        factory._create_client(
            LLMProvider.AZURE_OPENAI,
            config,
            EntraIdCredentials(tenant_id="t", client_id="c", client_secret="s"),
        )

        kwargs = mock_client_class.call_args.kwargs
        assert kwargs["api_key"] is None
        assert kwargs["azure_ad_token_provider"] is provider_callable
        assert kwargs["credential"] is credential

    @patch("testbench_ai_service.llm.factory.AzureOpenAIClient")
    def test_string_credential_produces_an_api_key_client(self, mock_client_class):
        factory = LLMFactory()
        config = _make_llm_config(provider=LLMProvider.AZURE_OPENAI)
        config.azure_endpoint = "https://example.openai.azure.com"
        config.api_version = "2024-10-21"

        factory._create_client(LLMProvider.AZURE_OPENAI, config, "azure-key")

        kwargs = mock_client_class.call_args.kwargs
        assert kwargs["api_key"] == "azure-key"
        assert kwargs["azure_ad_token_provider"] is None
        assert kwargs["credential"] is None

    @patch("testbench_ai_service.llm.factory.AnthropicClient")
    def test_claude_model_on_azure_config_creates_an_anthropic_client(self, mock_anthropic):
        """Regression: the Azure branch must key off the resolved provider."""
        factory = LLMFactory()
        config = _make_llm_config(provider=LLMProvider.AZURE_OPENAI)
        config.azure_endpoint = "https://example.openai.azure.com"
        config.api_version = "2024-10-21"

        factory._create_client(LLMProvider.ANTHROPIC, config, "anthropic-key")

        mock_anthropic.assert_called_once()

    @patch("testbench_ai_service.llm.factory.create_token_provider")
    def test_malformed_deployment_mapping_raises_before_a_credential_is_created(
        self, mock_token_provider
    ):
        """
        The deployment mapping must be resolved first: a credential created before it
        holds an open HTTP session that nothing would ever close.
        """
        factory = LLMFactory()
        config = _make_azure_entra_config()
        config.model_extra = {"deployment_mapping": ["invalid"]}

        with pytest.raises(ValueError, match=r"'deployment_mapping' must be a dictionary"):
            factory._create_client(
                LLMProvider.AZURE_OPENAI,
                config,
                EntraIdCredentials(tenant_id="t", client_id="c", client_secret="s"),
            )

        mock_token_provider.assert_not_called()

    def test_entra_credentials_rejected_for_non_azure_provider(self):
        factory = LLMFactory()
        config = _make_llm_config(provider=LLMProvider.OPENAI)

        with pytest.raises(ValueError, match="azure_openai"):
            factory._create_client(
                LLMProvider.OPENAI,
                config,
                EntraIdCredentials(tenant_id="t", client_id="c", client_secret="s"),
            )


class TestLLMFactoryAuthLogging:
    @patch("testbench_ai_service.llm.factory.create_token_provider")
    @patch("testbench_ai_service.llm.factory.AzureOpenAIClient")
    def test_logs_entra_id_without_the_secret(self, mock_client, mock_token, caplog):
        mock_token.return_value = (MagicMock(), MagicMock())
        factory = LLMFactory()
        config = _make_azure_entra_config()

        with caplog.at_level("INFO", logger="testbench_ai_service"):
            factory._create_client(
                LLMProvider.AZURE_OPENAI,
                config,
                EntraIdCredentials(
                    tenant_id="tenant-1", client_id="client-1", client_secret="secret-value"
                ),
            )

        messages = [record.getMessage() for record in caplog.records]
        assert any("Entra ID" in message for message in messages)
        assert not any("secret-value" in message for message in messages)


def test_declared_timeout_and_max_retries_reach_the_client_kwargs():
    """timeout/max_retries are declared fields now, not model_extra."""
    factory = LLMFactory()
    config = LLMConfig(provider=LLMProvider.OPENAI, timeout=42.5, max_retries=7)

    assert config.timeout == 42.5
    assert config.max_retries == 7
    assert factory._get_common_client_kwargs(config, LLMProvider.OPENAI) == {
        "timeout": 42.5,
        "max_retries": 7,
    }


def test_unset_timeout_and_max_retries_are_omitted_from_client_kwargs():
    """An unset field must not become an explicit None the SDK would honour."""
    factory = LLMFactory()

    assert (
        factory._get_common_client_kwargs(
            LLMConfig(provider=LLMProvider.OPENAI), LLMProvider.OPENAI
        )
        == {}
    )


def test_strict_response_validation_still_comes_from_extra():
    """The private SDK flag stays undeclared; it is not a config surface."""
    factory = LLMFactory()
    config = LLMConfig(provider=LLMProvider.OPENAI, _strict_response_validation=False)

    assert factory._get_common_client_kwargs(config, LLMProvider.OPENAI) == {
        "_strict_response_validation": False
    }


class TestModelRoutingForwarding:
    def test_nothing_is_forwarded_when_no_extra_models_are_configured(self):
        factory = LLMFactory()
        kwargs = factory._get_common_client_kwargs(LLMConfig(), LLMProvider.OPENAI)
        assert "model_routing" not in kwargs

    def test_only_this_provider_s_entries_are_forwarded(self):
        config = LLMConfig(
            extra_models={
                "gpt-6": {"provider": "openai", "routing": "reasoning"},
                "claude-opus-6": {"provider": "anthropic", "routing": "adaptive"},
            }
        )
        factory = LLMFactory()

        openai_kwargs = factory._get_common_client_kwargs(config, LLMProvider.OPENAI)
        anthropic_kwargs = factory._get_common_client_kwargs(config, LLMProvider.ANTHROPIC)

        assert openai_kwargs["model_routing"] == {"gpt-6": RoutingFamily.REASONING}
        assert anthropic_kwargs["model_routing"] == {"claude-opus-6": RoutingFamily.ADAPTIVE}

    def test_custom_never_receives_model_routing(self):
        """A CUSTOM client's kwargs must stay byte-identical to what they were.

        `_create_client` splats these into a class the operator named, and a
        third-party `__init__` that spells out `timeout`/`max_retries` without
        `**kwargs` raises TypeError on an unexpected one -- at `init_clients`
        during startup and at every `reload.apply`, taking all four production
        agents down with it. Nothing is lost: a CUSTOM client implements its
        own dispatch, so `fallback` is the only value ALLOWED_ROUTING permits
        for it (design 5.3) and the map would be decorative.
        """
        config = LLMConfig(
            provider=LLMProvider.CUSTOM,
            class_path="testbench_ai_service.llm.openai.OpenAIClient",
            extra_models={"my-local-llama": {"provider": "custom", "routing": "fallback"}},
        )
        kwargs = LLMFactory()._get_common_client_kwargs(config, LLMProvider.CUSTOM)
        assert "model_routing" not in kwargs

    def test_a_custom_entry_does_not_reach_another_provider_either(self):
        config = LLMConfig(
            extra_models={"my-local-llama": {"provider": "custom", "routing": "fallback"}}
        )
        kwargs = LLMFactory()._get_common_client_kwargs(config, LLMProvider.OPENAI)
        assert "model_routing" not in kwargs

    def test_a_project_merged_config_still_forwards_its_entries(self):
        """After `get_llm_config` merges a project block, the entries are plain
        dicts -- `model_copy(update=...)` skips validation. Reading
        `entry.provider` off one would be an AttributeError at client
        construction, on exactly the per-project catalogue design 5.3 promises.
        """
        merged = LLMConfig().model_copy(
            update={"extra_models": {"gpt-6": {"provider": "openai", "routing": "reasoning"}}}
        )
        kwargs = LLMFactory()._get_common_client_kwargs(merged, LLMProvider.OPENAI)
        assert kwargs["model_routing"] == {"gpt-6": RoutingFamily.REASONING}

    def test_declared_fields_still_do_not_leak_into_query_kwargs(self):
        # extra_models is declared, so it is not in model_extra and therefore
        # never spread into query_llm by agents/base.py:92.
        config = LLMConfig(extra_models={"gpt-6": {"provider": "openai", "routing": "reasoning"}})
        assert "extra_models" not in (config.model_extra or {})


class TestResolveProvider:
    def test_delegates_to_the_private_resolver(self):
        factory = LLMFactory()
        config = LLMConfig(provider=LLMProvider.OPENAI)
        assert factory.resolve_provider(config, "claude-opus-5") is LLMProvider.ANTHROPIC
        assert factory.resolve_provider(config, "gpt-4o") is LLMProvider.OPENAI

    def test_falls_back_to_the_configured_provider(self):
        factory = LLMFactory()
        config = LLMConfig(
            provider=LLMProvider.CUSTOM,
            class_path="testbench_ai_service.llm.openai.OpenAIClient",
        )
        assert factory.resolve_provider(config, "something-unknown") is LLMProvider.CUSTOM


class TestHasProjectCredential:
    def test_true_when_the_project_variable_is_set(self, monkeypatch):
        monkeypatch.setenv("CAR_CONFIGURATOR_OPENAI_API_KEY", "sk-project")
        factory = LLMFactory()
        assert factory.has_project_credential("Car Configurator", LLMProvider.OPENAI, LLMConfig())

    def test_false_when_only_the_global_variable_is_set(self, monkeypatch):
        monkeypatch.delenv("CAR_CONFIGURATOR_OPENAI_API_KEY", raising=False)
        monkeypatch.setenv("OPENAI_API_KEY", "sk-global")
        factory = LLMFactory()
        assert not factory.has_project_credential(
            "Car Configurator", LLMProvider.OPENAI, LLMConfig()
        )


def _make_pydantic_ai_config(model="ollama:qwen3", providers=None, settings=None):
    config = _make_llm_config(provider=LLMProvider.PYDANTIC_AI, model=model)
    config.providers = providers
    config.settings = settings
    return config


class TestLLMFactoryPydanticAI:
    """Provider 'pydantic_ai': one base client per project, keys looked up lazily from env."""

    def test_global_client_needs_no_api_key_at_startup(self, monkeypatch):
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        monkeypatch.delenv("PYDANTIC_AI_API_KEY", raising=False)
        factory = LLMFactory()

        factory.init_clients([_make_pydantic_ai_config(model="openai:gpt-4o")])

        assert isinstance(
            factory._clients[(LLMProvider.PYDANTIC_AI, AzureAuthMethod.API_KEY)],
            PydanticAIClient,
        )

    def test_every_project_gets_its_own_base_client(self):
        factory = LLMFactory()
        config = _make_pydantic_ai_config()

        alpha = factory.get_client(config, project_name="Alpha")
        beta = factory.get_client(config, project_name="Beta")

        assert alpha.project_name == "Alpha"
        assert beta.project_name == "Beta"
        assert alpha._provider_cache is not beta._provider_cache

    def test_requests_of_one_project_share_providers(self):
        factory = LLMFactory()
        config = _make_pydantic_ai_config()

        first = factory.get_client(config, project_name="Alpha")
        second = factory.get_client(config, project_name="Alpha")

        assert first is not second
        assert first._provider_cache is second._provider_cache

    def test_request_settings_do_not_stick_to_the_cached_client(self):
        factory = LLMFactory()

        hot = factory.get_client(
            _make_pydantic_ai_config(settings={"temperature": 1}), project_name="Alpha"
        )
        default = factory.get_client(_make_pydantic_ai_config(), project_name="Alpha")

        assert hot.settings == {"temperature": 1}
        assert default.settings == {}

    def test_base_client_is_built_from_config(self):
        factory = LLMFactory()
        config = _make_pydantic_ai_config(
            providers={"ollama": {"base_url": "http://localhost:11434/v1"}}
        )
        config.timeout = 120

        client = factory.get_client(config, project_name="Alpha")

        assert client.model == "ollama:qwen3"
        assert client.providers == {"ollama": {"base_url": "http://localhost:11434/v1"}}
        assert client.settings == {"timeout": 120}

    def test_deployment_mapping_is_ignored_with_one_warning(self, caplog):
        factory = LLMFactory()
        config = _make_pydantic_ai_config(model="azure:gpt-4o-prod")
        config.model_extra = {"deployment_mapping": {"gpt-4o-prod": "gpt-4o"}}

        with caplog.at_level("WARNING", logger="testbench_ai_service"):
            factory.get_client(config, project_name="Alpha")
            factory.get_client(config, project_name="Alpha")

        warnings = [r for r in caplog.records if "deployment_mapping" in r.getMessage()]
        assert len(warnings) == 1

    @pytest.mark.parametrize("model", ["gpt-4o", "o3", "claude-sonnet-4-5", "qwen3"])
    def test_prompt_model_is_never_rerouted(self, model):
        config = _make_pydantic_ai_config()
        assert LLMFactory()._resolve_provider(config, model) == LLMProvider.PYDANTIC_AI

    def test_model_without_prefix_is_rejected(self):
        config = _make_pydantic_ai_config(model=None)

        with pytest.raises(ValueError, match="no provider prefix"):
            LLMFactory().get_client(config, prompt_model="gpt-4o")

    def test_config_model_takes_precedence_over_prompt_model(self):
        config = _make_pydantic_ai_config(model="openai:gpt-4o")

        client = LLMFactory().get_client(config, prompt_model="gpt-4o")

        assert client.model == "openai:gpt-4o"

    async def test_close_clients_closes_project_providers(self):
        factory = LLMFactory()
        config = _make_pydantic_ai_config(
            providers={"ollama": {"base_url": "http://localhost:11434/v1"}}
        )
        client = factory.get_client(config, project_name="Alpha")
        sdk_client = client.get_model("ollama:qwen3").client
        assert not sdk_client.is_closed()

        await factory.close_clients()

        assert sdk_client.is_closed()

    def test_project_credential_is_found_by_the_model_prefix(self, monkeypatch):
        monkeypatch.setenv("CAR_CONFIGURATOR_OPENAI_API_KEY", "sk-project")
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-global")
        config = LLMConfig(provider=LLMProvider.PYDANTIC_AI)

        def scoped(model):
            return LLMFactory().has_project_credential(
                "Car Configurator", LLMProvider.PYDANTIC_AI, config, model
            )

        assert scoped("openai-chat:gpt-4o")
        assert not scoped("anthropic:claude-sonnet-5-5")


class TestPydanticAIEntraIdProjectCredential:
    """The console reports whether a pydantic-ai Azure run used the project's service principal."""

    _PROVIDERS: ClassVar = {
        "azure": {"azure_endpoint": "https://x.openai.azure.com", "auth_method": "entra_id"}
    }

    @pytest.fixture(autouse=True)
    def _entra_env(self, monkeypatch):
        for prefix in ("", "ALPHA_"):
            for name in ("TENANT_ID", "CLIENT_ID", "CLIENT_SECRET"):
                monkeypatch.delenv(f"{prefix}AZURE_{name}", raising=False)
        for name in ("TENANT_ID", "CLIENT_ID", "CLIENT_SECRET"):
            monkeypatch.setenv(f"AZURE_{name}", "global")

    def test_global_principal_is_not_a_project_credential(self):
        config = _make_pydantic_ai_config(model="azure:gpt-4o", providers=self._PROVIDERS)

        assert not LLMFactory().has_project_credential(
            "Alpha", LLMProvider.PYDANTIC_AI, config, "azure:gpt-4o"
        )

    def test_project_principal_is_a_project_credential(self, monkeypatch):
        for name in ("TENANT_ID", "CLIENT_ID", "CLIENT_SECRET"):
            monkeypatch.setenv(f"ALPHA_AZURE_{name}", "project")
        config = _make_pydantic_ai_config(model="azure:gpt-4o", providers=self._PROVIDERS)

        assert LLMFactory().has_project_credential(
            "Alpha", LLMProvider.PYDANTIC_AI, config, "azure:gpt-4o"
        )
