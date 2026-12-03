---
sidebar_position: 4
title: Web Console
---
# Web Console

The TestBench AI Service ships with a browser console for inspecting a running
service. Once the service is up, open it at:

```
http://<host>:<port>/admin
```

With the default `host` and `port` that is
[http://127.0.0.1:8010/admin](http://127.0.0.1:8010/admin).
The service root `/` redirects there too; with the console disabled it
redirects to the Swagger UI at `/docs` instead.

The console shows the current service status, a tail of the log file, and the
effective Service, LLM and Logging configuration.

![The Status screen of the web console](images/web-console/status.png)

The console can change the Service, LLM provider and Logging settings, which
agents run and which prompt each one uses, and which of those decisions a given
TestBench project overrides. It can also edit the prompt files themselves —
their messages, variables and variants — with a lint and a sandboxed preview,
move a message between the YAML and its own template file, and give a single
project its own copy of a prompt.

:::tip
New to the console? The [Configuration walkthrough](getting-started/configuration-walkthrough.md)
goes through a complete setup step by step. This page describes each screen in
detail.
:::

:::caution
Changing configuration from the console rewrites `config.toml` on the server.
The previous contents are always kept alongside as `config.toml.bak`, and your
comments and formatting are preserved.
:::

---

## Signing in

The console has no user database of its own. You sign in with the same
TestBench credentials you use for TestBench itself, and the service forwards
them to the TestBench server configured as `tb_server_url`.

![The sign-in screen](images/web-console/login.png)

That server is fixed by the service configuration and is shown on the sign-in
screen — the console cannot be pointed at a different TestBench server from the
browser.

Your TestBench password is never stored. On a successful login the service keeps
the resulting TestBench session server-side and hands the browser only an opaque
session id in an `httpOnly` cookie, plus a CSRF token the console echoes back on
every request that changes state.

A session ends after 60 minutes without activity, after 8 hours in total, or as
soon as you sign out — whichever comes first.

If the sign-in fails, the console names the likely cause — wrong credentials,
TestBench not reachable, an invalid `tb_server_url`, or the service itself not
answering — with a hint what to check. The raw error message is kept under
**Details**.

The language you pick (DE/EN) and the theme are remembered in the browser.

### Roles

The console reads your global TestBench roles at sign-in:

| Role                             | What you get                                       |
| -------------------------------- | -------------------------------------------------- |
| Global `Administrator`           | Full console, including changing configuration     |
| Any other role                   | Read-only console                                  |

Editing is Administrator-only. A non-admin session sees the same screens with
the values displayed rather than as form fields, and every route that changes
something refuses a non-admin regardless of what the browser sends. A strip at
the top says so, and **Service**, **LLM provider**, **Logging** and **Raw
config.toml** carry a lock in the navigation.

![The console for a user without the Administrator role](images/web-console/readonly-agent.png)

---

## Changing configuration

Edits are queued, reviewed, then written — nothing is saved as you type.

1. Change fields on the **Service**, **LLM provider** or **Logging** screen. A
   strip appears at the top of the console counting the queued changes for
   each screen; click a screen's count to go back to it.
2. **Review & apply…** opens the exact unified diff that would be written, the
   file it would be written to, and whether the change needs a service restart.
3. **Apply** in that dialog validates the result, writes `config.toml`
   atomically, and reloads the service in place. **Discard…** on the strip
   throws the queued changes away after you confirm.

<video
  src={require('./images/web-console/review-and-apply.webm').default}
  controls
  muted
  loop
  playsInline
  width="100%"
/>

![The strip counting unapplied changes](images/web-console/pending-changes.png)

![The diff shown before applying](images/web-console/review-diff.png)

Queued changes live in your browser, so they survive a page reload and are not
visible to anyone else. Two administrators editing at once do not clobber each
other silently: the diff is always computed against the file as it is on disk at
that moment, so the second one to apply sees the first one's changes in the
diff.

### What is written

The console edits `config.toml` in place through a comment-preserving TOML
document. Your comments, key order and formatting survive a save, and only the
keys you actually changed are touched — the console never expands the file with
every default.

Clearing a field removes its key rather than writing an empty value, so the
setting returns to its documented default.

The previous contents are kept as `config.toml.bak` next to the file. That is a
single undo step, not a history: each save overwrites it.

A configuration the service could not start with is refused before anything is
written, with the error marked against the offending field. A rejected apply
cannot leave a file the service will not boot from.

### Hot reload and restart

Most changes take effect immediately. The service re-applies logging, reloads
translations, swaps the configuration every request reads, and rebuilds its LLM
clients.

These cannot be swapped in a running process:

| Setting | Why |
| --- | --- |
| `host`, `port` | Handed to the web server when it binds its socket |
| `ssl_cert`, `ssl_key`, `ssl_ca_cert` | Same — TLS is configured at bind time |
| `trusted_proxies` | Fixed when the middleware stack is built |
| `admin_ui.enabled` | The console and its static files are mounted once, at startup |
| An agent's `endpoint_path` or `class_path` | Agent routes are registered once, at startup |

Note that `admin_ui.require_loopback` is hot-swappable — it is read per request,
unlike its sibling `admin_ui.enabled`.

Those are written to `config.toml` and then flagged: the diff dialog already
names them before you apply, the console then shows a "restart needed" strip
naming the settings involved, and the service keeps running with its old values
until it restarts.

![The diff dialog naming a setting that needs a restart](images/web-console/review-diff-restart.png)

![The restart-needed strip with Restart now](images/web-console/restart-needed.png)

An administrator can restart it from that strip with **Restart now**. The
restart happens inside the running process: the web server shuts down, the
configuration is read again, and a new server starts
with them. It therefore works the same in a terminal, from the executable and
as a Windows service. While it restarts:

- the service is unreachable for a few seconds; open requests get up to 15
  seconds to finish, after which they are cancelled;
- agent jobs still running end as "Aborted by a service restart";
- console sessions survive, so you stay signed in; links to job views end;
- if the service will listen on another host, port or scheme, the strip links
  to the new address;
- if the new configuration cannot start (the port is taken, a TLS file is
  missing), the service starts again with the previous one and the strip says
  so; the service log has the reason.

The restart refuses a `config.toml` the service could not start with and names
the problems instead. Command-line options such as `--port` still win over the
file after a restart. A service started with `--dev` (auto-reload), or with
`create_app` in an ASGI server of your own, offers no restart button; restart
it the way you started it, or see
[Windows service installation](windows-service-installation.md).

### Logging validation

Before the console writes `config.toml`, it validates that the log file path is
usable. An unwritable path — a directory that does not exist, a path that is
actually a directory, an empty value — is refused with a field-addressed error
and nothing is written.

This check runs before any write because the service calls the same logging
setup at startup. Writing a path that fails this check would produce a
`config.toml` the service could not boot from. Therefore, when a path is
refused, the reason is that the service would reject it, not that the console
is being overly cautious.

### Raw config.toml

The **Raw config.toml** screen shows the file the current queued changes would
produce, generated by the server rather than the browser, so it is the actual
text an apply would write. It is read-only; **Copy** puts it on the clipboard.

![The Raw config.toml screen](images/web-console/raw-config.png)

Credential-named values (`api_key`, `password`, `token`, `secret`, `credential`,
and their hyphenated and dot-separated variants like `api-key`, `x-api-key`,
`api.key`) are displayed as `***REDACTED***`. This is display-only — the file
on disk keeps the real values, and applying changes never writes the placeholder.
Without this redaction, credentials would leak on the Raw screen and in the
preview diff.

### Apply result

When **Apply** succeeds, the response indicates whether the reload succeeded or
completed with degradation. A change can be written and the service reloaded but
with a warning — for instance the new logging configuration could not be
applied — in which case the console shows the reason directly. This is important
when the logging path itself is the problem: a reason logged to a file that
cannot be written has nowhere to go, so the reason must be shown in the console
instead.

## Jobs

The **Jobs** screen lists the agent runs you triggered, newest first: agent, item (the unique ID of the element the agent was triggered on), project, start time, status and duration. The duration ticks every second while a job runs. Narrow the list by agent, and by status with the chips **All**, **Running**, **Succeeded** and **Failed**.

![The Jobs screen](images/web-console/jobs.png)

Each row is a link to the job's own page, `/admin/jobs/<job id>`, so you can open a job in a new tab, copy its link or compare two reports side by side. The page shows project, element, progress, warnings, the error of a failed run and, if the agent stores one, its report. **Newer job** and **Older job** step through the filtered list; **All jobs** returns to it with the filters kept. The same view opens outside the console when the TestBench plugin links to a job (see [Agents](agents/index.md)).

Each step of the job folds open to its log: the TestBench requests with their
status and duration, the model used, and warnings and errors highlighted. **Search
logs** filters all steps at once.

![The steps and log of one job](images/web-console/job-detail.png)

The list refreshes every few seconds while a job runs, otherwise every ten seconds and whenever you switch back to the tab, so jobs you start from TestBench show up without a reload. You only ever see your own jobs, administrators included. Jobs are deleted after `retention_days` (see [Configuration](configuration.md#jobs)).

## Agents

The **Agents** screen lists every agent the service knows about, with a switch
for each one, its endpoint path, and how many projects override it. Expanding a
row names those projects.

![The Agents screen](images/web-console/agents.png)

The **Model** column shows the model each agent runs on. An inherited model is
underlined with a dashed line and names where it comes from: the global entry,
the project's or the global LLM default, or the prompt. A model set for this
agent is bold and marked as an own value. Clicking the model opens a searchable
list per provider; a provider without an API key is marked, since runs with its
models fail. **Inherit** at the top removes the agent's own entry again.

![The model list of one agent](images/web-console/agents-model-picker.png)

<video
  src={require('./images/web-console/agent-model.webm').default}
  controls
  muted
  loop
  playsInline
  width="100%"
/>

The **Matrix** view is the same information as a grid of agents against
projects, which is the only place the whole override picture is visible at once.

![The Matrix view of agents against projects](images/web-console/agents-matrix.png)

A partial `[testbench-ai-service.agents.<key>]` block overrides only the
settings it names, so switching one agent off writes exactly one line and leaves
every other agent alone.

### Agent detail

Selecting an agent opens its own screen, with a scope switcher across the top:
**Global**, then one tab per project that overrides this agent. The **+** tab
after them opens a searchable list of the projects that have no override yet;
picking one opens that project's scope. Choosing a scope only changes what you
are looking at — nothing is written until you change a field and apply.

![The detail screen of an agent in the Global scope](images/web-console/agent-detail.png)

![Picking a project scope with +](images/web-console/agent-scope-picker.png)

In each scope you can set:

- whether the agent is **enabled**;
- the **prompt file**, relative to `prompts_dir/<language>/`;
- the prompt **variant**, as a list of the variants that prompt actually
  declares;
- the prompt **variables**, each rendered as the control its declaration calls
  for — a number box, a checkbox, a list of allowed values, or a text area;
- the **agent variables**, the agent's `args` table (for example
  `max_requirements` or `rm_service_url`), each rendered as the control its
  type calls for.

The variant list and the variable types come from the prompt YAML itself, not
from `config.toml`. If the prompt file cannot be read the console says so and
leaves the variant as a free-text field, so you can still correct the path that
caused it. The same happens for a prompt file configured as an absolute path
outside `prompts_dir`: the service runs it, but the console will not read
outside that directory, so it shows the variant as free text.

Prompt **variables** in a project scope are all-or-nothing. As soon as a project
sets one variable, its `vars` table replaces the global one entirely rather than
merging with it, so any variable the project does not name falls back to the
prompt's own default and not to the global value. The screen says so when it
applies.

A variable that is set in `config.toml` but not declared by the selected variant
is still shown, flagged, so a value the prompt will ignore cannot hide in the
file.

Which **agent variables** exist, with their types, defaults and descriptions,
comes from the agent class (its `ARGS_CLASS`). Unlike prompt variables they merge key by key: a project that
sets one agent variable keeps the global value of every other, and a key that
neither the project nor the global table sets falls back to the agent's own
default. Each field says which value applies.

In a project scope every field shows what it inherits and from where. The
screen resolves the prompt in the project's language, so a project with
`language = "de"` shows the German agent name and prompt variables:

![An agent in a project scope](images/web-console/agent-project-scope.png)

A credential such as
`rm_password` is never shown; type a new value to replace it, or use **Clear
override** to remove it. A key whose type has no form control (a list of
numbers, for instance) is shown read-only — edit it in `config.toml`. A change
takes effect with **Apply**, without a restart.

In a **project** scope an administrator also gets **Give this project its own
prompt**, which copies the prompt this project loads and points the project at
the copy. See [Giving a project its own copy of a
prompt](#giving-a-project-its-own-copy-of-a-prompt). It is on the agent screen
rather than on the Projects screen because a fork is per agent, and the agent
screen is the only place a project's effective prompt language is already
resolved.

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

## Projects

The **Projects** screen shows one card per project, over the union of the
projects TestBench reports and the projects `config.toml` mentions. A project
that is in your configuration but not in TestBench is flagged: usually it has
been renamed or deleted there, and its overrides are no longer doing anything.

Each card carries the project's `language` override, a three-state toggle per
agent, **Agent variables**, and **Remove all overrides**, which deletes the whole project block in a
single change — including anything else the block holds, such as an
`llm_config`.

![The Projects screen](images/web-console/projects.png)

The three states of an agent toggle are deliberate and different:

| State       | Meaning                                                      |
| ----------- | ------------------------------------------------------------ |
| Inherited   | The project says nothing; the global setting applies         |
| Off         | The project explicitly disables this agent                   |
| On          | The project explicitly enables this agent                    |

Clicking cycles through all three, so an override can always be taken back off.

<video
  src={require('./images/web-console/project-overrides.webm').default}
  controls
  muted
  loop
  playsInline
  width="100%"
/>
The same distinction applies to every field on the agent screens: a field that
is inherited shows what it inherits and from where, and **Clear override**
returns it to inheriting.

Per-project `llm_config` is not shown here: pick a project's model per agent
in the agent's expanded row on the Agents screen, and edit the rest of the
project's `llm_config` on the LLM screen, where **+** next to **Global** opens a
project scope like on an agent's screen. Note that **Remove
all overrides** deletes the whole project block, so an `llm_config` the project
carries goes with it — the preview diff shows exactly what would be removed.

### A project's agent variables

**Agent variables** on a project card opens a page with every agent of that
project: per agent its prompt variables and its agent variables, in the
project's scope. Each agent folds open with a click; an agent with a
validation problem or a change that is not applied yet is open from the start.
The header of each agent counts the variables the project overrides. The
fields work as on the agent screen — empty means inherited from the global
configuration — and changes are applied from the pending-changes strip like any
other.

![The agent variables of one project](images/web-console/project-agent-variables.png)

### The project list

The project list is read from TestBench once, when you sign in, and cached for
the session — the console avoids re-using your TestBench credentials any more
than it has to. The card header shows when it was fetched; **Refresh** reads it
again.

If TestBench could not be asked, the console says so and offers a free-text
field for typing a project name by hand. The name must match the name in
TestBench exactly, including spaces and punctuation.

## Prompts

The **Prompts** screen lists every `<language>/<agent>/prompt.yaml` the
service knows about, grouped by language, with each agent's name and its
variants. A prompt that fails to parse is listed too, marked with the reason
it failed instead of its variants. This is deliberate: the tree shows a broken
prompt rather than hiding it, so an operator can see which file is broken and
why — but an unparseable file has to be repaired on disk first. The editor
cannot open it.

![The Prompts tree](images/web-console/prompts.png)

Any signed-in session can browse the tree and open a prompt that parses.
Editing is Administrator-only, same as the rest of the console: a non-admin
sees the same form, with every control read-only.

### Prompt detail

Selecting a prompt opens an editor for:

- the prompt's **name**, **summary** and **description**;
- its **default model** and **default variant**;
- each **variant**'s own model override, its variable declarations, and its
  Jinja messages, one per role.

![The prompt editor](images/web-console/prompt-editor.png)

The tree on the left lists the variants and their messages, the middle shows the
open message, and the sidebar on the right lists what the template can use:
`agent.*`, the agent's context, and `vars.*`, the variables of the selected
variant. New variables are declared at the bottom of that list.

A variant of a multi-step agent (Link Finder, Coverage Checker) has `steps`
instead of messages. The tree lists each step's messages under the variant,
and they open in the editor like any message. Their text and role are
editable, with the same live syntax check and the same save as a message.
The steps themselves are not: the agent's code expects exactly these steps and
messages, so a step message cannot be added, removed, moved or pointed at
another template file. **Render** renders one step at a time: pick it in
the **Step** field beside the output. Opened from a step message, Render
starts on that message's step. The test run below does not cover steps yet.

A message body is edited in a Jinja-aware code editor.

#### Completion

Inside `{{ … }}` and `{% … %}` the editor suggests what the template can use:
the roots `agent` and `vars`, then their fields as you type the dot, and the
Jinja keywords (`if`, `for`, `endif`, …). The suggestions come from the same
agent context and variable declarations the preview renders with, so a name the
editor offers is one the preview can resolve. Clicking an entry in the sidebar
inserts it at the cursor.

<video
  src={require('./images/web-console/prompt-autocomplete.webm').default}
  controls
  muted
  loop
  playsInline
  width="100%"
/>

![Completion of the agent context after typing agent.](images/web-console/prompt-autocomplete.png)

#### Syntax check

The open message is checked as you type: half a second after you stop typing,
the server parses it and marks the first error in the editor, in the sidebar and
in a strip above the editor. While a message has an error, **Save** is refused.

The **Lint** button checks every message of the selected variant at once and
reports the line of the first error in each. Both checks only parse the
template; they are available to any signed-in session.

![A syntax error found by the live check](images/web-console/prompt-lint-error.png)

#### Render

**Render** (▶ at the top right of the editor) evaluates the variant's messages
against its variables and a sample of the agent's own context, and shows them as
Markdown or plain text. The variables and the context can be changed in the
render pane and rendered again. Render is **Administrator-only** — unlike lint,
it executes the template text, so a non-admin session sees lint errors but no
Render button. Preview always runs inside a sandboxed Jinja environment,
whatever the template does.

![The rendered preview of a variant](images/web-console/prompt-render.png)

The **context** pane that Render fills in is built server-side from the real
Jinja syntax tree of the variant's messages, not guessed in the browser, so
it always agrees with what a render will actually look up.

#### Test run

The **Test run** panel below the editor sends the variant you are editing —
including changes you have not saved — to a real model and shows the answer,
the latency, the resolved route (provider and model), whether the global or a
project's API key was used, and the token usage the provider reports.

- **Model** offers the models the service knows, plus **Other model…** for an
  ID that is not in the list. Missing models are added on the LLM provider
  screen.
- **Project** runs with that project's LLM settings and API key instead of the
  global ones.

It renders with the same sample context as Render, not with data from TestBench,
so the answer shows how the model reacts to the prompt, not what it would say
about a real test case.

![The result of a test run](images/web-console/prompt-test-run.png)

A test run is the one console action that costs money, so it only starts when
you click it. It is Administrator-only, one run per session at a time, and stops
after 60 seconds. Variants with `steps` (Link Finder, Coverage Checker) cannot
be test-run yet.

The divider above the panel can be dragged to give the editor or the panel more
room.

:::note
Renaming or removing a variant that an agent or a project still points at by
name is refused. The response names the global agents table or the project
holding the reference — not a specific agent, since you are already editing
this prompt's own agent. Repoint the referencing `prompt.variant` in
`config.toml` (globally, or on that project) to a variant that will still
exist, apply that change, and only then rename or remove the old one — a
variant name is a free string elsewhere in the configuration, so nothing else
catches this at save time.
:::

:::caution
Saving a prompt rewrites the whole `prompt.yaml` file and does **not**
preserve comments you added by hand. The prompt editor serializes with
`PyYAML` rather than a comment-preserving library, unlike the configuration
editor. Key order and non-ASCII text (German prompt text, for instance) are
kept, multi-line message text is written back as a literal block scalar, and
the `# yaml-language-server: $schema=` header is re-emitted — but a comment
is not data PyYAML round-trips, so it does not survive the first save from
the console. Keep prompt notes somewhere other than the YAML file if you rely
on them.
:::

### What saving does and does not do

Saving writes `prompt.yaml` and, for any message stored in an external file
(`source: "file"`), that file — each replaced in place, with the previous
contents kept as `<file>.bak` next to it. A file whose contents the save would
not change is left alone rather than rewritten.

A save can also create and delete template files: see *Moving a message
between the YAML and its own file* and *Deleting a template that nothing
references any more* below.

A message whose template file could **not** be read when the prompt was
loaded — it is missing, or it is not valid UTF-8 (an old latin-1 file, say) —
is shown with its reference and an empty body, so you can see which reference
is broken. Saving is then refused, naming that file: the editor is holding a
placeholder, not the file's text, and writing it back would leave the real
file empty. Repair the file on disk first, then reload the prompt.

Before you save, **Save** first asks the server what the save would do and
shows the answer: the files it would create, the files it would update, and
the files it would delete, each as its own group. The list is computed by the
server against the files as they are on disk at that moment, not guessed in
the browser, so it is the same work the save itself will do. A save the server
would refuse is refused in that dialog, with the reason, before anything is
written.

![The confirmation before saving a prompt](images/web-console/prompt-save-dialog.png)

### Moving a message between the YAML and its own file

Every message carries a source toggle: its text can live **inline** in
`prompt.yaml`, or in its own `.jinja` file beside it. Switching either way
keeps the text you are looking at.

Switching a message to a file proposes a name in the convention the shipped
prompts already use — `<variant>_<role>.jinja`, so the `system` message of a
variant called `Detailed explanation` is proposed as
`detailed_explanation_system.jinja`. If that name is already used by another
message in the same prompt, a number is appended. The name is a field you can
change.

A new template file is created in the prompt's **own directory**, under a
plain file name: no subdirectory, no `../`, no absolute path. Pointing a
message at an existing template somewhere else under `prompts_dir` is
unchanged and still allowed — only creating a file is confined this way.

If the name you give already exists on disk and this prompt does not already
reference it, the save is refused rather than overwriting a file that belongs
to something else. The one exception is a name whose content is already
exactly what this message holds: pointing at it is then allowed, because it
changes nothing and nothing is written.

Switching a message back to inline puts its text into `prompt.yaml` and leaves
the file as a deletion candidate, below.

### Deleting a template that nothing references any more

When a save leaves a template file that no prompt references, the save deletes
it and keeps its previous contents as `<file>.bak` next to where it was — the
same single undo step `config.toml.bak` and `prompt.yaml.bak` are, overwritten
by the next save rather than kept as history.

A file is only deleted when all three of these hold:

- the prompt referenced it on disk **before** this save — the server re-reads
  the file to decide this, so the browser cannot nominate a file for deletion;
- the document you are saving no longer references it;
- no other `prompt.yaml` anywhere under `prompts_dir` references it.

The last condition means a template shared by two prompts survives when one of
them stops using it.

:::caution
If **any** `prompt.yaml` under `prompts_dir` fails to parse, the save writes
normally but deletes **nothing at all**, and the dialog names the file that
blocked it. A prompt that cannot be parsed cannot be asked which templates it
uses, and treating it as using none would delete files that are still in
service. Repair that file and save again if you want the cleanup.
:::

Deletion only ever happens as a consequence of saving the prompt that used to
reference the file. A template orphaned by a hand edit, or left behind by a
save from an earlier release, is not swept up — there is no "clean up
`prompts_dir`" action.

### Giving a project its own copy of a prompt

On an **agent's** screen, in a project scope, **Give this project its own
prompt** copies the prompt the project currently loads and points the project
at the copy. It is Administrator-only.

The copy lands in a sibling directory beside the prompt it came from:

```
prompts_dir/<language>/<agent>__<project-slug>/
```

so it appears in the Prompts tree and can be opened in the editor on the next
request. The project name is slugged for the directory name. Leave **Target
directory** in the dialog empty to use that default, or type your own name for
the last segment — for instance when the project name slugs to nothing. A
directory that already exists is refused by name rather than silently given a
different one.

![The dialog that gives a project its own prompt](images/web-console/fork-prompt-dialog.png)

The copy contains the prompt's `prompt.yaml` plus a copy of every template it
references, each under its own file name, with the YAML's `file:` references
rewritten to point at the copies. The copied templates are copied byte for
byte, so a template that is not UTF-8, or has Windows line endings, arrives
intact.

The console then writes one key to `config.toml`:

```toml
[testbench-ai-service.projects."<project>".agents.<agent>.prompt]
file = "<language>/<agent>__<project-slug>/prompt.yaml"
```

with the language prefix included, so the value resolves the same way whether
or not the project later changes its own `language`. The previous
`config.toml` is kept as `config.toml.bak`, the result is validated before it
is written, and the service reloads in place — a `prompt.file` change never
needs a restart.

The fork is refused while your browser holds unapplied configuration changes,
and the button says so. The fork writes `config.toml` itself, so allowing both
at once would leave your pending-changes count describing a file that has
since moved underneath it.

:::caution
A forked `prompt.yaml` is written out fresh rather than copied byte for byte,
because every `file:` reference in it has to be rewritten. **Comments in the
prompt YAML do not survive the fork**, for the same reason they do not survive
an ordinary save. The copied `.jinja` templates are unaffected — those are
copied verbatim.
:::

A fork is never undone automatically. To go back to the shared prompt, clear
the project's **prompt file** override on the agent screen like any other
configuration change; the forked files stay on disk for you to remove by hand
if you want them gone.

### Still not available from the console

Repointing an agent at a renamed variant (still refused, see above), test runs
of a variant with `steps`, and editing `extra_models` per project (the console
edits the global catalogue only) are not available from the console.

---

## Configuration

**`[testbench-ai-service.admin_ui]`**

| Option              | Type    | Description                                                             | Default  |
| ------------------- | ------- | ----------------------------------------------------------------------- | -------- |
| `enabled`           | Boolean | Serve the console at `/admin`. When `false`, both `/admin` and the console API return `404`. | `true`   |
| `require_loopback`  | Boolean | Refuse console requests from any client that is not on this machine.    | `false`  |

**Example:**

```toml
# config.toml
[testbench-ai-service.admin_ui]
enabled = true
require_loopback = false
```

Disabling the console does not affect the agent endpoints — the service keeps
serving `/docs` and the agent API as usual.

### Security note

The console is reachable wherever the service itself is reachable. The default
`host = "127.0.0.1"` binds to loopback only, so the console stays on the
machine running the service. Changing `host` to `0.0.0.0` or a LAN address
exposes the console — and its TestBench sign-in form — to everyone who can
reach that address.

If you need a non-loopback bind for the agent API but want the console to stay
local, set:

```toml
[testbench-ai-service.admin_ui]
require_loopback = true
```

Anything that is not a loopback client then gets `403` from `/admin`, while the
agent endpoints remain reachable.

The session cookies are issued with the `Secure` flag when the service
terminates TLS itself, that is when both `ssl_cert` and `ssl_key` are set. A
reverse proxy that terminates TLS in front of a plain-HTTP service does not
change that, so keep the hop between proxy and service on a trusted network.
See [HTTPS / TLS](configuration.md#https--tls) and
[Reverse proxy](configuration.md#reverse-proxy).

Without TLS anywhere on the way, the sign-in form sends the TestBench user name
and password in clear text. Expose the console beyond loopback only over HTTPS.

Signing in with the TestBench *Administrator* role lets a user change what the
service runs: `config.toml`, including log file paths, the TestBench server URL
and agent class paths, and every prompt template. Treat that role as equivalent
to operator access to the service host.

---

## Troubleshooting

**`/admin` shows a page saying the console has not been built.**
The service is running from a source checkout whose frontend assets were never
built. Build them once:

```bash
cd frontend
npm ci
npm run build
```

Then restart the service. Release binaries ship with the console already built,
so this only affects development installs.

**`/admin` returns `404`.**
The console is switched off. Set `enabled = true` under
`[testbench-ai-service.admin_ui]` and restart.

**`/admin` returns `403`.**
`require_loopback = true` and the request did not come from this machine. Open
the console on the host running the service, or set `require_loopback = false`.

**Sign-in fails with a connection error.**
The service could not reach `tb_server_url`. Check that value, and — for a
TestBench server with a self-signed certificate — `tb_ssl_verify` and
`tb_ssl_ca_bundle`. See [Configuration](configuration.md#service-settings).

**The log panel is empty.**
The console tails the file named by
`[testbench-ai-service.logging.file] file_name`. If file logging is disabled or
the path points somewhere unwritable, there is nothing to show. See
[Logging](configuration.md#logging).
