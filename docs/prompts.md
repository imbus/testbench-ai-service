---
sidebar_position: 7
title: Prompts
---
# Prompts

Prompts are the instructions sent to the LLM. Each agent has an **agent definition**, one `agent.yaml` per language, that holds the agent's name, the endpoint TestBench calls it on, the class that implements it and its prompt variants, rendered with Jinja2.

---

## How prompts work

```
┌─────────────────────────────────────┐
│    Agent definition (agent.yaml)    │
│  ┌────────────────────────────────┐ │
│  │          Prompt variants       │ │
│  │  ┌──────────────────────────┐  │ │
│  │  │  Variant (by name)       │  │ │
│  │  │  - model: "gpt-4.1"      │  │ │
│  │  │  - messages:             │  │ │
│  │  │    - role: "user"        │  │ │
│  │  │      text: "..."         │  │ │
│  │  └──────────────────────────┘  │ │
│  │  ┌──────────────────────────┐  │ │
│  │  │  Another Variant         │  │ │
│  │  │  ...                     │  │ │
│  │  └──────────────────────────┘  │ │
│  └────────────────────────────────┘ │
└─────────────────────────────────────┘
```

1. The service loads the agent definition named by the agent's `agent_file` in `config.toml` (or the project's fork of it).
2. It selects the **variant** the request asks for, else the project's `variant` from `config.toml`, else the `default_variant` from the agent definition.
3. Each message is rendered with Jinja2. Content is either an inline `text` string or loaded from an external `file`. Template variables are resolved from two namespaces: `{{ agent.<key> }}` for agent-generated data and `{{ vars.<key> }}` for user-provided values.
4. The resulting messages and the variant's `model` (or the definition's `default_model`) are sent to the LLM.

---

## File location

Agent definitions are organized by language under the `prompts_dir` directory:

```
prompts/
├── en/
│   ├── test_case_set_reviewer/
│   │   ├── agent.yaml
│   │   └── *.jinja           # external template files referenced by agent.yaml
│   ├── test_case_set_describer/
│   │   ├── agent.yaml
│   │   └── *.jinja
│   └── defect_explainer/
│       ├── agent.yaml
│       └── *.jinja
└── de/
    ├── test_case_set_reviewer/
    ├── test_case_set_describer/
    └── defect_explainer/
```

The service resolves `agent_file` relative to `prompts_dir/<language>/`. So a config of:

```toml
# config.toml
[testbench-ai-service]
language = "en"
prompts_dir = "prompts"

[testbench-ai-service.agents.test_case_set_reviewer]
enabled = true
agent_file = "test_case_set_reviewer/agent.yaml"
```

will load `prompts/en/test_case_set_reviewer/agent.yaml`. The built-in agents need no block at all; they default to `<agent_dir>/agent.yaml`.

Every agent needs an agent definition in each language (`en` and `de`), and all of them must name the same `endpoint_path` and `class_path`; the service refuses to start otherwise.

---

## YAML schema

Each agent definition describes one agent in one language:

```yaml
# yaml-language-server: $schema=../../agent.schema.json
name: "TestCaseSetReviewer"
summary: "Review test case sets"
description: "Analyzes test case sets against best practices and writes results to the review comment field."  # optional
endpoint_path: "/test-case-set-reviews"
class_path: "testbench_ai_service.agents.test_case_set_reviewer.agent.TestCaseSetReviewer"
default_model: "gpt-5.5"          # fallback model for variants that don't specify one
default_variant: "Full Review"
variants:
  - name: "Full Review"
    model: "gpt-5.5"               # optional — overrides default_model for this variant
    vars:
      glossary:                    # declare a user-provided variable
        name: "Glossary"
        description: "Optional glossary of project-specific terms."
        value_type: "text"
        required: false
    messages:
      - role: "system"
        text: |                   # inline Jinja2 template
          You are a test analyst.
      - role: "user"
        file: "review_user.jinja" # OR reference an external template file

  - name: "Quick Review"
    model: "gpt-5.5-mini"
    messages:
      - role: "user"
        text: |
          Review this test case:
          {{ agent.test_case_set }}
          {% if vars.glossary %}
          Use this glossary:
          {{ vars.glossary }}
          {% endif %}
```

:::note
Each message must have **either** `text` (inline template) **or** `file` (path to an external template file such as `.jinja`, `.j2`, or `.md`) — not both. External `file` paths are resolved relative to the directory of the agent definition.
:::

### Schema reference

#### Agent definition fields

