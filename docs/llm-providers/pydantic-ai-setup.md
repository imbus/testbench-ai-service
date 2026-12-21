---
sidebar_position: 4
title: Pydantic AI Setup
---

# Pydantic AI Setup

The provider `pydantic_ai` connects the TestBench AI Service to the LLM providers that the [Pydantic AI](https://pydantic.dev/docs/ai/) library supports, for example a local Ollama server, Google Gemini or Mistral. The model name decides which provider a request goes to:

```text
<provider>:<model>
```

Examples are `ollama:qwen3`, `openai:gpt-4o`, `anthropic:claude-sonnet-4-6` and `azure:<deployment name>`.

---

## Requirements

- The TestBench AI Service installed and a `config.toml` present
- For some providers an additional package, see the table

| Provider | Model prefix | Additional package |
|---|---|---|
| OpenAI | `openai` | — |
| Anthropic | `anthropic` | — |
| Azure OpenAI | `azure` | — |
| Ollama | `ollama` | — |
| OpenRouter, DeepSeek, Together, Fireworks, LiteLLM, vLLM | `openrouter`, `deepseek`, `together`, `fireworks`, `litellm`, `vllm` | — |
| Google Gemini | `google` | `pydantic-ai-slim[google]` |
| Mistral | `mistral` | `pydantic-ai-slim[mistral]` |
| Groq | `groq` | `pydantic-ai-slim[groq]` |
| Amazon Bedrock | `bedrock` | `pydantic-ai-slim[bedrock]` |
| Cohere | `cohere` | `pydantic-ai-slim[cohere]` |

Install an additional package into the environment of the service:

```bash
pip install "pydantic-ai-slim[google]"
```

The standalone executable cannot be extended with additional packages. Use the Python installation for these providers.

---

## 1. Set the API key

API keys are read only from environment variables, named after the model prefix: `{PROVIDER}_API_KEY`.

| Model prefix | Environment variable |
|---|---|
| `openai`, `openai-chat`, `openai-responses` | `OPENAI_API_KEY` |
| `azure` | `AZURE_OPENAI_API_KEY` |
| `anthropic` | `ANTHROPIC_API_KEY` |
| `mistral` | `MISTRAL_API_KEY` |
| any other | the prefix in upper case, followed by `_API_KEY` |

```bash
# .env
MISTRAL_API_KEY=your_mistral_api_key
```

An Ollama server without authentication needs no key. An `api_key` in `config.toml` is ignored with a warning in the log.

## 2. Configure `config.toml`

```toml
# config.toml
[testbench-ai-service.llm_config]
provider = "pydantic_ai"
model = "mistral:mistral-large-latest"
```

The built-in prompts name their models without a provider prefix. Set `model`, or [`agent_models`](../configuration.md#model-per-agent) for single agents, so that every agent runs on a model with a prefix. A model without one is refused.

### Connection settings

A provider that needs more than an API key gets its own table under `providers`, named after the model prefix:

```toml
# config.toml
[testbench-ai-service.llm_config]
provider = "pydantic_ai"
model = "ollama:qwen3"

[testbench-ai-service.llm_config.providers.ollama]
base_url = "http://localhost:11434/v1"
```

```toml
# config.toml
[testbench-ai-service.llm_config]
provider = "pydantic_ai"
model = "azure:my-gpt-4o-deployment"

[testbench-ai-service.llm_config.providers.azure]
azure_endpoint = "https://your-resource.openai.azure.com"
api_version = "2025-04-01-preview"
```

### Azure OpenAI with Microsoft Entra ID

Azure can authenticate with a service principal instead of an API key. Set `auth_method = "entra_id"` in the `azure` table:

```toml
# config.toml
[testbench-ai-service.llm_config]
provider = "pydantic_ai"
model = "azure:my-gpt-4o-deployment"

[testbench-ai-service.llm_config.providers.azure]
azure_endpoint = "https://your-resource.openai.azure.com"
api_version = "2025-04-01-preview"
auth_method = "entra_id"
```

The service principal comes from the same environment variables as for the provider `azure_openai`:

```bash
# .env
AZURE_TENANT_ID=your_directory_tenant_id
AZURE_CLIENT_ID=your_application_client_id
AZURE_CLIENT_SECRET=your_client_secret
```

`AZURE_OPENAI_API_KEY` is not read in this mode. How to prepare the app registration and which role it needs is described in [Azure OpenAI Setup](azure-openai-setup.md#option-b-microsoft-entra-id). A project can use its own service principal with the variables prefixed by its normalized name, for example `CAR_CONFIGURATOR_AZURE_TENANT_ID`; without them it uses the global one. `auth_method = "entra_id"` is only accepted for `azure`, and the other providers keep their API keys.

Connection settings are taken only from `config.toml`. `providers` in the `llm_config` of a request is ignored, so that a request cannot send the API keys of the service to another server.

### Model settings

`settings` holds settings for every request, for example:

```toml
# config.toml
[testbench-ai-service.llm_config.settings]
temperature = 0
max_tokens = 4000
```

Other settings are `top_p`, `seed` and `thinking`. Not every model supports every setting. `timeout` and `max_retries` are set directly in `llm_config`, as for the other providers. A project or a request that sets `settings` replaces the whole table.

## 3. Optional: per-project configuration

A project can use its own model and connection settings. Its `providers` entries are merged over the global ones, provider by provider:

```toml
# config.toml
[testbench-ai-service.projects."Car Configurator".llm_config]
model = "ollama:llama3.3"

[testbench-ai-service.projects."Car Configurator".llm_config.providers.ollama]
base_url = "http://ollama.internal:11434/v1"
```

A project-specific API key follows the pattern `{NORMALIZED_PROJECT_NAME}_{PROVIDER}_API_KEY` and takes precedence over the global one:

```bash
# .env
CAR_CONFIGURATOR_MISTRAL_API_KEY=project-specific-key
```

## 4. Optional: offer models in the web console

The model lists of the [web console](../web-console/llm-provider.md#models) offer only models you add yourself, because the service has no built-in list for this provider:

```toml
# config.toml
[testbench-ai-service.llm_config.extra_models."ollama:qwen3"]
provider = "pydantic_ai"
routing = "fallback"
```

---

## Differences from the other providers

- **No automatic routing.** Models starting with `gpt-` or `claude-` are not sent to the OpenAI or Anthropic client.
- **Structured answers.** An agent that needs its answer in a fixed structure, such as the Test Idea Generator, sends the JSON schema along with the request. In a prompt with several steps this applies to the last step.
- **Azure OpenAI.** `deployment_mapping` is not supported; the deployment name goes directly into the model. Microsoft Entra ID is configured per provider, see [Azure OpenAI with Microsoft Entra ID](#azure-openai-with-microsoft-entra-id).

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `Model '...' has no provider prefix` | The model is written without a prefix, often the model of a prompt variant | Set `model` in `llm_config` as `<provider>:<model>` |
| `No API key found for provider '...'` | The environment variable is not set | Set one of the variables named in the message |
| `Entra ID authentication ... is incompletely configured` | `auth_method = "entra_id"` is set, but not all three service principal variables | Set `AZURE_TENANT_ID`, `AZURE_CLIENT_ID` and `AZURE_CLIENT_SECRET` (or all three project-prefixed variants) |
| `401 Unauthorized` or `403 Forbidden` with Entra ID | The app registration lacks the role on the Azure OpenAI resource | Assign **Cognitive Services OpenAI User**, see [Azure OpenAI Setup](azure-openai-setup.md#prepare-the-app-registration-in-azure) |
| `Please install the ... package` | The provider needs an additional package | Install it as described under [Requirements](#requirements) |
| A connection error with `ollama:` | The Ollama server does not run or `base_url` is wrong | Check the address; it ends in `/v1` |
