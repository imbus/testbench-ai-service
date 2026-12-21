---
sidebar_position: 10
title: Prompts
---
# Prompts

The **Prompts** screen lists every agent definition,
`<language>/<agent>/agent.yaml`, the service knows about, grouped by language, with each agent's name and its
variants. A prompt that fails to parse is listed too, marked with the reason
it failed instead of its variants. This is deliberate: the tree shows a broken
prompt rather than hiding it, so an operator can see which file is broken and
why — but an unparseable file has to be repaired on disk first. The editor
cannot open it.

![The Prompts tree](images/prompts.png)

Any signed-in session can browse the tree and open a prompt that parses.
Editing is Administrator-only, same as the rest of the console: a non-admin
sees the same form, with every control read-only.

For the structure of an agent definition — variants, variables, messages — see
[Prompts](../prompts.md).

## The editor

Selecting a prompt opens an editor for:

- the prompt's **name**, **summary** and **description**;
- its **default model** and **default variant**;
- each **variant**'s own model override, its variable declarations, and its
  Jinja messages, one per role.

![The prompt editor](images/prompt-editor.png)

The `agent.yaml` entry at the top of the tree opens the definition's own
fields. Besides name, summary, description, default model and default variant
it shows the agent's `endpoint_path` and `class_path`, read-only: changing
either needs code and a service restart. A save keeps the values in the file.

