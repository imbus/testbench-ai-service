---
sidebar_position: 3
title: Configuration walkthrough
---
# Configuration walkthrough

This page takes you once through the whole setup of the TestBench AI Service:
from an empty directory to a service whose agents, models, projects and prompts
are configured the way you want — almost all of it in the
[web console](../web-console/index.md).

Every step names the `config.toml` key it changes, so you can always check the
result in the file or in [Configuration](../configuration.md).

:::tip What you need

- the service installed (see [Installation](installation.md)),
- the URL of your TestBench REST API server,
- a TestBench user with the global **Administrator** role — only that role may
  change the configuration in the console,
- an API key for at least one LLM provider.
:::

---

## 1. Create the configuration

In the directory the service should run from:

```bash
testbench-ai-service init
```

This writes a default `config.toml` that registers the built-in agents, and
copies the agent definitions (`agent.yaml`, with the prompts) to `./prompts` and the write-back templates to
`./templates`.

Put your LLM API key into a `.env` file next to it. The service reads it at
startup; keys never go into `config.toml`.

```bash
# .env
OPENAI_API_KEY=sk-...
# ANTHROPIC_API_KEY=...
# AZURE_OPENAI_API_KEY=...
```

The only value you must set by hand before the first start is the TestBench
server, because the console signs you in against it:

```toml
# config.toml
[testbench-ai-service]
tb_server_url = "https://testbench.example.com:9443/api/"
```

