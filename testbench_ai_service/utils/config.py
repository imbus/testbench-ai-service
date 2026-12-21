import json
import shutil
import sys
from pathlib import Path

import tomli_w

from testbench_ai_service.validators import resolve_prompt_file_path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

from pydantic import BaseModel, ValidationError

from testbench_ai_service.config import PROMPTS_DIR, TEMPLATES_DIR, AppConfig
from testbench_ai_service.llm.base import AzureAuthMethod, LLMProvider
from testbench_ai_service.log import logger
from testbench_ai_service.migration import MigrationError, migrate_config_file
from testbench_ai_service.models.config import (
    AgentConfig,
    LLMConfig,
    ProjectAgentConfig,
    PromptConfig,
    ToolSettings,
    merge_agent_args,
    merge_mcp_server,
)
from testbench_ai_service.models.language import LanguageOption

CONFIG_PREFIX = "testbench-ai-service"

#: Opt-in agents that ``init`` writes into the generated config on top of the built-in
#: defaults, so they are ready to adjust. They are not part of ``DEFAULT_AGENTS``: a
#: config that leaves them out does not get them. The RM settings are placeholders; an
#: unreachable RM service only costs a warning, the requirements keep their TOV data.
INIT_AGENTS: dict[str, AgentConfig] = {
    "generate_test_ideas": AgentConfig(
        enabled=True,
        agent_file=Path("generate_test_ideas/agent.yaml"),
        args={
            "max_requirements": 20,
            "max_ideas_per_theme": 30,
            "create_test_case_sets": True,
            "rm_service_url": "https://rm.example.com",
            "rm_username": "rm-user",
            "rm_password": "rm-password",
            "rm_projects": ["Dream Car"],
        },
    ),
}


def _ignore_non_prompt_files(prompts_dir: str, contents: list[str]) -> set[str]:
    return {
        item
        for item in contents
        if not Path(prompts_dir, item).is_dir()
        and not any(
            item.endswith(ext)
            for ext in (".yaml", ".jinja", "jinja2", ".j2", ".md", ".txt", ".json")
        )
    }


def copy_default_prompts(target_dir: Path, force: bool = False) -> None:
    """
    Copy the built-in prompt YAML files from the package to a local directory.

    Args:
        target_dir: Destination directory for the copied prompts.
        force: Remove and recreate the directory if it already exists.
    """
    if target_dir.exists():
        if not force:
            print(
                f"Prompts directory already exists at '{target_dir.resolve()}'. "
                "Use --force to overwrite."
            )
            sys.exit(1)
        shutil.rmtree(target_dir)

    shutil.copytree(PROMPTS_DIR, target_dir, ignore=_ignore_non_prompt_files)
    print(f"Default prompts copied to '{target_dir.resolve()}'.")


def copy_default_templates(target_dir: Path, force: bool = False) -> None:
    """
    Copy the built-in jinja templates from the package to a local directory.

    Args:
        target_dir: Destination directory for the copied templates.
        force: Remove and recreate the directory if it already exists.
    """
    if target_dir.exists():
        if not force:
            print(
                f"Templates directory already exists at '{target_dir.resolve()}'. "
                "Use --force to overwrite."
            )
            sys.exit(1)
        shutil.rmtree(target_dir)

    shutil.copytree(TEMPLATES_DIR, target_dir, ignore=_ignore_non_prompt_files)
    print(f"Default templates copied to '{target_dir.resolve()}'.")


def create_default_config_file(
    output_path: str,
    force: bool = False,
    prompts_dir: str | None = None,
    templates_dir: str | None = None,
):
    """
    Write the default config to a TOML configuration file.

    Besides the built-in agents it registers the opt-in agents of ``INIT_AGENTS``
    (the test idea generator), with placeholder settings to adjust.

    When *prompts_dir* is given the built-in prompt files are copied there and
    all agent prompt paths in the generated config are made relative so that
    the config is portable and the prompts are easy to customise.

    Args:
        output_path: Path where the configuration file will be saved.
        force: Overwrite existing file if True.
        prompts_dir: If provided, copy default prompts to this directory and
            configure the service to load prompts from there.
        templates_dir: If provided, copy default templates to this directory and
            configure the service to load templates from there.
    """
    default_config_json = AppConfig().model_dump_json(exclude_none=True)
    default_config = json.loads(default_config_json)
    for key, agent in INIT_AGENTS.items():
        default_config["agents"][key] = json.loads(agent.model_dump_json(exclude_none=True))

    if prompts_dir is not None:
        target = Path(prompts_dir).resolve()
        copy_default_prompts(target, force=force)
        default_config["prompts_dir"] = str(target)

    if templates_dir is not None:
        target = Path(templates_dir).resolve()
        copy_default_templates(target, force=force)
        default_config["templates_dir"] = str(target)

    create_config_file(config=default_config, output_path=output_path, force=force)


