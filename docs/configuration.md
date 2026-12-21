---
sidebar_position: 3
title: Configuration
---
# Configuration

The TestBench AI Service is configured through a single TOML file (default: `config.toml` in the installation directory). This page documents every available option.

:::tip
Use the `init` command to generate a default configuration file instead of writing one from scratch:

```bash
testbench-ai-service init
```

See [CLI Commands](cli.md) for all options.
:::

---

## Configuration precedence

The following order shows which source takes precedence when the same setting is defined in multiple places (highest priority first):

1. **Request-level overrides** (per-request `prompt_config` and `llm_config` in the API body)
2. **Project-specific overrides** (`[testbench-ai-service.projects.<name>]`)
3. **Command-line flags** (`start --host ... --port ...`)
4. **Environment variables** (for API keys: `OPENAI_API_KEY`, `AZURE_OPENAI_API_KEY`, `ANTHROPIC_API_KEY`)
5. **`config.toml`**
6. **Built-in defaults**

---

## Full example

```toml
# config.toml
[testbench-ai-service]
tb_server_url = "https://localhost:9443/api/"
host = "127.0.0.1"
port = 8010
debug = false
language = "de"
prompts_dir = "prompts"
# tb_ssl_verify = true          # set to false to disable TLS verification (insecure)
# tb_ssl_ca_bundle = "/path/to/ca-bundle.pem"  # path to custom CA bundle
# tb_connect_timeout = 10.0     # seconds to wait for a connection
# tb_read_timeout = 120.0       # seconds to wait for data before giving up
# tb_max_retries = 3            # retries for failed TestBench connections

# LLM provider configuration
[testbench-ai-service.llm_config]
provider = "openai"

# Console logging
[testbench-ai-service.logging.console]
log_level = "INFO"
log_format = "%(levelname)s: %(message)s"

# File logging
[testbench-ai-service.logging.file]
file_name = "testbench-ai-service.log"
log_level = "INFO"
log_format = "%(asctime)s - %(levelname)8s - %(name)s - %(message)s"

# Browser console at /admin
[testbench-ai-service.admin_ui]
enabled = true
# require_loopback = false      # refuse console clients that are not on this host

# agent: Test Case Set Reviewer
[testbench-ai-service.agents.test_case_set_reviewer]
enabled = true
agent_file = "test_case_set_reviewer/agent.yaml"

# agent: Test Case Set Describer
[testbench-ai-service.agents.test_case_set_describer]
enabled = true
agent_file = "test_case_set_describer/agent.yaml"

# agent: Defect Explainer
[testbench-ai-service.agents.defect_explainer]
enabled = true
agent_file = "defect_explainer/agent.yaml"

# Project-specific overrides
[testbench-ai-service.projects."My Project"]
language = "en"

[testbench-ai-service.projects."My Project".agents.test_case_set_reviewer]
enabled = false
```

The three built-in agent blocks above only spell out the defaults; you can leave them out. The endpoint, implementing class, prompt variants and prompt variable defaults of an agent live in its [agent definition](prompts.md) (`agent.yaml`), not in `config.toml`.

---

## Service settings

**`[testbench-ai-service]`**

| Option            | Type    | Description                                                                                                   | Default                           |
| ----------------- | ------- | ------------------------------------------------------------------------------------------------------------- | --------------------------------- |
| `tb_server_url`    | String  | Base URL of the TestBench REST API server.                                                                    | `"https://localhost:9443/api/"` |
| `tb_ssl_verify`    | Boolean | Verify the SSL/TLS certificate of the TestBench server. Set to `false` to disable (insecure).                | `true`                          |
| `tb_ssl_ca_bundle` | String  | Path to a CA bundle file for verifying the TestBench server certificate. Takes precedence over `tb_ssl_verify` when set. | —                   |
| `tb_connect_timeout` | Float | Seconds to wait while establishing a connection to the TestBench server. | `10.0` |
| `tb_read_timeout`  | Float   | Seconds to wait for data from the TestBench server before giving up. Bounds requests that would otherwise stall indefinitely. | `120.0` |
| `tb_max_retries`   | Integer | Retries for a TestBench request that failed with a connection error. Only idempotent methods are retried; `POST` and `PATCH` are never replayed. | `3` |
| `host`             | String  | Host address to bind to.                                                                                      | `"127.0.0.1"`                   |
| `port`             | Integer | Port number to listen on.                                                                                     | `8010`                          |
| `debug`            | Boolean | Enable debug mode (verbose logging, auto-reload).                                                             | `false`                         |
| `language`         | String  | Default language for prompt resolution and localization (`"en"` or `"de"`).                               | `"de"`                          |
| `prompts_dir`      | String  | Directory containing the agent definitions (`<language>/<agent>/agent.yaml`) and their templates. A relative `agent_file` is resolved against this directory. | Built-in prompts directory        |
| `usage_file`       | String  | SQLite file holding the token usage per model, shown on the web console's Status screen. A relative path is resolved against the directory of `config.toml`. Delete the file to reset the counts. Changing it takes effect after a restart. | `usage.sqlite` next to `config.toml` |

