# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

### Added

- **LLM provider `pydantic_ai`**: one client for the providers that pydantic-ai supports, with the
  model given as `<provider>:<model>`, for example `ollama:qwen3`, `openai:gpt-4o` or
  `azure:<deployment>`. `[testbench-ai-service.llm_config]` gains `providers` (connection settings
  per provider such as `base_url`; a project's entries are merged over the global ones, those of a
  request are ignored) and `settings` (model settings such as `temperature`). API keys come only
  from the environment: `{PROJECT}_{PROVIDER}_API_KEY`, then `{PROVIDER}_API_KEY`. Providers such
  as Google, Mistral, Groq and Bedrock need their pydantic-ai extra installed. Azure can
  authenticate via Microsoft Entra ID with `auth_method = "entra_id"` in `providers.azure`, using
  the service principal from `{PROJECT}_AZURE_TENANT_ID`/`_CLIENT_ID`/`_CLIENT_SECRET`, then the
  same names without the project prefix. The console offers the provider; its model lists then
  show only the models added for it under `extra_models`. Documented in
  `docs/llm-providers/pydantic-ai-setup.md`.
- **Structured output** for every provider: an answer an agent validates against a Pydantic model
  (`get_structured_ai_response`, in a step chain the last step) is requested with the model's JSON
  schema instead of through the prompt alone.
- **`model_settings`** in `[testbench-ai-service.llm_config]`: model settings for one model, keyed
  by its name with or without provider prefix, globally and per project. See "Model settings" in
  `docs/configuration.md`.
- **Custom models**: `class_path` may name a pydantic-ai `Model` or a function returning one, built
  with the model name and the entries of `providers.custom`. Documented in
  `docs/llm-providers/custom-client.md`.
- **Tool loops in prompt steps** (ADR 0006): a step that names `tools` in the agent definition lets
  the model read more context itself before it answers; the step gets exactly the tools it names.
  `config.toml` holds the limits per agent (`max_requests`, `max_tool_calls`,
  `max_tool_result_chars`, globally or per project). TestBench tools
  `read_test_case_set`, `list_sibling_test_case_sets`, `read_test_theme` and `read_requirement`
  read with the rights of the user who started the agent; external MCP servers are configured under
  `[testbench-ai-service.mcp_servers.<name>]`, reached over HTTP only, with an explicit
  `allowed_tools` list and a token from `{PROJECT}_MCP_<SERVER>_TOKEN`, then `MCP_<SERVER>_TOKEN`.
  Every tool call is on the job page, and the end of each loop names the tools called. A tool name that is neither a TestBench tool nor a configured
  server stops the service at startup. See "Tools and MCP servers" in `docs/configuration.md`.
- **Web console: tools of a prompt step.** The step pane lists the TestBench tools, with the
  permission each needs, and the configured MCP servers with their allowed tools, each with a
  switch; the tree marks steps with tools. The list comes from the new `GET /admin/api/tools`,
  which names servers but never their URL or headers.
- **Tool loops with a structured answer no longer hang on gpt-5.5**: the answer comes as JSON
  in the reply instead of through an output tool, where the model supports that. Before, the
  request after a tool result mostly ran into the timeout ("Test Ideas with Context").
- **Variants with context for the other agents**: the Test Case Set Describer gets "Description
  with Context" ("Beschreibung mit Kontext"), the Defect Explainer "Explanation with Context"
  ("Erklärung mit Kontext"), the Test Idea Generator "Test Ideas with Context" ("Testideen mit
  Kontext"). New TestBench tools `read_execution_results` (the verdicts and execution comments of
  all test cases of the test case set in the cycle) and `list_theme_test_case_sets` (every test
  case set below the test theme, with its key). The describer and the defect explainer accept the
  RM service arguments for requirement texts.
- **Test Case Set Reviewer: variant "Review with Context"** ("Prüfung mit Kontext") that reads
  linked requirements, the test theme and neighbouring test case sets with tools. The reviewer now accepts the RM service arguments (`rm_service_url`, ...) for requirement
  texts.

### Changed

- **pydantic-ai's banner and update check are off**: a service started in a console neither prints
  the banner on its first agent run nor checks `info.pydantic.dev` for updates.
