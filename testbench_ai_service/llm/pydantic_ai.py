import copy
import inspect
import os
from collections.abc import Sequence
from typing import Any, TypeVar, cast

import pydantic_ai
from pydantic import BaseModel, ValidationError
from pydantic_ai import Agent, NativeOutput, capture_run_messages
from pydantic_ai.direct import model_request
from pydantic_ai.exceptions import (
    ModelAPIError,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
    UserError,
)
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    SystemPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import Model, infer_model
from pydantic_ai.providers import Provider, infer_provider_class
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import RequestUsage, RunUsage, UsageLimits

from testbench_ai_service.llm.azure_auth import (
    EntraIdCredentials,
    create_token_provider,
    resolve_entra_credentials,
)
from testbench_ai_service.llm.base import (
    AzureAuthMethod,
    LLMClient,
    LLMProvider,
    LLMResult,
    RoutingFamily,
    StructuredResult,
    TokenUsage,
    ToolLimits,
    ToolLoopLimitError,
    ToolLoopResult,
    ToolsNotSupportedError,
    attach_spent_usage,
)
from testbench_ai_service.llm.custom import CustomModel, build_custom_model
from testbench_ai_service.llm.families import (
    BUILTIN_FAMILIES,
    bare_model_name,
    family_defaults,
    family_settings,
)
from testbench_ai_service.llm.translation import (
    AZURE_PREFIX,
    model_prefix,
    qualify_model,
    service_name,
)
from testbench_ai_service.log import logger
from testbench_ai_service.models.prompt import Message
from testbench_ai_service.utils.naming import normalize_project_name
from testbench_ai_service.utils.structured_output import (
    StructuredOutputError,
    parse_structured_output,
)

# Keep the agent's start banner out of the service's terminal output.
pydantic_ai.BANNER_ENABLED = False

T = TypeVar("T")

# Provider prefixes that can authenticate via Microsoft Entra ID instead of an API key,
# and whose freely named deployments 'deployment_mapping' maps to canonical models.
ENTRA_ID_PROVIDERS = frozenset({"azure", AZURE_PREFIX})
AZURE_PREFIXES = ENTRA_ID_PROVIDERS

CUSTOM_PREFIX = "custom"

# What providers call the reasoning part of the output tokens in their usage details.
_REASONING_DETAILS = ("reasoning_tokens", "thoughts_tokens", "thinking_tokens")

# pydantic-ai greets a first agent run on a terminal with a banner and, from then on, checks
# https://info.pydantic.dev daily for updates. A service started in a console must neither
# write that into its log nor call out without the operator knowing; the flag stops both.
pydantic_ai.BANNER_ENABLED = False


class MissingAPIKeyError(ValueError):
    """No API key for a provider that needs one was found in the environment."""


def api_key_env_stem(provider_name: str) -> str:
    """
    Return the env var stem of the key for ``provider_name``.

    The stem names the service behind the prefix, not the prefix itself:
    "openai", "openai-chat" and "openai-responses" all map to "OPENAI";
    "azure" and "azure-responses" map to "AZURE_OPENAI", the name the service
    uses for Azure keys.
    """
    return normalize_project_name(service_name(provider_name))


def api_key_env_names(provider_name: str, project_name: str | None = None) -> list[str]:
    """Return the env vars searched for the key of ``provider_name``, the project's first."""
    stem = api_key_env_stem(provider_name)
    names = [f"{stem}_API_KEY"]
    if project_name:
        names.insert(0, f"{normalize_project_name(project_name)}_{stem}_API_KEY")
    return names


def model_provider(model: str) -> str:
    """Return the provider prefix of a "<provider>:<model_name>" string."""
    return model_prefix(model)


