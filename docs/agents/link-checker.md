---
sidebar_position: 4.8
title: Link Checker
---
# Link Checker

Checks whether a test case set really tests the requirements that are linked to it. In TestBench a link only claims that a set tests a requirement; the link checker reads the test steps and says for every linked requirement whether the set covers it, covers it only partly, or does not test it at all. It looks from the test case set to its requirements. The [Coverage Checker](coverage-checker.md) looks the other way, from one requirement to all sets linked to it.

**Endpoint:** `POST /link-checks` (configurable, see [Configuration](#configuration))

:::warning
The agent is **opt-in**: it is not part of the default agents and only runs when it is added to the `config.toml`. It runs on a **test case set** or on a **test theme** (every test case set below it), in a test object version (TOV) or a test cycle. It requires a **JSON-based** TOV and a configured **RM service**, since the requirement descriptions come from there. Links and test elements are never changed.
:::

## Authorization

The triggering user must hold the **project role** `TestManager` or `TestDesigner`.

For JWT tokens the following API token permissions are required: `ReadOwnUserDetails`, `ReadProjectDetails`, `ReadTovRequirements`, `ReadTovReport`, `ReadCycleReport`, `ReadReportingJobDetails`, `DownloadReportFile`, `ReadTestThemeTree`, `ReadTestCaseSetDetails`, `ModifySpecifications`.

## Verdicts

Each requirement linked to a set gets one verdict. The model supplies the evidence; the code assigns the verdict.

| Verdict | Meaning |
| --- | --- |
| covered | Every aspect of the requirement has a test case that performs the action **and checks the result**. |
| partially covered | At least one aspect is tested or touched, but not every aspect is fully proven. A test case that only performs the action without checking the result counts as touched. |
| not covered | No test case concerns any aspect of the requirement. Either the link is wrong or the test is missing. |
| not assessable | The check has nothing to work with, see below. |

A requirement is **not assessable** when

- it is not part of the test object version,
- the RM service delivers no description for it,
- no testable aspect can be derived from its description, or splitting it into aspects failed in this run,
- the test case set has neither a description nor any test step.

Only links on the test case set count. Each set is judged on its own: a requirement that is also linked to other sets is still expected to be tested by this one.

## How it works

1. **Precheck** (answers `409` with a reason otherwise): the trigger names a test case set or a test theme of a TOV, an RM service is configured, and the TOV is JSON-based. An XML-based TOV fails the precheck with a warning. The precheck then sorts the test case sets below the trigger:
   - sets **locked by another user** are left out with a warning,
   - sets **another user is responsible for** are left out with a warning,
   - sets **without linked requirements** are left out with one warning that lists them.

   The precheck fails if no set is left, if more than `max_test_case_sets` sets would have to be checked, or if they link more than `max_requirements` different requirements.
2. **Load**: the run loads the JSON report of the triggered node and the linked requirements with their descriptions from the RM service. If the RM service delivers no description for any of them, the job fails and nothing is written.
3. **Aspects**: the model splits each requirement's title and description into testable aspects. Each aspect must quote the requirement text; aspects that do not are dropped. A requirement linked to several sets is split only once. At most `max_aspects` are kept.
4. **Interpretation**: for each set and each of its requirements the model reads the test cases (keyword calls with arguments, `[check]` calls marked) against the aspects and names `full` or `partial` evidence. Large sets are read in batches of `max_test_cases_per_call`.
5. **Verdict** (code, not model): see [Verdicts](#verdicts).
6. **Findings**: one more model call per set words a suggestion for each partially or not covered requirement: what the set still has to test, or that the link should be removed.
7. **Write-back**: the set gets a block **AI Link Check** on top of its review comment. It lists only the requirements with a finding, each with its open aspects and the suggestion. A set whose linked requirements are all covered gets one line saying so.

## The block in the review comment

The block is wrapped in `<div id="tb-ai-link-checker">`. The agent finds it again by this ID, whatever language wrote it:

- a rerun **replaces** the block of the previous run in place,
- a set that has **no linked requirements any more** loses the block of an earlier run,
- everything else in the review comment stays, including the blocks of other agents.

The lock and the reviewer of the set are not touched. A set that another user locked between precheck and run is skipped and named in a job warning.

## Job

The trigger's `202` response carries a `job_id`. [`GET /jobs/{job_id}`](index.md#jobs) shows the progress (checked sets of all sets to check) and the warnings. The link checker stores no report; the findings are in the review comments and, in full, in the service log.

A set that could not be checked or written adds a job warning and leaves its review comment as it was; the other sets are still checked. The job is marked `failed` when the test case sets or the requirements cannot be loaded, when the RM service delivers no description at all, or when none of the sets could be checked.

## Configuration

```toml
[testbench-ai-service.agents.link_checker]
enabled = true
endpoint_path = "/link-checks"
class_path = "testbench_ai_service.agents.link_checker.agent.LinkChecker"

[testbench-ai-service.agents.link_checker.prompt]
file = "link_checker/prompt.yaml"

[testbench-ai-service.agents.link_checker.args]
rm_service_url = "https://rm.example.com/api/"   # required: the check needs the descriptions
rm_username = "rm-user"
rm_password = "rm-password"
# rm_projects = ["Dream Car"]                   # searched with a JWT; unset: every RM project
max_requirements = 25
max_test_case_sets = 25
max_aspects = 12
max_parallel_sets = 4
max_test_cases_per_call = 20
```

| Argument | Description | Default |
| --- | --- | --- |
| `max_requirements` | Most different requirements linked to the sets of one run; more are refused in the precheck. | `25` |
| `max_test_case_sets` | Most test case sets checked in one run; more are refused in the precheck. | `25` |
| `max_aspects` | Aspects kept per requirement. | `12` |
| `max_parallel_sets` | Sets checked and written at the same time. | `4` |
| `max_test_cases_per_call` | Test cases sent to the model in one call. | `20` |

One run asks the model once per requirement (aspects), once per set and linked requirement (interpretation, more often for large sets) and once per set with a finding (suggestions). The two limits keep that bounded; trigger the check on a smaller test theme if a scope exceeds them.

The RM lookup works as in the [requirement agent](generate-test-ideas.md): the baselines of the TOV are searched for the requirement. TestBench lists them only on its legacy API, which a JWT cannot use; with a JWT (or if that lookup fails) the baselines of the RM projects in `rm_projects`, or of every RM project, are searched instead.

The prompt uses one variant with three **steps**, run in this order: aspects, interpretation, findings. The web console shows the steps read-only; edit their template files directly.
