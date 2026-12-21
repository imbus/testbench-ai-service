from typing import ClassVar
from unittest.mock import MagicMock

import pytest
from pydantic_ai.models import Model
from pydantic_ai.models.function import FunctionModel

from testbench_ai_service.llm.base import AzureAuthMethod, LLMClient, LLMProvider, RoutingFamily
from testbench_ai_service.llm.factory import LLMFactory
from testbench_ai_service.llm.pydantic_ai import MissingAPIKeyError, PydanticAIClient
from testbench_ai_service.models.config import LLMConfig
from testbench_ai_service.models.prompt import Message

_ENV = [
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "AZURE_OPENAI_API_KEY",
    "CAR_CONFIGURATOR_OPENAI_API_KEY",
    "AZURE_TENANT_ID",
    "AZURE_CLIENT_ID",
    "AZURE_CLIENT_SECRET",
    "ALPHA_AZURE_TENANT_ID",
    "ALPHA_AZURE_CLIENT_ID",
    "ALPHA_AZURE_CLIENT_SECRET",
]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in _ENV:
        monkeypatch.delenv(name, raising=False)


def _azure_config(**kwargs) -> LLMConfig:
    return LLMConfig(
        provider=LLMProvider.AZURE_OPENAI,
        azure_endpoint="https://example.openai.azure.com",
        api_version="2024-10-21",
        **kwargs,
    )


class TestClients:
    """One base client per project, and a copy with the request's settings per call."""

    def test_every_project_gets_its_own_base_client(self):
        factory = LLMFactory()
        config = LLMConfig(provider=LLMProvider.OPENAI)

        alpha = factory.get_client(config, project_name="Alpha")
        beta = factory.get_client(config, project_name="Beta")
        default = factory.get_client(config)

        assert (alpha.project_name, beta.project_name, default.project_name) == (
            "Alpha",
            "Beta",
            None,
        )
        assert alpha._provider_cache is not beta._provider_cache

    def test_requests_of_one_project_share_providers(self):
        factory = LLMFactory()
        config = LLMConfig(provider=LLMProvider.OPENAI)

        first = factory.get_client(config, project_name="Alpha")
        second = factory.get_client(config, project_name="Alpha")

        assert first is not second
        assert first._provider_cache is second._provider_cache

    def test_request_settings_do_not_stick_to_the_cached_client(self):
        factory = LLMFactory()

        hot = factory.get_client(
            LLMConfig(provider=LLMProvider.OPENAI, settings={"temperature": 1}), project_name="A"
        )
        default = factory.get_client(LLMConfig(provider=LLMProvider.OPENAI), project_name="A")

        assert hot.settings == {"temperature": 1}
        assert default.settings == {}

    def test_the_request_carries_provider_model_and_settings(self):
        config = LLMConfig(
            provider=LLMProvider.ANTHROPIC,
            model="claude-sonnet-4-6",
            settings={"max_tokens": 100},
            model_settings={"gpt-5": {"thinking": "high"}},
            extra_models={"claude-next": {"provider": "anthropic", "routing": "adaptive"}},
            timeout=120,
        )

        client = LLMFactory().get_client(config)

        assert client.provider is LLMProvider.ANTHROPIC
        assert client.model == "claude-sonnet-4-6"
        assert client.settings == {"max_tokens": 100, "timeout": 120}
        assert client.model_settings == {"gpt-5": {"thinking": "high"}}
        assert client.families == {"claude-next": RoutingFamily.ADAPTIVE}

    def test_azure_fields_become_the_azure_responses_provider(self):
        client = LLMFactory().get_client(_azure_config(auth_method=AzureAuthMethod.ENTRA_ID))

        assert client.providers == {
            "azure-responses": {
                "azure_endpoint": "https://example.openai.azure.com",
                "api_version": "2024-10-21",
                "auth_method": "entra_id",
            }
        }

    def test_deployment_mapping_reaches_the_client(self):
        config = _azure_config()
        config.model_extra["deployment_mapping"] = {"prod": "gpt-5"}

        client = LLMFactory().get_client(config)

        assert client.deployment_mapping == {"prod": "gpt-5"}
        assert client.model_family("prod") is RoutingFamily.REASONING

    def test_invalid_deployment_mapping_raises(self):
        config = _azure_config()
        config.model_extra["deployment_mapping"] = ["not", "a", "dict"]

        with pytest.raises(ValueError, match="deployment_mapping"):
            LLMFactory().get_client(config)

    def test_model_without_prefix_is_rejected_for_pydantic_ai(self):
        config = LLMConfig(provider=LLMProvider.PYDANTIC_AI)

        with pytest.raises(ValueError, match="no provider prefix"):
            LLMFactory().get_client(config, prompt_model="qwen3")

    def test_config_model_takes_precedence_over_prompt_model(self):
        config = LLMConfig(provider=LLMProvider.PYDANTIC_AI, model="openai:gpt-4o")

        client = LLMFactory().get_client(config, prompt_model="qwen3")

        assert client.model == "openai:gpt-4o"

    async def test_close_clients_closes_project_providers(self):
        factory = LLMFactory()
        config = LLMConfig(
            provider=LLMProvider.PYDANTIC_AI,
            providers={"ollama": {"base_url": "http://localhost:11434/v1"}},
        )
        client = factory.get_client(config, project_name="Alpha")
        sdk_client = client.get_model("ollama:qwen3").client
        assert not sdk_client.is_closed()

        await factory.close_clients()

        assert sdk_client.is_closed()