**Example:**

```toml
# config.toml
[testbench-ai-service]
tb_server_url = "https://localhost:9443/api/"
host = "127.0.0.1"
port = 8010
debug = false
language = "de"
prompts_dir = "C:\\TestBenchAIService\\prompts"
...
```

### HTTPS / TLS

| Option          | Type   | Description                                                                    | Default |
| --------------- | ------ | ------------------------------------------------------------------------------ | ------- |
| `ssl_cert`    | String | Path to the certificate file.                                                  | —      |
| `ssl_key`     | String | Path to the private key file.                                                  | —      |
| `ssl_ca_cert` | String | Path to the CA certificate. When set, client certificates are required (mTLS). | —      |

**Example:**

```toml
# config.toml
[testbench-ai-service]
ssl_cert = "certs/server.crt"
ssl_key = "certs/server.key"
ssl_ca_cert = "certs/ca.crt"   # optional — enables mTLS
...
```

Set both `ssl_cert` and `ssl_key` to enable HTTPS. Add `ssl_ca_cert` to require client certificates (mTLS).

### Reverse proxy

Only needed when the service runs behind a load balancer or reverse proxy (e.g., Nginx).

| Option              | Type         | Description                                                | Default |
| ------------------- | ------------ | ---------------------------------------------------------- | ------- |
| `trusted_proxies` | List[String] | List of trusted proxy IPs for proper client IP forwarding. | —      |

When set, Uvicorn enables proxy header processing and only trusts `X-Forwarded-*` headers from the listed IPs.

**Example:**

```toml
# config.toml
[testbench-ai-service]
trusted_proxies = ["10.0.0.1"]
...
```

:::warning[Security]
Without proxy configuration, the service ignores all proxy headers. This is safe. Only enable proxy settings when actually behind a proxy.
:::

#### Nginx example

**Nginx configuration:**

```nginx
server {
    listen 443 ssl http2;
    server_name your-domain.com;

    ssl_certificate /path/to/certificate.crt;
    ssl_certificate_key /path/to/private.key;

    location / {
        proxy_pass http://127.0.0.1:8010;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

**Service configuration:**

```toml
# config.toml
[testbench-ai-service]
host = "127.0.0.1"   # bind to localhost only
port = 8010
trusted_proxies = ["10.0.0.1"]
...
```

---

## Jobs

**`[testbench-ai-service.jobs]`**

| Option           | Type    | Description                                                                                                                                    | Default |
| ---------------- | ------- | ---------------------------------------------------------------------------------------------------------------------------------------------- | ------- |
| `retention_days` | Integer | Jobs older than this many days are deleted when the service starts. Must be greater than 0. Jobs live in the `usage_file` SQLite file. | `90`    |

At startup, jobs still `running` are also marked `failed`, because a restart ended their runs. Their error message is in the default `language` of the [service settings](#service-settings). See [Jobs](agents/index.md#jobs).

**Example:**

```toml
# config.toml
[testbench-ai-service.jobs]
retention_days = 30
```

---

## LLM provider

:::tip[Provider setup guides]
For step-by-step instructions on configuring each provider see the [LLM Providers](llm-providers/index.md) section:
- [OpenAI Setup](llm-providers/openai-setup.md)
- [Anthropic Setup](llm-providers/anthropic-setup.md)
- [Azure OpenAI Setup](llm-providers/azure-openai-setup.md)
- [Pydantic AI Setup](llm-providers/pydantic-ai-setup.md) (Ollama, Google, Mistral and others)
- [Custom LLM Client](llm-providers/custom-client.md)
:::

**`[testbench-ai-service.llm_config]`**

| Option             | Type    | Description                                                                               | Default          |
| ------------------ | ------- | ----------------------------------------------------------------------------------------- | ---------------- |
| `provider`       | String  | LLM provider: `"openai"`, `"azure_openai"`, `"anthropic"`, `"pydantic_ai"`, or `"custom"`. | `"openai"`     |
| `model`          | String  | Override the default model (if not set, the model from the prompt variant is used).       | —               |
| `agent_models`   | Table   | The model one agent runs on, keyed by agent key. Takes precedence over `model`. See [Model per agent](#model-per-agent). | —               |
| `azure_endpoint` | String  | Azure OpenAI endpoint URL (required when `provider = "azure_openai"`).                  | —               |
| `api_version`    | String  | Azure OpenAI API version (required when `provider = "azure_openai"`).                   | —               |
| `class_path`     | String  | Full Python class path for a custom LLM client (required when `provider = "custom"`).   | —               |
| `providers`      | Table   | Connection settings per provider prefix, such as `base_url`, or `auth_method = "entra_id"` for `azure`. Needed mainly with `provider = "pydantic_ai"`. See [Pydantic AI Setup](llm-providers/pydantic-ai-setup.md#connection-settings). | —               |
| `settings`       | Table   | Model settings for every model, such as `temperature`, `max_tokens` or `thinking`. See [Model settings](#model-settings). | —               |
| `model_settings` | Table   | Model settings for one model, keyed by model name. See [Model settings](#model-settings). | —               |
| `timeout`        | Float   | Seconds to wait for an LLM response before giving up. Must be greater than 0. Unset uses the provider SDK's default. | _unset_ |
| `max_retries`    | Integer | How often the provider SDK retries a failed request. 0 disables retries. Unset uses the SDK's default.           | _unset_ |

**Note on validation:** The `timeout` and `max_retries` options are now validated at startup. Previously, invalid values (0 or negative for `timeout`, negative values for `max_retries`) were silently accepted. If you encounter a validation error when starting the service, remove the invalid line from your config file.

**OpenAI example:**

```toml
# config.toml
[testbench-ai-service.llm_config]
provider = "openai"
```

**Anthropic example:**

```toml
# config.toml
[testbench-ai-service.llm_config]
provider = "anthropic"
```

**Azure OpenAI example:**

```toml
# config.toml
[testbench-ai-service.llm_config]
provider = "azure_openai"
azure_endpoint = "https://your-resource.openai.azure.com"
api_version = "2025-04-01-preview"
model = "gpt-4o"  # use your Azure deployment name here
```

**Pydantic AI example** (here with a local Ollama server):

```toml
# config.toml
[testbench-ai-service.llm_config]
provider = "pydantic_ai"
model = "ollama:qwen3"

