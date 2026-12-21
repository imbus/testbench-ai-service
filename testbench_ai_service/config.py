import importlib
import inspect
from pathlib import Path
from typing import Any, get_type_hints

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from testbench_ai_service.log import logger
from testbench_ai_service.models.config import (
    AgentConfig,
    JobsConfig,
    LLMConfig,
    McpServerConfig,
    ProjectConfig,
    merge_agent_args,
    merge_mcp_server,
)
from testbench_ai_service.models.language import LanguageOption
from testbench_ai_service.models.logging import LoggingConfig
from testbench_ai_service.models.prompt import PromptDefinition, check_step_tools
from testbench_ai_service.models.webui import AdminUiConfig
from testbench_ai_service.tools.names import MCP_SERVER_NAME, TESTBENCH_TOOLS
from testbench_ai_service.transport import (
    DEFAULT_CONNECT_TIMEOUT,
    DEFAULT_MAX_RETRIES,
    DEFAULT_READ_TIMEOUT,
)
from testbench_ai_service.utils.prompt_utils import (
    chain_reference_errors,
    get_prompt_definition,
    template_variables,
    validate_agent_variable,
)
from testbench_ai_service.validators import (
    raise_field_validation_error,
    raise_nested_validation_error,
    resolve_prompt_file_path,
    validate_prompt_file,
    validate_tb_server_url,
)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8010
PROMPTS_DIR = (Path(__file__).parent / "prompts").resolve()
TEMPLATES_DIR = (Path(__file__).parent / "templates").resolve()

DEFAULT_AGENTS: dict[str, AgentConfig] = {
    "test_case_set_reviewer": AgentConfig(
        enabled=True, agent_file=Path("test_case_set_reviewer/agent.yaml")
    ),
    "test_case_set_describer": AgentConfig(
        enabled=True, agent_file=Path("test_case_set_describer/agent.yaml")
    ),
    "defect_explainer": AgentConfig(enabled=True, agent_file=Path("defect_explainer/agent.yaml")),
}


