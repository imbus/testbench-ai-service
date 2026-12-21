from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from testbench_ai_service.llm.base import AzureAuthMethod, LLMProvider, RoutingFamily
from testbench_ai_service.models.language import LanguageOption
from testbench_ai_service.validators import raise_field_validation_error, validate_class_path

ALLOWED_ROUTING: dict[LLMProvider, frozenset[RoutingFamily]] = {
    LLMProvider.OPENAI: frozenset(
        {RoutingFamily.CHAT, RoutingFamily.REASONING, RoutingFamily.FALLBACK}
    ),
    LLMProvider.AZURE_OPENAI: frozenset(
        {RoutingFamily.CHAT, RoutingFamily.REASONING, RoutingFamily.FALLBACK}
    ),
    LLMProvider.ANTHROPIC: frozenset(
        {RoutingFamily.ADAPTIVE, RoutingFamily.BUDGET, RoutingFamily.FALLBACK}
    ),
    # Every model may run through pydantic_ai, so every family's defaults may apply.
    LLMProvider.PYDANTIC_AI: frozenset(RoutingFamily),
    LLMProvider.CUSTOM: frozenset({RoutingFamily.FALLBACK}),
}


class ExtraModel(BaseModel):
    """One operator-supplied catalogue entry.

    ``routing`` is not decoration: it is the branch the client will take for
    this model. Without it a newly added model falls through to
    ``_query_fallback_model`` -- no thinking, no effort, max_tokens 4096 --
    which is the opposite of what an operator adding a new flagship wants
    (design D10).
    """

    provider: LLMProvider
    routing: RoutingFamily


class LLMConfig(BaseModel):
    provider: LLMProvider = LLMProvider.OPENAI
    auth_method: AzureAuthMethod = AzureAuthMethod.API_KEY
    model: str | None = None
    azure_endpoint: str | None = None
    api_version: str | None = None
    class_path: str | None = None
    timeout: float | None = Field(
        default=None,
        gt=0,
        description="Seconds to wait for an LLM response before giving up. Unset uses the provider SDK's own default.",
    )
    max_retries: int | None = Field(
        default=None,
        ge=0,
        description="How often the provider SDK retries a failed request. Unset uses the SDK's own default.",
    )
    extra_models: dict[str, ExtraModel] = Field(
        default_factory=dict,
        description=(
            "Models to offer in the console beyond those the clients already route, "
            "keyed by model name. Each entry names its provider and the request shape "
            "the client should use for it."
        ),
    )
    agent_models: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "The model one agent runs on, keyed by agent key. Takes precedence over "
            "'model'; a project or request table overrides it agent by agent."
        ),
    )

    providers: dict[str, dict] | None = Field(
        default=None,
        description=(
            "Only for provider 'pydantic_ai': connection settings such as 'base_url', keyed by "
            "the provider prefix of the model. A project's entries are merged over the global ones."
        ),
    )
    settings: dict | None = Field(
        default=None,
        description=(
            "Model settings such as 'temperature' or 'thinking' for every model. A project's "
            "or request's keys override the global ones key by key."
        ),
    )
    model_settings: dict[str, dict] | None = Field(
        default=None,
        description=(
            "Model settings for one model, keyed by its name with or without provider prefix. "
            "They override 'settings' of the same scope."
        ),
    )

    model_config = ConfigDict(extra="allow")

    def _validate_provider_auth_methods(self) -> None:
        from testbench_ai_service.llm.pydantic_ai import provider_auth_method  # noqa: PLC0415

        for name in self.providers or {}:
            try:
                provider_auth_method(self.providers, name)
            except ValueError as e:
                raise_field_validation_error(self, ("providers", name, "auth_method"), e)

    @model_validator(mode="after")
    def validate_config(self):
        if (
            self.auth_method == AzureAuthMethod.ENTRA_ID
            and self.provider != LLMProvider.AZURE_OPENAI
        ):
            raise_field_validation_error(
                self,
                "auth_method",
                ValueError(
                    "'auth_method = entra_id' is only supported for provider 'azure_openai'."
                ),
            )

        self._validate_provider_auth_methods()

        if self.provider == LLMProvider.CUSTOM:
            try:
                validate_class_path(self.class_path)
            except ValueError as e:
                raise_field_validation_error(self, "class_path", e)

        if self.provider == LLMProvider.AZURE_OPENAI:
            if not self.azure_endpoint:
                raise_field_validation_error(
                    self,
                    "azure_endpoint",
                    ValueError("'azure_endpoint' must be set for provider 'azure_openai'."),
                )
            if not self.api_version:
                raise_field_validation_error(
                    self,
                    "api_version",
                    ValueError("'api_version' must be set for provider 'azure_openai'."),
                )

        from testbench_ai_service.llm.routing import builtin_routing  # noqa: PLC0415

        for name, entry in self.extra_models.items():
            allowed = ALLOWED_ROUTING[entry.provider]
            if entry.routing not in allowed:
                raise_field_validation_error(
                    self,
                    ("extra_models", name, "routing"),
                    ValueError(
                        f"'{name}': routing '{entry.routing}' is not available for provider "
                        f"'{entry.provider}'. Allowed: "
                        f"{', '.join(sorted(family.value for family in allowed))}."
                    ),
                )
            if builtin_routing(name) is not None:
                # The whole entry is the problem here, not one of its fields.
                raise_field_validation_error(
                    self,
                    ("extra_models", name),
                    ValueError(
                        f"'{name}' is already routed by its client and cannot be redefined "
                        "here. Remove the entry; the model is offered automatically."
                    ),
                )
        return self


