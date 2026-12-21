import pytest

from testbench_ai_service.llm.base import AzureAuthMethod, LLMProvider
from testbench_ai_service.llm.translation import (
    qualify_model,
    service_name,
    translated_providers,
)


class TestQualifyModel:
    @pytest.mark.parametrize(
        ("model", "provider", "expected"),
        [
            ("gpt-4o", LLMProvider.OPENAI, "openai:gpt-4o"),
            ("o3-mini", LLMProvider.ANTHROPIC, "openai:o3-mini"),
            ("gpt-4o", LLMProvider.AZURE_OPENAI, "azure-responses:gpt-4o"),
            ("claude-sonnet-4-6", LLMProvider.OPENAI, "anthropic:claude-sonnet-4-6"),
            ("claude-sonnet-4-6", LLMProvider.AZURE_OPENAI, "anthropic:claude-sonnet-4-6"),
            ("my-deployment", LLMProvider.AZURE_OPENAI, "azure-responses:my-deployment"),
            ("my-model", LLMProvider.CUSTOM, "custom:my-model"),
            ("gpt-4o", LLMProvider.CUSTOM, "openai:gpt-4o"),
            ("gpt-4o", LLMProvider.PYDANTIC_AI, "openai:gpt-4o"),
            ("claude-opus-5", LLMProvider.PYDANTIC_AI, "anthropic:claude-opus-5"),
            ("ollama:qwen3", LLMProvider.OPENAI, "ollama:qwen3"),
        ],
    )
    def test_name_rules_then_default_prefix(self, model, provider, expected):
        assert qualify_model(model, provider) == expected

    def test_pydantic_ai_refuses_a_model_no_rule_claims(self):
        with pytest.raises(ValueError, match="has no provider prefix"):
            qualify_model("qwen3", LLMProvider.PYDANTIC_AI)


@pytest.mark.parametrize(
    ("prefix", "service"),
    [
        ("openai", "openai"),
        ("openai-responses", "openai"),
        ("azure", "azure_openai"),
        ("azure-responses", "azure_openai"),
        ("anthropic", "anthropic"),
        ("ollama", "ollama"),
    ],
)
def test_service_name(prefix, service):
    assert service_name(prefix) == service


class TestTranslatedProviders:
    def test_azure_fields_become_the_azure_responses_entry(self):
        result = translated_providers(
            LLMProvider.AZURE_OPENAI,
            None,
            azure_endpoint="https://x.openai.azure.com",
            api_version="2024-10-21",
            auth_method=AzureAuthMethod.ENTRA_ID,
        )
        assert result == {
            "azure-responses": {
                "azure_endpoint": "https://x.openai.azure.com",
                "api_version": "2024-10-21",
                "auth_method": "entra_id",
            }
        }

    def test_api_key_auth_adds_no_auth_method(self):
        result = translated_providers(
            LLMProvider.AZURE_OPENAI, None, azure_endpoint="https://x", api_version="v"
        )
        assert "auth_method" not in result["azure-responses"]

    def test_explicit_entry_wins(self):
        result = translated_providers(
            LLMProvider.AZURE_OPENAI,
            {"azure-responses": {"api_version": "explicit"}, "ollama": {"base_url": "b"}},
            azure_endpoint="https://x",
            api_version="legacy",
        )
        assert result["azure-responses"] == {"azure_endpoint": "https://x", "api_version": "explicit"}
        assert result["ollama"] == {"base_url": "b"}

    def test_other_providers_are_unchanged(self):
        providers = {"ollama": {"base_url": "b"}}
        result = translated_providers(LLMProvider.OPENAI, providers, azure_endpoint="ignored")
        assert result == providers
        assert result is not providers
