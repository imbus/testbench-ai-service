# Agent definitions (`agent.yaml`) and the TestBench plugin

An agent's **agent definition** (`prompts/<lang>/<agent>/agent.yaml`, formerly `prompt.yaml`)
is three things at once:

1. **The agent's wiring**: `endpoint_path` (its dedicated POST route) and `class_path` (the
   `Agent` subclass). Identical in every language file; startup refuses otherwise. A change
   needs a restart. `config.toml` only names the file (`agent_file`), `enabled` and `args`.
2. **The prompt**: the messages sent to the LLM, per variant, as Jinja templates.
3. **The agent's user interface in TestBench**: the TestBench client's AI plugin reads it
   (through the service API) to show the agent's name and description, the variants to choose
   from, and a form field for every variable in `vars`. What the user enters there comes back
   in the trigger request.

Get the YAML right for all three.

## How the plugin uses it

```
TestBench client                         AI Service
────────────────                         ──────────
right-click element → Export → AI plugin
  GET /agents?project_key=…  ─────────▶  name, summary, description per agent  (agent.yaml top level)
  GET /agents/{key}/prompt?project_key=… ▶ default_variant, variants[]: name, description,
                                          model, vars{ key: {name, description, value_type,
                                          choices, default_value, required} }
  plugin dialog:
    agent name / description
    "Variant" selector (variant name + description; preselected: default_variant)
    "Prompt Variables": one input per var of the selected variant
      label = vars.<key>.name, help = description, input type from value_type,
      enum → choices, prefilled with default_value, required → must be filled to Start
  Start ─ POST <endpoint_path> ────────▶  { …context…, "language": …,
                                            "prompt_config": {"variant": "<chosen>",
                                                              "vars": {"<key>": "<value>"}} }
                                          → precheck → 202 / 409 shown in the dialog
```

- The endpoints resolve **project overrides and language** (`project_key`, `language` query
  parameters), so the plugin shows the agent definition that will actually run. A project can
  switch to a fork (`agent_file`) or another `variant` without a code change.
- `summary` and `description` are also used as the OpenAPI summary/description of the agent's
  dedicated endpoint.
- Only the variant `name` travels back in the trigger. Renaming a variant breaks every
  project `variant` that references the old name (`Variant '…' not found`).
- Every language has its own YAML (`prompts/<lang>/<agent>/agent.yaml`). Variant names,
  labels and descriptions are what the user sees, so translate them. Keep the variable **keys**
  identical across languages, because templates and configs use the keys.

## File layout

```
prompts/
├── agent.schema.json                    JSON schema (first line of each YAML references it)
├── en/<agent_key>/agent.yaml            definition + variants
├── en/<agent_key>/<variant>_system.jinja   message templates referenced by `file:`
├── en/<agent_key>/<variant>_user.jinja
└── de/<agent_key>/…                     same structure, German texts
```

Shipped defaults live in `testbench_ai_service/prompts/`. `testbench-ai-service init --prompts-dir <dir>`
copies them there (without `--prompts-dir` nothing is copied) (in this repo's dev config: `./prompts`). The service reads only
`prompts_dir`. Start each YAML with
`# yaml-language-server: $schema=../../agent.schema.json` for editor validation.

## Structure (`models/prompt.py`, `prompts/agent.schema.json`)

```yaml
# yaml-language-server: $schema=../../agent.schema.json
name: "Test Case Set Reviewer"          # REQUIRED  agent name shown in the plugin
summary: "Review test case sets"        #           one-liner shown in the plugin / OpenAPI
description: >                          #           what the agent does and WHERE it writes the result
  Reviews the selected test case sets. The results are added to the review comment field.
endpoint_path: "/test-case-set-reviews" # REQUIRED  starts with "/"; same in every language
class_path: "testbench_ai_service.agents.test_case_set_reviewer.agent.TestCaseSetReviewer"  # REQUIRED
default_model: "gpt-5.5"                # REQUIRED  model for variants without `model`
default_variant: "Full Review"          # REQUIRED  must match a variant name; preselected in the plugin
variants:                               # REQUIRED  at least one
  - name: "Full Review"                 # REQUIRED  shown in the variant selector; sent back as prompt_config.variant
    description: "Comprehensive review …"   #       help text for the variant
    model: "gpt-5.5"                    #           overrides default_model (also selects the LLM provider)
    vars:                               #           form fields for this variant (key → definition)
      glossary:                         # key: used as {{ vars.glossary }} and in prompt_config.vars
        name: "Glossary"                # REQUIRED  field label
        description: "Optional glossary …"  #       field help text
        value_type: "text"              # REQUIRED  string | text | boolean | number | enum
        required: false                 #           true = plugin requires a value before Start
        default_value: ""               #           the var's default for every run without it; also the form prefill
      depth:
        name: "Review depth"
        value_type: "enum"
        choices: ["short", "detailed"]  # REQUIRED for enum, forbidden otherwise
    messages:                           # REQUIRED  in order; each has `text` XOR `file`
      - role: "system"                  # system | user | assistant (default user)
        file: "full_review_system.jinja"   # relative to this YAML's directory
      - role: "user"
        text: |
          {{ agent.test_case_set }}
          {% if vars.glossary %}Glossary:
          {{ vars.glossary }}{% endif %}
```

Unknown keys are rejected by the schema (`additionalProperties: false`), but the schema is
only checked at **startup**, for the files of enabled agents: the configured language's
agent definition, the other language's file at the same path (read for the endpoint/class
agreement check) and enabled project forks. At runtime
(`GET /agents`, trigger) the YAML is loaded with Pydantic only, which silently drops unknown
keys: a typo like `requried: true` in the other language's YAML just disappears. A YAML that
fails Pydantic validation breaks `GET /agents` and therefore the plugin's list for every agent
on that server. Validate **both** languages after every edit with
`validators.validate_prompt_file` (schema + model) or the YAML language server;
`get_prompt_definition(path)` does not check the schema.

