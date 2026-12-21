# TestBench AI Service

Runs AI agents on TestBench data (test case sets, test themes, execution results) and writes
their answers back into TestBench.

## Language

### Agents

**Agent definition**:
The `agent.yaml` of an agent in one language: its name, summary and description, the endpoint
TestBench calls it on, the class that implements it, and its prompt variants. Every language
has its own, with the same endpoint and class; a project fork has its own and may change both.
_Avoid_: Prompt file, prompt.yaml, agent config

### Prompts

**Prompt variant**:
One named way to prompt an agent, chosen per run; it either sends one set of messages or
consists of prompt steps.
_Avoid_: Prompt version, template

**Prompt step**:
One model call within a prompt variant, or one tool loop if the step names tools, with its own
messages, an optional model of its own and a step name.
_Avoid_: AI step, stage, job step

**Step name**:
The identifier of a prompt step, unique within its variant, by which later steps refer to its
output.
_Avoid_: Step label, step title

**Step chain**:
The prompt steps of a variant run one after the other in the order the prompt author lists
them, each exactly once per item, where every step can read the outputs of the steps before
it.
_Avoid_: Loop, pipeline, workflow

**Step output**:
The text the model answered in a prompt step that is not the last one, readable by later
steps of the same chain under `steps.<step name>`.
_Avoid_: Step result, intermediate result

**Chain answer**:
What the last prompt step of a chain answers: the agent's answer for the item, text or JSON as
the agent expects; an item whose chain did not reach it gets no answer at all.
_Avoid_: Final output, overall result

**Prompt author**:
The person who writes or changes an agent definition's prompt variants and their templates,
without touching agent code.
_Avoid_: Admin, configurator

### Tools

**Tool**:
A read the model may call during a prompt step to fetch context itself, either a TestBench
read defined in code, running with the rights of the user who started the agent, or a tool of
an MCP server.
_Avoid_: Function, action, skill

**MCP server**:
An external server, reached over HTTP, whose tools the operator makes available to agents by
name and by an explicit list of its allowed tools.
_Avoid_: Plugin, connector, integration

**Allowed tools**:
The tools and MCP servers the operator lets one agent use, globally or per project; a prompt
step gets only those of its own tools that are allowed.
_Avoid_: Whitelist, tool permissions, tool config

**Tool loop**:
A prompt step that names tools: the model is asked, calls tools, is asked again with their
results, and so on until it answers or a limit ends the step; its answer is the step output
or chain answer as for any step.
_Avoid_: Agent step, agentic step, agent loop

### Models

**Provider prefix**:
The part of a model name before the colon that names the LLM service the model is called on,
such as `openai`, `azure-responses` or `ollama` in `ollama:qwen3`.
_Avoid_: Provider (unqualified), model provider

**Default prefix**:
The provider prefix a model named without one gets when no name rule claims it; the
configured provider decides it.
_Avoid_: Default provider, fallback provider

**Model family**:
A group of models that share the same default settings, such as chat models, reasoning models
or models with budget or adaptive thinking; it decides defaults only, not where a request goes.
_Avoid_: Routing family, default profile, model type

**Canonical model**:
The well-known model a freely named deployment stands for, which gives the deployment its
model family.
_Avoid_: Base model, real model

**Model settings**:
Settings that apply to one model only, wherever it is used, ranking between the settings of
their own scope and those of the next narrower one.
_Avoid_: Per-model config, model overrides

### Jobs

**Job step**:
One phase of a running job as the user sees it in the progress display, such as loading,
asking the AI and writing back.
_Avoid_: Step (unqualified), prompt step