def create_config_file(
    config: AppConfig | dict,
    output_path: str,
    config_prefix: str = CONFIG_PREFIX,
    force: bool = False,
):
    """
    Write the given config object to a TOML configuration file.

    Args:
        config: AppConfig instance or dict representing configuration.
        output_path: Path where the configuration file will be saved.
        config_prefix: String prefix to nest config under (default: 'testbench-ai-service').
        force: Overwrite existing file if True.
    """
    path = Path(output_path)
    if path.exists() and not force:
        print(
            f"Configuration file already exists at '{path.resolve()}'. "
            "Use --force to overwrite existing file."
        )
        sys.exit(1)

    config_data = config.model_dump() if isinstance(config, AppConfig) else config
    to_serialize = {config_prefix: config_data}
    toml_str = tomli_w.dumps(to_serialize)
    path.write_text(toml_str, encoding="utf-8")

    print(f"Configuration file created at '{path.resolve()}'.")


def print_config_errors(
    e: ValidationError,
    config_path: Path | None = None,
    config_prefix: str | None = CONFIG_PREFIX,
):
    """
    Print user-friendly config validation errors from a pydantic ValidationError.

    This function processes all validation errors in a pydantic ValidationError instance,
    formatting each error message to show only the field name and its context
    (TOML section or file).

    Args:
        e: Pydantic ValidationError with error details
        config_path: Optional path to the configuration file, used for error messages
        config_prefix: Optional TOML section name (e.g., "testbench-ai-service")
    """
    for error in e.errors():
        locs = [str(loc) for loc in error["loc"]]
        if locs:
            field_name = locs[-1]
            section_parts = [config_prefix, *locs[:-1]] if config_prefix else locs[:-1]
            section = ".".join(section_parts) if section_parts else config_prefix
            error_type = error.get("type", "")
            if error_type == "missing":
                msg = f"Missing required field '{field_name}' in TOML section [{section}]"
            else:
                msg = f"Invalid field '{field_name}' in TOML section [{section}]"
        else:
            section = config_prefix
            msg = f"Invalid configuration in TOML section [{section}]"

        if config_path is not None:
            msg += f" in file '{config_path.resolve()}'"

        print(f"Configuration Error: {msg}")
        detail = error.get("msg")
        if detail:
            print(f"  Detail: {detail}")
        print()


def merge_dicts(default: dict, override: dict) -> dict:
    """
    Return a new dictionary by merging `override` into `default`,
    with `override` values taking precedence on key conflicts.
    """
    merged = default.copy()
    merged.update(override or {})
    return merged


def merge_model_dicts(
    default: dict[str, BaseModel], override: dict[str, dict]
) -> dict[str, BaseModel]:
    """
    Merge a dictionary of Pydantic models with a dictionary of partial updates.

    For each key, combine the existing model from `default` with the values
    in `override`, updating only the specified fields. New keys are added as
    new model instances.

    Args:
        default: The dictionary of default Pydantic models.
        override: A dictionary where each value is a partial dict for update.

    Returns:
        A merged dictionary of Pydantic models.
    """
    merged = default.copy()
    for key, value in override.items():
        if key in merged:
            merged[key] = merged[key].model_copy(update=value)
        else:
            model_cls = type(next(iter(default.values()))) if default else BaseModel
            try:
                merged[key] = model_cls(**value)
            except ValidationError as e:
                errors = []
                for error in e.errors():
                    error["loc"] = (key, *error["loc"])
                    errors.append(error)
                raise ValidationError.from_exception_data(title=e.title, line_errors=errors) from e  # type: ignore[arg-type]
    return merged


