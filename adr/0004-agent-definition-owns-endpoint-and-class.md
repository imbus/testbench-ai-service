---
status: accepted
---

# The agent definition owns the endpoint and the class; config.toml only switches agents on

An agent was spread over two files: `config.toml` named its endpoint (`endpoint_path`), its
implementation (`class_path`), its prompt file and default prompt variables, while
`prompt.yaml` held its name, summary, description and prompt variants. Defining an agent meant
editing both. The per-language YAML is now the **agent definition**, `agent.yaml`, and holds
`endpoint_path` and `class_path` as well. An agent block in `config.toml` keeps only `enabled`,
`agent_file` (the path to the agent definition, relative to `prompts_dir/<language>/`) and
`args`; a project override may also choose a `variant`.

```toml
[testbench-ai-service.agents.test_case_set_reviewer]
enabled = true
agent_file = "test_case_set_reviewer/agent.yaml"

[testbench-ai-service.projects.CarConfigurator.agents.test_case_set_reviewer]
variant = "Compact review"
agent_file = "test_case_set_reviewer__carconfigurator/agent.yaml"   # only for a fork
```

## Decisions

- **Every language file repeats `endpoint_path` and `class_path`.** One kind of file per agent
  and language; startup refuses to run when the languages of one agent disagree.
- **A project fork copies both and may change both.** A fork whose `class_path` differs runs
  its own class for that project. A fork whose `endpoint_path` differs gets an extra route that
  only serves that project (404 for any other); the global endpoint still serves the project
  with the fork's class and prompt. Two different agents or forks on the same path stop the
  service from starting. Path changes take effect after a restart.
- **`args` stay in `config.toml`.** They are operator settings, not prompt variables, and are
  merged per project as before.
- **`prompt.vars` leave `config.toml`.** Prompt variable defaults live only in the agent
  definition, as `default_value`, and the service fills every variable a run's request does
  not send with it; a value the request sends wins, even an empty one. Before, only the
  TestBench plugin used `default_value`, to prefill its form, so a migrated `prompt.vars`
  value would otherwise have been lost for runs started without the plugin.
- **The global `prompt.variant` leaves `config.toml`**; the agent definition's
  `default_variant` is the default. A project may still choose a `variant`, now a flat key.
- **Existing configurations are migrated automatically at startup.** The service backs up
  `config.toml` once (`config.toml.bak-<timestamp>`), renames `prompt.yaml` to `agent.yaml`
  under `prompts_dir`, inserts `endpoint_path` and `class_path` into each agent definition as
  text so comments survive, turns global `prompt.variant` into `default_variant` and
  `prompt.vars` into variable defaults (project `vars` into the project's fork, creating one if
  needed), and rewrites `config.toml` with comments preserved. Every change is logged. It never
  writes into the agent definitions shipped inside the package: when the configuration
  disagrees with them, startup stops and asks for a `prompts_dir`.

## Considered Options

- **One language-independent `agent.yaml` plus per-language prompt files.** Rejected: two
  kinds of file again, only moved.
- **`endpoint_path` and `class_path` only in the English file.** Rejected: a German-only
  deployment would have no complete definition.
- **Forks must keep the global endpoint and class.** Rejected: projects need their own
  implementation or endpoint.
- **Reject old configurations with an error, or accept them with a deprecation warning.**
  Rejected in favour of migrating them, so existing installations keep running untouched.
- **Keep `prompt.vars` and the global `prompt.variant` as overrides in `config.toml`.**
  Rejected: the agent definition already declares both.

## Consequences

- An agent is defined in one place per language; enabling it and passing `args` is all
  `config.toml` does.
- The agent class is resolved per project, not only per agent key.
- The web console shows `endpoint_path` and `class_path` read-only in the prompt editor, with
  a note that changing them needs code and a restart; the agent settings no longer show them.
- The migration writes to the operator's files on first start of the new version; the backup
  is the way back.