[testbench-ai-service.llm_config.providers.ollama]
base_url = "http://localhost:11434/v1"
```

### Model per agent

`agent_models` picks the model for single agents. Entries are keyed by agent key and take precedence over `model`, so `model` stays the model for every agent without an entry:

```toml
# config.toml
[testbench-ai-service.llm_config.agent_models]
test_case_set_reviewer = "claude-sonnet-4-6"

[testbench-ai-service.projects."Release 2.0".llm_config.agent_models]
test_case_set_reviewer = "gpt-4.1"
```

A project's `agent_models` overrides the global table agent by agent; agents the project does not name keep their global entry. The model of an agent is resolved in this order:

1. its `agent_models` entry (request, then project, then global)
2. `model` (request, then project, then global)
3. the `model` of the prompt variant
4. the `default_model` of the prompt

In the web console, the **Agents** screen sets the global entry in the model column and a project's entry in the agent's expanded row, and the agent's detail screen sets the entry of the selected scope. **Inherited** removes the entry.

### Automatic model routing

The service automatically routes each request to the correct client based on the model the agent runs on (see [Model per agent](#model-per-agent)), regardless of the globally configured `provider`. This lets you mix models from different providers across prompt variants without changing the global config:

| Model name prefix | Routed to |
| ----------------- | --------- |
| `gpt-*` (including `gpt-5.*`) | OpenAI (or Azure OpenAI when configured) |
| o-series (`o1`, `o3`, `o4-mini`, …) | OpenAI (or Azure OpenAI when configured) |
| `claude-*` | Anthropic |
| anything else | uses `config.provider` |

For example, if `provider = "openai"` is configured globally but a prompt variant specifies `model: "claude-sonnet-4-6"`, the service automatically uses the Anthropic client for that variant. The corresponding API key (`ANTHROPIC_API_KEY`) must be set in the environment.

A model may also name its provider as a prefix, for example `anthropic:claude-sonnet-4-6` or `ollama:qwen3`; a prefix always wins over these rules. With `provider = "pydantic_ai"` there is no fallback provider: a model that neither starts with `gpt-`, an o-series name or `claude-` nor names a prefix is refused.

### Adding a model the service does not know yet

The service knows a fixed set of models and the default settings each one gets, for example temperature 0 for a chat model or thinking for a Claude model. A newer model is still sent, but without these defaults. To give it the defaults of a known model family, add it to `extra_models` with its provider and its family (`routing`). No code change is needed, and the web console offers the model in its model lists. Settings you configure yourself always win over these defaults, see [Model settings](#model-settings).

**`[testbench-ai-service.llm_config.extra_models."<model name>"]`**

| Option     | Type   | Description                                       |
| ---------- | ------ | ------------------------------------------------- |
| `provider` | String | `openai`, `azure_openai`, `anthropic`, `pydantic_ai` or `custom` |
| `routing`  | String | The request shape, see below                      |

| `routing`   | Providers                     | Default settings                                              |
| ----------- | ----------------------------- | ------------------------------------------------------------- |
| `chat`      | `openai`, `azure_openai`, `pydantic_ai` | Temperature 0                                       |
| `reasoning` | `openai`, `azure_openai`, `pydantic_ai` | Reasoning effort `medium`                           |
| `adaptive`  | `anthropic`, `pydantic_ai`    | Adaptive thinking with effort `high`, `max_tokens` 16000      |
| `budget`    | `anthropic`, `pydantic_ai`    | Extended thinking with a budget of 4096 tokens (`low` 2048, `high` 8192), `max_tokens` 8192 |
| `fallback`  | all (the only one for `custom`) | None; for Anthropic `max_tokens` 4096                       |

Any other combination is refused when the configuration is loaded, and so is an entry for a model the clients already know: such a model is offered automatically.

**Example:**

```toml
# config.toml
[testbench-ai-service.llm_config.extra_models."gpt-6"]
provider = "openai"
routing = "reasoning"
```

### Model settings

`settings` holds settings for every model, `model_settings` settings for one model. Common keys are `temperature`, `max_tokens`, `top_p`, `seed` and `thinking` (`false`, `true`, `"low"`, `"medium"` or `"high"`); not every model supports every key, and a key a model does not support is left out of its request. `thinking` sets the reasoning effort of OpenAI reasoning models and the thinking of Claude models. `timeout` and `max_retries` are set directly in `llm_config`.

```toml
# config.toml
[testbench-ai-service.llm_config.settings]
temperature = 0.2