def load_config_from_file(config_path: str, config_prefix: str = CONFIG_PREFIX) -> AppConfig:
    """
    This function reads a TOML configuration file, extracts the section specified by `config_prefix`,
    and validates it against the `AppConfig` model. If the file does not exist, a FileNotFoundError
    is raised. If validation fails, user-friendly error messages are printed and the program exits.

    Args:
        config_path (str): Path to the TOML configuration file.
        config_prefix (str): The top-level section in the TOML file containing the app config (default: 'testbench-ai-service').

    Returns:
        AppConfig: An instance of the validated application configuration.
    """
    config_file_path = Path(config_path)
    if not config_file_path.exists():
        # try reading configuration from pyproject.toml if it exists
        try:
            project_toml = Path(__file__).parent.parent / "pyproject.toml"
            with project_toml.open("rb") as config_file:
                config_dict = tomllib.load(config_file)

            config_dict = {config_prefix: config_dict["tool"][config_prefix]}
            # The file actually read is pyproject.toml, not the originally
            # requested (nonexistent) config_path; record that below.
            config_file_path = project_toml

        except (FileNotFoundError, tomllib.TOMLDecodeError, KeyError):
            print(
                f"Configuration Error: Configuration file not found at: '{config_file_path.resolve()}'.\n\n"
                "If you don't have one yet, create it with:\n"
                "    testbench-ai-service init\n\n"
                "This will place a default config.toml in the current directory for you to edit."
            )
            sys.exit(1)
            return None  # type: ignore[unreachable]
    else:
        try:
            migrate_config_file(config_file_path, config_prefix)
        except MigrationError as e:
            print(f"Configuration Error: {e}")
            sys.exit(1)
            return None  # type: ignore[unreachable]
        try:
            with config_file_path.open("rb") as config_file:
                config_dict = tomllib.load(config_file)
        except tomllib.TOMLDecodeError as e:
            print(
                f"Configuration Error: The configuration file contains invalid TOML syntax.\nDetails: {e}"
            )
            sys.exit(1)
            return None  # type: ignore[unreachable]

        if config_prefix not in config_dict:
            print(
                f"Configuration Error: TOML section [{config_prefix}] not found in the configuration file."
            )
            sys.exit(1)
            return None  # type: ignore[unreachable]

    section = config_dict[config_prefix]

    try:
        config = AppConfig(**section)
    except ValidationError as e:
        print_config_errors(e, config_file_path, config_prefix)
        sys.exit(1)
        return None  # type: ignore[unreachable]

    config.loaded_from = config_file_path
    return config


def merge_prompt_configs(default: PromptConfig, override: BaseModel) -> PromptConfig:
    """
    Return a new PromptConfig by merging `override` into `default`.

    Every field `override` sets overwrites the one in `default`.
    """
    update_data = override.model_dump(exclude_unset=True)
    return default.model_copy(update=update_data)


def get_prompt_config(
    agent_key: str,
    config: AppConfig,
    project_name: str | None = None,
    request_config: BaseModel | None = None,
    language: LanguageOption | None = None,
) -> PromptConfig:
    """
    Get the prompt configuration of one run of the given agent.

    The agent definition is the project's fork if the project has one, else the
    agent's own. The variant is the request's, else the project's, else the
    definition's ``default_variant`` (``None`` here). Variable values come only
    from the request; their defaults live in the agent definition (ADR 0004).

    Args:
        agent_key: Registry key of the agent (e.g., "test_case_set_reviewer")
        config: AppConfig containing global and project configurations
        project_name: Optional project name
        request_config: Optional prompt config from request
        language: Language to resolve the file in; defaults to the project's

    Returns:
        PromptConfig: Prompt configuration with overrides applied
    """
    agent_config = config.agents[agent_key]
    prompt_config = PromptConfig(file=agent_config.agent_file)

    if project_name is not None:
        project_config = config.projects.get(project_name)
        project_agent_config = (
            project_config.agents.get(agent_key)
            if project_config is not None and project_config.agents
            else None
        )
        if project_agent_config is not None:
            if project_agent_config.agent_file is not None:
                prompt_config.file = project_agent_config.agent_file
            if project_agent_config.variant is not None:
                prompt_config.variant = project_agent_config.variant

    if request_config is not None:
        prompt_config = merge_prompt_configs(prompt_config, request_config)

    # Resolve the prompt file path using prompts_dir and language from config
    language = language or get_language_from_config(config, project_name)
    prompt_config.file = resolve_prompt_file_path(prompt_config.file, config.prompts_dir, language)
    logger.debug(f"Resolved prompt file path: {prompt_config.file}")

    return prompt_config


# Projects already warned about ignored request 'providers' (None = global client).
_warned_request_providers: set[str | None] = set()


