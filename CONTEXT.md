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
One model call within a prompt variant, with its own messages, an optional model of its own
and a step name.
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

### Jobs

**Job step**:
One phase of a running job as the user sees it in the progress display, such as loading,
asking the AI and writing back.
_Avoid_: Step (unqualified), prompt step