[testbench-ai-service.llm_config.model_settings."gpt-5"]
thinking = "high"

[testbench-ai-service.llm_config.model_settings."claude-sonnet-4-6"]
max_tokens = 32000
```

A `model_settings` entry without a provider prefix applies to the model however it is written, so `"gpt-5"` also applies to `openai:gpt-5`; an entry with a prefix applies only to that one.

The settings of a request are combined key by key, so setting one key keeps the others. From weakest to strongest:

1. the default settings of the model's family, see [Adding a model the service does not know yet](#adding-a-model-the-service-does-not-know-yet)
2. global `settings`
3. global `model_settings` of the model
4. the project's `settings`
5. the project's `model_settings` of the model
6. the request's `settings`

### Setting the API key

API keys are loaded from environment variables using the pattern `{PROVIDER}_API_KEY`:

| Provider         | Environment variable                          |
| ---------------- | --------------------------------------------- |
| `openai`       | `OPENAI_API_KEY`                            |
| `azure_openai` | `AZURE_OPENAI_API_KEY`                      |
| `anthropic`    | `ANTHROPIC_API_KEY`                         |
| `pydantic_ai`  | Depends on the model's provider prefix, see [Pydantic AI Setup](llm-providers/pydantic-ai-setup.md#1-set-the-api-key) |
| `custom`       | Not required (handled by your implementation) |

**Recommended:** Create a `.env` file at the root of your installation directory:

```bash
# .env
OPENAI_API_KEY=your_openai_api_key
AZURE_OPENAI_API_KEY=your_azure_openai_api_key
ANTHROPIC_API_KEY=your_anthropic_api_key
```

### Project-specific API keys

You can set a separate API key per TestBench project using the pattern `{NORMALIZED_PROJECT_NAME}_{PROVIDER}_API_KEY`. The project name is normalized by replacing all non-alphanumeric characters with underscores and uppercasing:

```bash
# .env
# For a project named "Car Configurator" using OpenAI:
CAR_CONFIGURATOR_OPENAI_API_KEY=sk-project-specific-key

# For a project named "Car Configurator" using Anthropic:
CAR_CONFIGURATOR_ANTHROPIC_API_KEY=sk-ant-project-specific-key

# For a project named "Car Configurator" using Azure OpenAI:
CAR_CONFIGURATOR_AZURE_OPENAI_API_KEY=azure-project-specific-key
```

If a project-specific key is found, the service creates a dedicated LLM client for that project. Otherwise, the global client is used.

### Azure OpenAI deployment mapping

In prompt variants you always use your Azure **deployment name** (as configured in the Azure portal). The service needs to know which canonical model each deployment corresponds to so it can choose the correct API call routing (chat vs. reasoning).

If your deployment names don't match any known canonical model name, add a `deployment_mapping` that maps each deployment name to the canonical model it represents:

```toml
# config.toml
[testbench-ai-service.llm_config]
provider = "azure_openai"
azure_endpoint = "https://your-resource.openai.azure.com"
api_version = "2025-04-01-preview"