![The agent definition's own fields, with endpoint_path and class_path read-only](images/prompt-meta.png)

Prompt variables are declared per variant, each with its type and an optional
default value. The defaults live only here; `config.toml` does not set prompt
variables, and the TestBench plugin sends the values for each run.

The tree on the left lists the variants and their messages, the middle shows the
open message, and the sidebar on the right lists what the template can use:
`agent.*`, the agent's context, and `vars.*`, the variables of the selected
variant. New variables are declared at the bottom of that list.

A variant can be a **step chain**: instead of one list of messages it has
`steps`, which run one after the other, and each later step can read what the
steps before it answered as `steps.<name>` (see
[Multi-step variants](../prompts.md#multi-step-variants)). The tree shows each
step as a node under its variant, numbered in run order, with the step's
messages below it. Everything about the steps is done in the tree:

- **+ step**, the last entry under the open variant, opens a name field. It
  starts with a free name such as `step_3`. A name is lowercase letters, digits
  and `_`, does not start with a digit, and is unique within the variant; the
  field says why a name is refused. **Enter** adds the step, **Escape** cancels.
  The new step gets one empty `user` message, which opens in the editor right
  away. On a variant that still has plain messages, those messages first become
  the step `step_1`, and the new step follows it.
- Hovering a step shows **↑** and **↓**, which move it up or down and with that
  change the order the steps run in.
- The bin beside them removes the step. If the step holds a message with
  content, or a later step reads its output, a short dialog asks first and says
  what would go. The last step of a chain cannot be removed.

![The steps of a variant in the tree](images/prompt-steps.png)

Clicking a step opens its own pane. There you set its **Name** and its
**Model**; left empty, the step uses the variant's model. A new name is taken
with **Enter** or when you leave the field. If other messages read the step as
`steps.<name>`, a dialog asks whether to rewrite those references to the new
name. **Rewrite references** changes them in inline messages and in template
files only this variant uses. A file that another variant also uses stays as it
is, because that variant may have a step of the old name; the dialog names such
files so you can adjust them by hand. **Rename only** leaves every reference
alone.

Under **Tools** the step pane lists every TestBench tool, with the TestBench
permission its read needs, and every MCP server configured in `config.toml`,
with the server tools it allows. A switched-on tool makes the step a
[tool loop](../configuration.md#tools-and-mcp-servers): the model reads more
context itself before it answers, with the rights of the user who starts the
agent. The pane then marks the step **tool loop**, and the tree shows a wrench
with the number of tools next to it. The step gets exactly the tools switched
on; nothing has to be allowed in `config.toml` as well. A name the service does
not know, e.g. a server removed from `config.toml`, is listed too, so it can be
switched off: the service would refuse the agent definition. A step's tools
stay with it when the step is renamed or moved; removing the step removes them.

![The tools of a step](images/prompt-step-tools.png)

Each step has a **+ message** button for its messages. They open in the editor
like any message and can be edited, moved, removed or moved into a template
file the same way. Completion offers `steps` and the names of the earlier steps
only. A step that reads its own output, a later step or one the variant does not
have is marked red in the tree, its pane says why, and **Save** stays disabled
until it is fixed. That also catches a reference that a move or a rename broke.

**Render** renders one step at a time: pick it in the **Step** field beside
the output. Opened from a step message, Render starts on that message's step.
The outputs of the earlier steps are not known without a model, so the preview
shows a placeholder such as `[output of step grouping]` in their place.

![A step rendered with the placeholder for the grouping step's output](images/prompt-step-render.png)

### Completion

A message body is edited in a Jinja-aware code editor. Inside `{{ … }}` and
`{% … %}` it suggests what the template can use: the roots `agent` and `vars`
(and `steps` in a later step of a chain), then their fields as you type the dot, and the Jinja keywords (`if`, `for`,
`endif`, …). The suggestions come from the same agent context and variable
declarations the preview renders with, so a name the editor offers is one the
preview can resolve. Clicking an entry in the sidebar inserts it at the cursor.

<video
  src={require('./images/prompt-autocomplete.webm').default}
  controls
  muted
  loop
  playsInline
  width="100%"
/>

![Completion of the agent context after typing agent.](images/prompt-autocomplete.png)

### Syntax check

The open message is checked as you type: half a second after you stop typing,
the server parses it and marks the first error in the editor, in the sidebar and
in a strip above the editor. While a message has an error, **Save** is refused.

The **Lint** button checks every message of the selected variant at once and
reports the line of the first error in each. Both checks only parse the
template; they are available to any signed-in session.

![A syntax error found by the live check](images/prompt-lint-error.png)

### Render

**Render** (▶ at the top right of the editor) evaluates the variant's messages
against its variables and a sample of the agent's own context, and shows them as
Markdown or plain text. The variables and the context can be changed in the
render pane and rendered again. Render is **Administrator-only** — unlike lint,
it executes the template text, so a non-admin session sees lint errors but no
Render button. Preview always runs inside a sandboxed Jinja environment,
whatever the template does.

![The rendered preview of a variant](images/prompt-render.png)

The **context** pane that Render fills in is built server-side from the real
Jinja syntax tree of the variant's messages, not guessed in the browser, so
it always agrees with what a render will actually look up.

### Test run

The **Test run** panel below the editor sends the variant you are editing —
including changes you have not saved — to a real model and shows the answer,
the latency, the token usage the provider reports, the resolved route
(provider and model) and whether the global or a project's API key was used.

- **Model** offers the models the service knows, plus **Other model…** for an
  ID that is not in the list. Missing models are added on the
  [LLM provider](llm-provider.md#models) screen.
- **Project** runs with that project's LLM settings and API key instead of the
  global ones.

It renders with the same sample context as Render, not with data from TestBench,
so the answer shows how the model reacts to the prompt, not what it would say
about a real test case.

![The result of a test run](images/prompt-test-run.png)

A test run is the one console action that costs money, so it only starts when
you click it. It is Administrator-only, one run per session at a time, and stops
after 60 seconds. Variants with `steps` cannot be test-run yet.

The divider above the panel can be dragged to give the editor or the panel more
room.

## Saving

Saving writes `agent.yaml` and, for any message stored in an external file
(`source: "file"`), that file — each replaced in place, with the previous
contents kept as `<file>.bak` next to it. A file whose contents the save would
not change is left alone rather than rewritten.

Before you save, **Save** first asks the server what the save would do and
shows the answer: the files it would create, the files it would update, and
the files it would delete, each as its own group. The list is computed by the
server against the files as they are on disk at that moment, not guessed in
the browser, so it is the same work the save itself will do. A save the server
would refuse is refused in that dialog, with the reason, before anything is
written.

![The confirmation before saving a prompt](images/prompt-save-dialog.png)

A message whose template file could **not** be read when the prompt was
loaded — it is missing, or it is not valid UTF-8 (an old latin-1 file, say) —
is shown with its reference and an empty body, so you can see which reference
is broken. Saving is then refused, naming that file: the editor is holding a
placeholder, not the file's text, and writing it back would leave the real
file empty. Repair the file on disk first, then reload the prompt.

:::caution
Saving a prompt rewrites the whole `agent.yaml` file and does **not**
preserve comments you added by hand. The prompt editor serializes with
`PyYAML` rather than a comment-preserving library, unlike the configuration
editor. Key order and non-ASCII text (German prompt text, for instance) are
kept, multi-line message text is written back as a literal block scalar, and
the `# yaml-language-server: $schema=` header is re-emitted — but a comment
is not data PyYAML round-trips, so it does not survive the first save from
the console. Keep prompt notes somewhere other than the YAML file if you rely
on them.
:::

:::note
Renaming or removing a variant that a project still points at by name is
refused. The response names the project holding the reference — not a specific
agent, since you are already editing this prompt's own agent. Repoint the
project's `variant` in `config.toml` to a variant that will still exist, apply that change, and only then rename or remove the old one — a
variant name is a free string elsewhere in the configuration, so nothing else
catches this at save time.
:::

### Moving a message between the YAML and its own file

Every message carries a source toggle: its text can live **inline** in
`agent.yaml`, or in its own `.jinja` file beside it. Switching either way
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

Switching a message back to inline puts its text into `agent.yaml` and leaves
the file as a deletion candidate, below.

### Deleting a template that nothing references any more

When a save leaves a template file that no prompt references, the save deletes
it and keeps its previous contents as `<file>.bak` next to where it was — the
same single undo step `config.toml.bak` and `agent.yaml.bak` are, overwritten
by the next save rather than kept as history.

A file is only deleted when all three of these hold:

- the prompt referenced it on disk **before** this save — the server re-reads
  the file to decide this, so the browser cannot nominate a file for deletion;
- the document you are saving no longer references it;
- no other `agent.yaml` anywhere under `prompts_dir` references it.

The last condition means a template shared by two prompts survives when one of
them stops using it.

:::caution
If **any** `agent.yaml` under `prompts_dir` fails to parse, the save writes
normally but deletes **nothing at all**, and the dialog names the file that
blocked it. A prompt that cannot be parsed cannot be asked which templates it
uses, and treating it as using none would delete files that are still in
service. Repair that file and save again if you want the cleanup.
:::

Deletion only ever happens as a consequence of saving the prompt that used to
reference the file. A template orphaned by a hand edit, or left behind by a
save from an earlier release, is not swept up — there is no "clean up
`prompts_dir`" action.

## Giving a project its own copy of a prompt

On an [agent's screen](agents.md#project-scope), in a project scope, **Give this
project its own prompt** copies the agent definition the project currently
loads and points the project at the copy. It is Administrator-only.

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

![The dialog that gives a project its own prompt](images/fork-prompt-dialog.png)

The copy contains the prompt's `agent.yaml`, including its `endpoint_path` and
`class_path`, plus a copy of every template it references, each under its own file name, with the YAML's `file:` references
rewritten to point at the copies. The copied templates are copied byte for
byte, so a template that is not UTF-8, or has Windows line endings, arrives
intact.

The console then writes one key to `config.toml`:

```toml
[testbench-ai-service.projects."<project>".agents.<agent>]
agent_file = "<language>/<agent>__<project-slug>/agent.yaml"
```

with the language prefix included, so the value resolves the same way whether
or not the project later changes its own `language`. The previous
`config.toml` is kept as `config.toml.bak`, the result is validated before it
is written, and the service reloads in place — the fork needs no restart.

A fork may change its `endpoint_path` and `class_path` by editing its
`agent.yaml`. A different `class_path` runs that class for this project; a
different `endpoint_path` adds a route that only serves this project. Both take
effect after a restart.

The fork is refused while your browser holds unapplied configuration changes,
and the button says so. The fork writes `config.toml` itself, so allowing both
at once would leave your pending-changes count describing a file that has
since moved underneath it.

:::caution
A forked `agent.yaml` is written out fresh rather than copied byte for byte,
because every `file:` reference in it has to be rewritten. **Comments in the
prompt YAML do not survive the fork**, for the same reason they do not survive
an ordinary save. The copied `.jinja` templates are unaffected — those are
copied verbatim.
:::

A fork is never undone automatically. To go back to the shared prompt, clear
the project's **agent file** override on the agent screen like any other
configuration change; the forked files stay on disk for you to remove by hand
if you want them gone.

## Not available from the console

Repointing an agent at a renamed variant (still refused, see above), test runs
of a variant with `steps`, and editing `extra_models` per project (the console
edits the global catalogue only) are not available from the console.
