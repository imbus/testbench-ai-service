---
status: accepted
---

# Prompt steps may run read-only tool loops; the step names its tools

_Amended 2026-12-21: the agent definition's step `tools` are the allow list. The first version
had the operator allow tools per agent in `config.toml` as well, with a step getting the
intersection; see "Considered Options"._

Agents load their TestBench data before the model is asked and render it into the prompt; the
model sees only what the agent code chose in advance. We let a prompt step give the model
tools instead, so it fetches more context itself in a loop of model calls and tool calls
until it answers. The tools are TestBench reads defined in code and the tools of external MCP
servers; the prompt author names them per step in the agent definition, and the configuration
holds the MCP servers and the limits. Tools only read: what the agent writes back still comes from the chain
answer through the existing write-back templates. The Test Case Set Reviewer is the pilot.

## Decisions

- **A step with `tools` becomes a tool loop; a step without runs exactly as today.** The step
  lists the tools it uses by name (`tools: [read_requirement, jira]`, a name being a code tool
  or a configured MCP server). Chain order, `steps.<name>`, job steps and write-back stay as
  they are; a step's output is still text, the last step's still what the agent expects.
- **The step names its tools, and that allows them.** A step gets exactly the tools in its
  `tools` list; there is no second list in the configuration. Whoever may change an agent
  definition, the operator through `prompts_dir` or the web console, decides about tools. A
  name that is neither a code tool nor a configured MCP server is an error when the agent
  definition is loaded. A server only another project defines is dropped for this project
  with one warning in the log.
- **TestBench tools are code, with the user's rights.** They run on the job's TestBench
  connection, so a model never reads more than the user who started the agent may, prompt
  injection included. They reach it through pydantic-ai's `deps`. The pilot's tools:
  `read_test_case_set(key)`, `list_sibling_test_case_sets()`, `read_test_theme()` and
  `read_requirement(key)`. Execution history across cycles is left out: no endpoint gives it
  cheaply.
- **Requirement texts only behind the user's TestBench rights.** The text comes from the RM
  service, which is called with a fixed account from the configuration. `read_requirement`
  therefore answers only for requirements linked to the current test case set that TestBench
  shows the user as assignments; only then is the RM service asked for the text. Without an
  RM service it returns the TestBench metadata (name, status, version) alone.
- **MCP servers over HTTP only.** No server is started as a process by the service, which also
  runs as a PyInstaller build and a Windows service. Servers are configured globally; a
  project overrides fields per server, as with `providers`; a request cannot set them.
  Header secrets come from the environment, `{PROJECT}_MCP_<SERVER>_TOKEN` before
  `MCP_<SERVER>_TOKEN`.
  ```toml
  [testbench-ai-service.mcp_servers.jira]
  url = "https://mcp.example.internal/jira"
  allowed_tools = ["search_issues", "get_issue"]
  ```
  Only the tools in `allowed_tools` are offered; without the list, none. A server adding a
  tool, or marking one as read-only, unlocks nothing.
- **Limits per step and item.** `max_requests` (model calls) and `max_tool_calls` in the agent
  block, with defaults in code and per-project overrides. A tool result
  longer than `max_tool_result_chars` is cut with a note saying how long it was.
- **Failures.** A tool that finds nothing or meets a missing permission answers the model with
  a short message, and the model carries on. Any other error ends the step, and the item gets
  no answer, as for every error in a chain today. Reaching a limit fails the item, with the
  limit named in the job; the model is not asked for a final answer from what it has.
- **Permissions are not checked before the start.** A tool that needs a right the agent's
  `REQUIRED_PERMISSIONS` do not contain (`ReadTestThemeDetails`, `ReadTovRequirements` for the
  pilot) meets "no permission" at the call. Open: deriving the required permissions from the
  step tools of the chosen variant, so a user learns of a missing right when starting the agent.
- **Visibility.** The job log shows every tool call with its name, arguments and (cut) result.
  The progress display shows the running job step as today, not each tool call.
- **Prompt test in the web console runs without tools.** A step with tools is asked without its
  loop there, and the console says so; a test with real tools on the admin's TestBench session
  is a later step.
- **The `PydanticAIClient` runs a tool loop** as a pydantic-ai agent with the step's toolsets,
  `deps` and usage limits; the job log and usage wrappers pass it through. A deprecated
  `LLMClient` custom client cannot run tools: a step with tools on such a model fails with a
  clear message. All TestBench calls of a run's loops share one limit on concurrent requests.

- **Every agent gets its tools where they make sense, as a variant of its own.** A tool
  starts from what the task is about: a test case set, a failed test case in its test case
  set with the cycle's execution, or a test theme. A tool that needs something the task lacks
  tells the model so instead of being refused when the definition is loaded. The standard
  variants keep running without tools; the "with context" variants cost more.

- **A structured answer of a loop comes as JSON in the reply, not through an output
  tool,** where the model supports native structured output (2026-12-21). gpt-5.5 with
  reasoning left most requests hanging until the timeout when it had to call the output
  tool after a tool result; with the schema as response format every request came back.
  Models without native structured output keep the output tool.

## Considered Options

- **The operator allows tools per agent in `config.toml`, a step gets the intersection.** The
  first version of this decision. Given up: a step with tools did nothing until a second list
  was kept in step with it, and since the tools only read with the user's rights, that list
  added little protection. MCP servers still need the operator, who configures them with their
  `allowed_tools`.
- **Only the agent class decides its tools.** Rejected: operators could not restrict or extend
  them per project, and MCP servers could not be added without code.
- **Tools freely configurable without code.** Rejected: every TestBench tool should be reviewed
  code that runs with the user's rights.
- **A step only switches the loop on and gets every allowed tool, or every step of an agent
  with allowed tools loops.** Rejected: a step that only formats would get tools it does not
  need, with their cost and attack surface.
- **A new kind of step, or a whole variant as one loop.** Rejected: the per-step switch keeps
  the step chain of ADR 0001 unchanged.
- **Writing tools behind an allowlist, or with human approval.** Deferred: a model reading
  test data or MCP results can be steered by what it reads; while it can only read, the harm
  stays small. Writing needs its own decision, human approval being the candidate.
- **MCP servers over stdio.** Rejected: starting foreign processes from a packaged service is
  costly and lets the configuration run arbitrary programs.
- **All tools of an MCP server, or those it marks `readOnlyHint`.** Rejected: the hint is the
  server's claim, not a guarantee, and new tools would be unlocked silently.
- **A service account for the tools, or an RM account that reads every requirement.**
  Rejected: the model could read what the user may not see in TestBench.
- **Asking the model for an answer when a limit is reached.** Rejected: the answer would look
  complete without being so; a failed item can be run again.
- **Required permissions fixed per agent, including everything its tools might need.**
  Rejected: users without those rights would lose the agent even where no tool is allowed.

## Consequences

- Agent definitions gain an optional `tools` list per step; the configuration gains the limits
  in the agent block and the `mcp_servers` table.
- A variant without step tools runs as before; one with them reads with tools wherever it runs.
- A user without a tool's permission gets a review made without that data, which the job log
  shows but the result does not.
- Cost per item is no longer a fixed number of calls; the limits cap it.
- That `validate_auth_token` closes the TestBench connection it hands to the background job
  should be checked separately; loops make more calls on it, for longer.
