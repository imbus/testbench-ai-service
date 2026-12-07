---
sidebar_position: 1
title: Agents
---
# Agents

An **agent** is a self-contained AI-driven workflow that the service exposes as an HTTP endpoint. Each agent follows the same lifecycle:

1. **Trigger**: TestBench sends a POST request with project, test-object-version, and (optionally) cycle information.
2. **Precheck**: The service validates requirements (e.g., that test structure elements are not locked by another user) and collects the items to process.
3. **Background execution**: The API responds with `202 Accepted` immediately. In the background, prompt templates are rendered with test data, sent to the configured LLM, and the results are written back to TestBench.

---

:::warning
Execution-level agents, such as the Defect Explainer, do not support XML-based test-object versions (TOVs).
:::

---

## Which agent for which task

| You want to …                                              | Agent                                                    | Start it on                                     | Where the result lands                                  |
| ---------------------------------------------------------- | -------------------------------------------------------- | ----------------------------------------------- | ------------------------------------------------------- |
| check the quality of specified test case sets              | [Test Case Set Reviewer](test-case-set-reviewer.md)      | a test case set, a test theme or the whole tree | **Review comment** of each test case set's specification |
| get a description for test case sets that have none        | [Test Case Set Describer](test-case-set-describer.md)    | a test case set, a test theme or the whole tree | **Description** of each test case set's specification    |
| understand why tests failed in a cycle                     | [Defect Explainer](defect-explainer.md)                  | a test case set or test theme **in a test cycle** | **Execution comment** next to each failed test case     |
| derive new tests from the requirements of a test theme     | [Test Idea Generator](generate-test-ideas.md)            | exactly one **test theme**                      | New test case sets below the theme (TestBench 5.0+), otherwise the theme's description |

## Starting an agent from TestBench

