"""The old provider configuration, translated into the pydantic-ai form (ADR 0005).

``provider`` names the default prefix; a model without a prefix gets one by the
name rules the old factory routed on; the ``azure_openai`` connection fields
move into ``providers.azure-responses``. Everything here is a pure function, so
the whole translation is tested without a client.
"""

import re
from typing import Any

from testbench_ai_service.llm.base import AzureAuthMethod, LLMProvider

AZURE_PREFIX = "azure-responses"

_DEFAULT_PREFIXES: dict[LLMProvider, str | None] = {
    LLMProvider.OPENAI: "openai",
    LLMProvider.ANTHROPIC: "anthropic",
    LLMProvider.AZURE_OPENAI: AZURE_PREFIX,
    LLMProvider.CUSTOM: "custom",
    # Every model names its prefix, or one of the name rules gives it one.
    LLMProvider.PYDANTIC_AI: None,
}

# Model prefixes that run on the same service as another one. The service names
# the API key's environment variable and the row of the usage statistics.
_SERVICES = {
    "openai-chat": "openai",
    "openai-responses": "openai",
    "azure": "azure_openai",
    AZURE_PREFIX: "azure_openai",
}

_OPENAI_NAME = re.compile(r"^(gpt-|o\d)")


def default_prefix(provider: LLMProvider) -> str | None:
    """The prefix a model gets when no name rule claims it; None for 'pydantic_ai'."""
    return _DEFAULT_PREFIXES[provider]


def service_name(prefix: str) -> str:
    """The service behind *prefix*: 'openai-chat' is 'openai', 'azure-responses' 'azure_openai'."""
    return _SERVICES.get(prefix, prefix)


def model_prefix(model: str) -> str:
    """The "<provider>" part of a "<provider>:<model_name>" string."""
    return model.split(":", 1)[0]


def qualify_model(model: str, provider: LLMProvider) -> str:
    """
    Return *model* as "<provider>:<model_name>".

    A model that names its prefix is returned as it is. Otherwise 'gpt-*' and
    'o<digit>*' go to OpenAI, or to Azure when *provider* is 'azure_openai',
    'claude-*' goes to Anthropic, and anything else gets the default prefix.

    Raises:
        ValueError: With provider 'pydantic_ai', for a model no rule claims.
    """
    if ":" in model:
        return model
    if _OPENAI_NAME.match(model):
        prefix = AZURE_PREFIX if provider == LLMProvider.AZURE_OPENAI else "openai"
    elif model.startswith("claude-"):
        prefix = "anthropic"
    else:
        prefix = default_prefix(provider)  # type: ignore[assignment]
    if prefix is None:
        raise ValueError(
            f"Model '{model}' has no provider prefix. Provider 'pydantic_ai' expects "
            "'<provider>:<model_name>', e.g. 'openai:gpt-4o' or 'ollama:qwen3'."
        )
    return f"{prefix}:{model}"


def translated_providers(
    providers: dict[str, dict[str, Any]] | None,
    azure_endpoint: str | None = None,
    api_version: str | None = None,
    auth_method: AzureAuthMethod = AzureAuthMethod.API_KEY,
) -> dict[str, dict[str, Any]]:
    """
    Return *providers* with the 'azure_openai' connection fields added.

    When 'azure_endpoint' or 'api_version' is set, they and 'auth_method'
    become the 'azure-responses' entry, whatever the provider: a request may
    switch to 'azure_openai', and the client cached for the project must not
    depend on which request came first. A key the operator set in
    'providers.azure-responses' itself wins.
    """
    result = {name: dict(args) for name, args in (providers or {}).items()}
    if not azure_endpoint and not api_version:
        return result
    legacy: dict[str, Any] = {}
    if azure_endpoint:
        legacy["azure_endpoint"] = azure_endpoint
    if api_version:
        legacy["api_version"] = api_version
    if auth_method != AzureAuthMethod.API_KEY:
        legacy["auth_method"] = auth_method.value
    result[AZURE_PREFIX] = {**legacy, **result.get(AZURE_PREFIX, {})}
    return result
