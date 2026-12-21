---
sidebar_position: 5
title: Test Idea Generator
---

# Test Idea Generator

AI-generated test ideas for requirements. The agent is triggered on a test theme. It loads the requirements assigned below that theme and looks at the tests that already exist there. It then writes a structured set of test ideas into the theme's description: test cases, grouped into subthemes where that helps. From TestBench 5.0, every idea also becomes a test case set below the theme.

**Endpoint:** configurable. The examples on this page use `POST /generate-test-ideas`.

:::info
This agent is **not registered by default**. You have to add it to `config.toml` yourself. See [Configuration](#configuration).
:::

## At a glance

|                     |                                                                                                       |
| ------------------- | ----------------------------------------------------------------------------------------------------- |
| **Start it on**     | Exactly one **test theme**, in a TOV or in a cycle                                                      |
| **It processes**    | All requirements assigned below that theme, at most `max_requirements`                                  |
| **It reads**        | The requirements (with their full text if an RM service is configured) and the tests that already exist below the theme |
| **It writes**       | From TestBench 5.0: one new **test case set per idea** below the theme. Before 5.0: an **AI Test Ideas** block in the theme's **description** |
| **It does not**     | Link requirements, create test steps, create subthemes, or change existing test case sets               |
| **Roles**           | Test Manager or Test Designer                                                                           |

## Using it in TestBench

### Before you start

- You work with **TestBench 5.0 or later**. The agent's plugin is available
  from TestBench 5.0 on.
- The agent's **plugin is enabled** for you: every agent has its own plugin
  in TestBench. In **Report and Report Management**, select **Used by me**
  for it (see [TestBench Integration](../testbench-integration.md#enable-plugins-for-your-user)).
  If the plugin is not listed, ask your TestBench administrator.
- **Requirements are assigned** below the test theme — to the theme itself or
  to test case sets below it. Without assigned requirements the precheck stops
  with *No requirements are assigned below test theme …*.
- For good ideas the model needs the **requirement text**. TestBench only
  carries ID, title and version; the description comes from the RM service.
  Ask your administrator whether `rm_service_url` is configured (see
  [Agent arguments](#agent-arguments)). Without it, the ideas are based on the
  titles alone.
- Nobody else has the theme **locked**, and nobody else is entered as
  **responsible** for the theme's specification.
- The theme should not be too large: one run hands all its requirements to the
  model at once, and a theme with more than `max_requirements` requirements is
  refused. Start the agent on a subtheme instead.

### Generating test ideas

1. In the test theme tree, select the **test theme** whose requirements you
   want tests for. A test case set or the root is refused with *Trigger the
   test idea generator on a test theme …*.
2. Start the agent's own plugin,
   **Requirement Test Ideas** (German: *Testideen zu Anforderung*). It is
   available from TestBench 5.0 on.
   Right-click the element, select **Export** and the plugin, or click its
   button in **Plugin Quick Access**.
   See [Starting an agent from TestBench](index.md#starting-an-agent-from-testbench).
3. Leave the **Variant** at **Test Ideas** (*Testideen*). Under **Prompt
   Variables** (*Prompt-Variablen*), the **Test case description template**
   (*Vorlage für die Testfallbeschreibung*) is prefilled with the default
   template: a sentence on the test objective, then *Preconditions*, *Steps*,
   *Checks* and, only where the same behaviour is checked with several values,
   *Test Cases* with parameter values:

   ```text
   It should be tested that [what the test case checks and why it matters, in one or two sentences].

   Preconditions
   - [state the system, its configuration and its data must be in before the test]

   Steps
   1. [high-level test step]
   2. [high-level test step]

   Checks
   - Check that [observable result the requirement demands]

   [optional: further Steps and Checks, one pair per stage of the test]

   Test Cases [optional: only if the test case runs with several parameter values]
   1. <parameter>: [value] <parameter>: [value]
   2. <parameter>: [value] <parameter>: [value]
   ```

   Text in square brackets is a hint the model replaces by content. Names in
   angle brackets are **parameters**: they stay in the steps and checks as they
   are (for example `<language>`), and the *Test Cases* section lists one line
   per combination of values. Edit the template to change the sections; an
   emptied field gives the same structure as the default. The German agent
   definition uses German labels (*Vorbedingungen*, *Schritte*, *Prüfungen*,
   *Testfälle*). Click **Start** (*Starten*).
4. Wait for the job: it is the slowest of the built-in agents, typically
   between half a minute and a few minutes, depending on the number of
   requirements. While it runs, the theme's description shows *"generation
   started"* and the theme is locked for you.
5. When the job has succeeded, **reload the theme**. From TestBench 5.0 the new
   test case sets appear directly below it.

The steps of the job page follow the run:

- *Loading the requirements*: the requirements of the theme, listed when you
  open the log line.
- *Collecting the context*: the test themes and test case sets already below
  the theme.
- One step per prompt step: *Grouping the requirements*, then *Generating test
  ideas*. Open the line *Answer of the AI* to read the grouping; each test idea
  has its own line, with its description folding out.
- *Checking the test ideas*: how many ideas were kept after duplicates and the
  limit were removed.
- *Writing back to TestBench*: from TestBench 5.0 the test case sets are created
  here, one `POST …/testCaseSets` line per set; then the theme's description is
  written back.

A prompt step of your own variant appears as `AI step '<name>'`.

### The result

**TestBench 5.0 and later.** Every idea becomes a test case set below the
theme, named after the idea. Its description holds the idea:

```text
AI Test Idea - 2026-12-01 15:06:01
It should be tested that an order just below the minimum order value gets no discount.

Preconditions
- A customer account without special conditions

Steps
1. Put together an order just below the minimum order value.
2. Complete the order.

Checks
- Check that no discount is applied.
- Check that the invoice shows no discount line.
Covers: REQ-12
──────────────────────────
AI-generated responses may be inaccurate.
```

In TestBench (German client) the four sets created for the requirement of
*5 Neues Testthema* look like this; the selected set shows its idea in the
description:

![Four test case sets created below a test theme, with the description of the first one](images/tb-test-ideas-result.png)

The sets have **no test steps** and are **not linked** to the requirements yet:
the TestBench API cannot do either. Link the requirements named under
*Covers* and specify the steps yourself, or delete the sets you do not want.
The theme's own description is left exactly as it was.

**No new ideas.** If the model finds nothing left to test, or the
[guardrails](#guardrails) drop every idea it proposed, no test case set is
created. The theme's description then gets an *AI Test Ideas* block with
*No new test ideas were generated.* (German: *Es wurden keine neuen Testideen
erzeugt.*). The job still succeeds: all requirements may simply be covered.
The theme keeps at most one such block: the next run without new ideas
replaces it, and a run that creates test case sets removes it.

**Before TestBench 5.0**, or with `create_test_case_sets = false`, the ideas
are written as one text block into the theme's description instead, grouped
into proposed subthemes (see [Output](#output)). Create the test case sets from
it by hand.

### Running it again

You can run the agent on the same theme again, for example after new
requirements were assigned. The model sees the test case sets that exist below
the theme, including those created by the earlier run, and is told not to
repeat what they already cover. When the ideas are written as text (before
TestBench 5.0 or with `create_test_case_sets = false`), the earlier *AI Test
Ideas* blocks in the description count as existing ideas: the model reads them
apart from the rest of the description and is told not to repeat them, so the
new block only adds what they leave out. When test case sets are created,
earlier blocks are left out of what the model reads, so their ideas can still
become test case sets.

### Troubleshooting

| What you see                                                                | Why                                                                                  | What to do                                                                       |
| --------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------- |
| *Trigger the test idea generator on a test theme.* | It was started on a test case set, a requirement or the root.                        | Select a test theme.                                                             |
| *No requirements are assigned below test theme …*                           | Nothing to derive ideas from.                                                        | Assign requirements to the theme or its test case sets.                          |
| *Test theme … has N requirements, more than the M allowed.*                 | The theme is larger than `max_requirements`.                                         | Start it on a subtheme, or ask your administrator to raise the limit.            |
| *The AI agent is already running on this element. …*                       | A test idea run on this theme has not finished yet (started by you or someone else). | Wait until its job has finished, then start the agent again if you still need to. |
| *Test theme … is locked by another user.*                                   | Another user has the theme locked.                                                   | Ask them to release the lock.                                                    |
| *… because '…' is entered as the responsible person.*                       | Someone else is the responsible person of the theme's specification.                 | Clear the responsible person, enter yourself, or let that person start it.       |
| *… because someone else is entered as the responsible person.*              | Another user is the responsible person, but TestBench did not return their name.     | As above; look up the responsible person in TestBench.                           |
| The job failed with *… is locked by another user* or *… responsible person* | Someone took the theme after you started the agent: the run checks it again first.   | Nothing was written. Clarify with them, then start the agent again.              |
| The job failed with *Could not read test theme '…'.*                        | Reading the theme again at the start of the run failed, e.g. TestBench was unreachable or the theme was deleted. | Nothing was written. Check the theme in TestBench and the service log, then start the agent again. |
| *Test theme … has no specification to write the test ideas into.*          | TestBench returned no specification for the theme.                                  | Check the theme in TestBench; the agent needs its specification to write into.   |
| The ideas are in the description, not as test case sets, and the job shows a warning | The API token lacks `ModifyTestStructureElements`.                          | Ask your administrator to grant it (see [Authorization](#authorization)).        |
| The ideas are shallow or only paraphrase the titles                         | No RM service is configured, or it does not know the requirements.                   | Configure `rm_service_url` (see [Agent arguments](#agent-arguments)); the job log shows when a requirement fell back to its TOV data. |

## Authorization

The triggering user must hold at least one of the following **project roles**:

| Role             | Description                     |
| ---------------- | ------------------------------- |
| `TestManager`  | Full project management access. |
| `TestDesigner` | Test design access.             |

When authenticating with a **JWT token**, the token must also grant all of the following API token permissions:

| Permission                   | Description                                                    |
| ---------------------------- | -------------------------------------------------------------- |
| `ReadOwnUserDetails`       | Read the authenticated user's details.                         |
| `ReadProjectDetails`       | Read project metadata.                                         |
| `ReadTestThemeTree`        | Read the test theme tree.                                      |
| `ReadTovRequirements`      | Read the requirements assigned in the test object version.     |
| `ReadTestThemeDetails`     | Read the test theme's specification.                           |
| `ReadTestCaseSetDetails`   | Read test case set details.                                    |
| `ModifySpecifications`     | Modify specifications (required to write back the test ideas). |
| `ModifySpecManagementInfo` | Modify specification management info (locker, reviewer).       |

Triggered on a test cycle, the agent reads the cycle's requirements instead, which needs `ReadCycleRequirements`. That one is not checked up front: without it, TestBench's own `403` is returned.

To create the test case sets (TestBench 5.0 and later), the token also needs `ModifyTestStructureElements`. It is not checked up front either, because tokens of older TestBench versions cannot carry it. Without it, the ideas are only written into the theme's description and the job shows a warning.

---

## How it works

1. The request must contain a `tov_key` and a `root_uid`, and the `root_uid` must name a **test theme**. If a `cycle_key` is given, the requirements are loaded from that cycle instead of the TOV. The active TestBench UI `filtering` is applied too.
2. Before accepting the request, the service checks that no other test idea run on the same theme is still going: only one runs per theme at a time, because two runs would both see the theme without test case sets and both create their own. A second start is refused until the first job has ended, however it ends. The service then loads the test structure below the theme and checks it:
   - The theme has a specification to write into.
   - The theme is not locked by another user.
   - No other user is entered as **responsible** for the theme's specification. A theme without a responsible person, or with the triggering user as responsible, is processed.
   - At least one requirement is assigned below the theme, and no more than `max_requirements` (if set).
3. When the run starts in the background, the service reads the theme again and repeats the lock and responsibility checks from step 2: someone may have taken the theme since. If so, the job fails with the same message and nothing is written. If the theme cannot be read at all, the job fails with *Could not read test theme '…'.* and nothing is written either.
4. The theme is marked as in progress: its description is replaced by a *"generation started"* marker (the previous description is kept below it), and the triggering user is set as locker and reviewer.
5. The service collects the context for the prompt:
   - **Requirement details.** If an `rm_service_url` is configured, each requirement's description, status, priority, owner and documents are fetched from the RM service. Every baseline of the requirement's repository in the TOV is tried, and the first one that knows the requirement wins. TestBench lists a TOV's baselines only on its legacy API, which a JWT cannot use, so with a JWT (or if that lookup fails) the service searches the RM service's own baselines instead: those of the projects in `rm_projects`, in that order, or of every RM project if it is unset. Within a project the `CURRENT` baseline is tried first. The match is on the requirement's ID and version, so a baseline other than the one the TOV references may answer. If the RM service is not configured, cannot be reached, or does not know a requirement, that requirement falls back to its TOV data (without a description). This never makes the run fail.
   - **Existing tests.** The theme's own attributes (path, priority, tags, user-defined fields, description, review comment), the subthemes below it, and every test case set below it with a short description and the requirements it is linked to. A linked requirement of the theme is named by its identifier; links to requirements outside the theme are only counted. When the ideas will be written as text, also the *AI Test Ideas* blocks earlier runs wrote into the description.
6. The model is asked through the prompt's step chain (see [Steps](#steps)). The shipped prompt has two steps:
   - **Grouping.** The model reads all requirements of the theme and answers in plain text which of them have to be looked at together.
   - **Ideas.** The model reads the requirements, the existing tests and the grouping, and answers the test ideas for all requirements at once. This answer is JSON, which is validated against a schema. If it is invalid, the model is asked once more to repair it.
7. The ideas are normalised deterministically (see [Guardrails](#guardrails)). Nothing is written to TestBench before the last step has answered.
8. **TestBench 5.0 and later** (unless `create_test_case_sets = false`): one test case set is created per idea, directly below the triggered theme, in the order of the ideas. See [Test case sets](#test-case-sets).
9. The ideas are rendered as plain text and written into the theme's description below the previous description. If test case sets were created in step 8, nothing is added to the theme: its description is set back to exactly what it was before the run. The theme's lock is restored: a theme the triggering user had locked stays locked for them, any other theme is unlocked.
10. If anything fails after step 4, the test case sets created so far are deleted again, the previous description is restored with a *"generation failed"* notice and the theme's lock is restored as in step 9. The next run that ends well removes this notice again.

:::note
If a check from step 1 or 2 fails, the endpoint answers `409 Conflict` and the reason is shown to the user; nothing is written to TestBench. Otherwise it answers `202 Accepted` and the rest runs in the background.
:::

### Steps

The steps are defined by the prompt, not by the agent: you can change, add, remove or reorder them in the agent definition (`agent.yaml`) or in the web console (see [Multi-step variants](../prompts.md#multi-step-variants)). Every step sees the same `{{ agent.requirements }}` and `{{ agent.existing_tests }}`, and the ideas step reads the grouping as `{{ steps.grouping }}` (`{{ steps.gruppierung }}` in the German prompt). Only the last step has to answer the ideas JSON.

If any step fails, the run fails as described in step 10. The job's progress shows the model request as one phase, and the job log lists each step's request.

### Guardrails

Whatever the model returns, the service enforces these rules before writing:

- `covered_requirements` keeps only requirements of the theme, without duplicates.
- Ideas without a title, and ideas that repeat an earlier title, are dropped.
- Subthemes with the same name are merged. At most `max_ideas_per_theme` ideas are kept (if set), counted in the order of the answer.
- A subtheme with fewer than two ideas is dissolved, and its ideas move directly under the theme.
- A subtheme name that already exists directly below the theme gets a numeric suffix, e.g. `Discount thresholds (2)`. Themes deeper down do not count: they sit under another parent.
- Subthemes are one level deep. Ideas directly under the theme come last.

### Output

If no test case sets were created (before TestBench 5.0, `create_test_case_sets = false`, or creation not permitted), the test ideas are appended to the theme's description as a block headed **AI Test Ideas - &lt;timestamp&gt;**, followed by an AI disclaimer. For example:

```text
Test ideas for:
REQ-12: Discount for large orders

1 Test theme: Discount thresholds

   1.1 Test case: No discount below the minimum order value
      Check that an order just below the minimum order value gets no discount ...
      Covers: REQ-12

   1.2 Test case: Discount applies exactly at the threshold
      ...

2 Test case: Discount is shown on the invoice
   ...
```

### Test case sets

From TestBench 5.0, the service also creates a test case set for every idea via `POST /api/2/projects/{projectKey}/tovs/{tovKey}/testCaseSets`:

- **Flat below the triggered theme.** TestBench's API cannot create test themes, so the subthemes the model proposes are not created. Because the theme's description then stays as it was, the proposed grouping is not kept.
- **Name:** the idea's title. Characters TestBench does not allow in names (`/ . , ' < ; > &`) are replaced by spaces, and the name is cut to 255 characters. If nothing is left of the title, the set is named *Test case &lt;n&gt;* (German: *Testfall &lt;n&gt;*), numbered by the idea's position. If a sibling already has the name, TestBench adds a numeric suffix.
- **Description:** the idea's description and the requirements it covers, headed **AI Test Idea - &lt;timestamp&gt;**, with the AI disclaimer (template `test_case_set.jinja`). The requirements are only named in the text: the API cannot link requirements to a test case set.

  The description is formatted from the layout of the model's text, without knowing the section labels, so it works for any test case description template:

  - a short line on its own after a blank line, with text right below it and no closing punctuation, is a **bold heading** (*Preconditions*, *Steps*, *Checks*, *Test Cases*);
  - lines starting with `-` become a **bulleted list**; an item indented deeper is nested below the item above it;
  - a name in angle brackets that gets values in a numbered line (`1. <browser>: Chrome`) is a **parameter**: every occurrence of it is shown **bold, italic and in a colour of its own**. Angle brackets that never get values, such as `https://<host>:<port>`, stay plain text;
  - every other line, numbered lines included, stays a line of its own.

  The template receives these as `blocks` (see `agents/generate_test_ideas/description.py`) and escapes every text.
- **All or nothing:** if creating a set or writing the theme's description fails, the sets created in this run are deleted again (`DELETE /api/2/projects/{projectKey}/testCaseSets/{testCaseSetKey}`). A set that cannot be deleted is logged and left in place.
- If TestBench answers the first creation with `403` (e.g. a token without `ModifyTestStructureElements`), no set is created, the ideas are written into the theme as text instead, and the job shows a warning.

On TestBench versions before 5.0, nothing changes: the ideas are only written into the theme's description.

When the agent runs again on the same theme, earlier test idea blocks are removed from the description before it goes into the prompt. This stops the model from reading its own earlier output as existing coverage.

---

## Test ideas with context

The variant *Test Ideas with Context* ("Testideen mit Kontext") runs the step that writes the test ideas as a [tool loop](../configuration.md#tools-and-mcp-servers). The prompt shows the existing test case sets below the theme only with their path and the first 300 characters of their description. In this variant the model lists them with `list_theme_test_case_sets` and reads one in full with `read_test_case_set` where it seems to cover an idea already, so it leaves that idea out or narrows it to what is not yet tested. The grouping step runs as before, and the requirements are still those assigned below the theme.

It makes more AI requests per theme, so it costs more than *Test Ideas*.

## Configuration

### Registering the agent

```toml
# config.toml
[testbench-ai-service.agents.generate_test_ideas]
enabled = true
agent_file = "generate_test_ideas/agent.yaml"

[testbench-ai-service.agents.generate_test_ideas.args]
max_requirements = 20
max_ideas_per_theme = 30
# create_test_case_sets = false
# rm_service_url = "https://rm.example.com"
# rm_username = "rm-user"
# rm_password = "rm-password"
# rm_projects = ["Dream Car", "Dream Car Legacy"]
```

The agent definition (`generate_test_ideas/agent.yaml`) sets `endpoint_path: "/generate-test-ideas"` and `class_path: "testbench_ai_service.agents.generate_test_ideas.agent.RequirementAgent"`.

The write-back templates (`started.jinja`, `template.jinja`, `failed.jinja`, `test_case_set.jinja`) are read from `templates/<language>/generate_test_ideas/`, whatever agent key you choose.

The agent's key is `generate_test_ideas`, the same name as its code, agent definition and template folders.

### Agent arguments

The agent accepts the following options in its `args` table. They are validated when the service starts.

| Option                  | Type    | Default  | Description                                                                                                  |
| ----------------------- | ------- | -------- | ------------------------------------------------------------------------------------------------------------ |
| `max_requirements`    | Integer | no limit | Skip themes with more requirements than this. Must be greater than 0.                                        |
| `max_ideas_per_theme` | Integer | no limit | Keep at most this many test ideas per theme. Must be greater than 0.                                         |
| `create_test_case_sets` | Boolean | `true` | From TestBench 5.0, also create a test case set below the theme for every idea. Ignored before 5.0. |
| `rm_service_url`      | String  | unset    | Base URL of the RM service to fetch requirement details from. If unset, only the TOV requirement data is used. |
| `rm_username`         | String  | unset    | User name for HTTP basic auth against the RM service. Required if `rm_service_url` is set.                   |
| `rm_password`         | String  | unset    | Password for HTTP basic auth against the RM service. Required if `rm_service_url` is set.                    |
| `rm_projects`         | List of strings | all projects | RM projects searched, in this order, when TestBench cannot name the TOV's baselines (e.g. with a JWT). Must not be empty. Unset means every project the RM service lists. |

For every requirement, the RM service is called with `POST {rm_service_url}projects/{project}/baselines/{baseline}/extended-requirement`. The request body is `{"id": ..., "version": ...}`. When the RM service's baselines are searched, they are listed once per run with `GET {rm_service_url}projects` (skipped if `rm_projects` is set) and `GET {rm_service_url}projects/{project}/baselines`.

### Agent data

The following variables are generated by the agent and are accessible in prompt templates as `{{ agent.<key> }}`. Every step of the prompt has both:

| Variable                 | Type            | Description                                                                                                                                                                                      |
| ------------------------ | --------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `agent.requirements`   | List of strings | One rendered block per requirement of the theme: identifier and title, attributes (version, status, priority, owner), full description, and the test case sets below the theme that are already linked to it. |
| `agent.existing_tests` | String          | The target theme: name, path, priority, tags, user-defined fields, current description (without earlier test ideas), review comment, and the subthemes and test case sets already below it, each set with its short description and linked requirements. |

### User-provided variables

The `Test Ideas` variant declares the following user-provided variable, accessible as `{{ vars.<key> }}` in its `test_ideas` step:

| Variable | Type | Description |
|----------|------|-------------|
| `vars.test_case_template` | Text | Template for the description of every generated test case: its sections, their labels and order. Defaults to the template shown under [Generating test ideas](#generating-test-ideas) (`default_value` in the agent definition). Text in `[square brackets]` is a hint the model replaces by content; `<angle brackets>` mark parameters, which stay in the text and get their values in the *Test Cases* section. An empty value falls back to the same sections. The model writes plain text; the test case set description formats it (see [Test case sets](#test-case-sets)). |

The plugin prefills the field with the default, and a run that does not send the variable uses it too. To change the default for every run, edit `default_value` in the variable's declaration in the agent definition, or in a project's fork of it:

```yaml
vars:
  test_case_template:
    name: "Test case description template"
    value_type: "text"
    required: false
    default_value: |-
      It should be tested that [what the test case checks and why].

      Preconditions
      - [state before the test]

      Steps
      1. [high-level test step]

      Checks
      - Check that [observable result]
```

Parameters are highlighted in the test case set description, but they are not created as TestBench parameters or test cases of the test case set.

### Project-specific override

The `args` of a project are merged over the global ones, key by key:

```toml
# config.toml
[testbench-ai-service.projects."My Project".agents.generate_test_ideas.args]
max_ideas_per_theme = 10
rm_service_url = "https://rm-other.example.com"
rm_username = "other-user"
rm_password = "other-password"
```

## Prompt variants

The built-in agent definition (`generate_test_ideas/agent.yaml`) ships with the following variant:

| Variant                  | Model       | Description                                                                                                                                                                                     |
| ------------------------ | ----------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Test Ideas` (default) | `gpt-5.5` | Derives test ideas from the requirements and the existing tests, structured like a TestBench test structure. Test cases are grouped under subthemes where they share a functional aspect. Has two steps, `grouping` (plain-text groups of related requirements) and `test_ideas` (the JSON answer), each with a system and a user message. |

You can change the steps freely, for example drop the grouping or add a review step before the ideas. Whatever the chain looks like, its **last** step must answer with JSON in the `{"groups": [{"theme_name": ..., "ideas": [{"title", "description", "covered_requirements"}]}]}` format. See [Prompts](../prompts.md) for details on how to customize or create your own variants.