- **One LLM client for every provider** (ADR 0005). `openai`, `anthropic`, `azure_openai` and
  `custom` now run through pydantic-ai; existing configurations keep working unchanged and send the
  same requests as before: temperature 0 for chat models, reasoning effort `medium`, Claude
  thinking budgets and `max_tokens` as before, Azure through the Responses API, the same API key
  variables. `settings` now apply to every provider, and a project's or request's `settings`
  override the global ones key by key instead of replacing the whole table. `thinking` replaces the
  fixed reasoning effort and can be set per model. Models without a provider prefix get one by
  their name (`gpt-*`/o-series to OpenAI or Azure, `claude-*` to Anthropic), also with
  `pydantic_ai`. `extra_models.<name>.routing` now names the family whose default settings a model
  gets, and accepts every family for `pydantic_ai`. `deployment_mapping` also applies to `azure:`
  and `azure-responses:` models.
- **A request can no longer change the connection settings**: `providers`, `azure_endpoint`,
  `api_version`, `auth_method` and `class_path` in a request's `llm_config` are ignored with a
  warning, so a request cannot send the service's credentials to another host.
- **Custom clients derived from `LLMClient` are deprecated.** They still work, answer text only
  and are warned about once when first used. They no longer receive `_strict_response_validation`.
- An empty answer from a model is an error for every provider, as it was for OpenAI and Anthropic.
- The service now installs `openai` 3.

## [1.4.1][1.4.1] - 2026-12-21

Fixes the wheel of 1.4.0, which shipped without the web console. The release binaries were not
affected. No configuration changes are required.

### Changed

- The agent pages of the documentation name the TestBench plugin each agent needs, and start the
  usage steps from that plugin. The Test Idea Generator's plugin exists from TestBench 5.0 on.
- The custom agent page is now the last one in the agent documentation.

### Fixed

- The wheel attached to a release contains the web console. It was built without it, so
  `/admin` showed the "web console has not been built" page after `pip install`.
- The progress of a job no longer jumps back to an older count while the Test Case Set Reviewer,
  the Test Case Set Describer or the Defect Explainer ask the model about several items at once.
- Without a built web console, an unknown path under `/admin/api` answers `404` instead of the
  placeholder page.
- Broken links to the TestBench plugin section in the quickstart and the configuration
  walkthrough, and a placeholder that broke the documentation build.

## [1.4.0][1.4.0] - 2026-12-17

Adds a web console, the Test Idea Generator and agent jobs. The shape of `config.toml` and the
prompt files changes; existing installations are migrated at the first start. Read **Changed**
before upgrading, and back up `config.toml` and `prompts_dir` first.

### Added

#### Web console

- A web console at `/admin`, served by the service itself and bundled in the release binary.
  Users sign in with their TestBench credentials against the server configured as
  `tb_server_url`. Editing requires the global `Administrator` role; every other session is
  read-only. A failed sign-in names the likely cause. The service root `/` redirects to the
  console, or to the Swagger UI when the console is disabled. Documented in
  `docs/web-console/index.md`.
- `[testbench-ai-service.admin_ui]` with `enabled` (default `true`) and `require_loopback`
  (default `false`). With `enabled = false`, `/admin` and the console API return `404`; the agent
  endpoints are unaffected.
- **Status** screen with service health, TestBench connection, API keys, token usage per model
  and recent activity.
- **Service**, **LLM provider** and **Logging** screens that edit `config.toml`, the LLM settings
  also per project. Changes are queued, shown as an exact diff and validated before anything is
  written. Comments, key order and formatting survive, the previous contents are kept as
  `config.toml.bak`, and the service reloads in place. **Raw config.toml** shows the complete
  resulting file.
- **Restart now** for settings a running process cannot take up, such as `host`, `port` and the
  TLS paths. It works in a terminal, from the executable and as a Windows service. Console
  sessions survive, and a configuration that cannot start falls back to the previous one.
- Changing `tb_server_url` in the console requires an Administrator login at the new server.
- **Agents** screen with a switch and a model per agent, a matrix of agents against projects, and
  a detail screen that edits an agent globally or per project, including its agent variables
  (`args`).
- **Projects** screen with language, agent switches and agent variables per project. Projects
  that `config.toml` mentions but TestBench does not know are flagged.
- **Prompts** screen to edit agent definitions and their templates, with completion, a syntax
  check, a sandboxed preview and a test run against a real model. Before saving, it lists the
  files that will be created, updated and deleted; changed and deleted files are kept as
  `<file>.bak`. **Give this project its own prompt** copies an agent definition for one project.
  Saving or copying does not preserve hand-written comments in `agent.yaml`.

#### Agents and jobs

- **Test Idea Generator** (`generate_test_ideas`), a new opt-in agent that generates test ideas
  for the requirements assigned below a test theme. From TestBench 5.0 it creates one test case
  set per idea, which needs the `ModifyTestStructureElements` permission; otherwise, or with
  `create_test_case_sets = false`, it writes the ideas into the theme's description. The prompt
  variable `test_case_template` sets the structure of the test case descriptions. `init` adds the
  agent to a new `config.toml`. Documented in `docs/agents/generate-test-ideas.md`.