def _prompt_file_is_absent(file: Path, prompts_dir: Path | None, language: str) -> bool:
    """Whether *file* cannot be found at all, as opposed to being unreadable.

    ``validate_prompt_file`` raises the same ``ValueError`` for a file that is
    missing and for one that is present but malformed. Only the first is a
    reason to treat an agent as simply not installed.
    """
    try:
        resolve_prompt_file_path(file, prompts_dir=prompts_dir, language=language)
    except ValueError:
        return True
    return False


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Merge *override* into *base*, recursing into nested tables.

    Neither argument is mutated. A non-table value replaces whatever is at that
    key; two tables are merged key by key, so ``{"args": {"x": 1}}``
    sets one arg without discarding the others.
    """
    merged = dict(base)
    for key, value in override.items():
        existing = merged.get(key)
        if isinstance(existing, dict) and isinstance(value, dict):
            merged[key] = _deep_merge(existing, value)
        else:
            merged[key] = value
    return merged


class AppConfig(BaseModel):
    tb_server_url: str = Field(
        "https://localhost:9443/api/",
        description="Base URL of the TestBench REST API server",
    )
    tb_ssl_verify: bool = Field(
        True,
        description="Verify the SSL/TLS certificate of the TestBench server. Set to False to disable verification (insecure).",
    )
    tb_ssl_ca_bundle: str | None = Field(
        default=None,
        description="Path to a CA bundle file used to verify the TestBench server certificate. When set, takes precedence over tb_ssl_verify.",
    )
    tb_connect_timeout: float = Field(
        DEFAULT_CONNECT_TIMEOUT,
        gt=0,
        description="Seconds to wait while establishing a connection to the TestBench server.",
    )
    tb_read_timeout: float = Field(
        DEFAULT_READ_TIMEOUT,
        gt=0,
        description="Seconds to wait for data from the TestBench server before giving up. Bounds requests that would otherwise stall indefinitely.",
    )
    tb_max_retries: int = Field(
        DEFAULT_MAX_RETRIES,
        ge=0,
        description="How often to retry a TestBench request that failed with a connection error. Only idempotent methods are retried; POST and PATCH are never replayed.",
    )
    host: str = Field(
        DEFAULT_HOST,
        description="Hostname or IP address to run the service on",
    )
    port: int = Field(
        DEFAULT_PORT,
        ge=1,
        le=65535,
        description="Port number to run the service on",
    )
    debug: bool = Field(False, description="Enable debug mode for the service")
    ssl_cert: str | None = Field(
        default=None,
        description="Path to SSL/TLS certificate file for HTTPS support",
    )
    ssl_key: str | None = Field(
        default=None,
        description="Path to SSL/TLS private key file for HTTPS support",
    )
    ssl_ca_cert: str | None = Field(
        default=None,
        description="Path to CA certificate file for client verification",
    )
    trusted_proxies: list[str] | None = Field(
        default=None,
        description="List of trusted proxy IPs for proper client IP forwarding",
    )
    prompts_dir: Path | None = Field(
        default=PROMPTS_DIR,
        description="Directory containing prompt YAML files. Relative paths in prompt configs are resolved against this base directory.",
    )
    templates_dir: Path | None = Field(
        default=TEMPLATES_DIR,
        description="Directory containing jinja templates for agents.",
    )
    usage_file: Path | None = Field(
        default=None,
        description="SQLite file holding the token usage per model. Relative paths are "
        "resolved against the config file's directory; unset means 'usage.sqlite' there.",
    )
    language: LanguageOption = LanguageOption.GERMAN
    llm_config: LLMConfig = Field(default_factory=LLMConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)
    admin_ui: AdminUiConfig = Field(
        default_factory=AdminUiConfig,
        description="Browser console served at /admin",
    )
    jobs: JobsConfig = Field(default_factory=JobsConfig)
    agents: dict[str, AgentConfig] = DEFAULT_AGENTS
    mcp_servers: dict[str, McpServerConfig] = Field(
        default_factory=dict,
        description="MCP servers agents may be allowed to use in tool loops (ADR 0006).",
    )
    projects: dict[str, ProjectConfig] = Field(default_factory=dict)
    loaded_from: Path | None = Field(
        default=None,
        exclude=True,
        description="Path this config was loaded from; set by load_config_from_file",
    )

    @field_validator("agents", mode="before")
    @classmethod
    def merge_agents_onto_defaults(cls, agents: Any) -> Any:
        """Let a partial ``[agents.<key>]`` block override one setting.

        Without this, ``agents`` is a plain replacement: every ``AgentConfig``
        field is required, so ``enabled = false`` on its own fails validation,
        and spelling the block out in full drops every agent the operator did
        not mention. There was no way to express "turn this agent off".

        A key that names a built-in is merged onto that built-in, recursively,
        so ``[agents.x] enabled = false`` keeps the built-in's ``agent_file``. A
        key that names no built-in is passed through untouched and must still
        be declared in full -- there is nothing to inherit from.

        Merging happens *before* validation on plain dicts, rather than through
        ``model_copy(update=...)`` on the built model: ``model_copy`` neither
        validates nor recurses, so a nested partial ``args`` table would replace
        the built-in's instead of being merged into it.
        """
        if not isinstance(agents, dict):
            return agents

        merged: dict[Any, Any] = {
            key: default.model_dump() for key, default in DEFAULT_AGENTS.items()
        }
        for key, override in agents.items():
            default = DEFAULT_AGENTS.get(key)
            if default is None:
                merged[key] = override
                continue
            # A Python caller passes AgentConfig objects; TOML gives dicts.
            fields = override.model_dump() if isinstance(override, BaseModel) else override
            if not isinstance(fields, dict):
                merged[key] = override
                continue
            merged[key] = _deep_merge(merged[key], fields)
        return merged

    @field_validator("tb_server_url", mode="after")
    @classmethod
    def validate_url(cls, tb_server_url: str):
        validate_tb_server_url(tb_server_url)
        return tb_server_url

    @field_validator("ssl_cert", "ssl_key", "ssl_ca_cert", "tb_ssl_ca_bundle")
    @classmethod
    def validate_ssl_files_exist(cls, v: str | None) -> str | None:
        """Validate that SSL certificate files exist if provided."""
        if v is not None and not Path(v).exists():
            raise ValueError(f"SSL certificate file not found: '{v}'")
        return v

    @field_validator("trusted_proxies", mode="before")
    @classmethod
    def validate_trusted_proxies(cls, v: Any) -> list[str] | None:
        """Validate and normalize trusted proxies input."""
        if not v:
            return None
        if isinstance(v, str):
            return [ip.strip() for ip in v.split(",") if ip.strip()]
        if isinstance(v, list):
            return v
        raise ValueError("trusted_proxies must be a list of strings or a comma-separated string")

    @field_validator("prompts_dir")
    @classmethod
    def validate_prompts_dir_exists(cls, v: Path | None) -> Path | None:
        """Validate that the prompts directory exists if provided."""
        if v is not None:
            if not v.exists():
                raise ValueError(f"Prompts directory not found: '{v.resolve()}'")
            if not v.is_dir():
                raise ValueError(f"Prompts path is not a directory: '{v.resolve()}'")
        return v

    @field_validator("templates_dir")
    @classmethod
    def validate_templates_dir_exists(cls, v: Path | None) -> Path | None:
        """Validate that the templates directory exists if provided."""
        if v is not None:
            if not v.exists():
                raise ValueError(f"Templates directory not found: '{v.resolve()}'")
            if not v.is_dir():
                raise ValueError(f"Templates path is not a directory: '{v.resolve()}'")
        return v

    def _is_untouched_builtin(self, agent_key: str, agent: AgentConfig) -> bool:
        """Whether *agent* is a built-in the operator's config left alone.

        Compares the merged entry against the built-in rather than tracking
        which keys the operator wrote: a block that spells the default out
        again means the same thing as no block at all.
        """
        default = DEFAULT_AGENTS.get(agent_key)
        return default is not None and agent.model_dump() == default.model_dump()

    @model_validator(mode="after")
    def validate_tools(self):
        """Check MCP server names and every agent's allowed tools and servers (ADR 0006).

        A project may define a server of its own, which then needs a ``url``, and
        allow it to its agents; other projects cannot see it.
        """
        for name in self.mcp_servers:
            self._check_server_name(name, ("mcp_servers", name))
        for agent_key, agent in self.agents.items():
            self._check_allowed(
                agent.tools, agent.mcp_servers, set(self.mcp_servers), ("agents", agent_key)
            )
        for proj_key, project in self.projects.items():
            servers = set(self.mcp_servers)
            for name, override in (project.mcp_servers or {}).items():
                loc = ("projects", proj_key, "mcp_servers", name)
                self._check_server_name(name, loc)
                try:
                    merge_mcp_server(self.mcp_servers.get(name), override)
                except ValueError as e:
                    raise_field_validation_error(self, loc, e)
                servers.add(name)
            for agent_key, agent_override in (project.agents or {}).items():
                self._check_allowed(
                    agent_override.tools or [],
                    agent_override.mcp_servers or [],
                    servers,
                    ("projects", proj_key, "agents", agent_key),
                )
        return self

    def _check_server_name(self, name: str, loc: tuple[str, ...]) -> None:
        if not MCP_SERVER_NAME.fullmatch(name) or name in TESTBENCH_TOOLS:
            raise_field_validation_error(
                self,
                loc,
                ValueError(
                    f"MCP server name '{name}' must use lowercase letters, digits and '_', "
                    "start with a letter and not be the name of a TestBench tool."
                ),
            )

    def _check_allowed(
        self,
        tools: list[str],
        servers: list[str],
        known_servers: set[str],
        loc: tuple[str, ...],
    ) -> None:
        unknown_tools = sorted(set(tools) - TESTBENCH_TOOLS)
        if unknown_tools:
            raise_field_validation_error(
                self,
                (*loc, "tools"),
                ValueError(
                    f"Unknown tools: {', '.join(unknown_tools)}. "
                    f"Known: {', '.join(sorted(TESTBENCH_TOOLS))}."
                ),
            )
        unknown_servers = sorted(set(servers) - known_servers)
        if unknown_servers:
            raise_field_validation_error(
                self,
                (*loc, "mcp_servers"),
                ValueError(f"No MCP server is configured as {', '.join(unknown_servers)}."),
            )

    def _tool_names(self) -> frozenset[str]:
        """Every name a prompt step may give as a tool: code tools and configured servers."""
        servers = set(self.mcp_servers)
        for project in self.projects.values():
            servers |= set(project.mcp_servers or {})
        return TESTBENCH_TOOLS | servers

    @model_validator(mode="after")
    def validate_agent_definitions(self):
        """Validate every agent definition and read its ``endpoint_path`` and ``class_path``.

        Two agents are exempt, because for them an agent definition is not
        something the operator asked for:

        * a **disabled** agent -- it gets no endpoint, so requiring its agent
          definition to exist would make ``enabled = false`` an incomplete off
          switch, and that is the documented way to withdraw an agent. Its
          definition is still read when it can be, so the console can show it;
        * an **untouched built-in whose agent definition is absent** -- since the
          ``agents`` table merges onto the built-ins, every config carries all
          three, including one whose ``prompts_dir`` holds only the operator's
          own agents. Failing there would refuse to start a service, naming an
          agent the operator never wrote down. It is dropped with a warning
          instead: it cannot run.

        Every language that has the agent definition must name the same
        endpoint and class as the configured language (ADR 0004). A project's
        fork (``agent_file``) is read in the project's language and may name
        its own; its values land in the project override's excluded fields.
        """
        for agent_key, agent in list(self.agents.items()):
            if not agent.enabled:
                self._read_definition_quietly(agent)
                continue
            try:
                definition = self._read_definition(agent.agent_file, self.language.value)
            except ValueError as e:
                if self._is_untouched_builtin(agent_key, agent) and _prompt_file_is_absent(
                    agent.agent_file, self.prompts_dir, self.language.value
                ):
                    logger.warning(
                        "Built-in agent '%s' is not configured and its agent definition '%s' was "
                        "not found under '%s'. The agent is unavailable. Configure it explicitly "
                        "if you meant to run it; otherwise this message can be ignored.",
                        agent_key,
                        agent.agent_file,
                        self.prompts_dir,
                    )
                    del self.agents[agent_key]
                    continue
                raise_field_validation_error(self, ("agents", agent_key, "agent_file"), e)
            agent.endpoint_path = definition.endpoint_path
            agent.class_path = definition.class_path
            try:
                self._check_languages_agree(agent)
            except ValueError as e:
                raise_field_validation_error(self, ("agents", agent_key, "agent_file"), e)

        self._read_project_forks()
        try:
            self._check_endpoints_unique()
        except ValueError as e:
            raise_field_validation_error(self, ("agents",), e)
        return self

    def _read_project_forks(self) -> None:
        """Read the endpoint and class of every project's fork into its override."""
        for proj_key, project in self.projects.items():
            project_language = (
                project.language.value if project.language is not None else self.language.value
            )
            for agent_key, agent_override in (project.agents or {}).items():
                if agent_override.agent_file is None:
                    continue
                try:
                    definition = self._read_definition(agent_override.agent_file, project_language)
                except ValueError as e:
                    raise_field_validation_error(
                        self, ("projects", proj_key, "agents", agent_key, "agent_file"), e
                    )
                agent_override.endpoint_path = definition.endpoint_path
                agent_override.class_path = definition.class_path

    def _read_definition(self, file: Path, language: str) -> PromptDefinition:
        """Validate the agent definition *file* in *language* and parse it.

        Raises:
            ValueError: It is missing, malformed, or does not fit the model.
        """
        path = validate_prompt_file(file, prompts_dir=self.prompts_dir, language=language)
        try:
            definition = get_prompt_definition(path)
        except ValidationError as e:
            raise ValueError(f"Invalid agent definition '{path}': {e}") from e
        check_step_tools(definition, self._tool_names(), path)
        return definition

    def _read_definition_quietly(self, agent: AgentConfig) -> None:
        """Fill in *agent*'s endpoint and class if its definition can be read; else leave them."""
        try:
            definition = self._read_definition(agent.agent_file, self.language.value)
        except ValueError:
            return
        agent.endpoint_path = definition.endpoint_path
        agent.class_path = definition.class_path

    def _check_languages_agree(self, agent: AgentConfig) -> None:
        """Every language that has *agent*'s definition names the same endpoint and class.

        Raises:
            ValueError: A language names a different ``endpoint_path`` or ``class_path``.
        """
        if self.prompts_dir is None or agent.agent_file.is_absolute():
            return
        for language in LanguageOption:
            if language == self.language:
                continue
            path = self.prompts_dir / language.value / agent.agent_file
            if not path.is_file():
                continue
            definition = self._read_definition(path, language.value)
            for field in ("endpoint_path", "class_path"):
                ours, theirs = getattr(agent, field), getattr(definition, field)
                if ours != theirs:
                    raise ValueError(
                        f"'{field}' differs between the languages of '{agent.agent_file}': "
                        f"'{ours}' ({self.language.value}) and '{theirs}' ({language.value}). "
                        "Every language of an agent must name the same one."
                    )

    def _check_endpoints_unique(self) -> None:
        """No two agents, or forks with an endpoint of their own, share an endpoint path.

        A fork that keeps its agent's endpoint gets no route of its own, so it
        does not count.

        Raises:
            ValueError: Two of them name the same path.
        """
        owners: dict[str, str] = {}

        def claim(path: str, owner: str) -> None:
            if path in owners:
                raise ValueError(
                    f"Endpoint path '{path}' is used by both {owners[path]} and {owner}. "
                    "Every agent and every fork with an endpoint of its own needs its own path."
                )
            owners[path] = owner

        for agent_key, agent in self.agents.items():
            if agent.enabled and agent.endpoint_path:
                claim(agent.endpoint_path, f"agent '{agent_key}'")
        for proj_key in self.projects:
            for agent_key, path in project_endpoints(self, proj_key).items():
                claim(path, f"the fork of agent '{agent_key}' in project '{proj_key}'")

    @model_validator(mode="after")
    def validate_config(self):
        for agent in self.agents.values():
            if not agent.enabled:
                continue
            self._validate_imported_agent(agent.class_path, agent.agent_file, self.language.value)
        for proj_key, project in self.projects.items():
            project_language = (
                project.language.value if project.language is not None else self.language.value
            )
            for agent_key, override in (project.agents or {}).items():
                agent = self.agents.get(agent_key)
                if agent is None or override.agent_file is None:
                    continue
                if not (override.enabled if override.enabled is not None else agent.enabled):
                    continue
                try:
                    self._validate_imported_agent(
                        override.class_path or agent.class_path,
                        override.agent_file,
                        project_language,
                    )
                except ValueError as e:
                    raise_field_validation_error(
                        self, ("projects", proj_key, "agents", agent_key, "agent_file"), e
                    )
        return self

    def _validate_imported_agent(self, class_path: str, agent_file: Path, language: str) -> None:
        """Import the agent class *class_path* and check the agent definition against it."""
        try:
            module_path, class_name = class_path.rsplit(".", 1)
        except ValueError as e:
            raise ValueError(
                "'class_path' must be a valid import path, e.g. 'package.module.ClassName'."
            ) from e

        try:
            module = importlib.import_module(module_path)
            getattr(module, class_name)
        except (ImportError, AttributeError) as e:
            raise ValueError(f"cannot import '{class_name}' from '{module_path}': {e}") from e

        prompt_path = resolve_prompt_file_path(
            agent_file, prompts_dir=self.prompts_dir, language=language
        )
        user_variables = template_variables(prompt_file=prompt_path)
        agent_data: Any = {}
        for _, obj in inspect.getmembers(module):
            if inspect.isclass(obj) and hasattr(obj, "AGENT_DATA_CLASS"):
                agent_data = get_type_hints(obj.AGENT_DATA_CLASS).keys()

        if not validate_agent_variable(user_variables, agent_data):
            logger.error(
                "Template validation failed. User variables: %s do not match agent data requirements.",
                user_variables,
            )
            raise ValueError(
                "Failed to validate template: variables are incompatible with the agent."
            )
        chain_errors = chain_reference_errors(prompt_path)
        if chain_errors:
            raise ValueError(
                f"Failed to validate the step chain of '{prompt_path}': {' | '.join(chain_errors)}"
            )

    @model_validator(mode="after")
    def validate_agent_args(self):
        """Validate each agent's ``args`` against its ``ARGS_CLASS``.

        The global table must be complete on its own; each project override is
        validated merged over it, so a project can only override keys. A
        project's fork with a class of its own is validated against that
        class's ``ARGS_CLASS``.
        """
        for agent_key, agent in self.agents.items():
            args_class = _args_class(agent.class_path)
            if args_class is not None:
                try:
                    args_class.model_validate(agent.args)
                except ValidationError as e:
                    raise_nested_validation_error(self, ("agents", agent_key, "args"), e)

            for proj_key, project in self.projects.items():
                agent_override = (project.agents or {}).get(agent_key)
                if agent_override is None:
                    continue
                own_class = agent_override.class_path not in (None, agent.class_path)
                if agent_override.args is None and not own_class:
                    continue
                project_args_class = _args_class(agent_override.class_path or agent.class_path)
                if project_args_class is None:
                    continue
                try:
                    project_args_class.model_validate(
                        merge_agent_args(agent.args, agent_override.args)
                    )
                except ValidationError as e:
                    raise_nested_validation_error(
                        self, ("projects", proj_key, "agents", agent_key, "args"), e
                    )
        return self


