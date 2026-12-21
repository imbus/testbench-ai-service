---
status: accepted
---

# One LLM client via pydantic-ai; the old provider configuration is translated, not migrated

The service had a client per provider (`openai`, `azure_openai`, `anthropic`, `custom`), each
with its own model lists that decided the request shape, plus `pydantic_ai` for every other
provider. Tools and MCP servers for agentic loops would have had to be built once per client.
We replace them all with the `PydanticAIClient`. Existing configurations stay valid: they are
translated in one place into the pydantic-ai form, so operators change nothing and the rest of
the code knows only one client. The old clients, the `ModelRoutingClient` and the factory's
per-provider credential code are deleted in the same change.

## Decisions

- **`provider` names the default prefix.** `openai` maps to `openai` (Responses API),
  `anthropic` to `anthropic`, `azure_openai` to `azure-responses` (Responses API as before,
  not `azure`, which is Chat Completions); `azure_endpoint`, `api_version` and `auth_method`
  move to `providers.azure-responses`. Entra ID and the environment variable names apply to
  `azure-responses` as they do to `azure`.
- **Models without a prefix get one by the old name rules.** `gpt-*` and `o<digit>*` go to
  `openai`, or `azure-responses` when `provider = "azure_openai"`; `claude-*` goes to
  `anthropic`; anything else gets the default prefix. With `provider = "pydantic_ai"` a model
  no rule matches is still an error. Built-in prompts therefore run on every provider without
  `agent_models`.
- **Model families stay, but only set defaults.** The model lists assign a model to a family;
  each family has fixed default settings equal to today's request values: chat temperature 0;
  reasoning effort medium; budget thinking with a budget of 2048/4096/8192 tokens by effort
  (medium by default) and `max_tokens` 8192, sent explicitly so pydantic-ai's own budgets do
  not apply; adaptive thinking at high with `max_tokens` 16000; Anthropic fallback
  `max_tokens` 4096. `reasoning_effort` is replaced by the `thinking` setting. The family is
  looked up by the model name without its prefix, so `openai:gpt-4o` behaves like `gpt-4o`.
  An unknown model gets no defaults unless `extra_models.<name>.routing` names its family.
- **New table `model_settings."<model>"`** in the LLM configuration, globally and per
  project. A key without a prefix applies to the model however it is written; a key with a
  prefix only to that one.
- **Settings merge key by key**, weakest first: family defaults, global `settings`, global
  `model_settings`, project `settings`, project `model_settings`, request `settings`. Setting
  one key never drops the defaults of the others.
- **`deployment_mapping` stays** for Azure: the canonical model gives the family and
  pydantic-ai's model profile. It now also applies to `azure:` and `azure-responses:` models.
- **Custom clients are told apart by their class.** A `class_path` to an `LLMClient` subclass
  is wrapped by an adapter, warned about once as deprecated, and answers text only. A
  `class_path` to a pydantic-ai `Model` subclass, or to a function returning one, is called as
  `cls(model_name, **providers.custom)` for models named `custom:<name>`; it reads its secrets
  from the environment itself, and `timeout`/`max_retries` come through `settings` as for
  every other model. Anything else is a configuration error.
- **Usage statistics and the job log keep the service names.** The prefix is mapped as for API
  keys: `openai*` to `openai`, `azure*` to `azure_openai`, others unchanged, so totals continue
  across the update.
- **The documentation keeps one page per provider** in the old form; prefixed models remain
  the way to reach further providers.

## Considered Options

- **Rewrite `config.toml` to `provider = "pydantic_ai"` with prefixed models.** Rejected: it
  breaks operator configurations, built-in prompts and the documentation at once.
- **A switch between the old clients and pydantic-ai, or keeping the old clients for one
  release.** Rejected: two implementations to test, and untested dead code is no real way
  back; the translation can still be turned into a rewrite later if wanted.
- **Derive defaults from pydantic-ai's model profiles instead of our model lists.** Rejected:
  budget and adaptive thinking cannot be told apart that way, so today's requests could not
  be reproduced exactly.
- **Replace the whole `settings` table when a project or request sets it, as before.**
  Rejected: setting `max_tokens` alone would silently switch thinking off.
- **Per-model settings inside `settings` or under `extra_models`.** Rejected: `settings` stays
  exactly pydantic-ai's model settings, and `extra_models` stays "make an unknown model known".
- **Azure on Chat Completions (`azure:`), or `azure:` redirected to the Responses API.**
  Rejected: the first changes the API under existing deployments, the second changes what
  `azure:` means in pydantic-ai's own documentation.
- **Keep `LLMClient` as the only custom interface, or replace it outright.** Rejected: the
  first gives custom clients no tools, the second breaks existing ones.

## Consequences

- Every request that today's client tests check must look the same through the new path;
  those tests, against a mock transport, are the acceptance criterion.
- Configurations that used `provider = "pydantic_ai"` with prefixed models now also get family
  defaults; the provider was never released, so no installation changes behaviour.
- Tools and MCP servers for agentic loops are built once, against pydantic-ai.