def _merge_providers(
    default: dict[str, dict] | None, override: dict[str, dict] | None
) -> dict[str, dict]:
    """
    Merge provider configs per provider name; keys in 'override' win within a provider.
    """
    merged = {name: dict(args) for name, args in (default or {}).items()}
    for name, args in (override or {}).items():
        merged[name] = {**merged.get(name, {}), **(args or {})}
    return merged


def _warn_ignored_request_providers(project_name: str | None) -> None:
    """
    Warn once per client that request 'providers' are ignored.

    A request must not point the server's API keys at another host, and the
    cached client per project must not depend on whichever request came first.
    """
    if project_name in _warned_request_providers:
        return
    _warned_request_providers.add(project_name)
    logger.warning(
        "Ignoring the connection settings in the request's LLM configuration%s "
        "('providers', 'azure_endpoint', 'api_version', 'auth_method', 'class_path'). "
        "They can only be set in the global or project configuration.",
        f" for project '{project_name}'" if project_name else "",
    )


# Fields that decide where requests go and with which credentials. A request may
# not set them: the cached client of a project is built from them, and a request
# must not point the service's keys or Entra ID tokens at another host.
_CONNECTION_FIELDS = ("providers", "azure_endpoint", "api_version", "auth_method", "class_path")


def _merge_settings(
    base_settings: dict | None,
    base_model_settings: dict[str, dict] | None,
    settings: dict | None,
    model_settings: dict[str, dict] | None,
) -> tuple[dict, dict[str, dict]]:
    """
    Lay a narrower scope's settings over a wider one's, key by key (ADR 0005).

    The narrower ``settings`` also win over the wider scope's ``model_settings``,
    so the order is: wider settings < wider model settings < narrower settings
    < narrower model settings.
    """
    merged = {**(base_settings or {}), **(settings or {})}
    overridden = set(settings or {})
    merged_models = {
        model: {key: value for key, value in values.items() if key not in overridden}
        for model, values in (base_model_settings or {}).items()
    }
    for model, values in (model_settings or {}).items():
        merged_models[model] = {**merged_models.get(model, {}), **(values or {})}
    return merged, {model: values for model, values in merged_models.items() if values}


def _overlay_llm_config(base: LLMConfig, override: LLMConfig) -> LLMConfig:
    """Apply the fields *override* states onto *base*.

    ``agent_models`` is merged key by key, ``providers`` per provider name (so
    a project setting 'azure' keeps the global 'ollama'), and ``settings`` and
    ``model_settings`` key by key as ``_merge_settings`` describes.
    """
    update = override.model_dump(exclude_unset=True)
    if "agent_models" in update:
        update["agent_models"] = {**base.agent_models, **update["agent_models"]}
    if "providers" in update:
        update["providers"] = _merge_providers(base.providers, update["providers"])
    if "settings" in update or "model_settings" in update:
        update["settings"], update["model_settings"] = _merge_settings(
            base.settings,
            base.model_settings,
            update.get("settings"),
            update.get("model_settings"),
        )
    return base.model_copy(update=update)


def get_llm_config(
    config: AppConfig,
    project_name: str | None = None,
    request_config: LLMConfig | None = None,
    agent_key: str | None = None,
) -> LLMConfig:
    """
    Get the LLM configuration based on the given app configuration, optional project name
    and optional request_config.

    Resolving config overrides in the following order:
    1. Request config (highest priority)
    2. Project-specific config
    3. Global config (lowest priority)

    With *agent_key*, the merged ``agent_models`` entry for that agent, if any,
    replaces ``model``.

    Args:
        config: AppConfig containing global and project configurations
        project_name: Optional project name
        request_config: Optional LLM config from request
        agent_key: Optional key of the agent the config is resolved for

    Returns:
        LLMConfig: LLM configuration with overrides applied

    Raises:
        ValueError: If the merged configuration selects Entra ID authentication
            for a provider other than 'azure_openai'.
    """
    # Start with global config
    llm_config = config.llm_config.model_copy(deep=True)

    # Override with project-specific config if available
    if project_name is not None:
        project_config = config.projects.get(project_name)
        if project_config is not None and project_config.llm_config is not None:
            llm_config = _overlay_llm_config(llm_config, project_config.llm_config)

    # Override with request config if provided
    if request_config:
        if request_config.model_fields_set & set(_CONNECTION_FIELDS):
            _warn_ignored_request_providers(project_name)
        connection = {name: getattr(llm_config, name) for name in _CONNECTION_FIELDS}
        llm_config = _overlay_llm_config(llm_config, request_config)
        for name, value in connection.items():
            setattr(llm_config, name, value)

    if agent_key is not None and (agent_model := llm_config.agent_models.get(agent_key)):
        llm_config = llm_config.model_copy(update={"model": agent_model})

    # 'model_copy(update=...)' skips validation, so 'LLMConfig.validate_config'
    # cannot guarantee this invariant across a merge. Re-check it narrowly here
    # instead of re-validating the whole merged config, which other fields rely
    # on being lenient.
    if (
        llm_config.auth_method == AzureAuthMethod.ENTRA_ID
        and llm_config.provider != LLMProvider.AZURE_OPENAI
    ):
        raise ValueError(
            f"'auth_method = {AzureAuthMethod.ENTRA_ID.value}' is only supported for provider "
            f"'{LLMProvider.AZURE_OPENAI.value}', but the merged LLM configuration uses provider "
            f"'{llm_config.provider.value}'."
        )

    return llm_config