[testbench-ai-service.llm_config.deployment_mapping]
"my-gpt4-deployment" = "gpt-4.1"
"my-gpt4-mini-deployment" = "gpt-4.1-mini"
```

When the deployment name from a prompt variant matches a key in `deployment_mapping`, the corresponding canonical model name is used for routing decisions. The deployment name itself is still what gets sent to the Azure API.

### Custom LLM provider

To use a custom LLM provider, set `provider = "custom"` and specify the fully-qualified class path to your `LLMClient` implementation:

```toml
# config.toml
[testbench-ai-service.llm_config]
provider = "custom"
class_path = "my_module.MyCustomLLMClient"
```

Your class must extend `LLMClient` from `testbench_ai_service.llm.base` and implement three methods:

| Method | Description |
|---|---|
| `__init__(self, api_key, **kwargs)` | Called once at startup. `api_key` is always `None` for custom providers. Receives `timeout`, `max_retries`, and `_strict_response_validation` from `llm_config` via `**kwargs` if set. |
| `async query_llm(self, model, messages, *args, **kwargs) -> str` | Sends messages to the model and returns the plain-text response. |
| `async close(self)` | Releases connections and resources (called on service shutdown). |

:::tip
The module must be importable from the working directory where the service is started. Place your implementation file in the same directory or add its location to `PYTHONPATH`.
:::

For a complete implementation guide, examples, and troubleshooting reference, see [Custom LLM Client](llm-providers/custom-client.md).

---

## Agent settings

**`[testbench-ai-service.agents.<agent_key>]`**

Each agent is configured under its own key. The three built-in Agents are `test_case_set_reviewer`, `test_case_set_describer`, and `defect_explainer`.

A block for a **built-in** agent overrides only the settings it names; everything else keeps its built-in value, and agents you do not mention are unaffected. So turning one agent off is a single line:

```toml
[testbench-ai-service.agents.test_case_set_reviewer]
enabled = false
```

Nested tables merge the same way: a project or global `args` table sets single keys and keeps the others. A built-in agent needs no block at all; it uses `<agent_dir>/agent.yaml`. A **new** agent key has nothing to inherit from, so it must declare `enabled` and `agent_file`.

Because the table merges, the built-in agents are always present: an empty `[testbench-ai-service.agents]` block, or none at all, leaves all three enabled. An agent cannot be removed by omission — set `enabled = false`.

A disabled agent registers no HTTP endpoint at all, and is exempt from the startup checks on its agent definition and class. If you point `prompts_dir` at a directory that holds only your own agent definitions, a built-in you never configured is skipped with a warning rather than stopping the service: it has no agent definition to run.

| Option       | Type    | Description                                                 | Required |
| ------------ | ------- | ----------------------------------------------------------- | -------- |
| `enabled`    | Boolean | Whether this agent is active. A disabled agent registers no endpoint. | For a new agent |
| `agent_file` | String  | Path to the agent's [agent definition](prompts.md) (`agent.yaml`), relative to `prompts_dir/<language>/`. | For a new agent |
| `args`       | Table   | Agent-specific arguments, see below.                        | No       |
| `max_requests` | Integer | Model requests per tool loop and item, see [Tools and MCP servers](#tools-and-mcp-servers). Default: `10`. | No |
| `max_tool_calls` | Integer | Tool calls per tool loop and item. Default: `20`. | No |
| `max_tool_result_chars` | Integer | A longer tool result is cut to this many characters. Default: `20000`. | No |

The rest of an agent is defined in its agent definition, one `agent.yaml` per language: the `name`, `summary` and `description` shown in TestBench and the OpenAPI UI, the `endpoint_path` TestBench calls the agent on, the `class_path` of the Python class that implements it, its prompt variants with `default_variant`, and the defaults of its prompt variables (`default_value` in a variable's declaration). Every language file of one agent must name the same `endpoint_path` and `class_path`; the service refuses to start otherwise. A change to either takes effect after a restart. See the [Prompts](prompts.md) page.

Per-run prompt variable values come from the TestBench plugin request (`prompt_config`); there is no place for them in `config.toml`.

**`[testbench-ai-service.agents.<agent_key>.args]`**

Optional agent-specific arguments. Which keys are accepted depends on the agent. They are validated when the service starts. In a project override, the `args` are merged over the global ones, key by key. Of the shipped agents, the [Test Idea Generator](agents/generate-test-ideas.md#agent-arguments) and the [Test Case Set Reviewer](agents/test-case-set-reviewer.md#agent-arguments) accept arguments.

**Example:**

```toml
# config.toml
[testbench-ai-service.agents.generate_test_ideas]
enabled = true
agent_file = "generate_test_ideas/agent.yaml"

