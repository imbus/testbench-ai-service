import os
import re
from typing import Any

from testbench_ai_service.llm.anthropic import AnthropicClient
from testbench_ai_service.llm.azure_auth import (
    EntraIdCredentials,
    create_token_provider,
    resolve_entra_credentials,
)
from testbench_ai_service.llm.base import AzureAuthMethod, LLMClient, LLMProvider, RoutingFamily
from testbench_ai_service.llm.credentials import get_api_key, get_project_api_key, uses_entra_id
from testbench_ai_service.llm.openai import AzureOpenAIClient, OpenAIClient
from testbench_ai_service.llm.pydantic_ai import (
    PydanticAIClient,
    api_key_env_names,
    model_provider,
    provider_auth_method,
    resolve_provider_entra_credentials,
)
from testbench_ai_service.log import logger
from testbench_ai_service.models.config import LLMConfig, resolved_extra_models
from testbench_ai_service.utils.import_utils import load_class_from_path
from testbench_ai_service.utils.naming import normalize_project_name

Credential = str | EntraIdCredentials | None


class LLMFactory:
    """
    Manages creation, caching, and retrieval of LLM clients for multiple LLM providers.
    """

    def __init__(self) -> None:
        # Keyed by (provider, auth method): 'auth_method' is per-project
        # overridable, so a provider alone would let a project configured for
        # Entra ID get a cache hit on the API-key client built at startup.
        self._clients: dict[tuple[LLMProvider, AzureAuthMethod], LLMClient] = {}
        self._project_clients: dict[tuple[str, LLMProvider], LLMClient] = {}

    def init_clients(self, configs: list[LLMConfig]):
        """
        Initialize and cache global clients for the given LLM provider configurations.
        """
        for config in configs:
            self.get_client(config)

    def get_client(
        self, config: LLMConfig, prompt_model: str | None = None, project_name: str | None = None
    ) -> LLMClient:
        """
        Retrieve a client instance for the specified provider and (optionally) project.

        The provider is resolved from `prompt_model` when possible (via model-name prefix),
        falling back to `config.provider`.

        If a project name is provided, this method checks for an existing client instance specific
        to that project. If none exists, it attempts to retrieve a project-specific API key.
        If the API key exists, it creates a new client, caches it and returns it.

        If no project name is given, this method checks for a global (default) client for the provider.
        If not already created, it retrieves the API key for the provider, creates the client, caches it and returns it.
        """
        provider = self._resolve_provider(config, prompt_model)
        if provider == LLMProvider.PYDANTIC_AI:
            return self._get_pydantic_ai_client(config, prompt_model, project_name)

        # If a project name is provided, handle project-specific client retrieval/creation
        if project_name is not None:
            # Check if a project-specific client already exists
            key = (project_name, provider)
            if key in self._project_clients:
                return self._project_clients[key]
            # Attempt to retrieve a project-specific credential
            credential = self._get_project_credential(project_name, provider, config)
            if credential is not None:
                # Create, cache, and return the new project-specific client
                self._project_clients[key] = self._create_client(provider, config, credential)
                return self._project_clients[key]

        # If no global client for provider/auth method is found, retrieve the
        # credential and create the client
        global_key = (provider, config.auth_method)
        if global_key not in self._clients:
            credential = self._get_credential(provider, config)
            self._clients[global_key] = self._create_client(provider, config, credential)

        return self._clients[global_key]

    def has_project_credential(
        self,
        project_name: str,
        provider: LLMProvider,
        config: LLMConfig,
        model: str | None = None,
    ) -> bool:
        """Whether a project-specific credential exists for this provider.

        A thin wrapper over the exact call ``get_client`` makes, so the console
        can report which credential a run used without restating the
        environment-variable naming rules (design D4). A credential resolver
        that raises is reported as "no project credential" rather than
        propagating: this is a reporting aid, and the real failure surfaces on
        the call itself.

        For PYDANTIC_AI the key depends on the provider prefix of *model*.
        """
        if provider == LLMProvider.PYDANTIC_AI:
            if model is None:
                return False
            prefix = model_provider(model)
            try:
                if provider_auth_method(config.providers, prefix) == AzureAuthMethod.ENTRA_ID:
                    return resolve_provider_entra_credentials(project_name)[1]
            except Exception:
                return False
            return bool(os.getenv(api_key_env_names(prefix, project_name)[0]))
        try:
            return self._get_project_credential(project_name, provider, config) is not None
        except Exception:
            return False

    def resolve_provider(self, config: LLMConfig, prompt_model: str | None) -> LLMProvider:
        """Which provider this model routes to -- the same answer get_client uses.

        Public because the console reports the resolved route back to the
        operator (design D4) and must not reach into a private method to do
        it. Delegates rather than reimplements: a second copy of the prefix
        rules would be a second thing to keep in step.
        """
        return self._resolve_provider(config, prompt_model)

    async def close_clients(self):
        """
        Close all cached clients.
        """
        all_clients = list(self._clients.values()) + list(self._project_clients.values())
        for client in all_clients:
            await client.close()

    def _is_openai_model(self, model_name: str) -> bool:
        """
        Return True for OpenAI model names: gpt-* prefix or o-series (o1, o3, o4-mini, …).
        """
        return model_name.startswith("gpt-") or bool(re.match(r"^o\d+", model_name))

    def _resolve_provider(self, config: LLMConfig, prompt_model: str | None) -> LLMProvider:
        """
        Determine the LLM provider from the model name, falling back to `config.provider`.

        When the model is an OpenAI model (gpt-* or o-series), the configured provider is
        preserved if it is OPENAI or AZURE_OPENAI, so Azure deployments are routed correctly.
        For Claude models the provider is always ANTHROPIC regardless of config.
        PYDANTIC_AI is never rerouted: it serves every model through its
        "<provider>:<model_name>" prefix, OpenAI and Claude models included.
        """
        if config.provider == LLMProvider.PYDANTIC_AI:
            return LLMProvider.PYDANTIC_AI
        if prompt_model is not None:
            if self._is_openai_model(prompt_model):
                if config.provider == LLMProvider.AZURE_OPENAI:
                    return config.provider
                return LLMProvider.OPENAI
            if prompt_model.startswith("claude-"):
                return LLMProvider.ANTHROPIC
        return config.provider

    def _get_api_key(self, provider: LLMProvider) -> str | None:
        """
        Load the API key from environment variables using the pattern '{PROVIDER}_API_KEY'.
        """
        return get_api_key(provider)

    def _normalize_project_name(self, project_name: str) -> str:
        """
        Replace all non-alphanumeric characters with underscores, then uppercase
        """
        return normalize_project_name(project_name)

    def _get_project_api_key(self, project_name: str, provider: LLMProvider) -> str | None:
        """
        Load the project API key from environment variables using the pattern '{NORMALIZED_PROJECT_NAME}_{PROVIDER}_API_KEY'.
        """
        return get_project_api_key(project_name, provider)

    def _uses_entra_id(self, provider: LLMProvider, config: LLMConfig) -> bool:
        """
        Return True when this provider/config combination authenticates via Entra ID.
        """
        return uses_entra_id(provider, config)

    def _get_pydantic_ai_client(
        self, config: LLMConfig, prompt_model: str | None, project_name: str | None
    ) -> LLMClient:
        """
        Return a per-request PydanticAIClient for the project, or the global one.

        One base client is cached per project (and one globally) and holds the
        providers with their connections. API keys are not resolved here: the
        client looks them up lazily per provider type, project key first. Each
        call gets a copy carrying this request's model and settings, so request
        settings never leak into the cached client.
        """
        # Same precedence as 'Agent.get_ai_response': config model over prompt model.
        self._check_pydantic_ai_model(config.model or prompt_model)

        base: LLMClient
        if project_name is not None:
            key = (project_name, LLMProvider.PYDANTIC_AI)
            if key not in self._project_clients:
                self._project_clients[key] = self._create_pydantic_ai_client(config, project_name)
            base = self._project_clients[key]
        else:
            global_key = (LLMProvider.PYDANTIC_AI, config.auth_method)
            if global_key not in self._clients:
                self._clients[global_key] = self._create_pydantic_ai_client(config, None)
            base = self._clients[global_key]

        assert isinstance(base, PydanticAIClient)
        return base.with_request_config(
            model=config.model or "",
            settings=config.settings,
            timeout=config.timeout,
            max_retries=config.max_retries,
        )

    def _create_pydantic_ai_client(
        self, config: LLMConfig, project_name: str | None
    ) -> PydanticAIClient:
        """
        Create the cached base PydanticAIClient for a project (or globally).
        """
        if (config.model_extra or {}).get("deployment_mapping") is not None:
            logger.warning(
                "Ignoring 'deployment_mapping' for provider 'pydantic_ai'%s. Use the Azure "
                "deployment name in the model instead, e.g. 'azure:<deployment>'.",
                f" (project '{project_name}')" if project_name else "",
            )
        return PydanticAIClient(
            model=config.model or "",
            providers=config.providers,
            settings=config.settings,
            project_name=project_name,
            timeout=config.timeout,
            max_retries=config.max_retries,
        )

    def _check_pydantic_ai_model(self, model: str | None) -> None:
        """
        Reject models without the "<provider>:" prefix pydantic-ai needs to pick a provider.
        """
        if model is not None and ":" not in model:
            raise ValueError(
                f"Model '{model}' has no provider prefix. Provider 'pydantic_ai' expects "
                "'<provider>:<model_name>', e.g. 'openai:gpt-4o' or 'ollama:qwen3'."
            )

    def _get_credential(self, provider: LLMProvider, config: LLMConfig) -> Credential:
        """
        Load the global credential for the provider: Entra ID credentials or an API key.
        """
        if self._uses_entra_id(provider, config):
            return resolve_entra_credentials(None)
        return self._get_api_key(provider)

    def _get_project_credential(
        self, project_name: str, provider: LLMProvider, config: LLMConfig
    ) -> Credential:
        """
        Load the project-specific credential, or None to fall back to the global one.
        """
        if self._uses_entra_id(provider, config):
            return resolve_entra_credentials(project_name)
        return self._get_project_api_key(project_name, provider)

    def _create_client(
        self,
        provider: LLMProvider,
        config: LLMConfig,
        credential: Credential,
    ) -> LLMClient:
        """
        Create an LLM client instance using the given LLMConfig and credential.
        """
        common_kwargs = self._get_common_client_kwargs(config, provider)

        if provider == LLMProvider.OPENAI:
            return OpenAIClient(api_key=self._as_api_key(credential), **common_kwargs)

        if provider == LLMProvider.AZURE_OPENAI:
            assert config.azure_endpoint is not None
            assert config.api_version is not None
            return self._create_azure_client(config, credential, common_kwargs)

        if provider == LLMProvider.ANTHROPIC:
            return AnthropicClient(api_key=self._as_api_key(credential), **common_kwargs)

        if provider == LLMProvider.CUSTOM:
            assert config.class_path is not None
            client_class: type[LLMClient] = load_class_from_path(config.class_path)
            return client_class(self._as_api_key(credential), **common_kwargs)

        raise NotImplementedError(f"Unsupported LLM provider: '{provider}'.")

    def _as_api_key(self, credential: Credential) -> str | None:
        """
        Narrow a credential to an API key, rejecting Entra ID credentials.
        """
        if isinstance(credential, EntraIdCredentials):
            raise ValueError("Entra ID credentials are only supported for provider 'azure_openai'.")
        return credential

    def _create_azure_client(
        self,
        config: LLMConfig,
        credential: Credential,
        common_kwargs: dict[str, Any],
    ) -> LLMClient:
        """
        Create an Azure OpenAI client using either Entra ID or an API key.
        """
        # Resolved before the credential is created: a malformed
        # 'deployment_mapping' raises here, and doing that first means there is
        # no open credential session to leak.
        deployment_mapping = self._get_deployment_mapping(config)

        api_key: str | None = None
        azure_credential = None
        token_provider = None

        if isinstance(credential, EntraIdCredentials):
            azure_credential, token_provider = create_token_provider(credential)
            logger.info(
                "Azure OpenAI client for endpoint '%s' authenticates via Entra ID "
                "(tenant '%s', client '%s').",
                config.azure_endpoint,
                credential.tenant_id,
                credential.client_id,
            )
        else:
            api_key = self._as_api_key(credential)
            logger.info(
                "Azure OpenAI client for endpoint '%s' authenticates via API key.",
                config.azure_endpoint,
            )

        assert config.azure_endpoint is not None
        assert config.api_version is not None
        return AzureOpenAIClient(
            api_key=api_key,
            azure_endpoint=config.azure_endpoint,
            api_version=config.api_version,
            deployment_mapping=deployment_mapping,
            azure_ad_token_provider=token_provider,
            credential=azure_credential,
            **common_kwargs,
        )

    def _get_common_client_kwargs(self, config: LLMConfig, provider: LLMProvider) -> dict[str, Any]:
        """Kwargs passed to every provider SDK client.

        'timeout' and 'max_retries' are declared fields (the console renders
        them), so they are read off the model. Only an explicitly-set value is
        forwarded: passing None would override the SDK's own default with
        nothing. '_strict_response_validation' stays undeclared -- it is a
        private SDK flag, not a configuration surface -- so it still comes from
        model_extra.

        'model_routing' is filtered to *provider* so an OpenAI entry never
        reaches the Anthropic client, and is omitted entirely when empty: a
        third-party CUSTOM client should see exactly the kwargs it saw before
        this field existed.

        It is never forwarded to CUSTOM at all, empty or not. `_create_client`
        splats these kwargs into a class the operator named, and a third-party
        `__init__` that spells out `timeout` and `max_retries` without a
        `**kwargs` catch-all raises TypeError on an unexpected one -- at
        `init_clients` during startup and at every `reload.apply`, taking down
        all four production agents rather than just the console. Nothing is
        lost: a CUSTOM client implements its own dispatch, so the routing
        family is decorative there, which is why `fallback` is the only value
        ALLOWED_ROUTING permits for it (design 5.3).
        """
        kwargs: dict[str, Any] = {}
        if config.timeout is not None:
            kwargs["timeout"] = config.timeout
        if config.max_retries is not None:
            kwargs["max_retries"] = config.max_retries

        if provider != LLMProvider.CUSTOM:
            model_routing: dict[str, RoutingFamily] = {
                name: entry.routing
                for name, entry in resolved_extra_models(config).items()
                if entry.provider == provider
            }
            if model_routing:
                kwargs["model_routing"] = model_routing

        extra = config.model_extra or {}
        if "_strict_response_validation" in extra:
            kwargs["_strict_response_validation"] = extra["_strict_response_validation"]
        return kwargs

    def _get_deployment_mapping(self, config: LLMConfig) -> dict[str, str] | None:
        extra = config.model_extra or {}
        deployment_mapping = extra.get("deployment_mapping")

        if deployment_mapping is None:
            return None

        if not isinstance(deployment_mapping, dict):
            raise ValueError(
                "'deployment_mapping' must be a dictionary mapping deployment names to canonical model names."
            )

        if not all(
            isinstance(deployment_name, str) and isinstance(canonical_model, str)
            for deployment_name, canonical_model in deployment_mapping.items()
        ):
            raise ValueError(
                "'deployment_mapping' must only contain string keys and string values."
            )

        return deployment_mapping