- Agent jobs. Every agent trigger returns a `job_id` in its `202` response, and
  `GET /jobs/{job_id}` reports status, progress, steps with their logs, warnings, error and
  report to the user who triggered the run. Jobs are kept in the `usage_file` SQLite file;
  `[testbench-ai-service.jobs] retention_days` (default 90) deletes older ones at startup. The
  console's **Jobs** screen lists a user's own jobs. Documented in `docs/agents/index.md`.
- A job can be opened in the browser: `POST /jobs/{job_id}/view-ticket` returns a one-time ticket
  for the standalone page `/jobs/{job_id}/view`, so the JWT never reaches the browser.
- Optional agent arguments: an `args` table per agent, validated at startup and merged key by key
  with a project's override.
- For custom agents: `ARGS_CLASS` declares the accepted `args`, `USES_LLM = False` runs an agent
  without an LLM client, `ONE_RUN_PER_ROOT` refuses a second run on the same element while one is
  running, and `ExecutionContext.agent_key` carries the key the agent is configured under. Pass
  `agent_key=context.agent_key` when resolving write-back templates.

#### Prompts, models and logging

- Step chains in prompts. A variant may carry `steps` instead of `messages`; the steps run one
  after the other, a later step reads an earlier answer as `{{ steps.<name> }}`, and each step may
  set its own `model`. Works for every agent. Documented in `docs/prompts.md`.
- A model per agent: `[testbench-ai-service.llm_config.agent_models]` maps agent keys to models
  and takes precedence over `model`. A project can override it agent by agent.
- `[testbench-ai-service.llm_config.extra_models]` adds models the service does not know yet,
  with the provider and request shape to use. Documented in `docs/configuration.md`.
- `timeout` and `max_retries` in `[testbench-ai-service.llm_config]` are now validated and
  documented.
- Token usage is counted per provider and model and kept in `usage.sqlite` next to `config.toml`,
  or in the file set as `usage_file`. Only totals are stored.
- An activity log in JSON Lines format that feeds the console's Status screen, configured under
  `[testbench-ai-service.logging.activity]` and enabled by default.

### Changed

- **Agents are now defined in `agent.yaml`; `config.toml` only switches them on.**
  - `prompts_dir/<language>/<agent>/prompt.yaml` is now `agent.yaml`, the *agent definition*, and
    also holds `endpoint_path` and `class_path`. Every language file of an agent must name the
    same two. The JSON schema is now `agent.schema.json`.
  - An agent block in `config.toml` keeps `enabled`, `agent_file` (replaces `prompt.file`,
    relative to `prompts_dir/<language>/`) and `args`. `endpoint_path`, `class_path` and the
    `[...prompt]` table are gone. Built-in agents need no block at all.
  - The default variant is the definition's `default_variant`. A variable's default is its
    `default_value`, which the service fills in when a request does not send the variable.
  - A project override takes `enabled`, `variant` (replaces `prompt.variant`), `agent_file` and
    `args`. A project's own agent definition may name a different class or endpoint.

  **Existing installations are migrated automatically at the first start**, and every change is
  logged as a warning:
  - `config.toml` is backed up once as `config.toml.bak-<timestamp>` and rewritten with its
    comments preserved, except a comment directly above a removed `[...prompt]` table.
  - Every `prompt.yaml` under `prompts_dir` is renamed to `agent.yaml` and gets `endpoint_path`
    and `class_path` inserted; its comments survive.
  - A global `prompt.variant` becomes `default_variant`, and `prompt.vars` become the variables'
    `default_value`. A project's `vars` go into the project's own agent definition, which is
    created if needed. **Writing variable defaults loses the comments in that `agent.yaml`.**
  - The definitions shipped in the package are never changed. If `prompts_dir` is the package
    default and `config.toml` disagrees with them, the service stops with an error: run
    `testbench-ai-service init --prompts-dir <dir>`, set `prompts_dir`, and start again.

  Custom agents already configured the old way are migrated too. New ones put `endpoint_path` and
  `class_path` into each language's `agent.yaml` and are registered with `enabled = true` and
  `agent_file = "<dir>/agent.yaml"`.
- **Configuring one built-in agent no longer drops the others.** A partial
  `[testbench-ai-service.agents.<key>]` block overrides only the settings it names. To turn an
  agent off, set `enabled = false`.
- A disabled agent is no longer checked at startup. A built-in agent that is not configured and
  has no files in a custom `prompts_dir` is skipped with a warning.