[testbench-ai-service.agents.generate_test_ideas.args]
max_requirements = 20
```

### Tools and MCP servers

A prompt step can let the model read more context itself instead of getting only what the agent puts into the prompt. A step that names `tools` in the [agent definition](prompts.md#multi-step-variants) runs as a **tool loop**: the model is asked, calls tools, is asked again with their results, and so on until it answers. The tools only read. What the agent writes back to TestBench still comes from the step chain's answer.

The agent definition decides what a step may use: a step gets exactly the tools it names, and a step without `tools` runs as a plain request. So only a step written for it, such as the reviewer's variant *Review with Context*, reads with tools. `config.toml` holds what the tools need: the MCP servers and the limits of the loops. A name that is neither a TestBench tool nor a configured MCP server stops the service when it loads the agent definition. A step naming a server that only another project defines runs without it in this project, and the service log warns once.

```toml
# config.toml
[testbench-ai-service.agents.test_case_set_reviewer]
max_requests = 10      # model requests per tool loop and item
max_tool_calls = 20    # tool calls per tool loop and item

[testbench-ai-service.mcp_servers.jira]
url = "https://mcp.example.internal/jira"
allowed_tools = ["search_issues", "get_issue"]
```

**TestBench tools.** They run on the TestBench connection of the user who started the agent, so the model never reads more than that user may. Where TestBench refuses a read or finds nothing, the model is told so and carries on. A tool starts from what the task is about: a test case set (Describer, Reviewer), a failed test case in its test case set and the cycle's execution (Defect Explainer), or a test theme (Test Idea Generator). A tool that needs something the task does not have, such as `read_execution_results` for the Reviewer, tells the model so.

| Tool | Reads | TestBench permission |
| ---- | ----- | -------------------- |
| `read_test_case_set` | A test case set of the project, by its key, or the current one: specification, test cases, parameters, test sequence and the keys of its linked requirements. | `ReadTestCaseSetDetails` |
| `list_sibling_test_case_sets` | The other test case sets of the current one's test theme: key, numbering, name. | `ReadTestThemeTree` |
| `read_test_theme` | The test theme that contains the current test case set: name, numbering, specification. | `ReadTestThemeDetails` |
| `read_requirement` | A requirement linked to the current test case set: name, version, status, priority, owner and, with an RM service, its text. | `ReadTovRequirements` |
| `read_execution_results` | How every test case of the current test case set was executed in the run's cycle: verdict, execution status, tester, defects and execution comment, the test case the task is about marked as current. Only where the task is about an execution, as for the Defect Explainer. | `ReadTestCaseSetDetails` |
| `list_theme_test_case_sets` | Every test case set below the current test theme, also in its sub-themes, with key, numbering and name. The current test theme is the one the task is about (Test Idea Generator) or the one containing the current test case set. | `ReadTestThemeTree` |

The permissions are not checked when an agent starts. A user without one gets a result made without that data, and the job log shows the refused reads.

`read_requirement` answers only for requirements that are linked to the current test case set and that TestBench shows the user as assigned below it. Only then does it ask the RM service for the text, if the agent has `rm_service_url`, `rm_username` and `rm_password` in its `args`. The RM service is called with that fixed account, so this check keeps the model from reading requirements the user cannot see.

**MCP servers** are reached over HTTP (Streamable HTTP or SSE). The service never starts an MCP server as a process, so `url` must be an `http://` or `https://` URL. A server's tools are offered to the model as `<server>_<tool>`, and only those in `allowed_tools`: a server that adds a tool, or marks one as read-only, unlocks nothing. Make sure the listed tools only read.

| Option | Type | Description | Required |
| ------ | ---- | ----------- | -------- |
| `url` | String | The server's HTTP endpoint. | Yes |
| `allowed_tools` | List | The server's tools a model may call. Default: none. | No |
| `headers` | Table | Further HTTP headers, without secrets. | No |
| `timeout` | Number | Seconds to wait for an answer. Default: `30`. | No |

A server name uses lowercase letters, digits and `_`. Its bearer token comes from the environment, never from `config.toml`: `<PROJECT>_MCP_<SERVER>_TOKEN` for a project (the project name normalized as for API keys), then `MCP_<SERVER>_TOKEN`, e.g. `MCP_JIRA_TOKEN`. A request from the TestBench plugin cannot set MCP servers or tools. A prompt step uses a server by its name, e.g. `tools: ["read_requirement", "jira"]`.