def resolved_extra_models(config: LLMConfig) -> dict[str, ExtraModel]:
    """``config.extra_models`` as ``ExtraModel`` objects, whatever the merge left.

    ``get_llm_config`` merges a project's block with
    ``model_copy(update=project.llm_config.model_dump(exclude_unset=True))``,
    and ``model_copy`` skips validation -- so after a project override the
    entries are the plain dicts ``model_dump`` produced, not ``ExtraModel``
    instances. Every reader that does ``entry.provider`` would then raise
    ``AttributeError`` on exactly the per-project catalogue design 5.3
    promises. Coercing here keeps that knowledge in one place instead of two.

    A malformed entry is dropped rather than raised on: both callers are on a
    path where one bad row must not take out the whole catalogue or every
    client constructor, and ``validate_config_dict`` already refuses such a
    row, with a field-addressed issue, before it can be written.
    """
    resolved: dict[str, ExtraModel] = {}
    for name, entry in (config.extra_models or {}).items():
        if isinstance(entry, ExtraModel):
            resolved[name] = entry
            continue
        try:
            resolved[name] = ExtraModel.model_validate(entry)
        except ValidationError:
            continue
    return resolved


PromptVarValue = str | bool | int | float


class PromptConfig(BaseModel):
    """The prompt of one run: the agent definition file, the variant and the variable values.

    Not part of ``config.toml``. It is assembled per run from the agent definition the
    config names, a project's ``variant`` and the request's ``prompt_config``.
    """

    file: Path
    variant: str | None = None
    vars: dict[str, PromptVarValue] | None = None

    model_config = ConfigDict(extra="allow")


class JobsConfig(BaseModel):
    retention_days: int = Field(
        default=90, gt=0, description="Delete jobs older than this many days at startup."
    )


class AgentConfig(BaseModel):
    """An agent block of ``config.toml``: on or off, its agent definition and its args.

    ``endpoint_path`` and ``class_path`` are not written in ``config.toml``; ``AppConfig``
    reads them from the agent definition (ADR 0004). They stay empty for an agent whose
    definition was not read, such as a disabled one.
    """

    enabled: bool
    agent_file: Path
    args: dict[str, Any] = Field(default_factory=dict)
    endpoint_path: str = Field(default="", exclude=True)
    class_path: str = Field(default="", exclude=True)


class ProjectAgentConfig(BaseModel):
    """A project's override of one agent.

    ``agent_file`` names the project's fork of the agent definition, whose
    ``endpoint_path`` and ``class_path`` ``AppConfig`` reads into the excluded fields.
    """

    enabled: bool | None = None
    variant: str | None = None
    agent_file: Path | None = None
    args: dict[str, Any] | None = None
    endpoint_path: str | None = Field(default=None, exclude=True)
    class_path: str | None = Field(default=None, exclude=True)


def merge_agent_args(
    global_args: dict[str, Any], project_args: dict[str, Any] | None
) -> dict[str, Any]:
    """
    Merge project-specific agent args over the global ones, key by key.

    A nested table (``args.embedding``) is merged key by key too, so a project
    that overrides one of its keys keeps the global values of the others. Any
    other value, lists included, is replaced whole.

    Args:
        global_args: The ``args`` table of the global agent config.
        project_args: The ``args`` table of a project override, if any.

    Returns:
        A new dict with the project keys taking precedence.
    """
    merged = dict(global_args)
    for key, value in (project_args or {}).items():
        base = merged.get(key)
        if isinstance(base, dict) and isinstance(value, dict):
            merged[key] = merge_agent_args(base, value)
        else:
            merged[key] = value
    return merged


class ProjectConfig(BaseModel):
    language: LanguageOption | None = None
    llm_config: LLMConfig | None = None
    agents: dict[str, ProjectAgentConfig] | None = None