:::note
A TestBench server with a self-signed certificate also needs `tb_ssl_verify` or
`tb_ssl_ca_bundle`, see [Service settings](../configuration.md#service-settings).
:::

## 2. Start the service and open the console

```bash
testbench-ai-service start
```

Open [http://127.0.0.1:8010/admin](http://127.0.0.1:8010/admin) and sign in with your TestBench user name
and password. The service checks them against TestBench and never stores the
password.

![The sign-in screen of the web console](../web-console/images/login.png)

The **DE / EN** switch and the theme button at the top right are remembered in
your browser.

## 3. Check the status

The **Status** screen is the place to verify that the basics work before you
configure anything else.

![The status screen](../web-console/images/status.png)

| Card                      | What to look for                                                                                             |
| ------------------------- | ------------------------------------------------------------------------------------------------------------ |
| **Service**         | `Running`, the address and version                                                                         |
| **TestBench**       | `Connected` and the URL from `tb_server_url`. If not, fix the URL or the TLS settings first              |
| **API keys (.env)** | A green `key set` for the provider you want to use. A missing key means every run with that provider fails |
| **Agents**          | How many agents are registered, enabled and overridden per project                                           |
| **Token usage**     | Calls and tokens per model, once agents have run                                                             |

Below the cards the **Activity** list shows the latest service and user events.

## 4. Service settings

**Service** holds the `[testbench-ai-service]` table, split into the tabs
**General**, **TestBench connection**, **HTTPS / TLS** and **Reverse proxy**.

![The Service screen](../web-console/images/service.png)

Most installations only touch:

- `language` — the default language for prompts and written-back texts
  (`de` or `en`); a project can override it later,
- `host` and `port` — where the service listens,
- the TestBench connection timeouts and retries if your server is slow.

Each field shows its key and a short description. Changing a field does not
save anything yet — that is the next step.

## 5. Review and apply a change

The console never writes while you type. Every change is queued, shown to you as
a diff, and only written when you apply it.

<video
  src={require('../web-console/images/review-and-apply.webm').default}
  controls
  muted
  loop
  playsInline
  width="100%"
/>

1. Change a field. A strip appears at the top that counts the unapplied changes
   per screen, and the field gets a **Revert** button.

   ![The pending-changes strip after one change](../web-console/images/pending-changes.png)
2. **Review & apply…** opens the exact diff the service would write into
   `config.toml`.

   ![The diff dialog before applying](../web-console/images/review-diff.png)
3. **Apply** validates the result, writes the file and reloads the service.
   **Discard…** throws the queued changes away.

Your comments and formatting in `config.toml` are kept, and the previous file is
saved as `config.toml.bak`.

:::info Changes that need a restart
`host`, `port`, the TLS files, `trusted_proxies`, `admin_ui.enabled` and a
change of an agent's endpoint or class (for example by pointing it at another
agent definition, or a project fork with an endpoint of its own) only take effect
after a restart. The diff dialog names them before you apply:

![The diff dialog naming a setting that needs a restart](../web-console/images/review-diff-restart.png)

After applying, a strip offers **Restart now**. The service restarts inside its
own process, so this works in a terminal, from the executable and as a Windows
service.

![The restart-needed strip](../web-console/images/restart-needed.png)
:::

## 6. Choose the LLM provider and model

**LLM provider** holds `[testbench-ai-service.llm_config]`.

![The LLM provider screen](../web-console/images/llm-provider.png)

- **provider** — `openai`, `azure_openai`, `anthropic`, `pydantic_ai` or `custom`. See [LLM providers](../llm-providers/index.md) for what each needs.
- **model** — the global default model. Leave it empty to use the model each
  prompt variant names.
- **azure_endpoint**, **api_version**, **auth_method** — Azure only.
- **timeout**, **max_retries** — how long and how often to wait for the model.

The **Models** table at the bottom adds models the service does not know yet,
with the provider and the request shape their client should use (see
[Adding a model the service does not know yet](../configuration.md#adding-a-model-the-service-does-not-know-yet)).
Added models then appear in every model list of the console.

The **+** tab at the top gives a single project its own LLM settings, for
example a different provider or model. See
[Per-project LLM configuration](../configuration.md#per-project-llm-configuration).

Apply the change as in step 5.

## 7. Logging

**Logging** sets the level and format of the console and the file log, and the
log file name.

![The Logging screen](../web-console/images/logging.png)

A path the service could not write to is refused before anything is written,
because the service would not start with it.

## 8. Agents

**Agents** lists every agent with its model, endpoint, agent definition and an
**enabled** switch.

![The Agents screen](../web-console/images/agents.png)

- **Switch an agent off** with its switch. A disabled agent registers no
  endpoint.
- **Pick the model per agent** by clicking the model. The list can be searched
  and is grouped by provider; **Inherit** removes the agent's own entry again.

<video
  src={require('../web-console/images/agent-model.webm').default}
  controls
  muted
  loop
  playsInline
  width="100%"
/>

Click an agent's name to open its own screen.

![The detail screen of an agent](../web-console/images/agent-detail.png)

There you set:

- **agent_file** — which agent definition (`agent.yaml`) the agent loads; in a
  project's scope also its **variant**, from the list the agent definition
  declares,
- **Agent variables** — the agent's own settings, for example the requirement
  service (`rm_service_url`, `rm_username`, `rm_password`) and the limits of
  the **Requirement Test Ideas** agent. A password is never shown; type a new
  one to replace it.

The endpoint and the class of an agent, and the defaults of its prompt
variables, are part of its agent definition. The prompt editor (step 10) shows
`endpoint_path` and `class_path` read-only; change them in `agent.yaml` and
restart. Prompt variable defaults are the `default_value` of each variable in
the agent definition; the value for a single run is entered in the TestBench
plugin.

## 9. Project-specific settings

Everything in step 8 can be different for a single TestBench project. The
console reads the projects from TestBench when you sign in.

### On the Projects screen

**Projects** shows one card per project with its `language` and a switch per
agent.

![The Projects screen with overrides on one project](../web-console/images/projects.png)

Each agent switch has three states: **Inherited** (the global setting applies),
**Off** and **On**. Clicking cycles through all three, so an override can always
be taken back. **Remove all overrides** deletes the whole project block.

<video
  src={require('../web-console/images/project-overrides.webm').default}
  controls
  muted
  loop
  playsInline
  width="100%"
/>

**Agent variables** on a card opens the prompt and agent variables of every
agent for this project on one page. Empty fields inherit the global value.

![The agent variables of one project](../web-console/images/project-agent-variables.png)

### On an agent's screen

On an agent's screen, **+** next to **Global** opens a searchable list of
projects. Picking one opens that project's scope; nothing is written until you
change a field.

![Choosing a project scope on an agent screen](../web-console/images/agent-scope-picker.png)

In the project scope each field shows what it inherits and from where, and
**Clear override** returns it to inheriting. The scope shows the agent as this
project loads it — here in German, because the project's `language` is `de`.

![An agent in a project scope](../web-console/images/agent-project-scope.png)

The **Matrix** view on the Agents screen shows all agents against all projects
at once.

![The Matrix view of agents and projects](../web-console/images/agents-matrix.png)

## 10. Adapt the prompts

**Prompts** lists the prompt of every agent per language, with its variants.

![The prompt tree](../web-console/images/prompts.png)

Opening one shows the prompt editor: the variants and their messages on the
left, the Jinja editor in the middle, and the variables the message can use on
the right.

![The prompt editor](../web-console/images/prompt-editor.png)

The editor completes what the template can use. Inside `{{ … }}` or
`{% … %}` it offers `agent` and `vars`, then their fields, and the Jinja
keywords. Clicking a variable on the right inserts it at the cursor.

<video
  src={require('../web-console/images/prompt-autocomplete.webm').default}
  controls
  muted
  loop
  playsInline
  width="100%"
/>

While you type, the open message is checked for Jinja syntax errors. **Lint**
checks every message of the variant, and **Save** is refused while one has an
error.

![A syntax error reported by the live check](../web-console/images/prompt-lint-error.png)

**Render** (the ▶ button) shows the messages as the model would receive them,
with the variant's variables and a sample of the agent's context.

![The rendered preview of a prompt](../web-console/images/prompt-render.png)

**Test run** sends the variant you are editing to a real model and shows the
answer, the latency and the route used. It costs tokens, so it only runs when you
click it. The context it renders with is the same sample as Render, not data from
TestBench, so expect a generic answer.

![The result of a test run](../web-console/images/prompt-test-run.png)

**Save** first lists the files it would update, create or delete. The previous
version of each file is kept as `<file>.bak`.

![The confirmation before saving a prompt](../web-console/images/prompt-save-dialog.png)

:::caution
Saving rewrites `agent.yaml` and drops comments you added to it by hand.
:::

### A prompt for one project only

To change a prompt for a single project without touching the shared one, open
the agent's screen in that project's scope and click **Give this project its own
prompt**. The console copies the prompt to
`prompts/<language>/<agent>__<project>/agent.yaml` and points the project's
`agent_file` at the copy. The copy keeps the agent's `endpoint_path` and
`class_path`; see [Project forks](../configuration.md#project-forks-of-an-agent-definition)
for what changing them in a fork does.
Leave **Target directory** empty to use that default name.

![The dialog that forks a prompt for one project](../web-console/images/fork-prompt-dialog.png)

## 11. Connect TestBench and check the jobs

Activate the AI Service plugins in the TestBench client (see
[TestBench integration](../testbench-integration.md#ai-service-plugins-in-testbench))
and run an agent from there.

The **Jobs** screen lists the runs you started, newest first. It refreshes
itself, so a job started in TestBench appears without a reload.

![The Jobs screen](../web-console/images/jobs.png)

A job's page shows every step with its log — the TestBench requests, the model
used and warnings such as an unreachable requirement service.

![The steps and log of one job](../web-console/images/job-detail.png)

## Read-only access

A user without the Administrator role can sign in too. The Service, LLM
provider, Logging and Raw config screens are marked with a lock, and every
screen shows its values instead of form fields.

![The console for a user without the Administrator role](../web-console/images/readonly-agent.png)

## Checklist

- [ ] `tb_server_url` set, **Status** shows TestBench `Connected`
- [ ] API key for your provider shows `key set`
- [ ] Provider and default model chosen on **LLM provider**
- [ ] Agents you do not need switched off
- [ ] Agent variables filled in (for example the requirement service)
- [ ] Project overrides set where a project differs
- [ ] Prompts adapted and saved
- [ ] Pending restart done, if the strip asks for one
- [ ] Plugins active in TestBench, a first job visible under **Jobs**

The **Raw config.toml** screen shows the complete file the console would write,
with credentials hidden — a quick way to review the end result.

![The Raw config.toml screen](../web-console/images/raw-config.png)

## Next steps

- Every screen in detail → [Web Console](../web-console/index.md)
- All `config.toml` keys → [Configuration](../configuration.md)
- What each agent does → [Agents](../agents/index.md)
- Writing prompts → [Prompts](../prompts.md)
- Running as a Windows service → [Windows service installation](../windows-service-installation.md)