**Limits and failures.** A tool result longer than `max_tool_result_chars` is cut, with a note on its full length. A tool loop that reaches `max_requests` or `max_tool_calls` before the model answers fails the item, with the limit named in the job; the model is not asked to answer from what it has. An error the MCP server reports is shown to the model; any other error, such as an unreachable server, fails the item as any error in a step chain does.

**What you see.** On the job page, in the TestBench plugin and in the web console alike, the AI step shows one line per tool call, e.g. `Tool read_requirement({"key": "REQ-12"}): 840 characters`, which folds open to the result as the model got it. The line that ends a tool loop says which tools were called and how often, e.g. `3 requests, 2 tool calls: read_requirement, read_test_theme`, or `no tool called`. The progress in the TestBench plugin shows the running step as before. The prompt test in the web console sends the step's messages without tools.

---

## Project-specific overrides

**`[testbench-ai-service.projects."<project_name>"]`**

Any global setting can be overridden per TestBench project. The project name must match exactly as it appears in TestBench (including spaces and special characters — use quotes in TOML).

| Option                    | Type    | Description                                     |
| ------------------------- | ------- | ----------------------------------------------- |
| `language`                | String  | Override the default language for this project. |
| `llm_config`              | Table   | Override the LLM provider configuration.        |
| `agents.<key>.enabled`    | Boolean | Enable or disable a specific agent.             |
| `agents.<key>.variant`    | String  | Prompt variant to use for this project instead of the agent definition's `default_variant`. |
| `agents.<key>.agent_file` | String  | The project's fork of the agent definition, e.g. `"en/test_case_set_reviewer__car-configurator/agent.yaml"`. |
| `agents.<key>.args`       | Table   | Agent arguments, merged over the global `args` key by key. |
| `agents.<key>.max_requests`, `max_tool_calls`, `max_tool_result_chars` | Integer | Tool loop limits for this project. |
| `mcp_servers.<name>`      | Table   | Fields of an MCP server for this project, over the global ones. A server only this project has needs a `url`. |

A project cannot set prompt variables in `config.toml`. To give a project its own variable defaults, change `default_value` in its fork.

**Example:**

```toml
# config.toml

# Global: German
[testbench-ai-service]
language = "de"

# Project "Car Configurator": English, its own reviewer variant, no defect explainer
[testbench-ai-service.projects."Car Configurator"]
language = "en"

[testbench-ai-service.projects."Car Configurator".agents.test_case_set_reviewer]
variant = "Quick Review"

[testbench-ai-service.projects."Car Configurator".agents.defect_explainer]
enabled = false
```

### Project forks of an agent definition

A **fork** is a copy of an agent definition that only one project uses. The web console's **Give this project its own prompt** creates it as `prompts_dir/<language>/<agent>__<project-slug>/agent.yaml` and sets the project's `agent_file` to `"<language>/<agent>__<project-slug>/agent.yaml"`; you can also write one by hand.

A fork copies `endpoint_path` and `class_path` and may change both:

- **A different `class_path`** runs that class for the project. A fork's class is loaded per request, so changing it needs no restart; it is still checked at startup.
- **A different `endpoint_path`** registers an extra route that serves only this project; any other project gets `404` on it. The agent's global endpoint keeps serving the project too, with the fork's class and definition.

Two agents or forks on the same path stop the service from starting. A changed `endpoint_path` takes effect after a restart.

### Per-project LLM configuration

A project may override any `llm_config` setting. The override is *sparse*:
state only what differs, and every other setting is inherited from the global
`[testbench-ai-service.llm_config]` table.

```toml
[testbench-ai-service.projects."Release 2.0".llm_config]
model = "gpt-5"
timeout = 30
```

Edit this from the console on the **LLM** screen, which has a tab per project.
An empty field inherits; clearing a field removes the override.

Two things behave differently from the rest of the table:

- **`extra_models` is not merged.** A project that declares any `extra_models`
  entry replaces the global catalogue for that project rather than adding to
  it. The console therefore edits `extra_models` globally only.
