---
sidebar_position: 2
title: Test Case Set Reviewer
---

# Test Case Set Reviewer

AI-powered quality reviews of test case sets. The service analyzes test case structure, steps, parameters, and naming against best practices (ISTQB, ISO 29119) and writes the review notes back into the TestBench review comment section.

**Endpoint:** `POST /test-case-set-reviews`

:::warning
This agent requires **TestBench 4.1 or newer**. Against an older TestBench server the precheck fails immediately with a `409 Conflict` and an unsupported-version message.
:::

## At a glance

|                     |                                                                                              |
| ------------------- | -------------------------------------------------------------------------------------------- |
| **Start it on**     | A test case set, a test theme, or the root of the test theme tree, in a TOV or in a cycle      |
| **It processes**    | Every test case set below that element that passes the TestBench filter and the precheck      |
| **It reads**        | Name, description, test steps (with flow/check type and parameters) and parameter combinations |
| **It writes**       | A time-stamped **AI Review** block at the top of each set's **review comment**                 |
| **It does not**     | Change the test steps, the name, the description or the test cases                            |
| **Roles**           | Test Manager or Test Designer                                                                 |

## Using it in TestBench

### Before you start

- The agent's **plugin is enabled** for you: every agent has its own plugin
  in TestBench. In **Report and Report Management**, select **Used by me**
  for it (see [TestBench Integration](../testbench-integration.md#enable-plugins-for-your-user)).
  If the plugin is not listed, ask your TestBench administrator.
- The test case sets have **test steps**. A set without steps can still be
  reviewed, but the review will only say that steps are missing.
- Nobody else has the **specification** of the sets locked, and nobody else is
  entered as **responsible**. Such sets are skipped (see
  [Troubleshooting](#troubleshooting)). If you are the responsible person, the
  set is processed.
- Optional: a **glossary** of the keyword terms your project uses. With one,
  the review also flags step names that use a synonym instead of the agreed
  term.

### Starting a review

1. In the test theme tree, select what you want reviewed: one test case set,
   a test theme (all sets below it), or the root (all sets of the TOV or
   cycle). Narrow it with the tree's filters if you only want some of them.
2. Start the agent's own plugin,
   **Test Case Set Reviewer** (German: *Testfallsatz-Reviewer*).
   Right-click the element, select **Export** and the plugin, or click its
   button in **Plugin Quick Access**.
   See [Starting an agent from TestBench](index.md#starting-an-agent-from-testbench).
3. Choose the **Variant**:
   - **Full Review** (*Umfassende Prüfung*) — checks name, description, step form, validation steps
     and consistency between them. Use it for a real review.
   - **Quick Review** (*Kompakte Prüfung*) — at most four findings on missing validation steps,
     generic names and wrong step form. Use it to screen many sets quickly.
4. Optional: open **Prompt Variables** (*Prompt-Variablen*) and paste the
   **Glossary** (*Glossar*), one term per line, for example
   `ABS = Anti-lock Braking System`.
5. Click **Start** (*Starten*). If some sets cannot be processed, TestBench
   lists them with the reason; the others are reviewed. If none can be
   processed, the precheck fails and nothing is changed:

   ![A failed precheck: the specification of the selected test case set is locked](images/tb-precheck-error.png)

6. When the job has succeeded, reload the test case sets and open the
   **review comment** of their specification.

![The job page of a review: one test case set loaded, one AI request, the review written back](images/reviewer-job.png)

The job page shows one line per test case set in the *AI requests* step and,
in the last step, which review comments were written and whether the lock was
released.

### The result

The review is put **above** the existing review comment, so earlier reviews
and your own notes stay below it:

```text
AI Review - 2026-12-02 09:12:27
The test case set misses a validation of the login result.
- No step of type check verifies that the dashboard is shown after "Submit Login Form".
- Step "User enters password" is not in imperative form; use "Enter Password".
──────────────────────────
AI-generated responses may be inaccurate.

<previous review comment>
```

A set without findings gets `Review successful! No findings.` The review lists
problems only; it does not rewrite steps or suggest new ones.

While the review runs, the review comment shows *"… AI review started …"*. If
the run fails for a set, its review comment becomes *"AI Review failed"* with
the previous comment below it, and nothing else of the set changes.

### Running it again

Each run adds a new block on top. Delete old blocks from the review comment
yourself if you no longer need them.

### Troubleshooting

| What you see                                                                 | Why                                                                                           | What to do                                                                       |
| ---------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------- |
| *The specification is currently locked (UID: …)*                             | Another user has the specification of this set locked.                                         | Ask them to release the lock, then start again.                                  |
| *The AI agent cannot process the test case set because '…' is entered as the responsible person* | Someone else is the responsible person of the set's specification.      | Clear the responsible person, enter yourself, or let that person start the review. |
| *Missing test object version key …*                                          | The plugin was not started inside a test object version or cycle.                             | Select the element in a TOV or cycle and start again.                            |
| The precheck fails with an unsupported-version message                       | The TestBench server is older than 4.1.                                                       | Update TestBench.                                                                |
| *AI Review failed* in the review comment                                     | The model could not be reached or answered with an error.                                     | Open the job page: the *AI requests* step names the error. See also [LLM providers](../llm-providers/index.md). |
| A set is missing from the run                                                | It is hidden by a filter in the TestBench tree, or it was skipped by the precheck (see the warnings). | Clear the filter or fix the reason, then start the agent on that set.     |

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
| `ModifySpecifications` | Write the review result back to the specification. |
| `ModifySpecManagementInfo` | Update specification management metadata. |

The variant *Review with Context* reads with tools. Its reads of test themes and requirements need `ReadTestThemeDetails` and `ReadTovRequirements` as well. They are not checked at the start: without them, the review is made without that context. See [Tools and MCP servers](../configuration.md#tools-and-mcp-servers).

---

## How it works

1. The service checks the connected TestBench server version. **TestBench 4.1** is required; against an older server the precheck fails immediately.
2. The service retrieves all test case sets from the specified test-object-version (and optional cycle / subtree).
3. For each test case set, it applies the following precheck filters. A test case set is included only if **all** conditions are met:
   - The **specification tab** is not locked by another user.
   - No other user is entered as **responsible** for the specification. Test case sets without a responsible person, or with the triggering user as responsible, are processed.
4. Items that pass the precheck are processed concurrently in the background:
   - The current review comment is saved as a backup.
   - A "review started" marker is written to the review comment.
   - Test case data (steps, parameters, parameter combinations) is rendered into the prompt template.
   - The prompt is sent to the configured LLM.
   - The AI response is written to the review comment section.
   - If an error occurs, the previous review comment is restored.
   - The specification is unlocked afterwards — unless it was already locked before the run, in which case the lock is kept.

## Configuration

### Default configuration

The agent is on by default and needs no block in `config.toml`. Spelled out, the default is:

```toml
# config.toml
[testbench-ai-service.agents.test_case_set_reviewer]
enabled = true
agent_file = "test_case_set_reviewer/agent.yaml"
```

Its agent definition (`test_case_set_reviewer/agent.yaml`) sets `endpoint_path: "/test-case-set-reviews"` and `class_path: "testbench_ai_service.agents.test_case_set_reviewer.agent.TestCaseSetReviewer"`.

### Agent data

The following variables are generated by the agent and are accessible in prompt templates as `{{ agent.<key> }}`:

| Variable | Type | Description |
|------------|------|-------------|
| `agent.test_case_set` | String | Formatted string representation of the test case set (name, steps, parameters). |
| `agent.parameter_combinations` | String | Formatted parameter combination table. May be empty. |
| `agent.test_case_set_description` | String | The existing test case set description, if one is present (plain text, stripped of HTML). May be empty. |

### User-provided variables

The built-in prompt variants declare the following user-provided variable, accessible as `{{ vars.<key> }}`:

| Variable | Type | Description |
|----------|------|-------------|
| `vars.glossary` | String | Optional glossary of project-specific terms. When provided, test steps are checked against it. |

The value is entered per run in the TestBench plugin. To give it a default for every run (the plugin also prefills the field with it), set `default_value` in the variable's declaration in the agent definition (or in a project's fork of it):

```yaml
vars:
  glossary:
    name: "Glossary"
    value_type: "text"
    required: false
    default_value: "ABS = Anti-lock Braking System\nESC = Electronic Stability Control"
```

### Agent arguments

The reviewer accepts the RM service arguments of the [Test Idea Generator](generate-test-ideas.md#agent-arguments): `rm_service_url`, `rm_username`, `rm_password` and `rm_projects`. They are only used by the `read_requirement` tool of *Review with Context*, to give the model the text of a linked requirement. Without them, the tool returns the requirement's name, version and status from TestBench.

### Reading context with tools

*Review with Context* runs the full review as a tool loop. Its prompt has the model read the context first: the reviewed test case set, to learn its linked requirements, then each of those requirements, the test theme and the list of the theme's other test case sets, opening one of them only where its name suggests an overlap. Then it checks whether the steps cover the linked requirements and whether another test case set already checks the same. Its step names the four tools in the agent definition; nothing has to be switched on in `config.toml`. For requirement texts, give the reviewer the RM service args:

```toml
# config.toml
[testbench-ai-service.agents.test_case_set_reviewer.args]
rm_service_url = "https://rm.example.internal/api/"
rm_username = "rm-reader"
rm_password = "..."
```

A tool loop makes several model requests per test case set, so it costs more than *Full Review*; `max_requests` and `max_tool_calls` cap it.

### Project-specific override

```toml
# config.toml
[testbench-ai-service.projects."My Project".agents.test_case_set_reviewer]
variant = "Quick Review"

[testbench-ai-service.projects."Other Project".agents.test_case_set_reviewer]
enabled = false
```

## Prompt variants

The built-in agent definition (`test_case_set_reviewer/agent.yaml`) ships with the following variants:

| Variant | Model | Description |
|---------|-------|-------------|
| `Full Review` (default) | `gpt-5.5` | Comprehensive ISTQB/ISO 29119 quality review. Examines naming, description, step formulation, validation coverage, and consistency. Uses system+user message structure for best results with GPT chat models. |
| `Quick Review` | `gpt-5.5` | Lightweight structural review focused on missing validation steps, generic names, incorrect step form, and glossary mismatches. Fast and cost-efficient; suitable for high-volume batch processing. |
| `Review with Context` | `gpt-5.5` | The full review as a tool loop that reads linked requirements, the test theme and neighbouring test case sets from TestBench (see [Reading context with tools](#reading-context-with-tools)). |

All variants support the optional `glossary` user-provided variable. See [Prompts](../prompts.md) for details on how to customize or create your own variants.