The `value_type` enum lives in two places, `models/prompt.py` (`Literal`) and
`agent.schema.json`. Change both together, otherwise a YAML passes one and fails the other.

### Two variable namespaces

|                    | `agent.*`                                                               | `vars.*`                                                   |
| ------------------ | ------------------------------------------------------------------------- | ------------------------------------------------------------ |
| Source             | the agent code (`AgentData` dict built in `run()`)                    | the user, via the plugin form (the trigger request)        |
| Declared in        | `AGENT_DATA_CLASS` (TypedDict keys)                                     | `variants[].vars` in the YAML                              |
| Shown in plugin    | no                                                                        | yes, one field each                                          |
| Checked at trigger | every `agent.<key>` used must exist in `AGENT_DATA_CLASS` → else 422 | see "required" below                                         |
| Typical content    | test case set text, parameters, existing description                      | glossary, style options, switches                            |

`vars` values come only from the trigger request (`prompt_config.vars`); `config.toml` has no
`vars` (global or project). The only default is `default_value` in the declaration:
`build_prompt` fills every var the request does not send with it (a sent value wins, even
`""`), and the plugin prefills its form with it. For project-specific
defaults, change `default_value` in the project's fork. Request `vars` must be strings
(`dict[str, str]`); a JSON `true` or `3` is rejected with 422.

### Value types

Request `vars` reach the template as **strings** (`PromptConfigRequest.vars: dict[str, str]`),
whatever the `value_type` (a `default_value` filled in for an unsent var keeps its YAML type):

| `value_type` | Plugin input (intended) | In the template                                                                                                                    |
| -------------- | ----------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| `string`     | single-line text        | `{{ vars.x }}`                                                                                                                   |
| `text`       | multi-line text         | `{{ vars.x }}`                                                                                                                   |
| `number`     | number field            | a string: `{{ vars.x \| int }}` / `\| float` before comparing                                                                    |
| `boolean`    | checkbox                | `"true"`/`"false"`: compare explicitly, `{% if vars.x == "true" %}`. A bare `{% if vars.x %}` is also true for `"false"` |
| `enum`       | dropdown of `choices` | one of the choices: `{% if vars.depth == "detailed" %}`                                                                          |

A var the request does not send gets its `default_value`, with its YAML type (a `boolean`
default arrives as `True`, not `"true"`, so `== "true"` fails for it; write conditions that
work for both, e.g. `{% if vars.x in (true, "true") %}`). A var with neither a request value nor
a default is undefined and renders as empty; guard it with `{% if vars.x %}`.

### `required`

`required: true` is how the plugin knows a field must be filled before **Start**. It is
essential for variables the prompt cannot work without (e.g. a target language or a mandatory
glossary). Mark exactly those, and keep optional inputs `required: false` with a template
guard.

On the service side, `routes.validate_template_and_agent_vars` checks that every required var
is used in the variant's templates. **Known bug (as of 2026-10):** its variable extractor
(`prompt_utils.template_variables` → `_build_ast_path`) collects only paths rooted at `agent`.
Because of that, a variant with any `required: true` var is rejected with
`422 Missing required variables`, even when the template uses the var (and the "unauthorized
vars" check never fires). Fix the extractor to also collect `vars.*` before shipping required
variables, and add a test that triggers a variant with a required var.

## Design rules for prompts

- One variant per user-visible mode ("Full Review", "Quick Review"). Each variant has its own
  `vars`, so repeat shared vars (same key) in every variant that uses them.
- `description` says what the agent changes in TestBench (which field, appended or replaced).
  The plugin shows it before the user starts the agent.
- Put long instructions in `*_system.jinja` files, and the item data (`agent.*`) in the user
  message.
- If the agent parses the answer (JSON, fixed lines), define the format in the system message
  and keep it identical in every language and variant.
- The model in `variants[].model` / `default_model` also selects the LLM provider
  (`gpt-*`/`o*` → OpenAI/Azure, `claude-*` → Anthropic; see `service-internals.md`).
- Inspect what the plugin will get:
  `GET /agents/{key}/prompt?project_key=<key>&language=de` (Swagger at `/docs`).