- **A project API key is separate from the project's config.** The key is read
  from `<PROJECT_NAME>_<PROVIDER>_API_KEY` in the environment (see
  [Project-specific API keys](#project-specific-api-keys)); when it is not set,
  runs for that project fall back to the global credential even though the
  project's own LLM settings still apply.

---

## Migrating from prompt.yaml

Before agent definitions, an agent was configured with `endpoint_path`, `class_path` and a `[testbench-ai-service.agents.<key>.prompt]` table (`file`, `variant`, `vars`) in `config.toml`, and its prompt lived in `prompt.yaml`. The first start of the new version migrates such an installation automatically and logs every change as a warning:

1. `config.toml` is backed up as `config.toml.bak-<timestamp>` next to it. The backup is the way back.
2. Every `prompt.yaml` under `prompts_dir` becomes `agent.yaml`, including files no agent is configured for, and gets the agent's `endpoint_path` and `class_path` inserted. These are inserted as text, so comments in the file survive.
3. A global `prompt.variant` becomes the `default_variant` of every language file that has that variant.
4. Global `prompt.vars` become the `default_value` of the variables in the agent definition. A project's `vars` go into the project's fork, which is created if the project has none. Writing variable defaults re-renders the file, which **drops the comments in that file**.
5. `config.toml` is rewritten with its comments preserved: `endpoint_path`, `class_path` and the `[...prompt]` tables are removed, `prompt.file` becomes `agent_file`, and a project's `prompt.variant` becomes `variant`. A comment directly above a removed `[...prompt]` table is removed with it.
6. `prompts_dir/prompt.schema.json` is replaced by `agent.schema.json`.

The migration never changes the agent definitions shipped inside the package. If `prompts_dir` is not set (the package default) and `config.toml` sets an endpoint, class, variant or variables that disagree with the shipped definitions, the service stops with an error. Copy the prompts to a directory of your own with `testbench-ai-service init --prompts-dir <path>`, set `prompts_dir`, and start again.

---

## Logging

### Console

**`[testbench-ai-service.logging.console]`**

| Option         | Type   | Description                                                                          | Default                          |
| -------------- | ------ | ------------------------------------------------------------------------------------ | -------------------------------- |
| `log_level`  | String | Minimum log level. One of `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`. | `"INFO"`                       |
| `log_format` | String | Python `logging` format string.                                                    | `"%(levelname)s: %(message)s"` |

**Example:**

```toml
# config.toml
[testbench-ai-service.logging.console]
log_level = "INFO"
log_format = "%(levelname)s: %(message)s"
```

### File

**`[testbench-ai-service.logging.file]`**

| Option         | Type   | Description                                                                          | Default                                                     |
| -------------- | ------ | ------------------------------------------------------------------------------------ | ----------------------------------------------------------- |
| `file_name`  | String | Path to the log file. Relative paths are resolved from the working directory.        | `"testbench-ai-service.log"`                              |
| `log_level`  | String | Minimum log level. One of `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`. | `"INFO"`                                                  |
| `log_format` | String | Python `logging` format string.                                                    | `"%(asctime)s - %(levelname)8s - %(name)s - %(message)s"` |

**Example:**

```toml
# config.toml
[testbench-ai-service.logging.file]
file_name = "testbench-ai-service.log"
log_level = "INFO"
log_format = "%(asctime)s - %(levelname)8s - %(name)s - %(message)s"
```

### Activity log

**`[testbench-ai-service.logging.activity]`**

A separate JSON Lines file that feeds the activity view of the [web console](web-console/index.md): what each user's agent runs did, and, for administrators, what the service itself did. Credentials found in the environment are masked in this file only.

| Option         | Type    | Description                                                                   | Default                                  |
| -------------- | ------- | ----------------------------------------------------------------------------- | ---------------------------------------- |
| `enabled`      | Boolean | Write the activity log. When `false`, the activity view stays empty.          | `true`                                   |
| `file_name`    | String  | Path to the file. Relative paths are resolved from the working directory.     | `"testbench-ai-service.activity.jsonl"` |
| `log_level`    | String  | Minimum log level. One of `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`.    | `"INFO"`                                 |
| `max_bytes`    | Integer | Size at which the file is rotated.                                            | `5242880` (5 MB)                         |
| `backup_count` | Integer | Rotated files to keep. The activity view reads them too.                      | `3`                                      |

**Example:**

```toml
# config.toml
[testbench-ai-service.logging.activity]
enabled = true
file_name = "testbench-ai-service.activity.jsonl"
max_bytes = 5242880
backup_count = 3
```

---

## Web console

**`[testbench-ai-service.admin_ui]`**

| Option             | Type    | Description                                                                                  | Default |
| ------------------ | ------- | -------------------------------------------------------------------------------------------- | ------- |
| `enabled`          | Boolean | Serve the browser console at `/admin`. When `false`, `/admin` and the console API return `404`. | `true`  |
| `require_loopback` | Boolean | Refuse console requests from any client that is not on this machine.                          | `false` |

**Example:**

```toml
# config.toml
[testbench-ai-service.admin_ui]
enabled = true
require_loopback = false
```

See [Web Console](web-console/index.md) for signing in, the roles it checks, and the
security implications of a non-loopback `host`.