class TestInitClients:
    def test_a_missing_key_of_the_configured_provider_stops_the_start(self):
        with pytest.raises(MissingAPIKeyError, match="OPENAI_API_KEY"):
            LLMFactory().init_clients([LLMConfig(provider=LLMProvider.OPENAI)])

    def test_with_the_key_the_start_succeeds(self, monkeypatch):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant")
        factory = LLMFactory()

        factory.init_clients([LLMConfig(provider=LLMProvider.ANTHROPIC)])

        assert isinstance(factory._clients[None], PydanticAIClient)

    def test_incomplete_entra_credentials_stop_the_start(self, monkeypatch):
        monkeypatch.setenv("AZURE_TENANT_ID", "tenant")

        with pytest.raises(ValueError, match="incompletely configured"):
            LLMFactory().init_clients([_azure_config(auth_method=AzureAuthMethod.ENTRA_ID)])

    def test_pydantic_ai_needs_no_key_at_startup(self):
        factory = LLMFactory()

        factory.init_clients([LLMConfig(provider=LLMProvider.PYDANTIC_AI, model="openai:gpt-4o")])

        assert isinstance(factory._clients[None], PydanticAIClient)


class TestResolveProvider:
    @pytest.mark.parametrize(
        ("provider", "model", "expected"),
        [
            (LLMProvider.OPENAI, "gpt-4o", LLMProvider.OPENAI),
            (LLMProvider.AZURE_OPENAI, "gpt-4o", LLMProvider.AZURE_OPENAI),
            (LLMProvider.AZURE_OPENAI, "o3-mini", LLMProvider.AZURE_OPENAI),
            (LLMProvider.ANTHROPIC, "o3", LLMProvider.OPENAI),
            (LLMProvider.OPENAI, "claude-sonnet-4-6", LLMProvider.ANTHROPIC),
            (LLMProvider.AZURE_OPENAI, "claude-sonnet-4-6", LLMProvider.ANTHROPIC),
            (LLMProvider.ANTHROPIC, "omni-model", LLMProvider.ANTHROPIC),
            (LLMProvider.PYDANTIC_AI, "ollama:qwen3", LLMProvider.PYDANTIC_AI),
            (LLMProvider.PYDANTIC_AI, "openai:gpt-4o", LLMProvider.OPENAI),
            (LLMProvider.OPENAI, "my-model", LLMProvider.OPENAI),
        ],
    )
    def test_by_name_rules_then_configured_provider(self, provider, model, expected):
        config = (
            _azure_config()
            if provider is LLMProvider.AZURE_OPENAI
            else LLMConfig(provider=provider)
        )
        assert LLMFactory().resolve_provider(config, model) is expected

    def test_without_a_model_the_configured_provider(self):
        config = LLMConfig(provider=LLMProvider.ANTHROPIC)
        assert LLMFactory().resolve_provider(config, None) is LLMProvider.ANTHROPIC

    @pytest.mark.parametrize(
        ("model", "service"),
        [
            ("gpt-4o", "azure_openai"),
            ("claude-sonnet-4-6", "anthropic"),
            ("ollama:qwen3", "ollama"),
        ],
    )
    def test_service_names_the_usage_row(self, model, service):
        assert LLMFactory().service(_azure_config(), model) == service


