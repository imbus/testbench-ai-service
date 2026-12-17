---
sidebar_position: 6
title: LLM provider
---
# LLM provider

**LLM provider** edits `[testbench-ai-service.llm_config]`: which provider the
agents use, which model they run on by default, and which models the console
offers in its model lists.

![The LLM provider screen](images/llm-provider.png)

## Settings

| Field | Meaning |
| --- | --- |
| `provider` | `openai`, `azure_openai`, `anthropic`, `pydantic_ai` or `custom` — see [LLM providers](../llm-providers/index.md) |
| `model` | The default model. Empty uses the model each prompt variant names. With `pydantic_ai`, written as `<provider>:<model>` |
| `auth_method` | Azure only: `api_key` or `entra_id` |
| `azure_endpoint`, `api_version` | Required for Azure |
| `class_path` | The class of a custom provider |
| `timeout` | Seconds to wait for an answer. Empty uses the provider SDK's default |
| `max_retries` | Retries after a failed request. Empty uses the provider SDK's default |

API keys never go into `config.toml`; they come from the environment. The
[Status](status.md) screen shows which keys the service found.

The `providers` and `settings` tables of `pydantic_ai`, such as the address of an
Ollama server, have no fields here; edit them in [Raw config.toml](raw-config.md).
See [Pydantic AI Setup](../llm-providers/pydantic-ai-setup.md).

The model an individual agent runs on is chosen on the [Agents](agents.md)
screen.

## Models

The **Models** table adds models the service does not know yet. Give the model
name, its provider and the request shape (**routing**) its client should use,
then **Add**. Added models appear in every model list of the console — on the
Agents screen and in the prompt editor's test run.

With `pydantic_ai` the model lists offer only the models added here for that
provider, because it takes no model without a provider prefix. With any other
provider those models are not offered.

Without an entry, a model the service does not know is still sent, but as a
plain fallback request and with a warning in the log. See
[Adding a model the service does not know yet](../configuration.md#adding-a-model-the-service-does-not-know-yet)
for the routing values.

## Per project

The tabs at the top switch between **Global** and the projects that have their
own LLM settings; **+** opens a searchable list of the other projects. In a
project scope each field shows the global value it inherits until you set its
own. A project can use a different provider, endpoint or model, and its own API
key from `<PROJECT_NAME>_<PROVIDER>_API_KEY` in the environment. See
[Per-project LLM configuration](../configuration.md#per-project-llm-configuration).

The **Models** table is edited globally only: a project that declared its own
`extra_models` would replace the global catalogue instead of adding to it.