Users never call the endpoints below themselves. The TestBench client starts an
agent from its **KI-Service** dialog (*AI Service*) and sends the request on
the user's behalf. One dialog serves every agent; you pick the agent in it. The
setup on the TestBench side is described in
[TestBench Integration](../testbench-integration.md#ai-service-plugins-in-testbench).

The screenshots below come from a German TestBench client. The labels are
**KI-Service** (AI Service), **Agent**, **Variante** (Variant),
**Beschreibung** (Description), **Prompt-Variablen** (Prompt Variables),
**Starten** (Start) and **Abbrechen** (Cancel).

### 1. Select the element

Select the element the agent should work on in the test theme tree. Where you
select it decides the scope:

- In the **Spezifikation** tab (specification) the agent works on the test
  object version. This is where the Reviewer, the Describer and the Test Idea
  Generator are started.
- In the **Durchführung** tab (execution) of a **test cycle** the agent also
  knows the cycle. The Defect Explainer only works here, because it reads
  execution results.
- Selecting a **test theme** or the **root** includes every test case set
  below it. The **filters** active in the TestBench tree are applied too, so
  a filtered-out test case set is not processed.

### 2. Open the KI-Service dialog

Click **KI-Service**. In the Spezifikation tab the button is in the
*Verwaltungsinformationen* (management information) area, next to *Test
simulieren*:

![The KI-Service button in the Spezifikation tab of a test theme](images/tb-ki-service-button-spec.png)

In the Durchführung tab it is below *Beginnen*, *Fortsetzen* and *Betrachte
Details*:

![The KI-Service button in the Durchführung tab of a test cycle](images/tb-ki-service-button-execution.png)

The button is the AI plugin in **Plugin Quick Access**. Without it, open the
same dialog via right-click on the element, **Export**, and the AI plugin.

### 3. Choose the agent and fill in the form

![The KI-Service dialog with the Test Case Set Reviewer, its Quick Review variant and the Glossary prompt variable](images/tb-ki-service-dialog.png)

- **Agent** lists the agents enabled for this project, named in the project's
  language: for example *Testfallsatz-Reviewer* for the Test Case Set
  Reviewer. Each agent page names its German label.
- **Variante** lists the variants of the agent's prompt, for example
  *Kompakte Prüfung* (*Quick Review*).
- **Beschreibung** folds open to what the agent and the variant do.
- **Prompt-Variablen** shows the variables the variant declares, such as the
  *Glossar* of the Reviewer. The arrow next to a field resets it to its
  default. The form is built from the agent's [agent definition](../prompts.md), so
  a variable a variant declares shows up here without a TestBench update.

### 4. Start

Click **Starten**. The service runs the *precheck* at once: it checks your
project role, the TestBench version, locks and the responsible person. If
nothing can be processed, an *Anfragefehler* (request error) names the reason
and nothing is changed in TestBench:

![A failed precheck: the specification of the test case set is locked](images/tb-precheck-error.png)

If the precheck passes, the run continues in the background and TestBench
confirms the start:

![The confirmation that an agent was started, with the button to open its job page](images/tb-agent-started.png)

### 5. Follow the run

**Job-Seite öffnen** (open job page) opens the [job page](#job-page-in-the-browser)
of the run in the browser, with every step and its log. The same job appears on
the [Jobs](../web-console/jobs.md) screen of the web console.

![The job page of a Test Case Set Reviewer run: precheck, loading the test case set, one AI request, writing the review back](images/reviewer-job.png)

### 6. See the result

Once the job has succeeded, **reload the element** in TestBench. Where the
result lands is listed in [Which agent for which task](#which-agent-for-which-task).

### Locks and markers

While the Reviewer, the Describer or the Test Idea Generator works on an
element, it **locks** the specification for the triggering user and writes a
marker such as *"AI review started …"* into the field it is going to fill. When
the run ends, the marker is replaced by the result, or by a *"failed"* notice
with the previous content restored, and the lock is released — unless you had
locked the element yourself before, then it stays locked for you. The Defect
Explainer writes no marker; it imports its explanations into the execution
results in one go at the end.

:::tip Running an agent again
Every agent can be run again on the same elements. The Reviewer and the
Describer add a new, time-stamped block and keep the earlier ones; the Defect
Explainer replaces its earlier explanation of the same failure; the Test Idea
Generator ignores its earlier ideas when reading the theme. See each agent's
page for the details.
:::

---

## Built-in Agents

| Agent key                                                | Description                                                                                                                                |
| -------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| [`test_case_set_reviewer`](test-case-set-reviewer.md)   | AI-powered quality reviews. Results are added to the review comment section of each test structure element specification.                  |
| [`test_case_set_describer`](test-case-set-describer.md) | Automatic generation of descriptive summaries. Results are assigned to the description field of each test structure element specification. |
| [`defect_explainer`](defect-explainer.md)               | AI-generated explanations for defects found during test execution. Results are added to the comment section of the execution overview.     |

Opt-in (not part of the default agents, enable it in the `config.toml`):

| Agent key                             | Description                                                                                                         |
| ------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| [`requirement`](generate-test-ideas.md) | AI-generated test ideas for the requirements assigned below a test theme. Results are added to the description of the test theme; from TestBench 5.0 every idea also becomes a test case set. |
| [`test_planner`](test-planner.md)     | Plans the most diverse test selection of a cycle via embeddings: sets the selected test cases to Planned and logs the result. |
| [`coverage_checker`](coverage-checker.md) | Checks whether the tests linked to a requirement prove all its aspects. Results are added to the review comment of every linked test case set. |
| [`link_finder`](link-finder.md) | Finds test case sets that test a requirement but are not linked to it. Every candidate gets a hint in its review comment; links are never set. |
| [`link_checker`](link-checker.md) | Checks whether a test case set tests the requirements linked to it. Findings and suggestions are written to the set's review comment; links are never changed. |

---

## Custom Agents

In addition to the built-in agents, the service supports custom agents. A custom agent is a Python class that extends the `Agent` base class. Its agent definition (`agent.yaml`) names the class (`class_path`) and the endpoint (`endpoint_path`), and an agent block in `config.toml` switches it on. It follows the same lifecycle and is exposed on the same generic endpoints as built-in agents.

See the [Custom Agent](custom-agent.md) guide for step-by-step instructions.

---

## Generic agent endpoints

In addition to the dedicated trigger endpoints, the service exposes a set of generic endpoints that work with any agent by key:

| Method   | Endpoint                        | Description                                                          |
| -------- | ------------------------------- | -------------------------------------------------------------------- |
| `GET`  | `/agents`                     | List all configured agents.                                          |
| `GET`  | `/agents/{agent_key}`         | Get details for a specific agent.                                    |
| `GET`  | `/agents/{agent_key}/prompt`  | Inspect the configured prompt and its variants.                      |
| `POST` | `/agents/{agent_key}/trigger` | Trigger any agent by key (same request body as dedicated endpoints). |

### Query parameters

The `GET` endpoints accept the following optional query parameters:

| Parameter       | Applies to           | Type                | Description                                                            |
| --------------- | -------------------- | ------------------- | ---------------------------------------------------------------------- |
| `keys`        | `GET /agents`      | String (repeatable) | Filter the list by one or more agent keys.                             |
| `project_key` | All`GET` endpoints | String              | Resolve the agent's effective configuration for the given project key. |
| `language`    | All`GET` endpoints | String              | Override language for prompt resolution (`en` or `de`).            |
| `enabled`     | `GET /agents`      | Boolean             | Filter by enabled status.                                              |

For example, to trigger the Test Case Set Reviewer via the generic endpoint:

```
POST /agents/test_case_set_reviewer/trigger
```

---

## Common request format

All agent trigger endpoints accept the same request body:

```json
{
  "project_key": "PRJ-123",
  "tov_key": "TOV-456",
  "cycle_key": "CYC-789",
  "root_uid": "UID-000",
  "root_key": "ROOT-001",
  "element_type": "TESTCASESET",
  "tree_type": "TESTTHEMES",
  "language": "en",
  "prompt_config": {
    "file": "custom_prompt/agent.yaml",
    "variant": "variant-name",
    "vars": {
      "glossary": "Domain: automotive\nABS = Anti-lock Braking System"
    }
  },
  "llm_config": {
    "provider": "openai",
    "model": "gpt-4.1"
  }
}
```

| Field             | Type   | Description                                                                                                                                                                                                               | Required |
| ----------------- | ------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------- |
| `project_key`   | String | TestBench project key.                                                                                                                                                                                                    | Yes      |
| `tov_key`       | String | Test-object-version key.                                                                                                                                                                                                  | Yes      |
| `cycle_key`     | String | Test cycle key (required for defect explanations).                                                                                                                                                                        | No       |
| `root_uid`      | String | Unique ID of the element in TestBench on which the agent was triggered. Limits processing to the subtree rooted at this element.                                                                                          | No       |
| `root_key`      | String | Key of the element in TestBench on which the agent was triggered. Alternative to`root_uid` for subtree scoping.                                                                                                         | No       |
| `element_type`  | String | Type of the element the agent was triggered on (e.g.`"TESTCASESET"`, `"TESTTHEME"`, `"ROOT"`). Provided by the TestBench plugin as part of the execution context.                                                   | No       |
| `tree_type`     | String | Tree the element belongs to in TestBench (e.g.`"TESTTHEMES"`, `"TESTELEMENTS"`, `"REQUIREMENTS"`). Provided by the TestBench plugin as part of the execution context.                                               | No       |
| `filtering`     | Object | Active UI filter state from TestBench at the time of triggering:`appliedFilters` (list of named filters), `excludedTestThemes` (UIDs of collapsed/excluded themes), and `labelFilter` (active label filter string). | No       |
| `language`      | String | Override language (`"en"` or `"de"`).                                                                                                                                                                                 | No       |
| `prompt_config` | Object | Override prompt configuration for this request.                                                                                                                                                                           | No       |
| `llm_config`    | Object | Override LLM configuration for this request.                                                                                                                                                                              | No       |

### Response

On success, `202 Accepted`:

```json
{
  "status": "accepted",
  "job_id": "7f3a9c1e5b2d4e8f9a0b1c2d3e4f5a6b",
  "warnings": ["Optional list of per-item warnings from the precheck"]
}
```

`job_id` identifies this run. Use it with [`GET /jobs/{job_id}`](#jobs) to follow the run and to fetch its report. It is also the `run_id` in the service log.

### Error responses

| Status  | Meaning                                                                                     |
| ------- | ------------------------------------------------------------------------------------------- |
| `401` | Missing or invalid authorization token.                                                     |
| `403` | Insufficient permissions or project role. See each agent's page for the exact requirements. |
| `404` | Agent not found, project not found, or agent is disabled for the project.                   |
| `409` | Precheck failed. No items passed validation.                                                |
| `422` | Invalid request body. The request failed schema validation.                                 |
| `502` | The service could not reach the TestBench REST API server.                                  |

---

## Jobs

Every accepted trigger starts a **job**. The `202` response carries its `job_id`; the TestBench plugin polls the job to show progress and, once it is done, the agent's report.

```
GET /jobs/{job_id}
```

The request needs the same `Authorization` header as the agent endpoints. Example response for a running job:

```json
{
  "job_id": "7f3a9c1e5b2d4e8f9a0b1c2d3e4f5a6b",
  "agent_key": "coverage_checker",
  "project_key": "PRJ-1",
  "project_name": "Dream Car",
  "root_key": "REQ-12",
  "root_uid": "iTB-RQ-1234",
  "item_ids": [],
  "status": "running",
  "progress": {"done": 3, "total": 7, "text": "Interpreting test case sets"},
  "error": null,
  "warnings": [],
  "report_type": null,
  "report": null,
  "steps": [
    {
      "name": "Prepare",
      "status": "succeeded",
      "started_at": "2026-10-22T09:14:03Z",
      "finished_at": "2026-10-22T09:14:04Z",
      "done": null,
      "total": null,
      "lines": [
        {"at": "2026-10-22T09:14:03Z", "level": "info", "message": "Agent started | agent='coverage_checker' | project='Dream Car'"}
      ],
      "dropped": 0
    },
    {
      "name": "Interpreting test case sets",
      "status": "running",
      "started_at": "2026-10-22T09:14:09Z",
      "finished_at": null,
      "done": 3,
      "total": 7,
      "lines": [],
      "dropped": 0
    }
  ],
  "created_at": "2026-10-22T09:14:03Z",
  "updated_at": "2026-10-22T09:14:21Z",
  "finished_at": null
}
```

| Field                              | Description                                                                                                  |
| ---------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| `root_key`, `root_uid`            | Key and unique ID of the element the agent was triggered on, as sent in the trigger. Either may be `null`.  |
| `status`                           | `running`, `succeeded` or `failed`. These are the only values.                                               |
| `progress`                         | `done` of `total` steps plus an optional `text`; `null` while the agent reports none.                        |
| `error`                            | Why the job `failed`, in the language of the run. `null` otherwise.                                          |
| `warnings`                         | Per-item warnings from the precheck.                                                                         |
| `report_type`, `report`            | Set once the agent has stored a report, otherwise `null`. See [Reports](#reports).                           |
| `steps`                            | The phases of the run in order, see [Steps](#steps). Only in `GET /jobs/{job_id}`, not in the job list.      |
| `created_at`, `updated_at`, `finished_at` | Timestamps. `finished_at` is `null` while the job runs.                                               |

Poll every 2 to 3 seconds until `status` is `succeeded` or `failed`.

| Status | Meaning                                                                                                |
| ------ | ------------------------------------------------------------------------------------------------------ |
| `404`  | No such job, or it belongs to another user. Both look the same, and administrators are no exception.     |
| `401`  | Missing or invalid authorization token.                                                                |
| `503`  | The job store could not be read. Try again later.                                                      |

### Steps

A job is divided into steps, like a CI run. Every job starts with **Prepare** and **Run agent**; after that, each new progress `text` of the agent starts a new step, so the steps are the agent's phases (for the coverage checker: splitting the requirement into aspects, interpreting test case sets, explaining gaps). A new step ends the previous one as `succeeded`.

| Field                        | Description                                                                                              |
| ---------------------------- | -------------------------------------------------------------------------------------------------------- |
| `name`                       | The step's name in the language of the run.                                                              |
| `status`                     | `running`, `succeeded` or `failed`. When the job ends, its running step ends with the job's status.      |
| `started_at`, `finished_at`  | Timestamps. `finished_at` is `null` while the step runs.                                                 |
| `done`, `total`              | The job's progress while the step ran; `null` for a step without progress.                               |
| `lines`                      | What the service logged during the step at level INFO or above, plus the job's warnings and errors. `level` is `info`, `warning` or `error`. Credentials are masked. |
| `dropped`                    | Log lines left out because the step already had 1000 lines.                                              |

Log lines reach the job about once a second while the step runs. A job from a version without steps has an empty `steps` list.

### Job page in the browser

A browser cannot send the `Authorization` header, so a plain link to `GET /jobs/{job_id}` fails with `401`. To show a job in the browser, the plugin first asks for a one-time ticket with the header:

```
POST /jobs/{job_id}/view-ticket?language=de
```

```json
{
  "view_path": "/jobs/7f3a9c1e5b2d4e8f9a0b1c2d3e4f5a6b/view",
  "view_token": "q2X…",
  "expires_in": 120
}
```

It then opens `<service URL>{view_path}?view_token={view_token}` in the browser. `language` (`de` or `en`) is optional and defaults to the service's `language`. Only the user who triggered the job gets a ticket; anyone else gets `404`, as for `GET /jobs/{job_id}`.

- The ticket works **once** and only within `expires_in` seconds (2 minutes). A ticket presented for another job is used up as well.
- Redeeming it opens a view session for this job and user, kept for 8 hours in an HttpOnly cookie that is only sent to the job's view path. The browser is then redirected to the same path without the ticket, so it does not stay in the address bar or the browser history.
- The page shows the job as the web console's job page does: status, the [steps](#steps) (each folds open to its log; the toggle is orange while the step runs, red when it failed and green when it succeeded; running and failed steps are open from the start; the logs can be searched), error, warnings and the report, the coverage checker's and link finder's reports in their own views and any other report [laid out from its shape](#reports-without-a-view). It updates itself every 3 seconds while the job runs.
- With the web console enabled, *Sign in* in the top bar signs in to the console and opens the same job there. A user already signed in to the console goes straight to it.
- The JWT never reaches the browser. Tickets and view sessions live in memory, so a service restart ends them; a new click in the plugin opens a new link.

An expired or reused link shows a page asking to open the job again from TestBench (`401`).

### Reports

`report_type` names the schema of `report`; the service stores the report as JSON and returns it unchanged. The plugin renders it; the [job page](#job-page-in-the-browser) shows it as the web console does.

| `report_type`      | `report`                                                                                                  |
| ------------------ | --------------------------------------------------------------------------------------------------------- |
| `coverage_checker` | The [Coverage Checker](coverage-checker.md#report)'s `CoverageResult`.                                    |
| `link_finder`      | The [Link Finder](link-finder.md#report)'s `LinkFinderResult`; not yet agreed on with the plugin.          |

:::caution
The report schemas are a contract with the plugin. A change to one, for example to `CoverageResult`, is a breaking change.
:::

Agents without a report type still have a job with status and progress, but `report_type` and `report` stay `null`.

#### Reports without a view

The web console and the job page have a view of their own for the report types above. Any other report, for example a [custom agent](custom-agent.md)'s, is laid out from the shape of its JSON; no schema is required:

| In the report                                   | Shown as                                                                                   |
| ----------------------------------------------- | ------------------------------------------------------------------------------------------ |
| Short string, number, boolean, `null`           | A line with the field name as label (`sets_screened` reads "Sets screened").              |
| List of short values                            | The same line, comma-separated.                                                            |
| String with a line break or over 120 characters | A block under the field name, rendered as Markdown. HTML is not rendered, it stays text.   |
| List of objects                                 | A table. A field is a column if it fits on one line in every row; the rest opens per row.  |
| Object                                          | A section under the field name, laid out the same way.                                     |

A switch shows the stored JSON instead. A report reads best with short values at the top level, lists of same-shaped objects for tabular results and Markdown for prose.

### Retention

Jobs are kept in the same SQLite file as the [token usage](../configuration.md#service-settings) (`usage_file`). At startup, jobs older than `[testbench-ai-service.jobs] retention_days` (default 90) are deleted, and jobs still `running` become `failed` with the error "Aborted by a service restart", since a restart ends their runs. The error is written in the service's default `language`, so a German service writes "Durch Neustart des Service abgebrochen". See [Configuration](../configuration.md#jobs).

---

## Authorization

All agent endpoints require an **`Authorization` header** containing either a JWT token or a session token. The token is validated by calling the TestBench REST API.

Allowed project roles and required API token permissions differ per agent. See each agent's page for details:

- [Test Case Set Reviewer](test-case-set-reviewer.md#authorization)
- [Test Case Set Describer](test-case-set-describer.md#authorization)
- [Defect Explainer](defect-explainer.md#authorization)
- [Test Idea Generator](generate-test-ideas.md#authorization)
- [Test Planner](test-planner.md#authorization)
- [Link Finder](link-finder.md#authorization)
- [Coverage Checker](coverage-checker.md#authorization)

The permissions an OpenAI API key needs per agent are listed in [OpenAI Setup](../llm-providers/openai-setup.md#restrict-the-keys-permissions).

For custom agents, implement your own permission and role checks inside `precheck()`. See [Custom Agent: 1. Implement the agent class](custom-agent.md#1-implement-the-agent-class) for details.

:::note
The API token permission check applies only to JWT tokens. Session tokens bypass it but still require the correct project role.
:::

---

## Configuring Agents

Each agent can be enabled/disabled, assigned a different prompt, or overridden per project in `config.toml`. See the [Configuration](../configuration.md#agent-settings) page for details.