def _args_class(class_path: str) -> Any:
    """The ``ARGS_CLASS`` of the agent class *class_path*, or ``None``.

    ``None`` too when *class_path* is empty or cannot be imported: an agent
    whose definition was not read, or a disabled one whose class is gone,
    has nothing to validate its args against.
    """
    if not class_path:
        return None
    try:
        module_path, class_name = class_path.rsplit(".", 1)
        agent_class = getattr(importlib.import_module(module_path), class_name)
    except (ValueError, ImportError, AttributeError):
        return None
    return getattr(agent_class, "ARGS_CLASS", None)


def project_endpoints(config: AppConfig, project_name: str) -> dict[str, str]:
    """The endpoint paths of *project_name*'s forks that differ from their agent's, by agent key.

    Only enabled forks of known agents count: they are the ones that get a
    route of their own, serving only that project (ADR 0004).
    """
    project = config.projects.get(project_name)
    result: dict[str, str] = {}
    for agent_key, override in ((project.agents if project else None) or {}).items():
        agent = config.agents.get(agent_key)
        if agent is None or not override.endpoint_path:
            continue
        if override.endpoint_path == agent.endpoint_path:
            continue
        if not (override.enabled if override.enabled is not None else agent.enabled):
            continue
        result[agent_key] = override.endpoint_path
    return result