def provider_auth_method(
    providers: dict[str, dict[str, Any]] | None, provider_name: str
) -> AzureAuthMethod:
    """
    Return how ``provider_name`` authenticates, from its 'auth_method' in ``providers``.

    Raises:
        ValueError: If 'auth_method' is unknown, or 'entra_id' for a provider
            other than those in ``ENTRA_ID_PROVIDERS``.
    """
    value = (providers or {}).get(provider_name, {}).get("auth_method", AzureAuthMethod.API_KEY)
    try:
        auth_method = AzureAuthMethod(value)
    except ValueError:
        allowed = ", ".join(f"'{method.value}'" for method in AzureAuthMethod)
        raise ValueError(
            f"Unknown 'auth_method' '{value}' for provider '{provider_name}'. Allowed: {allowed}."
        ) from None
    if auth_method == AzureAuthMethod.ENTRA_ID and provider_name not in ENTRA_ID_PROVIDERS:
        allowed = ", ".join(f"'{name}'" for name in sorted(ENTRA_ID_PROVIDERS))
        raise ValueError(
            f"'auth_method = entra_id' is not supported for provider '{provider_name}'. "
            f"Only for: {allowed}."
        )
    return auth_method


def resolve_provider_entra_credentials(
    project_name: str | None,
) -> tuple[EntraIdCredentials, bool]:
    """
    Return the Entra ID credentials for a project, and whether they are its own.

    A project without credentials of its own uses the global ones.

    Raises:
        ValueError: If the credentials are partially set, or no global ones exist.
    """
    if project_name is not None:
        credentials = resolve_entra_credentials(project_name)
        if credentials is not None:
            return credentials, True
    credentials = resolve_entra_credentials(None)
    assert credentials is not None  # the global lookup raises instead
    return credentials, False