| Field  | Type  | Description | Required |
| ------ | ----- | ----------- | -------- |
| `name` | String | Identifier for the agent definition. Shown as the **agent name** in TestBench and the OpenAPI UI. | Yes |
| `summary` | String | Short label for the agent. Shown as the **agent summary** in TestBench and the OpenAPI UI. | No |
| `description` | String | Longer description of the agent. Shown as the **agent description** in TestBench and the OpenAPI UI. | No |
| `endpoint_path` | String | The URL path of the agent's dedicated trigger endpoint. Must start with `/`. The same in every language file. A change takes effect after a restart. | Yes |
| `class_path` | String | Fully-qualified import path of the Python class that implements the agent (`package.module.ClassName`). The same in every language file. | Yes |
| `default_model` | String | Fallback LLM model for variants that don't declare their own. | Yes      |
| `default_variant` | String | Name of the default variant to use when none is specified.    | Yes      |
| `variants`        | List[Variant]   | At least one variant is required.                             | Yes      |

#### Variant fields

| Field           | Type   | Description                                                                                          | Required |
| --------------- | ------ | ---------------------------------------------------------------------------------------------------- | -------- |
| `name`        | String | Unique variant identifier.                                                                           | Yes      |
| `description` | String | Human-readable description.                                                                          | No       |
| `model`       | String | LLM model to use (e.g.,`"gpt-5.5"`, `"claude-opus-5-5"`). Falls back to `default_model` if not set.         | No       |
| `vars`        | Object | Declared user-provided variables for this variant (see [Variable declarations](#variable-declarations)). | No       |
| `messages`    | List[Message]   | Ordered list of message blocks. Either `messages` or `steps` is required.                            | Conditional |
| `steps`       | List[Step] | A step chain: steps asked one after the other, each able to read the earlier ones' output (see [Multi-step variants](#multi-step-variants)). | Conditional |

#### Multi-step variants

A variant can ask the model several times in one run. Such a variant carries `steps` instead of `messages`: a **step chain**, an ordered list of steps written like the steps of a GitHub Actions job. Each step has a `name`, its own `messages` and optionally its own `model`. A variant uses either `messages` or `steps`, never both, and every step needs at least one message. A variant with plain `messages` is the same as a chain of one step.

The steps run one after the other, in the order of the list, once per item the agent processes. Every step sees the same `{{ agent.* }}` and `{{ vars.* }}` values. A step can also read what an earlier step answered, as `{{ steps.<name> }}`. The answer of every step but the last is plain text. The **last** step gives the agent its answer, in the form the agent expects (text, or JSON that is repaired once if it is invalid). If any step fails, the whole item fails and nothing of it is written back.

```yaml
variants:
  - name: "Grouped"
    steps:
      - name: "grouping"
        model: "gpt-5.5-mini"
        messages:
          - role: "system"
            file: "grouping_system.jinja"
          - role: "user"
            file: "grouping_user.jinja"
      - name: "test_ideas"
        messages:
          - role: "system"
            file: "test_ideas_system.jinja"
          - role: "user"
            text: |
              {{ agent.requirements }}

              <requirement_groups>
              {{ steps.grouping }}
              </requirement_groups>
```

| Field        | Type          | Description                                                                                                  | Required |
| ------------ | ------------- | ------------------------------------------------------------------------------------------------------------ | -------- |
| `name`     | String        | Name of the step, unique within the variant: lowercase letters, digits and `_`, not starting with a digit. Later steps read its output as `steps.<name>`. | Yes      |
| `model`    | String        | LLM model for this step. Falls back to the variant's `model`, then to `default_model`.                       | No       |
| `messages` | List[Message] | The messages sent to the model in this step. At least one.                                                   | Yes      |
| `tools`    | List[String]  | TestBench tools and MCP servers the model may call in this step, which makes the step a tool loop (see below). | No       |

You can add, remove, rename and reorder steps freely: the agent's code does not know them. A step may only read **earlier** steps. A reference to its own step, a later step or a step the variant does not have is refused when the service loads the prompt and when the web console saves it. A `model` set in the `llm_config` (globally, per project or per request) wins over the models in the prompt, for every step.

In the job log, each model request of a step is labelled with the step's name; the job still shows the agent's work as one step.

A step with `tools` runs as a **tool loop**: the model may call the named tools to read more context, for example a linked requirement, before it answers. Its answer is used like any step's. The step only gets the tools the operator allows the agent in `config.toml`; without them it runs as a plain request. A name that is neither a TestBench tool nor a configured MCP server is refused when the service loads the agent definition. See [Tools and MCP servers](configuration.md#tools-and-mcp-servers) for the tools, the limits and what the operator has to allow.

```yaml
    steps:
      - name: "review"
        tools: ["read_test_case_set", "read_requirement"]
        messages:
          - role: "system"
            file: "full_review_system.jinja"
          - role: "user"
            file: "full_review_user.jinja"
```

#### Message fields

Exactly one of `text` or `file` must be provided per message.

| Field    | Type   | Description                                                                                                                                  | Default    |
| -------- | ------ | -------------------------------------------------------------------------------------------------------------------------------------------- | ---------- |
| `role` | String | Message role: `"system"`, `"user"`, or `"assistant"`.                                                                                   | `"user"` |
| `text` | String | Inline Jinja2 template string.                                                                                                               | —         |
| `file` | String | Path to an external template file (`.jinja`, `.j2`, or `.md`). Relative paths are resolved from the directory of the agent definition. | —         |

#### Variable declarations

The `vars` object on a variant declares the user-provided variables that the prompt expects. These are shown in the API and used for validation. Each key maps to a variable definition:

| Field             | Type    | Description                                                               | Required               |
| ----------------- | ------- | ------------------------------------------------------------------------- | ---------------------- |
| `name`          | String  | Human-readable label.                                                     | Yes                    |
| `description`   | String  | Explains the purpose of the variable.                                     | No                     |
| `value_type`    | String  | One of `"string"`, `"text"`, `"boolean"`, `"number"`, `"enum"`. | Yes                    |
| `choices`       | List    | Allowed values (required when `value_type` is `"enum"`).              | Conditional            |
| `default_value` | Any     | Default value of the variable, used for every run whose request does not send the variable. The TestBench plugin also prefills the form field with it. This is the only place for a variable's default; `config.toml` has none. | No                     |
| `required`      | Boolean | Whether the variable must be provided.                                    | No (default `false`) |

A JSON Schema for validation is available at `prompts/agent.schema.json`. The first line of each agent definition references it (`# yaml-language-server: $schema=../../agent.schema.json`) for editor validation.

---

## Jinja2 variables

Message templates (both inline `text` and external `file`) support [Jinja2](https://jinja.palletsprojects.com/) template syntax. Two separate variable namespaces are available at render time:

| Namespace       | Source                                                                    | Example                   |
| --------------- | ------------------------------------------------------------------------- | ------------------------- |
| `agent.<key>` | Data generated by the agent (e.g. test case data fetched from TestBench). | `{{ agent.test_case_set }}` |
| `vars.<key>`  | User-provided values from the request, else the variable's `default_value`. | `{{ vars.glossary }}`   |

See each agent's documentation for the full list of available `agent.*` variables. User-provided variables are declared in the variant's `vars` section.

**Example:**

Prompt message (inline `text`):

```yaml
- role: "user"
  text: |
    Review this test case:
    {{ agent.test_case_set }}
    {% if vars.glossary %}
    Use this glossary as reference:
    {{ vars.glossary }}
    {% endif %}
```

Or using an external template `file` (content of `review_user.jinja`):

```jinja
Review this test case:
{{ agent.test_case_set }}
{% if vars.glossary %}
Use this glossary as reference:
{{ vars.glossary }}
{% endif %}
```

Default value (in the variant's variable declaration):

```yaml
vars:
  glossary:
    name: "Glossary"
    value_type: "text"
    default_value: "Domain: automotive\nABS = Anti-lock Braking System"
```

:::tip
Per-run values come from the TestBench plugin, in the `prompt_config.vars` field of the request body, and win over the `default_value`, even when empty. A variable the request leaves out gets its `default_value`; only a variable without one is undefined in the template, so guard such optional variables with `{% if vars.<key> %}`. For project-specific defaults, fork the agent definition for the project (see [Project forks](configuration.md#project-forks-of-an-agent-definition)) and change `default_value` there.
:::

---

## Customizing prompts

### Using the `init` command

When you run `testbench-ai-service init`, the built-in agent definitions are copied to a local `./prompts` directory. You can edit these files directly to customize prompts without modifying the package.

### Adding a new variant

Add a new entry to the `variants` list in the agent definition:

```yaml
name: "TestCaseSetReviewer"
summary: "Review test case sets"
endpoint_path: "/test-case-set-reviews"
class_path: "testbench_ai_service.agents.test_case_set_reviewer.agent.TestCaseSetReviewer"
default_model: "gpt-5.5"
default_variant: "Full Review"
variants:
  - name: "Full Review"
    model: "gpt-5.5"
    messages:
      - role: "system"
        text: |
          You are a test analyst.
      - role: "user"
        file: "full_review_user.jinja"  # external template file

  - name: "Quick Review"
    model: "gpt-5.5-mini"
    messages:
      - role: "user"
        text: |
          Review this test case: {{ agent.test_case_set }}
```

### Using a different agent definition

1. Create a new agent definition under `prompts/<language>/` for every language, following the [schema](#yaml-schema). Keep the agent's `endpoint_path` and `class_path`.
2. Point the agent at it in your config:

```toml
# config.toml
[testbench-ai-service.agents.test_case_set_reviewer]
enabled = true
agent_file = "my_custom_reviews/agent.yaml"
```

To change an agent for one project only, give the project a fork instead (see [Project forks](configuration.md#project-forks-of-an-agent-definition)).

---

## Inspecting prompts via API

The service exposes a read-only endpoint to inspect the configured prompt and its variants:

```
GET /agents/{agent_key}/prompt?project_key=<project_key>
```

This returns the prompt definition including all variants and their variables, useful for debugging and integration.