- The service starts without a provider API key. The LLM clients are created on demand, so a
  missing key surfaces on the first agent request.
- The built-in model lists follow the current OpenAI, Azure OpenAI and Anthropic offerings. New:
  `gpt-5.6-sol`, `gpt-5.6-terra`, `gpt-5.6-luna`, `gpt-6-astra`, `gpt-6-sol`, `gpt-6-luna`,
  `gpt-6.1-sol`, `gpt-6.1-terra`, `claude-opus-5`, `claude-opus-5-5`, `claude-sonnet-5`,
  `claude-sonnet-5-5`, `claude-haiku-5-5`, `claude-fable-5` and `claude-fable-5-1`.

### Removed

- Models that are no longer offered, from the built-in lists: `gpt-3.5-turbo*`, `gpt-4`,
  `gpt-4-turbo*`, the `gpt-4o*-search-preview` models, the o-series (`o1*`, `o3*`, `o4-mini*`) and
  `claude-opus-4-1*`. These names now take the fallback request unless `extra_models` declares them.

### Fixed

- A run whose `llm_config.model` belongs to another provider than the prompt's model now reaches
  that provider's client.
- A project that overrides both `language` and an agent's prompt file no longer keeps the service
  from starting. The file is now checked against the project's language.
- A `port` outside 1 to 65535 is rejected when the configuration is validated instead of failing
  when the server binds.
- A fresh installation no longer fails at startup with `No module named 'httpx'`. `httpx` is now
  a declared dependency; current `openai` and `anthropic` versions stopped installing it.

### Security

- Prompt and write-back templates are rendered in a sandboxed Jinja environment. Before, an edited
  template could run code in the service process.

## [1.3.1][1.3.1] - 2026-11-26

### Added

- Support for Python 3.15.

### Changed

- The `openai` dependency accepts 3.x, and `anthropic` accepts 1.x.

### Removed

- Support for Python 3.10. Python 3.11 or newer is required.

## [1.3.0][1.3.0] - 2026-10-27

Release for **TestBench 4.2**. The minimum TestBench version for the built-in agents stays at
4.1.

### Changed

- Dependency raised to `testbench2robotframework>=2.1.0,<3.0.0`, the release that ships with
  TestBench 4.2.
- Documentation states that the service is tested against TestBench 4.2, describes the
  responsible-person precheck and the lock handling of the Test Case Set Reviewer and Describer,
  and lists the JSON-TOV check and the accepted `Fail` verdict of the Defect Explainer.

## [1.2.2][1.2.2] - 2026-10-09

### Added

- The Test Case Set Reviewer and Describer skip a test case set when another user is entered as
  responsible for its specification, with a localized precheck warning naming that user.

### Fixed

- A specification that was already locked before the run stays locked after the Test Case Set
  Reviewer or Describer finishes instead of being unlocked.

## [1.2.1][1.2.1] - 2026-08-25

### Added

- `tb_connect_timeout`, `tb_read_timeout` and `tb_max_retries` in `app_config` to tune outbound
  TestBench requests. They default to 10 s, 120 s and 3 retries; documented in
  `docs/configuration.md`.

### Fixed

- Outbound TestBench requests are now bounded and retried. The adapter that
  `testbench-cli-reporter` mounts has no timeout of its own and overwrites any per-request
  timeout, so a stalled request blocked the connection heartbeat — observed at 600 s — and a
  keep-alive connection dropped by the peer aborted the whole agent run with a
  `ConnectionError`. The service now mounts an adapter that applies a default
  `(connect, read)` timeout only when the caller supplied none and retries connection and read
  failures. Retries are limited to idempotent methods, so a `PATCH` on a specification is never
  replayed and a review comment cannot be appended twice.
- Token validation during authentication is bounded as well, so an unreachable or stalled
  TestBench server fails the request instead of hanging it.
- A TestBench server that accepts the connection and then stalls now returns `502 Bad Gateway`
  instead of `500 Internal Server Error`. With the request timeouts in place such a server
  raises `requests.exceptions.Timeout`, which is not a `ConnectionError` and therefore escaped
  the handlers that translate unreachable-server failures into a `502`.
- Test case sets are no longer skipped when the project uses a unique-ID prefix other than
  `iTB`. Node filtering now matches the `-TC-<number>` suffix instead of the full
  `iTB-TC-<number>` pattern.

## [1.2.0][1.2.0] - 2026-08-20

### Added

