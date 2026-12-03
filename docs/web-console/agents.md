---
sidebar_position: 8
title: Agents
---
# Agents

The **Agents** screen lists every agent the service knows about, with a switch
for each one, its endpoint path, and how many projects override it. Expanding a
row names those projects.

![The Agents screen](images/agents.png)

A partial `[testbench-ai-service.agents.<key>]` block overrides only the
settings it names, so switching one agent off writes exactly one line and leaves
every other agent alone. Changes are queued and applied as described in
[Applying changes](applying-changes.md).

## Model per agent

The **Model** column shows the model each agent runs on. An inherited model is
underlined with a dashed line and names where it comes from: the global entry,
the project's or the global LLM default, or the prompt. A model set for this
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

In each scope you can set:

- whether the agent is **enabled**;
- the **prompt file**, relative to `prompts_dir/<language>/`;
- the prompt **variant**, as a list of the variants that prompt actually
  declares;
- the model the agent runs on in this scope;
- the prompt **variables**, each rendered as the control its declaration calls
  for — a number box, a checkbox, a list of allowed values, or a text area;
- the **agent variables**, the agent's `args` table (for example
  `max_requirements` or `rm_service_url`), each rendered as the control its
  type calls for.

### Prompt file and variant

The variant list and the variable types come from the prompt YAML itself, not
from `config.toml`. If the prompt file cannot be read the console says so and
leaves the variant as a free-text field, so you can still correct the path that
caused it. The same happens for a prompt file configured as an absolute path
outside `prompts_dir`: the service runs it, but the console will not read
outside that directory, so it shows the variant as free text.

### Prompt variables

Prompt **variables** in a project scope are all-or-nothing. As soon as a project
sets one variable, its `vars` table replaces the global one entirely rather than
merging with it, so any variable the project does not name falls back to the
prompt's own default and not to the global value. The screen says so when it
applies.

A variable that is set in `config.toml` but not declared by the selected variant
is still shown, flagged, so a value the prompt will ignore cannot hide in the
file.

### Agent variables

Which **agent variables** exist, with their types, defaults and descriptions,
comes from the agent class (its `ARGS_CLASS`). Unlike prompt variables they
merge key by key: a project that sets one agent variable keeps the global value
of every other, and a key that neither the project nor the global table sets
falls back to the agent's own default. Each field says which value applies.

A credential such as `rm_password` is never shown; type a new value to replace
it, or use **Clear override** to remove it. A key whose type has no form control
(a list of numbers, for instance) is shown read-only — edit it in `config.toml`.
A change takes effect with **Apply**, without a restart.

### Project scope

In a project scope every field shows what it inherits and from where, and
**Clear override** returns it to inheriting. The screen resolves the prompt in
the project's language, so a project with `language = "de"` shows the German
agent name and prompt variables:

![An agent in a project scope](images/agent-project-scope.png)

In a project scope an administrator also gets **Give this project its own
prompt**, which copies the prompt this project loads and points the project at
the copy. See [Giving a project its own copy of a
prompt](prompts.md#giving-a-project-its-own-copy-of-a-prompt). It is on the
agent screen rather than on the Projects screen because a fork is per agent,
and the agent screen is the only place a project's effective prompt language is
already resolved.

### Not editable here

`endpoint_path` and `class_path` are shown but not editable. Defining an agent
means shipping a Python class, which is a deployment rather than a
configuration change, and a typo in either one stops the service from starting.
Edit them in `config.toml` directly; both need a restart to take effect.

:::note
An agent cannot be removed by leaving it out of `config.toml` — every built-in
agent is always present. Set `enabled = false` instead. A disabled agent
registers no endpoint, so the effect is the same, and its prompt file and class
path are no longer checked at startup.
:::
