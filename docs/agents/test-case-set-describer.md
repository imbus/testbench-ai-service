---
sidebar_position: 3
title: Test Case Set Describer
---

# Test Case Set Describer

Automatic generation of descriptive summaries for test case sets. The service analyzes the test case structure, steps, and parameters and writes a concise description back into the TestBench specification.

**Endpoint:** `POST /test-case-set-descriptions`

:::warning
This agent requires **TestBench 4.1 or newer**. Against an older TestBench server the precheck fails immediately with a `409 Conflict` and an unsupported-version message.
:::

## At a glance

|                     |                                                                                              |
| ------------------- | -------------------------------------------------------------------------------------------- |
| **Start it on**     | A test case set, a test theme, or the root of the test theme tree, in a TOV or in a cycle      |
| **It processes**    | Every test case set below that element that passes the TestBench filter and the precheck      |
| **It reads**        | Name, test steps (with flow/check type and parameters) and parameter combinations             |
| **It writes**       | A time-stamped **AI Description** block at the end of each set's **description**              |
| **It does not**     | Replace or shorten the existing description, or change steps and test cases                   |
| **Roles**           | Test Manager or Test Designer                                                                 |

## Using it in TestBench

### Before you start

- The agent's **plugin is enabled** for you: every agent has its own plugin
  in TestBench. In **Report and Report Management**, select **Used by me**
  for it (see [TestBench Integration](../testbench-integration.md#enable-plugins-for-your-user)).
  If the plugin is not listed, ask your TestBench administrator.
- The test case sets have **test steps** and, ideally, **parameter
  combinations**: the description is derived only from them. The agent does
  not invent preconditions or expected results that the steps do not show.
- Nobody else has the **specification** of the sets locked, and nobody else is
  entered as **responsible**. Such sets are skipped.

### Generating descriptions

1. In the test theme tree, select one test case set, a test theme (all sets
   below it) or the root. Use the tree's filters to leave sets out.
2. Start the agent's own plugin,
   **Test Case Set Describer** (German: *Testfallsatz-Beschreiber*).
   Right-click the element, select **Export** and the plugin, or click its
   button in **Plugin Quick Access**.
   See [Starting an agent from TestBench](index.md#starting-an-agent-from-testbench).
3. Choose the **Variant**:
   - **Full Description** (*Vollständige Beschreibung*) — test objective, the key verifications, and one
     line per test case of the parameter combinations. Use it as the actual
     documentation of the set.
   - **Short Description** (*Kurzbeschreibung*) — a single sentence with the test objective. Use it
     when you only want a label for many sets.
4. Click **Start** (*Starten*). Sets that cannot be processed are listed with the reason;
   the others are described.
5. When the job has succeeded, reload the sets and open their
   **description**.

![The job page of a description run](images/describer-job.png)

### The result

The description is added **below** the existing description, which is kept
unchanged. With *Full Description*:

```text
<previous description>

AI Description - 2026-12-02 09:12:38
This test case set verifies that a registered user can log in with valid credentials.

Verifications:
- Verify Dashboard Displayed confirms the successful login.

Test cases:
- Login as user "alice" with timeout 30.
- Login as user "bob" with timeout 30.
──────────────────────────
AI-generated responses may be inaccurate.
```

While the agent runs, the description starts with *"… AI description
generation started …"*. If it fails for a set, the previous description is
restored and *"AI Description failed"* is added below it.

:::tip
Read the generated description before you rely on it and edit it like any other
text. The [Test Case Set Reviewer](test-case-set-reviewer.md) flags
descriptions that still look like unreviewed AI output.
:::

### Running it again

Each run adds another *AI Description* block. Remove the older block yourself
if you only want to keep the newest.

### Troubleshooting

| What you see                                                                 | Why                                                                           | What to do                                                                     |
| ---------------------------------------------------------------------------- | ----------------------------------------------------------------------------- | ------------------------------------------------------------------------------ |
| *The specification is currently locked (UID: …)*                             | Another user has the specification locked.                                    | Ask them to release the lock, then start again.                                |
| *… because '…' is entered as the responsible person*                         | Someone else is the responsible person of the specification.                  | Clear the responsible person, enter yourself, or let that person start it.     |
| *Missing test object version key …*                                          | The plugin was not started inside a test object version or cycle.             | Select the element in a TOV or cycle and start again.                          |
| *AI Description failed* in the description                                   | The model could not be reached or answered with an error.                     | Open the job page; the *AI requests* step names the error.                     |
| The description is very generic                                              | The set has few steps or no parameter combinations to describe.               | Add check steps and parameter combinations, or use *Short Description*.        |

## Authorization

The triggering user must hold at least one of the following **project roles**:

| Role | Description |
|------|-------------|
| `TestManager` | Full project management access. |
| `TestDesigner` | Specification authoring access. |

When authenticating with a **JWT token**, the token must also grant all of the following API token permissions:

| Permission | Description |
|------------|-------------|
| `ReadOwnUserDetails` | Read the authenticated user's details. |
| `ReadProjectDetails` | Read project metadata. |
| `ReadTovReport` | Read test-object-version reports. |
| `ReadCycleReport` | Read test cycle reports. |
| `ReadReportingJobDetails` | Read reporting job details. |
| `DownloadReportFile` | Download report files. |
| `ReadTestThemeTree` | Read the test theme tree. |
| `ReadTestCaseSetDetails` | Read test case set details. |
| `ModifySpecifications` | Write the generated description back to the specification. |
| `ModifySpecManagementInfo` | Update specification management metadata. |

---

## How it works

1. The service checks the connected TestBench server version. **TestBench 4.1** is required; against an older server the precheck fails immediately.
2. The service retrieves all test case sets from the specified test-object-version (and optional cycle / subtree).
3. For each test case set, it applies the following precheck filters. A test case set is included only if **all** conditions are met:
   - The **specification tab** is not locked by another user.
   - No other user is entered as **responsible** for the specification. Test case sets without a responsible person, or with the triggering user as responsible, are processed.
4. Items that pass the precheck are processed concurrently in the background:
   - The current description is saved as a backup.
   - A "generation started" marker is written.
   - Test case data (steps, parameters, parameter combinations) is rendered into the prompt template.
   - The prompt is sent to the configured LLM.
   - The AI-generated description is written to the description field of the test structure element specification.
   - If an error occurs, the previous description is restored.
   - The specification is unlocked afterwards — unless it was already locked before the run, in which case the lock is kept.

## Description with context

The variant *Description with Context* ("Beschreibung mit Kontext") writes the full description as a [tool loop](../configuration.md#tools-and-mcp-servers). Before it writes, the model reads from TestBench the test case set's linked requirements, its test theme and the other test case sets of the theme, so the description can say which requirements the test case set verifies and what it checks that its neighbours do not. It does not add steps the test case set does not have.

It makes several AI requests per test case set, so it costs more than *Full Description*. Its reads also need `ReadTestThemeDetails` and `ReadTovRequirements`; they are not checked at the start, and without them the description is written without that context.

The describer accepts the RM service arguments of the [Test Idea Generator](generate-test-ideas.md#agent-arguments) (`rm_service_url`, `rm_username`, `rm_password`, `rm_projects`). Only this variant uses them, to give the model the text of a linked requirement; without them it sees the requirement's name, version and status.

## Configuration

### Default configuration

The agent is on by default and needs no block in `config.toml`. Spelled out, the default is:

```toml
# config.toml
[testbench-ai-service.agents.test_case_set_describer]
enabled = true
agent_file = "test_case_set_describer/agent.yaml"
```

Its agent definition (`test_case_set_describer/agent.yaml`) sets `endpoint_path: "/test-case-set-descriptions"` and `class_path: "testbench_ai_service.agents.test_case_set_describer.agent.TestCaseSetDescriber"`.

### Agent data

The following variables are generated by the agent and are accessible in prompt templates as `{{ agent.<key> }}`:

| Variable | Type | Description |
|------------|------|-------------|
| `agent.test_case_set` | String | Formatted string representation of the test case set (name, steps, parameters). |
| `agent.parameter_combinations` | String | Formatted parameter combination table. May be empty. |

### Project-specific override

```toml
# config.toml
[testbench-ai-service.projects."My Project".agents.test_case_set_describer]
variant = "Short Description"

[testbench-ai-service.projects."Other Project".agents.test_case_set_describer]
enabled = false
```

## Prompt variants

The built-in agent definition (`test_case_set_describer/agent.yaml`) ships with the following variants:

| Variant | Model | Description |
|---------|-------|-------------|
| `Full Description` (default) | `gpt-5.5` | Generates a structured description with three sections: test objective, key verifications performed, and a summary of each concrete test case. Recommended for full documentation. |
| `Short Description` | `gpt-5.5` | Generates a single-sentence test objective only. Fast and cost-efficient; ideal when a brief label is needed. |

See [Prompts](../prompts.md) for details on how to customize or create your own variants.
