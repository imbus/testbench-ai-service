---
sidebar_position: 8
title: Agents
---
# Agents

The **Agents** screen lists every agent the service knows about, with a switch
for each one, its endpoint path, its agent definition (`agent_file`), and how
many projects override it. Expanding a row names those projects.

![The Agents screen](images/agents.png)

A partial `[testbench-ai-service.agents.<key>]` block overrides only the
settings it names, so switching one agent off writes exactly one line and leaves
every other agent alone. Changes are queued and applied as described in
[Applying changes](applying-changes.md).

## Model per agent

The **Model** column shows the model each agent runs on. An inherited model is
underlined with a dashed line and names where it comes from: the global entry,
the project's or the global LLM default, or the prompt variant. A model set for this
agent is bold and marked as an own value. Clicking the model opens a searchable
list per provider; a provider without an API key is marked, since runs with its
models fail. **Inherit** at the top removes the agent's own entry again.

![The model list of one agent](images/agents-model-picker.png)

<video
  src={require('./images/agent-model.webm').default}
  controls
  muted
  loop
  playsInline
  width="100%"
/>

The list offers the models the service knows plus those added on the
[LLM provider](llm-provider.md) screen.

## Matrix view

The **Matrix** view is the same information as a grid of agents against
projects, which is the only place the whole override picture is visible at once.

![The Matrix view of agents against projects](images/agents-matrix.png)

## Agent detail

Selecting an agent opens its own screen, with a scope switcher across the top:
**Global**, then one tab per project that overrides this agent. The **+** tab
after them opens a searchable list of the projects that have no override yet;
picking one opens that project's scope. Choosing a scope only changes what you
are looking at — nothing is written until you change a field and apply.

![The detail screen of an agent in the Global scope](images/agent-detail.png)

![Picking a project scope with +](images/agent-scope-picker.png)

In the **Global** scope you can set:

- whether the agent is **enabled**;
- its **agent file**, the agent definition (`agent.yaml`), relative to
  `prompts_dir/<language>/`;
- the model the agent runs on;
- the **agent variables**, the agent's `args` table (for example
  `max_requirements` or `rm_service_url`), each rendered as the control its
  type calls for.

A project scope adds the **variant** of the agent definition the project uses;
see [Project scope](#project-scope).

There is no global variant: the agent definition's own `default_variant`
applies until a project chooses another one. Prompt variables are not set on
this screen either. Their defaults are declared in the agent definition and
edited in the [prompt editor](prompts.md); the TestBench plugin sends the
values for each run.

### Agent file and variant

The variant list comes from the agent definition itself, not from
`config.toml`. If the agent file cannot be read the console says so and leaves
the variant as a free-text field, so you can still correct the path that
caused it. The same happens for an agent file configured as an absolute path
outside `prompts_dir`: the service runs it, but the console will not read
outside that directory, so it shows the variant as free text.

### Agent variables

Which **agent variables** exist, with their types, defaults and descriptions,
comes from the agent class (its `ARGS_CLASS`). They merge key by key: a project that sets one agent variable keeps the global value
of every other, and a key that neither the project nor the global table sets
falls back to the agent's own default. Each field says which value applies.

A credential such as `rm_password` is never shown; type a new value to replace
it, or use **Clear override** to remove it. A key whose type has no form control
(a list of numbers, for instance) is shown read-only — edit it in `config.toml`.
A change takes effect with **Apply**, without a restart.

### Project scope

In a project scope you set whether the agent is **enabled** for the project,
the **variant** of the agent definition it uses, and the project's own **agent
file** — the path of its fork, if it has one. The variant is a list of the
variants the project's agent definition declares: the fork's when the project
has one, otherwise the global agent file's. Left empty, the definition's
`default_variant` applies, and the field says so.

Every field shows what it inherits and from where, and **Clear override**
returns it to inheriting. The screen resolves the agent definition in the
project's language, so a project with `language = "de"` shows the German agent
name and variants:

![An agent in a project scope](images/agent-project-scope.png)

In a project scope an administrator also gets **Give this project its own
prompt**, which copies the agent definition this project loads and points the
project at the copy. See [Giving a project its own copy of a
prompt](prompts.md#giving-a-project-its-own-copy-of-a-prompt). It is on the
agent screen rather than on the Projects screen because a fork is per agent,
and the agent screen is the only place a project's effective prompt language is
already resolved.

### Endpoint and class

An agent's `endpoint_path` and `class_path` are part of its agent definition,
not of `config.toml`, so the agent screen does not show them. The
[prompt editor](prompts.md#the-editor) shows both read-only: defining an agent
means shipping a Python class, which is a deployment rather than a
configuration change, and changing either one needs a restart. The Agents list
shows the endpoint each agent is running on.

:::note
An agent cannot be removed by leaving it out of `config.toml` — every built-in
agent is always present. Set `enabled = false` instead. A disabled agent
registers no endpoint, so the effect is the same, and its agent definition and
class are no longer checked at startup.
:::