- Microsoft Entra ID authentication for Azure OpenAI via a service principal, selected with `auth_method = "entra_id"` in `llm_config`. Credentials are read from `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` and `AZURE_CLIENT_SECRET`, with per-project overrides using the `{PROJECT}_` prefix. A project that sets none of the three variables uses the global service principal; setting only some of them is rejected with `Entra ID authentication ... is incompletely configured`, which names the variables that are missing.
- `azure-identity` and `aiohttp` as runtime dependencies. Both are required for `auth_method = "entra_id"` and are bundled in the released binary; they are imported only when Entra ID authentication is actually configured, so API key installations are unaffected.

### Fixed

- Azure OpenAI client creation no longer overrides the provider resolved from the model name, so a `claude-*` model in a prompt variant correctly creates an Anthropic client even when `provider = "azure_openai"` is configured.

## [1.1.0][1.1.0] - 2026-07-30

### Added

- Minimum TestBench version check: all built-in agents now verify the connected server during
  precheck and fail with `409 Conflict` and a localized message if it is older than
  **TestBench 4.1**.
- `check_min_testbench_version(context, conn)` helper, available to custom agents. Custom agents
  that support older servers can skip it or check `conn.server_version` themselves.
- The Defect Explainer now rejects **XML-based test object versions**. Only JSON-based TOVs are
  supported — either set directly on the TOV or inherited from the project's default exchange
  format.
- TestBench API support for reading project and TOV metadata: `get_project_details()`,
  `get_tov_details()` and `is_json_based_tov()`, backed by the new `ProjectDetails`, `TOVDetails`
  and `ProjectContext` models and the `ProjectStatus`, `ProjectExchangeFormat` and
  `TOVExchangeFormat` enums.
- English and German messages for both new precheck failures.
- Dependabot configuration to keep GitHub Actions up to date.

### Changed

- The Defect Explainer reads failure messages and inserts explanations using the `data-tb-*`
  anchors of the current **testbench2robotframework 2.x** comment format. Comments written by
  tb2rf 1.1 and older are still handled by a legacy fallback.
- Re-running the Defect Explainer on the same test case now replaces the previous explanation
  instead of appending another one — including when only its heading remained in the stored
  comment.
- LLM output is HTML-escaped before it is written into an execution comment, so explanations
  containing `<` or `&` no longer corrupt the comment markup.
- Dependencies now require final releases instead of pre-releases:
  `testbench-cli-reporter>=3.0.0,<4.0.0` and `testbench2robotframework>=2.0.0,<3.0.0`.
- Documentation states the TestBench version requirements per agent and the TOV format
  restriction of the Defect Explainer.

### Fixed

- An empty execution comment is no longer replaced by a bare AI disclaimer heading.
- Execution traces passed to the LLM keep table cells on one line and no longer contain
  non-breaking spaces from tb2rf's comment indentation.
- Test cases without an explanation are skipped instead of producing an empty annotation.

## [1.0.1][1.0.1] - 2026-06-29

### Fixed

- Use the current version of a test case set instead of the checked-in version.
- Do not automatically switch to a checked-in version just because one exists.

## [1.0.0][1.0.0] - 2026-06-12

### Added

- Initial public release as open source project
- Three AI agents: test case set reviewer, test case set describer, and defect explainer
- Pluggable LLM provider architecture with built-in support for OpenAI, Azure OpenAI, and Anthropic
- YAML-based prompt templates with Jinja2 support for full customization
- Per-project overrides for language and LLM configuration
- German and English locale support
- REST API with built-in Swagger UI at `/docs`
- SSL/TLS support with optional mutual TLS (mTLS)
- Trusted reverse proxy configuration
- CLI commands: `init` (scaffold config) and `start` (run the service)

[1.0.0]: https://github.com/imbus/testbench-ai-service/releases/tag/v1.0.0
[1.0.1]: https://github.com/imbus/testbench-ai-service/releases/tag/v1.0.1
[1.1.0]: https://github.com/imbus/testbench-ai-service/releases/tag/v1.1.0
[1.2.0]: https://github.com/imbus/testbench-ai-service/releases/tag/v1.2.0
[1.2.1]: https://github.com/imbus/testbench-ai-service/releases/tag/v1.2.1
[1.2.2]: https://github.com/imbus/testbench-ai-service/releases/tag/v1.2.2
[1.3.0]: https://github.com/imbus/testbench-ai-service/releases/tag/v1.3.0
[1.3.1]: https://github.com/imbus/testbench-ai-service/releases/tag/v1.3.1
[1.4.0]: https://github.com/imbus/testbench-ai-service/releases/tag/v1.4.0
[1.4.1]: https://github.com/imbus/testbench-ai-service/releases/tag/v1.4.1
