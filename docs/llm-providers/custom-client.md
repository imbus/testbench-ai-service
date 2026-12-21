---
sidebar_position: 5
title: Custom LLM Client
---

# Custom LLM Client

If none of the built-in providers fit your needs, you can plug in your own model through configuration. A custom model is a [Pydantic AI](https://pydantic.dev/docs/ai/) `Model`, so it works with structured answers like every other provider.

---

## Requirements

- The TestBench AI Service installed and a `config.toml` present
- A Python package containing your implementation, importable from the service's working directory

The standalone executable cannot load your own Python package. Use the Python installation for a custom model.

---

## 1. Implement the model

`class_path` names either a class derived from `pydantic_ai.models.Model` or a function that returns such a model. The service calls it with the model name as the first argument and the entries of `providers.custom` as keyword arguments:

```python
cls_or_function(model_name, **providers_custom)
```

Most in-house LLM APIs speak the OpenAI protocol. A function that builds a Pydantic AI model for it is then enough:

```python
# my_llm/models.py
import os

from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider


def inhouse_model(model_name: str, base_url: str) -> OpenAIChatModel:
    provider = OpenAIProvider(base_url=base_url, api_key=os.environ["INHOUSE_API_KEY"])
    return OpenAIChatModel(model_name, provider=provider)
```

For an API that speaks no protocol Pydantic AI knows, derive a class from `Model` and implement `request`; see [Custom models](https://pydantic.dev/docs/ai/models/overview/#custom-models) in the Pydantic AI documentation.

Read secrets such as API keys from the environment inside your code. Only settings without secrets belong in `config.toml`.

## 2. Make the module importable

Place your file so it is importable from the directory where the service is started. For example, put `my_llm/models.py` next to `config.toml`, or add its parent directory to `PYTHONPATH`:

```bash
# Windows
$env:PYTHONPATH = "C:\path\to\my_llm_parent"

# Linux / macOS
export PYTHONPATH="/path/to/my_llm_parent"
```

## 3. Register in `config.toml`

```toml
# config.toml
[testbench-ai-service.llm_config]
provider = "custom"
class_path = "my_llm.models.inhouse_model"
model = "inhouse-7b"

[testbench-ai-service.llm_config.providers.custom]
base_url = "https://llm.example.internal/v1"
```

`class_path` is the fully-qualified Python path of the class or function. With `provider = "custom"` every model runs on your model, except models starting with `gpt-`, an o-series name or `claude-`: they still go to OpenAI or Anthropic. To name your model explicitly, write it with the prefix `custom:`, for example `custom:inhouse-7b`.

`settings`, `model_settings`, `timeout` and `max_retries` apply to a custom model as to every other model; see [Model settings](../configuration.md#model-settings).

---

## Older custom clients (deprecated)

Up to version 1.4, a custom client was a class derived from `LLMClient` in `testbench_ai_service.llm.base`. Such a class still works: `class_path` may name it, and the service calls it as before with `api_key = None` and `timeout` and `max_retries` from `llm_config`, if set. It answers text only, so structured answers are requested through the prompt. When it is first used, the service logs a warning that this kind of client is deprecated.

Convert such a client into a `Model` when you next change it. If it wraps an OpenAI-compatible API, the function in [step 1](#1-implement-the-model) replaces it entirely.

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `ModuleNotFoundError` on startup | Module not on `sys.path` | Set `PYTHONPATH` or place the file in the working directory |
| `Class '...' not found in '...'` | Wrong class or function name in `class_path` | Verify the exact name in your file |
| `'class_path' '...' returned ..., not a pydantic-ai Model` | The function returns something else | Return a `pydantic_ai.models.Model` |
| `TypeError: ... unexpected keyword argument` | An entry of `providers.custom` is not a parameter of your class or function | Add the parameter or remove the entry |
| `Model 'custom:...' needs 'class_path'` | `class_path` is missing in the LLM config | Set `class_path` |
| Warning "LLMClient subclass, which is deprecated" | `class_path` names an older custom client | Convert it into a `Model`, see [Older custom clients](#older-custom-clients-deprecated) |
