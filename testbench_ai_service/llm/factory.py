import os
from typing import Any

from testbench_ai_service.llm.base import AzureAuthMethod, LLMClient, LLMProvider, RoutingFamily
from testbench_ai_service.llm.pydantic_ai import (
    CUSTOM_PREFIX,
    PydanticAIClient,
    api_key_env_names,
    provider_auth_method,
    resolve_provider_entra_credentials,
)
from testbench_ai_service.llm.translation import (
    default_prefix,
    model_prefix,
    qualify_model,
    service_name,
    translated_providers,
)
from testbench_ai_service.log import logger
from testbench_ai_service.models.config import LLMConfig, resolved_extra_models

# The configured provider a service is reported as in the console; every other
# service runs on a provider only pydantic_ai names.
_SERVICE_PROVIDERS = {
    "openai": LLMProvider.OPENAI,
    "azure_openai": LLMProvider.AZURE_OPENAI,
    "anthropic": LLMProvider.ANTHROPIC,
    CUSTOM_PREFIX: LLMProvider.CUSTOM,
}


class LLMFactory:
    """
    Creates and caches the LLM client of every project (ADR 0005).

    Every provider runs through one ``PydanticAIClient``. One base client is
    cached per project, and one globally; it holds the providers and their
    connections, built from the configuration's connection fields, which a
    request cannot change. Each call to ``get_client`` returns a copy carrying
    that request's model, provider and settings.
    """

    def __init__(self) -> None:
        self._clients: dict[str | None, PydanticAIClient] = {}

    def init_clients(self, configs: list[LLMConfig]):
        """
        Create the global client, so a broken configuration fails at startup.

        For 'openai', 'anthropic' and 'azure_openai' the provider is built too,
        so a missing API key or Entra ID credential stops the start as it did
        before ADR 0005; other providers are built on first use.
        """
        for config in configs:
            client = self.get_client(config)
            prefix = default_prefix(config.provider)
            if prefix is not None and prefix != CUSTOM_PREFIX:
                client.get_provider(prefix)

    def get_client(
        self, config: LLMConfig, prompt_model: str | None = None, project_name: str | None = None
    ) -> PydanticAIClient:
        """
        Return the client for a project (or the global one) with this request's settings.

        Raises:
            ValueError: If the run's model, config model before prompt model as in
                'Agent.get_ai_response', has no prefix and no rule gives it one.
        """
        run_model = config.model or prompt_model
        if run_model is not None:
            qualify_model(run_model, config.provider)

        if project_name not in self._clients:
            self._clients[project_name] = self._create_client(config, project_name)
        return self._clients[project_name].with_request_config(
            model=config.model or "",
            settings=config.settings,
            timeout=config.timeout,
            max_retries=config.max_retries,
            provider=config.provider,
            model_settings=config.model_settings or {},
            deployment_mapping=self._get_deployment_mapping(config) or {},
            families=self._families(config),
        )

    def qualify(self, config: LLMConfig, model: str) -> str:
        """*model* as "<provider>:<model_name>", as the client will call it."""
        return qualify_model(model, config.provider)

    def service(self, config: LLMConfig, model: str) -> str:
        """The service *model* runs on, as usage statistics and the job log name it."""
        return service_name(model_prefix(self.qualify(config, model)))

    def resolve_provider(self, config: LLMConfig, prompt_model: str | None) -> LLMProvider:
        """The configured provider the console reports for *prompt_model*.

        OpenAI, Azure OpenAI, Anthropic and custom models are reported as such;
        a model of any other service as 'pydantic_ai'.
        """
        if prompt_model is None:
            return config.provider
        return _SERVICE_PROVIDERS.get(self.service(config, prompt_model), LLMProvider.PYDANTIC_AI)

    def uses_entra_id(self, config: LLMConfig, model: str) -> bool:
        """Whether a call to *model* authenticates via Entra ID instead of an API key."""
        prefix = model_prefix(self.qualify(config, model))
        try:
            auth_method = provider_auth_method(self._providers(config), prefix)
        except ValueError:
            return False
        return auth_method == AzureAuthMethod.ENTRA_ID

    def credential_env_names(
        self, config: LLMConfig, model: str, project_name: str | None
    ) -> list[str]:
        """The environment variables a call to *model* takes its API key from, project's first."""
        if self.uses_entra_id(config, model):
            return []
        return api_key_env_names(model_prefix(self.qualify(config, model)), project_name)

    def has_project_credential(
        self,
        project_name: str,
        provider: LLMProvider,
        config: LLMConfig,
        model: str | None = None,
    ) -> bool:
        """Whether a call to *model* uses a credential of the project rather than the global one.

        A reporting aid for the console: a lookup that raises counts as "no
        project credential", and the real failure surfaces on the call itself.
        *provider* is kept for the callers; the model decides.
        """
        if model is None:
            model = config.model
        if model is None:
            return False
        try:
            if self.uses_entra_id(config, model):
                return resolve_provider_entra_credentials(project_name)[1]
            names = self.credential_env_names(config, model, project_name)
        except Exception:
            return False
        # With a project, the project's variable comes first; alone it is the global one.
        return len(names) > 1 and bool(os.getenv(names[0]))

    async def close_clients(self):
        """
        Close all cached clients.
        """
        for client in self._clients.values():
            await client.close()

    def _providers(self, config: LLMConfig) -> dict[str, dict[str, Any]]:
        """The configuration's 'providers', with the 'azure_openai' fields translated in."""
        return translated_providers(
            config.providers,
            azure_endpoint=config.azure_endpoint,
            api_version=config.api_version,
            auth_method=config.auth_method,
        )

    def _create_client(self, config: LLMConfig, project_name: str | None) -> PydanticAIClient:
        """
        Create the cached base client for a project (or globally).
        """
        logger.debug(
            "Creating LLM client%s for provider '%s'.",
            f" for project '{project_name}'" if project_name else "",
            config.provider,
        )
        return PydanticAIClient(
            model=config.model or "",
            provider=config.provider,
            providers=self._providers(config),
            settings=config.settings,
            model_settings=config.model_settings,
            deployment_mapping=self._get_deployment_mapping(config),
            families=self._families(config),
            class_path=config.class_path,
            project_name=project_name,
            timeout=config.timeout,
            max_retries=config.max_retries,
        )

    def _families(self, config: LLMConfig) -> dict[str, RoutingFamily]:
        """The family of every model 'extra_models' names."""
        return {name: entry.routing for name, entry in resolved_extra_models(config).items()}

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


__all__ = ["LLMClient", "LLMFactory"]
