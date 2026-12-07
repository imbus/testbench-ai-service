---
sidebar_position: 9
title: Projects
---
# Projects

The **Projects** screen shows one card per project, over the union of the
projects TestBench reports and the projects `config.toml` mentions. A project
that is in your configuration but not in TestBench is flagged: usually it has
been renamed or deleted there, and its overrides are no longer doing anything.

Each card carries the project's `language` override, a three-state toggle per
agent, **Agent variables**, and **Remove all overrides**, which deletes the
whole project block in a single change — including anything else the block
holds, such as an `llm_config`. The navigation shows how many projects have
overrides.

![The Projects screen](images/projects.png)

## Agent toggles

The three states of an agent toggle are deliberate and different:

| State       | Meaning                                                      |
| ----------- | ------------------------------------------------------------ |
| Inherited   | The project says nothing; the global setting applies         |
| Off         | The project explicitly disables this agent                   |
| On          | The project explicitly enables this agent                    |

Clicking cycles through all three, so an override can always be taken back off.

<video
  src={require('./images/project-overrides.webm').default}
  controls
  muted
  loop
  playsInline
  width="100%"
/>

The same distinction applies to every field on the agent screens: a field that
is inherited shows what it inherits and from where, and **Clear override**
returns it to inheriting. Changes are queued and applied as described in
[Applying changes](applying-changes.md).

Per-project `llm_config` is not shown here: pick a project's model per agent
in the agent's expanded row on the [Agents](agents.md) screen, and edit the rest
of the project's `llm_config` on the [LLM provider](llm-provider.md#per-project)
screen. Note that **Remove all overrides** deletes the whole project block, so
an `llm_config` the project carries goes with it — the preview diff shows
exactly what would be removed.

## A project's agent variables

**Agent variables** on a project card opens a page with every agent of that
project: per agent its agent variables (`args`), in the project's scope.
Prompt variables are not set here; their defaults live in the agent
definition, and the TestBench plugin sends the values for each run. Each agent folds open with a click; an agent with a
validation problem or a change that is not applied yet is open from the start.
The header of each agent counts the variables the project overrides. The
fields work as on the [agent screen](agents.md#agent-detail) — empty means
inherited from the global configuration — and changes are applied from the
pending-changes strip like any other.

![The agent variables of one project](images/project-agent-variables.png)

## The project list

The project list is read from TestBench once, when you sign in, and cached for
the session — the console avoids re-using your TestBench credentials any more
than it has to. The page header shows when it was fetched; **Refresh** reads it
again.

If TestBench could not be asked, the console says so and offers a free-text
field for typing a project name by hand. The name must match the name in
TestBench exactly, including spaces and punctuation.
