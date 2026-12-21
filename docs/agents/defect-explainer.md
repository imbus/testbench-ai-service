---
sidebar_position: 4
title: Defect Explainer
---
# Defect Explainer

AI-generated explanations for defects found during test execution. The service analyzes failed test cases and writes human-readable explanations back into the TestBench execution overview comments.

**Endpoint:** `POST /defect-explanations`

:::warning
This agent requires **TestBench 4.1 or newer**. Against an older TestBench server the precheck fails immediately with a `409 Conflict` and an unsupported-version message.
The Defect Explainer does not support XML-based test-object versions (TOVs).
:::

## At a glance

|                     |                                                                                                   |
| ------------------- | ------------------------------------------------------------------------------------------------- |
| **Start it on**     | A test case set, a test theme or the root **inside a test cycle**                                  |
| **It processes**    | Every test case set below that element whose execution is *Performed* with verdict *Fail* or *To Verify* |
| **It reads**        | The executed steps with their verdicts and parameters, and the failure message of each failed test case |
| **It writes**       | One **AI Explanation** per failed test case into the set's **execution comment**                    |
| **It does not**     | Change verdicts, execution status or the specification                                             |
| **Roles**           | Test Manager or Tester                                                                             |

## Using it in TestBench

### Before you start

- The agent's **plugin is enabled** for you: every agent has its own plugin
  in TestBench. In **Report and Report Management**, select **Used by me**
  for it (see [TestBench Integration](../testbench-integration.md#enable-plugins-for-your-user)).
  If the plugin is not listed, ask your TestBench administrator.
- The tests were **executed and their results imported** into the cycle,
  typically by testbench2robotframework (tb2rf). The agent reads the failure
  message from the execution comment tb2rf writes; comments from tb2rf 1.2 or
  newer let it place each explanation exactly next to its failure.
- The test object version uses the **JSON** exchange format, not XML.
- Nobody else has the **execution** of the sets locked.

### Explaining failures

1. Open the **test cycle** whose results you want explained and select a
   failed test case set, a test theme or the root. Starting the agent outside
   a cycle fails with *Missing cycle key*.
2. Start the agent's own plugin, **Defect Explainer** (German:
   *Fehler-Erklärer*). Right-click the element, select **Export** and the
   plugin, or click its button in **Plugin Quick Access**.
3. Leave the **Variant** at **Detailed Explanation** (*Detaillierte
   Erklärung*). Optional: under **Prompt Variables** switch on **Validate
   Output** (*Output Validierung*); the model then checks that its answer is
   exactly one plain sentence before returning it.
4. Click **Start** (*Starten*). Sets that passed, were not performed or are locked are
   listed as skipped; the failed ones are explained.
5. When the job has succeeded, reload the set and open its **execution
   comment** in the execution overview.

![The job page of a Defect Explainer run: one failed test case found, one AI request, the explanation imported into the cycle](images/defect-explainer-job.png)

### The result

Each failed test case gets **one sentence** in business language, directly
below its failure message in the execution comment:

```text
iTB-TC-30-PC-93   FAIL   Expected 'Dashboard' but was 'Login'
                         AI Explanation:
                         The user could not log in with the password `secret`, so the dashboard was never shown.
──────────────────────────
AI-generated responses may be inaccurate.
```

If the agent cannot find the failure message of a test case in the comment
(for example a comment written by hand or by an old tb2rf), it collects those
explanations in one *AI Explanation* block at the end of the comment, each
headed by the test case ID.

The explanations are written by importing the changed execution results into
the cycle. If the AI request for a set fails, its comment gets an *AI
Explanation failed* notice instead, and the failure messages stay as they were.

### Running it again

A second run on the same failures **replaces** the earlier explanation of each
failure instead of adding another one. Run it again after a re-execution to
explain the new failures.

### Troubleshooting

| What you see                                                                   | Why                                                                                   | What to do                                                                      |
| ------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------- |
| *Missing cycle key. Please select a cycle to continue.*                        | The plugin was started in the test object version, not in a cycle.                    | Open the cycle and start the plugin there.                                      |
| *The AI agent does not support XML-based test object versions …*              | The TOV (or the project default) uses the XML exchange format.                        | Use a JSON-based TOV.                                                           |
| *The execution verdict must be 'To Verify' or 'Fail'*                          | The set passed or has no verdict; there is nothing to explain.                        | Nothing to do — only failed sets are explained.                                 |
| *The execution status must be 'Performed'*                                     | The set has not been executed yet.                                                    | Import the execution results first.                                             |
| *The test case set has no execution data*                                      | No results were imported for this set in this cycle.                                  | Import the execution results first.                                             |
| *The execution is currently locked*                                            | Another user has the execution of this set locked.                                    | Ask them to release the lock.                                                   |
| The explanation is at the end of the comment instead of next to the failure    | The failure message could not be matched in the comment (no tb2rf comment, or tb2rf older than 1.2). | Re-import with a current tb2rf, then run the agent again.              |

## Authorization

The triggering user must hold at least one of the following **project roles**:

| Role            | Description                     |
| --------------- | ------------------------------- |
| `TestManager` | Full project management access. |
| `Tester`      | Execution access.               |

When authenticating with a **JWT token**, the token must also grant all of the following API token permissions:

| Permission                           | Description                                                     |
| ------------------------------------ | --------------------------------------------------------------- |
| `ReadOwnUserDetails`               | Read the authenticated user's details.                          |
| `ReadProjectDetails`               | Read project metadata.                                          |
| `ReadTovReport`                    | Read test-object-version reports.                               |
| `ReadCycleReport`                  | Read test cycle reports.                                        |
| `ReadReportingJobDetails`          | Read reporting job details.                                     |
| `DownloadReportFile`               | Download report files.                                          |
| `ReadTestThemeTree`                | Read the test theme tree.                                       |
| `ReadTestCaseSetDetails`           | Read test case set details.                                     |
| `ImportExecutionResults`           | Import execution results (required to write back explanations). |
| `ReadExecutionImportingJobDetails` | Read execution import job status.                               |

---

## How it works

1. The service checks the connected TestBench server version. **TestBench 4.1** is required; against an older server the precheck fails immediately.
2. The service checks that the test-object-version is **JSON-based** — either set directly on the TOV or inherited from the project's default exchange format. XML-based TOVs fail the precheck immediately.
3. The service retrieves all test case sets from the specified test-object-version and **cycle** (a `cycle_key` is required).
4. For each test case set, it applies the following precheck filters. A test case set is included only if **all** conditions are met:
   - Execution data exists.
   - The execution **verdict** is `ToVerify` or `Fail`.
   - The execution **activity status** is `Performed`.
   - The **execution tab** is not locked by another user.
5. Items that pass the precheck are processed concurrently in the background:
   - Failed test cases are extracted from the execution comments.
   - For each failed test case, the test data and error message are rendered into the prompt template.
   - Each prompt is sent to the configured LLM.
   - All AI-generated explanations are aggregated and written to the comment section of the execution overview.

:::note
Unlike the other Agents, defect explanations require a `cycle_key` in the request. If `cycle_key` is not provided, the precheck fails with a `409 Conflict` response.
:::

## Explanation with context

The variant *Explanation with Context* ("Erklärung mit Kontext") explains each failed test case as a [tool loop](../configuration.md#tools-and-mcp-servers). Before it explains, the model reads from TestBench:

- with `read_execution_results`, how every test case of the test case set was executed in this cycle: verdict, defects and execution comment, the failed one marked;
- the test case set's specification and test cases, and the linked requirement the failed step concerns;
- if useful, the test theme.

That tells a failure of the system under test from a problem of the test: one test case failing where the others pass with other parameter values points to those values; all failing in the same step points to that step. The answer stays one sentence, as for *Detailed Explanation*.

It makes several AI requests per failed test case, so it costs more. Its reads also need `ReadTestThemeDetails` and `ReadTovRequirements`; they are not checked at the start, and without them the explanation is made without that context.

The defect explainer accepts the RM service arguments of the [Test Idea Generator](generate-test-ideas.md#agent-arguments) (`rm_service_url`, `rm_username`, `rm_password`, `rm_projects`); only this variant uses them, for the text of a linked requirement.

## Configuration

### Default configuration

The agent is on by default and needs no block in `config.toml`. Spelled out, the default is:

```toml
# config.toml
[testbench-ai-service.agents.defect_explainer]
enabled = true
agent_file = "defect_explainer/agent.yaml"
```

Its agent definition (`defect_explainer/agent.yaml`) sets `endpoint_path: "/defect-explanations"` and `class_path: "testbench_ai_service.agents.defect_explainer.agent.DefectExplainer"`.

### Agent data

The following variables are generated by the agent and are accessible in prompt templates as `{{ agent.<key> }}`:

| Variable                   | Type   | Description                                                                                                                                                                                                      |
| -------------------------- | ------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `agent.failed_test_case` | String | Execution trace of the failed test case: set name, each step with its execution verdict (`►[Pass]`/`▼[Fail]`), and parameters. Children of compound steps are only included when the compound step failed. |
| `agent.error_message`    | String | The error message extracted from the failed test case.                                                                                                                                                           |

### User-provided variables

The built-in prompt variants declare the following user-provided variable, accessible as `{{ vars.<key> }}`:

| Variable                 | Type    | Description                                                                                                                                    |
| ------------------------ | ------- | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| `vars.validate_output` | Boolean | When enabled, the model first outputs a management summary and then validates that the output contains only the summary. Defaults to disabled. |

To change the default for every run (the TestBench plugin also prefills the field with it), set `default_value` in the variable's declaration in the agent definition.

### Project-specific override

```toml
# config.toml
# Switch the agent off for one project ...
[testbench-ai-service.projects."My Project".agents.defect_explainer]
enabled = false

# ... or give another project a fork of the agent definition,
# in which validate_output has default_value: true
[testbench-ai-service.projects."Other Project".agents.defect_explainer]
agent_file = "en/defect_explainer__other-project/agent.yaml"
```

## Prompt variants

The built-in agent definition (`defect_explainer/agent.yaml`) ships with the following variant:

| Variant                            | Model       | Description                                                                                                                                                                                       |
| ---------------------------------- | ----------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Detailed Explanation` (default) | `gpt-5.5` | Structured failure analysis with a focused step-by-step examination. Produces a business-readable one-sentence summary. Uses system+user message structure for best results with GPT chat models. |

The variant supports the optional `validate_output` user-provided variable. See [Prompts](../prompts.md) for details on how to customize or create your own variants.
