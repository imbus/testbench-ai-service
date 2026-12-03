---
sidebar_position: 5
title: Test Idea Generator
---

# Test Idea Generator

AI-generated test ideas for requirements. The agent is triggered on a test theme. It loads the requirements assigned below that theme and looks at the tests that already exist there. It then writes a structured set of test ideas into the theme's description: test cases, grouped into subthemes where that helps. From TestBench 5.0, every idea also becomes a test case set below the theme.

**Endpoint:** configurable. The examples on this page use `POST /requirement-test-ideas`.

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
- The theme should not be too large: one run asks the model once per group of
  related requirements, and a theme with more than `max_requirements`
  requirements is refused. Start the agent on a subtheme instead.

### Generating test ideas

1. In the test theme tree, select the **test theme** whose requirements you
   want tests for. A test case set or the root is refused with *Trigger the
   test idea generator on a test theme …*.
2. In the **Spezifikation** tab, click **KI-Service** and choose the agent
   **Requirement Test Ideas** (German: *Testideen zu Anforderung*). See
   [Starting an agent from TestBench](index.md#starting-an-agent-from-testbench).
3. Leave the **Variant** at **Test Ideas** (*Testideen*) and click **Start**
   (*Starten*). The variant
   has no prompt variables.
4. Wait for the job: it is the slowest of the built-in agents, typically
   between half a minute and a few minutes, depending on the number of
   requirements. While it runs, the theme's description shows *"generation
   started"* and the theme is locked for you.
5. When the job has succeeded, **reload the theme**. From TestBench 5.0 the new
   test case sets appear directly below it.

![The job page of a test idea run: requirements loaded and grouped, ideas generated per group, four test case sets created](images/test-ideas-job.png)

The steps of the job page follow the run: *loading requirements*, *grouping
requirements*, *generating test ideas per requirement group* (one AI request
per group) and *writing back*, where one `POST …/testCaseSets` line appears per
created set.

### The result

**TestBench 5.0 and later.** Every idea becomes a test case set below the
theme, named after the idea. Its description holds the idea:

```text
AI Test Idea - 2026-12-01 15:06:01
Objective: Check that an order just below the minimum order value gets no discount.
Preconditions:
- A customer account without special conditions
Approach:
1. Put together an order just below the minimum order value.
2. Complete the order.
3. Open the invoice.
Checks:
- Order value just below the threshold (boundary)
Expected result:
- No discount is applied.
- The invoice shows no discount line.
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

**Before TestBench 5.0**, or with `create_test_case_sets = false`, the ideas
are written as one text block into the theme's description instead, grouped
into proposed subthemes (see [Output](#output)). Create the test case sets from
it by hand.

### Running it again

You can run the agent on the same theme again, for example after new
requirements were assigned. The model sees the test case sets that exist below
the theme, including those created by the earlier run, and is told not to
repeat what they already cover. Earlier *AI Test Ideas* blocks in the
description are left out of what the model reads, so it does not count its own
old ideas as existing tests.

### Troubleshooting

| What you see                                                                | Why                                                                                  | What to do                                                                       |
| --------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------- |
| *Trigger the test idea generator on a test theme of a test object version.* | It was started on a test case set, a requirement or the root.                        | Select a test theme.                                                             |
| *No requirements are assigned below test theme …*                           | Nothing to derive ideas from.                                                        | Assign requirements to the theme or its test case sets.                          |
| *Test theme … has N requirements, more than the M allowed.*                 | The theme is larger than `max_requirements`.                                         | Start it on a subtheme, or ask your administrator to raise the limit.            |
| *Test theme … is locked by another user.*                                   | Another user has the theme locked.                                                   | Ask them to release the lock.                                                    |
| *… because '…' is entered as the responsible person.*                       | Someone else is the responsible person of the theme's specification.                 | Clear the responsible person, enter yourself, or let that person start it.       |
| *Test theme … has no specification to write the test ideas into.*          | TestBench returned no specification for the theme.                                  | Check the theme in TestBench; the agent needs its specification to write into.   |
| The ideas are in the description, not as test case sets, and the job shows a warning | The API token lacks `ModifyTestStructureElements`.                          | Ask your administrator to grant it (see [Authorization](#authorization)).        |
| The ideas are shallow or only paraphrase the titles                         | No RM service is configured, or it does not know the requirements.                   | Configure `rm_service_url` (see [Agent arguments](#agent-arguments)); the job log shows when a requirement fell back to its TOV data. |
| The job warns that some requirements got no ideas                           | The AI request of one group failed; the other groups were still written.             | Run the agent again; existing ideas are not repeated.                            |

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
2. Before accepting the request, the service loads the test structure below the theme and checks it:
   - The theme has a specification to write into.
   - The theme is not locked by another user.
   - No other user is entered as **responsible** for the theme's specification. A theme without a responsible person, or with the triggering user as responsible, is processed.
   - At least one requirement is assigned below the theme, and no more than `max_requirements` (if set).
3. The theme is marked as in progress: its description is replaced by a *"generation started"* marker (the previous description is kept below it), and the triggering user is set as locker and reviewer.
4. The service collects the context for the prompt:
   - **Requirement details.** If an `rm_service_url` is configured, each requirement's description, status, priority, owner and documents are fetched from the RM service. Every baseline of the requirement's repository in the TOV is tried, and the first one that knows the requirement wins. TestBench lists a TOV's baselines only on its legacy API, which a JWT cannot use, so with a JWT (or if that lookup fails) the service searches the RM service's own baselines instead: those of the projects in `rm_projects`, in that order, or of every RM project if it is unset. Within a project the `CURRENT` baseline is tried first. The match is on the requirement's ID and version, so a baseline other than the one the TOV references may answer. If the RM service is not configured, cannot be reached, or does not know a requirement, that requirement falls back to its TOV data (without a description). This never makes the run fail.
   - **Existing tests.** The theme's own attributes (path, priority, tags, user-defined fields, description, review comment), the subthemes below it, and every test case set below it with a short description and the requirements it is linked to.
5. The model is asked in two steps (see [Steps](#steps)). Every answer is JSON, which is validated against a schema. If it is invalid, the model is asked once more to repair it.
   - **Grouping.** The model reads all requirements of the theme and answers which of them have to be looked at together. A theme with a single requirement skips this step.
   - **Ideas.** The model is asked once per group, up to `max_parallel_groups` groups at the same time. Each request holds the group's requirements in full, the theme's other requirements by identifier and title, and the existing tests.
6. The answers of all groups are merged in the order of the groups and normalised deterministically (see [Guardrails](#guardrails)). Nothing is written to TestBench before every group has answered.
7. **TestBench 5.0 and later** (unless `create_test_case_sets = false`): one test case set is created per idea, directly below the triggered theme, in the order of the ideas. See [Test case sets](#test-case-sets).
8. The ideas are rendered as plain text and written into the theme's description below the previous description. If test case sets were created in step 7, nothing is added to the theme: its description is set back to exactly what it was before the run. The theme's lock is restored: a theme the triggering user had locked stays locked for them, any other theme is unlocked.
9. If anything fails after step 3, the test case sets created so far are deleted again, the previous description is restored with a *"generation failed"* notice and the theme's lock is restored as in step 8.

:::note
If a check from step 1 or 2 fails, the endpoint answers `409 Conflict` and the reason is shown to the user; nothing is written to TestBench. Otherwise it answers `202 Accepted` and the rest runs in the background.
:::

### Steps

The grouping only decides what the model sees together; the service makes sure every requirement is handled exactly once:

- An identifier the theme does not have is ignored.
- A requirement the model names in several groups stays in the first one.
- A requirement the model leaves out gets a group of its own.

If the request of one group fails, the ideas of the other groups are still written, and the job shows a warning naming the requirements without ideas. If the grouping fails, or no group could be answered, the run fails as described in step 9. The job's progress counts the answered groups.

### Guardrails

Whatever the model returns, the service enforces these rules before writing:

- `covered_requirements` keeps only the requirements of the idea's own group, without duplicates.
- Ideas without a title, and ideas that repeat an earlier title, are dropped.
- Subthemes with the same name are merged, also across groups. At most `max_ideas_per_theme` ideas are kept (if set), counted in the order of the groups.
- A subtheme with fewer than two ideas is dissolved, and its ideas move directly under the theme.
- A subtheme name that already exists below the theme gets a numeric suffix, e.g. `Discount thresholds (2)`.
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
- **Name:** the idea's title. Characters TestBench does not allow in names (`/ . , ' < ; > &`) are replaced by spaces, and the name is cut to 255 characters. If a sibling already has the name, TestBench adds a numeric suffix.
- **Description:** the idea's description and the requirements it covers, headed **AI Test Idea - &lt;timestamp&gt;**, with the AI disclaimer (template `test_case_set.jinja`). The requirements are only named in the text: the API cannot link requirements to a test case set.
- **All or nothing:** if creating a set or writing the theme's description fails, the sets created in this run are deleted again (`DELETE /api/2/projects/{projectKey}/testCaseSets/{testCaseSetKey}`). A set that cannot be deleted is logged and left in place.
- If TestBench answers the first creation with `403` (e.g. a token without `ModifyTestStructureElements`), no set is created, the ideas are written into the theme as text instead, and the job shows a warning.

On TestBench versions before 5.0, nothing changes: the ideas are only written into the theme's description.

When the agent runs again on the same theme, earlier test idea blocks are removed from the description before it goes into the prompt. This stops the model from reading its own earlier output as existing coverage.

---

## Configuration

### Registering the agent

```toml
# config.toml
[testbench-ai-service.agents.requirement]
enabled = true
endpoint_path = "/requirement-test-ideas"
class_path = "testbench_ai_service.agents.generate_test_ideas.agent.RequirementAgent"

[testbench-ai-service.agents.requirement.prompt]
file = "generate_test_ideas/prompt.yaml"

[testbench-ai-service.agents.requirement.args]
max_requirements = 20
max_ideas_per_theme = 30
# create_test_case_sets = false
# max_parallel_groups = 4
# rm_service_url = "https://rm.example.com/api/"
# rm_username = "rm-user"
# rm_password = "rm-password"
# rm_projects = ["Dream Car", "Dream Car Legacy"]
```

The write-back templates (`started.jinja`, `template.jinja`, `failed.jinja`, `test_case_set.jinja`) are read from `templates/<language>/requirement/`, whatever agent key you choose.

### Agent arguments

The agent accepts the following options in its `args` table. They are validated when the service starts.

| Option                  | Type    | Default  | Description                                                                                                  |
| ----------------------- | ------- | -------- | ------------------------------------------------------------------------------------------------------------ |
| `max_requirements`    | Integer | no limit | Skip themes with more requirements than this. Must be greater than 0.                                        |
| `max_ideas_per_theme` | Integer | no limit | Keep at most this many test ideas per theme. Must be greater than 0.                                         |
| `create_test_case_sets` | Boolean | `true` | From TestBench 5.0, also create a test case set below the theme for every idea. Ignored before 5.0. |
| `max_parallel_groups` | Integer | `4` | Ask the model for at most this many requirement groups at once. Must be greater than 0. |
| `rm_service_url`      | String  | unset    | Base URL of the RM service to fetch requirement details from. If unset, only the TOV requirement data is used. |
| `rm_username`         | String  | unset    | User name for HTTP basic auth against the RM service. Required if `rm_service_url` is set.                   |
| `rm_password`         | String  | unset    | Password for HTTP basic auth against the RM service. Required if `rm_service_url` is set.                    |
| `rm_projects`         | List of strings | all projects | RM projects searched, in this order, when TestBench cannot name the TOV's baselines (e.g. with a JWT). Must not be empty. Unset means every project the RM service lists. |

For every requirement, the RM service is called with `POST {rm_service_url}projects/{project}/baselines/{baseline}/extended-requirement`. The request body is `{"id": ..., "version": ...}`. When the RM service's baselines are searched, they are listed once per run with `GET {rm_service_url}projects` (skipped if `rm_projects` is set) and `GET {rm_service_url}projects/{project}/baselines`.

### Agent data

The following variables are generated by the agent and are accessible in prompt templates as `{{ agent.<key> }}`. The first step (grouping) only has `agent.requirements`, there with all requirements of the theme and without the linked test case sets; the second step (ideas) has all three:

| Variable                 | Type            | Description                                                                                                                                                                                      |
| ------------------------ | --------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `agent.requirements`   | List of strings | One rendered block per requirement of the group: identifier and title, attributes (version, status, priority, owner), full description, and the test case sets below the theme that are already linked to it. |
| `agent.other_requirements` | String      | The theme's requirements outside the group, one line each with identifier and title. Empty if there are none. |
| `agent.existing_tests` | String          | The target theme: name, path, priority, tags, user-defined fields, current description (without earlier test ideas), review comment, and the subthemes and test case sets already below it.     |

### Project-specific override

The `args` of a project are merged over the global ones, key by key:

```toml
# config.toml
[testbench-ai-service.projects."My Project".agents.requirement.args]
max_ideas_per_theme = 10
rm_service_url = "https://rm-other.example.com/api/"
rm_username = "other-user"
rm_password = "other-password"
```

## Prompt variants

The built-in prompt file (`generate_test_ideas/prompt.yaml`) ships with the following variant:

| Variant                  | Model       | Description                                                                                                                                                                                     |
| ------------------------ | ----------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Test Ideas` (default) | `gpt-5.5` | Derives test ideas from the requirements and the existing tests, structured like a TestBench test structure. Test cases are grouped under subthemes where they share a functional aspect. Has two steps, `Grouping` and `Test ideas`, each with a system and a user message asking for a JSON answer. |

The agent runs the steps by their position: the first step of a variant is the grouping, the second derives the ideas. A variant of your own must have exactly these two steps in this order, otherwise the service refuses to start; their names are free. A prompt file from before the steps existed (one `messages` list) has to be changed accordingly. The first step must answer with `{"groups": [{"requirements": [...], "reason": ...}]}`.

In the second step, a variant must still answer with JSON in the `{"groups": [{"theme_name": ..., "ideas": [{"title", "description", "covered_requirements"}]}]}` format. See [Prompts](../prompts.md) for details on how to customize or create your own variants.
