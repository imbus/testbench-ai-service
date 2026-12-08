---
status: accepted
---

# Prompt authors define step chains; intermediate step outputs are text only

Agents used to ask the model several times only when their code declared `STEPS` and chained
them itself, addressing each prompt step by its position and validating each answer against a
Pydantic model. We replace that with step chains that the prompt author defines in
`prompt.yaml` or the web console, for every agent: the steps run in the listed order, once per
item, and a later step reads an earlier step's output as `steps.<step name>`. Only the last step
answers in the agent's contract (text or JSON); every earlier step's output is plain text,
because a prompt author can add or reorder steps without code and so no code-side schema can
exist for them. Step names are identifiers, so they can be referenced and autocompleted, and
a reference to an unknown or later step is a configuration error, not a runtime one.

## Considered Options

- **Keep code-driven `STEPS` and add a helper that passes outputs along.** Rejected: adding a
  step would still need a code change, which is exactly what prompt authors should not need.
- **Both worlds side by side** (code-driven steps for agents that declare them, author chains
  for the rest). Rejected to keep one mechanism; only one agent used `STEPS`.
- **Structured (JSON) intermediate outputs.** Deferred: without a schema per step the agent
  cannot rely on their shape, and nobody needs field access yet.
- **Free-text step names with `steps["…"]` access.** Rejected: names with spaces or umlauts
  cannot be completed or read as `steps.<name>`, and the name doubles as the display text.

## Consequences

- `generate_test_ideas` loses its per-group fan-out: grouping becomes a text step and one
  final step generates the ideas for all requirements of the theme at once. Its existing limit
  on the number of requirements bounds that single call.
- An item whose chain fails at any step gets no answer: no step output is written back for it,
  only the agent's usual failure state (e.g. the previous content restored under a "failed"
  notice). Other items of the same run continue.
- A variant's `messages` stays valid as a chain of exactly one step, so existing prompt files
  keep working.
- Each step may name its own model; a chain is more model calls, so cost per item grows with
  its length.