class TestCredentials:
    def test_project_api_key_is_a_project_credential(self, monkeypatch):
        monkeypatch.setenv("CAR_CONFIGURATOR_OPENAI_API_KEY", "sk-project")
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-global")
        config = LLMConfig(provider=LLMProvider.OPENAI)

        def scoped(model):
            return LLMFactory().has_project_credential(
                "Car Configurator", LLMProvider.OPENAI, config, model
            )

        assert scoped("gpt-4o")
        assert scoped("openai-chat:gpt-4o")
        assert not scoped("claude-sonnet-5-5")

    def test_credential_env_names_project_first(self):
        names = LLMFactory().credential_env_names(
            LLMConfig(provider=LLMProvider.ANTHROPIC), "claude-sonnet-4-6", "Car Configurator"
        )
        assert names == ["CAR_CONFIGURATOR_ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY"]

    def test_entra_id_has_no_api_key_names(self):
        config = _azure_config(auth_method=AzureAuthMethod.ENTRA_ID)

        factory = LLMFactory()

        assert factory.uses_entra_id(config, "gpt-4o")
        assert factory.credential_env_names(config, "gpt-4o", None) == []
        assert not factory.uses_entra_id(config, "claude-sonnet-4-6")


class TestEntraIdProjectCredential:
    """The console reports whether an Azure run used the project's service principal."""

    _PROVIDERS: ClassVar = {
        "azure": {"azure_endpoint": "https://x.openai.azure.com", "auth_method": "entra_id"}
    }

    @pytest.fixture(autouse=True)
    def _global_principal(self, monkeypatch):
        for name in ("TENANT_ID", "CLIENT_ID", "CLIENT_SECRET"):
            monkeypatch.setenv(f"AZURE_{name}", "global")

    @pytest.mark.parametrize(
        ("config", "model"),
        [
            (LLMConfig(provider=LLMProvider.PYDANTIC_AI, providers=_PROVIDERS), "azure:gpt-4o"),
            (_azure_config(auth_method=AzureAuthMethod.ENTRA_ID), "gpt-4o"),
        ],
    )
    def test_global_then_project_principal(self, monkeypatch, config, model):
        factory = LLMFactory()
        assert not factory.has_project_credential("Alpha", config.provider, config, model)

        for name in ("TENANT_ID", "CLIENT_ID", "CLIENT_SECRET"):
            monkeypatch.setenv(f"ALPHA_AZURE_{name}", "project")

        assert factory.has_project_credential("Alpha", config.provider, config, model)


class LegacyClient(LLMClient):
    """An old custom client, as operators wrote them before ADR 0005."""

    instances: ClassVar[list["LegacyClient"]] = []

    def __init__(self, api_key=None, **kwargs):
        self.api_key = api_key
        self.kwargs = kwargs
        self.closed = False
        LegacyClient.instances.append(self)

    async def query_llm(self, model, messages, *args, **kwargs):
        return f"{model}: " + " | ".join(f"{m.role}={m.content}" for m in messages)

    async def close(self):
        self.closed = True


def custom_model(model_name: str, **kwargs) -> Model:
    """A custom model factory, as 'class_path' may name one."""
    model = FunctionModel(lambda _messages, _info: MagicMock(), model_name=model_name)
    model.kwargs = kwargs  # type: ignore[attr-defined]
    return model


class TestCustom:
    async def test_an_old_llm_client_still_answers(self, caplog):
        config = LLMConfig(
            provider=LLMProvider.CUSTOM,
            class_path=f"{__name__}.LegacyClient",
            timeout=30,
        )
        factory = LLMFactory()
        client = factory.get_client(config)

        with caplog.at_level("WARNING", logger="testbench_ai_service"):
            text = await client.query_llm(
                "my-model",
                [Message(role="system", content="S"), Message(role="user", content="U")],
            )

        assert text == "my-model: system=S | user=U"
        legacy = LegacyClient.instances[-1]
        assert legacy.api_key is None
        assert legacy.kwargs == {"timeout": 30}
        assert any("deprecated" in r.getMessage() for r in caplog.records)

        await factory.close_clients()
        assert legacy.closed

    def test_a_model_factory_gets_the_custom_provider_settings(self):
        config = LLMConfig(
            provider=LLMProvider.CUSTOM,
            class_path=f"{__name__}.custom_model",
            providers={"custom": {"base_url": "http://inhouse"}},
        )

        model = LLMFactory().get_client(config).get_model("inhouse-7b")

        assert model.model_name == "inhouse-7b"
        assert model.kwargs == {"base_url": "http://inhouse"}  # type: ignore[attr-defined]

    def test_a_gpt_model_still_goes_to_openai(self):
        config = LLMConfig(provider=LLMProvider.CUSTOM, class_path=f"{__name__}.LegacyClient")

        assert LLMFactory().get_client(config).resolve_model("gpt-4o") == "openai:gpt-4o"