def get_language_from_config(config: AppConfig, project_name: str | None = None) -> LanguageOption:
    """
    Get the language setting from app configuration.

    Args:
        config: AppConfig containing global and project configurations.
        project_name: Optional project name. If provided, checks for a project-specific language override.

    Returns:
        LanguageOption: Project-specific language override if exists, else app-level default language.
    """
    if project_name is not None:
        project_config = config.projects.get(project_name)
        if project_config is not None and project_config.language is not None:
            return project_config.language

    return config.language


def get_agent_config(
    agent_key: str, config: AppConfig, project_name: str | None = None
) -> AgentConfig:
    """
    Get the agent configuration based on the given app configuration and optional project name.

    A project override turns the agent on or off, merges its ``args`` key by
    key, and with a fork brings the fork's agent definition, endpoint and class.

    Args:
        agent_key: Registry key of the agent.
        config: AppConfig containing global and project configurations.
        project_name: Optional project name. If provided, checks for a project-specific override.

    Returns:
        AgentConfig: The agent's config with the project's override applied, if any.
    """
    agent_config = config.agents[agent_key].model_copy(deep=True)

    if project_name is not None:
        project_config = config.projects.get(project_name)
        if project_config is not None and project_config.agents is not None:
            override = project_config.agents.get(agent_key, None)
            if override is not None:
                _apply_agent_override(agent_config, override)

    return agent_config


def _apply_agent_override(agent_config: AgentConfig, override: ProjectAgentConfig) -> None:
    """Apply a project's *override* to *agent_config* in place."""
    if override.enabled is not None:
        agent_config.enabled = override.enabled
    if override.args is not None:
        # Project args override single keys instead of replacing the whole table
        agent_config.args = merge_agent_args(agent_config.args, override.args)
    if override.agent_file is not None:
        agent_config.agent_file = override.agent_file
    if override.endpoint_path:
        agent_config.endpoint_path = override.endpoint_path
    if override.class_path:
        agent_config.class_path = override.class_path
    # Lists replace the global ones whole: what a project names is what it allows.
    for field in _TOOL_FIELDS:
        value = getattr(override, field)
        if value is not None:
            setattr(agent_config, field, value)


_TOOL_FIELDS = ("tools", "mcp_servers", "max_requests", "max_tool_calls", "max_tool_result_chars")


def get_tool_settings(
    agent_key: str, config: AppConfig, project_name: str | None = None
) -> ToolSettings:
    """What *agent_key* may use in tool loops in *project_name* (ADR 0006).

    The allowed MCP servers come with the project's fields applied; a server
    the agent names but no longer exists is left out.
    """
    agent_config = get_agent_config(agent_key, config, project_name)
    project = config.projects.get(project_name) if project_name is not None else None
    overrides = (project.mcp_servers if project is not None else None) or {}
    servers = {}
    for name in agent_config.mcp_servers:
        if name in config.mcp_servers or name in overrides:
            servers[name] = merge_mcp_server(config.mcp_servers.get(name), overrides.get(name))
    return ToolSettings(
        tools=agent_config.tools,
        mcp_servers=servers,
        max_requests=agent_config.max_requests,
        max_tool_calls=agent_config.max_tool_calls,
        max_tool_result_chars=agent_config.max_tool_result_chars,
    )


def agent_enabled(agent_key: str, config: AppConfig, project_name: str | None = None) -> bool:
    """
    Checks if a specific agent is enabled based on the given global or project-specific configuration.
    """
    agent_config = get_agent_config(agent_key, config, project_name)
    return agent_config.enabled