class PydanticAIClient(LLMClient):
    """The service's LLM client, for every provider pydantic-ai supports (ADR 0005).

    The model is given as "<provider>:<model_name>", e.g. "ollama:qwen3",
    "openai:gpt-4o" or "azure:<deployment>". A model without a prefix gets one
    from ``qualify_model``: by its name, else by the configured ``provider``.

    Each call's settings are, weakest first: the defaults of the model's family,
    ``settings``, the model's entry in ``model_settings``, and the call's own
    keyword arguments. The family then turns ``thinking`` into the exact values
    the model expects. The non-secret kwargs for each
    provider come from ``providers``, keyed by the same prefix:

        providers = {
            "ollama": {"base_url": "http://ollama.internal:11434/v1"},
            "azure": {"azure_endpoint": "...", "api_version": "2024-10-21"},
        }

    API keys come only from the environment, looked up when a provider is first
    used: '{PROJECT}_{TYPE}_API_KEY' first if a project is set, then
    '{TYPE}_API_KEY', where TYPE is ``api_key_env_stem(prefix)``. Without a key
    the provider falls back to its own defaults (e.g. an Ollama without auth).

    Azure can authenticate via Microsoft Entra ID instead, with
    ``auth_method = "entra_id"`` in its provider config. The service principal
    then comes from '{PROJECT}_AZURE_TENANT_ID' / '_CLIENT_ID' / '_CLIENT_SECRET',
    or the same names without the project prefix.

    Providers are created lazily on first use and reused afterwards, also by the
    per-request copies from ``with_request_config``.
    """

    def __init__(
        self,
        *,
        model: str = "",
        provider: LLMProvider = LLMProvider.PYDANTIC_AI,
        providers: dict[str, dict[str, Any]] | None = None,
        settings: dict[str, Any] | None = None,
        model_settings: dict[str, dict[str, Any]] | None = None,
        deployment_mapping: dict[str, str] | None = None,
        families: dict[str, RoutingFamily] | None = None,
        class_path: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
        project_name: str | None = None,
        **kwargs: Any,
    ):
        """
        Args:
            model: The model of the run, used when a call names none.
            provider: The configured provider; it gives models without a prefix one.
            providers: Connection settings per provider prefix, without secrets.
            settings: Model settings for every call.
            model_settings: Model settings per model, keyed with or without prefix.
            deployment_mapping: Azure deployment name -> canonical model.
            families: Model family per model name, for models the lists do not know.
            class_path: The custom model or client for "custom:<name>" models.
            timeout: Seconds to wait for a response; part of the settings.
            max_retries: Retries of a failed request; part of the settings.
            project_name: The project whose API keys are looked up first.
        """
        self.model = model
        self.provider = provider
        self.project_name = project_name
        self.providers = self._without_api_keys(providers or {})
        self.settings = self._build_settings(settings, timeout, max_retries)
        self.model_settings = model_settings or {}
        self.deployment_mapping = deployment_mapping or {}
        self.families = families or {}
        self.class_path = class_path
        # Only an old LLMClient behind 'class_path' takes these as constructor arguments.
        self._client_kwargs = {
            name: value
            for name, value in (("timeout", timeout), ("max_retries", max_retries))
            if value is not None
        }
        self._provider_cache: dict[str, Provider[Any]] = {}
        self._custom_models: dict[str, CustomModel] = {}
        # Clients and credentials built here for a provider, which the provider
        # does not close itself. Shared with the per-request copies like the cache.
        self._owned_resources: list[Any] = []

    @staticmethod
    def _build_settings(
        settings: dict[str, Any] | None, timeout: float | None, max_retries: int | None
    ) -> ModelSettings:
        result = cast(ModelSettings, dict(settings or {}))
        if timeout is not None:
            result.setdefault("timeout", timeout)
        if max_retries is not None:
            result.setdefault("max_retries", max_retries)  # type: ignore[typeddict-item]
        return result

    def _without_api_keys(self, providers: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
        """Drop 'api_key' from the provider config, warning once: keys come only from env."""
        result = {}
        for provider_name, config_args in providers.items():
            args = dict(config_args)
            if args.pop("api_key", None) is not None:
                logger.warning(
                    "Ignoring 'api_key' in the config of provider '%s'. Set the API key in "
                    "the environment variable %s instead.",
                    provider_name,
                    " or ".join(f"'{name}'" for name in self.api_key_env_names(provider_name)),
                )
            result[provider_name] = args
        return result

    def with_request_config(
        self,
        model: str = "",
        settings: dict[str, Any] | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
        *,
        provider: LLMProvider | None = None,
        model_settings: dict[str, dict[str, Any]] | None = None,
        deployment_mapping: dict[str, str] | None = None,
        families: dict[str, RoutingFamily] | None = None,
    ) -> "PydanticAIClient":
        """
        Return a copy with this request's model, provider and settings.

        The copy shares the providers, custom models and their connections with
        this client, so request settings apply per call without changing the
        cached client. What is not given keeps this client's value.
        """
        derived = copy.copy(self)
        derived.model = model
        derived.settings = self._build_settings(settings, timeout, max_retries)
        if provider is not None:
            derived.provider = provider
        if model_settings is not None:
            derived.model_settings = model_settings
        if deployment_mapping is not None:
            derived.deployment_mapping = deployment_mapping
        if families is not None:
            derived.families = families
        return derived

    def resolve_model(self, model: str | None = None) -> str:
        """Return *model*, or the run's model, as "<provider>:<model_name>"."""
        model_name = model or self.model
        if not model_name:
            raise ValueError("No model given. Expected '<provider>:<model_name>'.")
        return qualify_model(model_name, self.provider)

    def canonical_model(self, model: str) -> str | None:
        """The canonical model an Azure deployment stands for, if 'deployment_mapping' names one."""
        qualified = self.resolve_model(model)
        if model_prefix(qualified) not in AZURE_PREFIXES:
            return None
        return self.deployment_mapping.get(bare_model_name(qualified))

    def model_family(self, model: str) -> RoutingFamily:
        """The family of *model*: configured, else by its canonical or own name, else fallback.

        'extra_models' may name an Azure deployment or the canonical model it stands for.
        """
        qualified = self.resolve_model(model)
        bare = bare_model_name(qualified)
        canonical = self.canonical_model(qualified)
        for name in (qualified, bare, canonical):
            if name is not None and name in self.families:
                return self.families[name]
        for name in (canonical, bare):
            if name is not None and name in BUILTIN_FAMILIES:
                return BUILTIN_FAMILIES[name]
        return RoutingFamily.FALLBACK

    def settings_for(self, model: str, overrides: dict[str, Any] | None = None) -> ModelSettings:
        """
        Return the settings of a call to *model*.

        Weakest first: the family's defaults, ``settings``, the model's entry in
        ``model_settings`` (the one with prefix over the one without) and the
        valid model settings among *overrides*.
        """
        qualified = self.resolve_model(model)
        family = self.model_family(qualified)
        result = family_defaults(family, service_name(model_prefix(qualified)))
        result.update(self.settings)
        result.update(self.model_settings.get(bare_model_name(qualified), {}))
        result.update(self.model_settings.get(qualified, {}))
        result.update(
            {k: v for k, v in (overrides or {}).items() if k in ModelSettings.__annotations__}
        )
        return cast(ModelSettings, family_settings(family, result))

    def api_key_env_names(self, provider_name: str) -> list[str]:
        """Return the env vars searched for the key of ``provider_name``, in order."""
        return api_key_env_names(provider_name, self.project_name)

    def _find_api_key(self, provider_name: str) -> str | None:
        for env_name in self.api_key_env_names(provider_name):
            api_key = os.getenv(env_name)
            if api_key:
                return api_key
        return None

    def uses_entra_id(self, provider_name: str) -> bool:
        """Whether ``provider_name`` authenticates via Entra ID instead of an API key."""
        return provider_auth_method(self.providers, provider_name) == AzureAuthMethod.ENTRA_ID

    def provider_args(self, provider_name: str) -> dict[str, Any]:
        """Return the constructor kwargs for ``provider_name``, with its key from env."""
        args = dict(self.providers.get(provider_name, {}))
        args.pop("auth_method", None)
        if self.uses_entra_id(provider_name):
            return args
        api_key = self._find_api_key(provider_name)
        if api_key:
            provider_cls = infer_provider_class(provider_name)
            if "api_key" in inspect.signature(provider_cls.__init__).parameters:
                args["api_key"] = api_key
        return args

    def get_provider(self, provider_name: str) -> Provider[Any]:
        """Return the provider for a prefix, built on first use with its key or credential.

        Raises:
            MissingAPIKeyError: If the provider needs an API key and none is set.
            ValueError: If its Entra ID credentials are incomplete.
        """
        return self._get_provider(provider_name)

    def _get_provider(self, provider_name: str) -> Provider[Any]:
        """Build the provider with its configured kwargs, cached per name."""
        if provider_name not in self._provider_cache:
            if self.uses_entra_id(provider_name):
                self._provider_cache[provider_name] = self._create_entra_id_provider(provider_name)
                return self._provider_cache[provider_name]
            provider_cls = infer_provider_class(provider_name)
            args = self.provider_args(provider_name)
            try:
                provider = provider_cls(**args)
            except UserError as e:
                # pydantic-ai names the missing key's env var, e.g. 'OPENAI_API_KEY'.
                stem = api_key_env_stem(provider_name)
                if "api_key" not in args and f"{stem}_API_KEY" in str(e):
                    names = " or ".join(f"'{n}'" for n in self.api_key_env_names(provider_name))
                    raise MissingAPIKeyError(
                        f"No API key found for provider '{provider_name}'. "
                        f"Please set the environment variable {names}."
                    ) from e
                raise
            self._provider_cache[provider_name] = provider
        return self._provider_cache[provider_name]

    def _create_entra_id_provider(self, provider_name: str) -> Provider[Any]:
        """Build an Azure provider whose client fetches Entra ID tokens for each request."""
        # Imported here like azure-identity in 'create_token_provider': only Entra ID needs it.
        from openai import AsyncAzureOpenAI  # noqa: PLC0415

        credentials, _ = resolve_provider_entra_credentials(self.project_name)
        args = self.provider_args(provider_name)
        credential, token_provider = create_token_provider(credentials)
        try:
            openai_client = AsyncAzureOpenAI(**args, azure_ad_token_provider=token_provider)
            # Only the Azure providers in ENTRA_ID_PROVIDERS get here; they take 'openai_client'.
            provider_cls = cast(Any, infer_provider_class(provider_name))
            provider = cast(Provider[Any], provider_cls(openai_client=openai_client))
        except BaseException:
            self._owned_resources.append(credential)
            raise
        self._owned_resources.extend([openai_client, credential])
        logger.info(
            "Provider '%s' at '%s' authenticates via Entra ID (tenant '%s', client '%s')%s.",
            provider_name,
            args.get("azure_endpoint", "AZURE_OPENAI_ENDPOINT"),
            credentials.tenant_id,
            credentials.client_id,
            f" for project '{self.project_name}'" if self.project_name else "",
        )
        return provider

    def get_model(self, model: str | None = None) -> Model:
        """Resolve *model*, or the run's model, to a configured Model.

        An Azure deployment that 'deployment_mapping' maps to a canonical model
        gets that model's profile, so pydantic-ai shapes the request for it (for
        example sends the reasoning effort) although it does not know the name.
        """
        qualified = self.resolve_model(model)
        prefix = model_prefix(qualified)
        if prefix == CUSTOM_PREFIX:
            return self._get_custom_model(bare_model_name(qualified))
        resolved = infer_model(qualified, provider_factory=self._get_provider)
        canonical = self.canonical_model(qualified)
        if canonical is None:
            return resolved
        provider = self._get_provider(prefix)
        # An Azure model class (chat or responses), rebuilt with the canonical model's profile.
        model_cls = cast(Any, type(resolved))
        return cast(
            Model,
            model_cls(
                resolved.model_name, provider=provider, profile=provider.model_profile(canonical)
            ),
        )

    def _get_custom_model(self, model_name: str) -> Model:
        """Build the model 'class_path' names, cached per model name."""
        if model_name not in self._custom_models:
            if not self.class_path:
                raise ValueError(
                    f"Model '{CUSTOM_PREFIX}:{model_name}' needs 'class_path' in the LLM config."
                )
            self._custom_models[model_name] = build_custom_model(
                self.class_path,
                model_name,
                self.providers.get(CUSTOM_PREFIX, {}),
                self._client_kwargs,
            )
        return self._custom_models[model_name].model

    @staticmethod
    def _to_model_messages(messages: list[Message]) -> list[ModelMessage]:
        """Convert the service's Message list into pydantic-ai message history."""
        result: list[ModelMessage] = []
        for message in messages:
            if message.role == "assistant":
                result.append(ModelResponse(parts=[TextPart(content=message.content)]))
                continue
            part = (
                SystemPromptPart(content=message.content)
                if message.role == "system"
                else UserPromptPart(content=message.content)
            )
            if result and isinstance(result[-1], ModelRequest):
                result[-1].parts = [*result[-1].parts, part]
            else:
                result.append(ModelRequest(parts=[part]))
        return result

    async def query_llm(self, model: str, messages: list[Message], *args, **kwargs) -> str:
        """Send ``messages`` to ``model`` and return the response text.

        Extra kwargs that are valid model settings (e.g. ``temperature``)
        override the client-level settings for this call.
        """
        result = await self.query_llm_with_usage(model, messages, *args, **kwargs)
        return result.text

    async def query_llm_with_usage(
        self, model: str, messages: list[Message], *args, **kwargs
    ) -> LLMResult:
        """Like ``query_llm``, but also return the token usage, if the provider reported any."""
        response = await model_request(
            self.get_model(model),
            self._to_model_messages(messages),
            model_settings=self.settings_for(model, kwargs),
        )
        if not response.text:
            raise RuntimeError(f"Model '{model}' returned an empty response.")
        return LLMResult(text=response.text, usage=self._token_usage(response.usage))

    @staticmethod
    def _token_usage(usage: RequestUsage | RunUsage) -> TokenUsage | None:
        if not usage.input_tokens and not usage.output_tokens:
            return None
        return TokenUsage(
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            reasoning_tokens=next(
                (usage.details[key] for key in _REASONING_DETAILS if key in usage.details), None
            ),
        )

    def supports_structured_output(self, model: str) -> bool:
        """Every model does: pydantic-ai falls back to tool calls or the prompt."""
        return True

    async def query_structured(
        self,
        model: str,
        messages: list[Message],
        output_type: type[T],
        *,
        output_retries: int = 1,
        **kwargs: Any,
    ) -> T:
        """Send ``messages`` to ``model`` and return the answer as a validated ``output_type``.

        The schema is sent along in the way the model supports best (tool call, native
        JSON schema or prompt), so the prompt does not have to describe it. An invalid
        answer is sent back with the validation error up to ``output_retries`` times.

        Args:
            model: The model as "<provider>:<model_name>".
            messages: The prompt; the last message must not be an assistant message.
            output_type: The type to return, usually a Pydantic model.
            output_retries: How often the model may correct an invalid answer. Unlike the
                ``max_retries`` setting, this does not concern failed HTTP requests.
            **kwargs: Model settings for this call, as in ``query_llm``.

        Raises:
            StructuredOutputError: No valid answer, e.g. still invalid after the retries,
                cut off by ``max_tokens`` or blocked by a content filter.
        """
        result = await self.query_structured_with_usage(
            model, messages, output_type, output_retries=output_retries, **kwargs
        )
        return result.output

    async def query_structured_with_usage(
        self,
        model: str,
        messages: list[Message],
        output_type: type[T],
        *,
        output_retries: int = 1,
        **kwargs: Any,
    ) -> StructuredResult[T]:
        """Like ``query_structured``, but also return the usage of all requests it took."""
        # The agent would take a trailing assistant message for the model's own answer.
        if not messages or messages[-1].role == "assistant":
            raise ValueError("The last message must be a user or system message.")

        agent = Agent(
            self.get_model(model),
            output_type=output_type,
            retries={"output": output_retries},
        )
        usage = RunUsage()
        with capture_run_messages() as run_messages:
            try:
                result = await agent.run(
                    message_history=self._to_model_messages(messages),
                    model_settings=self.settings_for(model, kwargs),
                    usage=usage,
                )
                output = result.output
            except Exception as e:
                # Some API errors are also an UnexpectedModelBehavior; they are not about the output.
                if isinstance(e, ModelAPIError) or not isinstance(e, UnexpectedModelBehavior):
                    attach_spent_usage(e, self._token_usage(usage))
                    raise
                raw = self._last_answer(run_messages)
                parsed = self._parse_text_answer(raw, output_type)
                if parsed is None:
                    type_name = getattr(output_type, "__name__", str(output_type))
                    invalid = StructuredOutputError(
                        f"Model '{model}' returned no valid {type_name}: {e}", raw_response=raw
                    )
                    attach_spent_usage(invalid, self._token_usage(usage))
                    raise invalid from e
                output = parsed
        return StructuredResult(
            output=output, usage=self._token_usage(usage), requests=usage.requests
        )

    async def run_tool_loop(
        self,
        model: str,
        messages: list[Message],
        *,
        toolsets: Sequence[Any],
        deps: Any,
        limits: ToolLimits,
        output_type: type[T] | None = None,
        **kwargs: Any,
    ) -> ToolLoopResult[Any]:
        """Run ``messages`` as a pydantic-ai agent with ``toolsets`` until the model answers.

        ``deps`` reaches every tool as ``ctx.deps``. ``limits`` caps the model requests
        and tool calls; reaching one fails the loop instead of forcing an answer from
        what the model has so far (ADR 0006).

        Raises:
            ToolLoopLimitError: A limit was reached first.
            ToolsNotSupportedError: The model cannot call tools, e.g. an old custom client.
        """
        if not messages or messages[-1].role == "assistant":
            raise ValueError("The last message must be a user or system message.")
        resolved = self.get_model(model)
        if not resolved.profile.get("supports_tools", True):
            raise ToolsNotSupportedError(
                f"Model '{model}' cannot call tools, but the prompt step names tools."
            )
        agent: Agent[Any, Any] = Agent(
            resolved, output_type=self._loop_output(resolved, output_type), retries={"output": 1}
        )
        usage = RunUsage()
        try:
            result = await agent.run(
                message_history=self._to_model_messages(messages),
                model_settings=self.settings_for(model, kwargs),
                deps=deps,
                toolsets=list(toolsets),
                usage_limits=UsageLimits(
                    request_limit=limits.max_requests, tool_calls_limit=limits.max_tool_calls
                ),
                usage=usage,
            )
        except UsageLimitExceeded as e:
            reached = ToolLoopLimitError(
                f"The tool loop on '{model}' stopped without an answer: {e} "
                f"(max_requests = {limits.max_requests}, "
                f"max_tool_calls = {limits.max_tool_calls})."
            )
            attach_spent_usage(reached, self._token_usage(usage))
            raise reached from e
        except Exception as e:
            attach_spent_usage(e, self._token_usage(usage))
            raise
        return ToolLoopResult(
            output=result.output,
            usage=self._token_usage(usage),
            requests=usage.requests,
            tool_calls=usage.tool_calls,
            tools_called=self._tools_called(result.all_messages()),
        )

    @staticmethod
    def _loop_output(model: Model, output_type: type[T] | None) -> Any:
        """How a tool loop asks for its answer: as JSON in the reply where the model can.

        A reasoning model that has to call an output tool after a tool result (OpenAI then
        sends ``tool_choice=required``) often never answers: gpt-5.5 left 9 of 10 such
        requests hanging until the timeout, while the same request with the answer's schema
        as the response format came back every time. Models without native structured
        output keep the output tool.
        """
        if output_type is None:
            return str
        if model.profile.get("supports_json_schema_output", False):
            return NativeOutput(output_type)
        return output_type

    @staticmethod
    def _tools_called(messages: list[ModelMessage]) -> tuple[str, ...]:
        """The tools that answered, in order; the agent's own output tool is not one."""
        return tuple(
            part.tool_name
            for message in messages
            if isinstance(message, ModelRequest)
            for part in message.parts
            if isinstance(part, ToolReturnPart) and part.tool_kind != "output"
        )

    @staticmethod
    def _parse_text_answer(raw: str, output_type: type[T]) -> T | None:
        """Accept valid JSON written as text by a model that does not call the output tool."""
        if not (isinstance(output_type, type) and issubclass(output_type, BaseModel)):
            return None
        try:
            return cast(T, parse_structured_output(raw, output_type))
        except ValidationError:
            return None

    @staticmethod
    def _last_answer(messages: list[ModelMessage]) -> str:
        """Return the model's last answer as text: its tool arguments or its plain text."""
        for message in reversed(messages):
            if isinstance(message, ModelResponse):
                calls = [p.args_as_json_str() for p in message.parts if isinstance(p, ToolCallPart)]
                return "\n".join(calls) or message.text or ""
        return ""

    async def close(self):
        """Close all providers created by this client and its per-request copies."""
        for provider in self._provider_cache.values():
            # A provider closes its HTTP client when it is exited, which needs an entry first.
            async with provider:
                pass
        self._provider_cache.clear()
        # Clients before the credentials their token provider uses.
        for resource in self._owned_resources:
            await resource.close()
        self._owned_resources.clear()
        for custom in self._custom_models.values():
            if custom.close is not None:
                await custom.close()
        self._custom_models.clear()
