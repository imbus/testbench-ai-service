"""What the console needs to know about an agent class: the JSON schema of its
``args`` and a typed sample of its ``agent.*`` template context."""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from testbench_ai_service.models.config import AgentConfig


@dataclass(frozen=True)
class AgentInfo:
    args_schema: dict[str, Any] | None
    context_sample: dict[str, Any]
    agent_class: type


def import_agent_class(class_path: str) -> type:
    """Import *class_path* (``package.module.ClassName``).

    Raises:
        ValueError: *class_path* is malformed or cannot be imported.
    """
    try:
        module_path, class_name = class_path.rsplit(".", 1)
    except ValueError as e:
        raise ValueError(
            "'class_path' must be a valid import path, e.g. 'package.module.ClassName'."
        ) from e
    try:
        module = importlib.import_module(module_path)
        agent_class: type = getattr(module, class_name)
        return agent_class
    except (ImportError, AttributeError) as e:
        raise ValueError(f"cannot import '{class_name}' from '{module_path}': {e}") from e


def _args_schema(agent_class: type) -> dict[str, Any] | None:
    args_class = getattr(agent_class, "ARGS_CLASS", None)
    if not (isinstance(args_class, type) and issubclass(args_class, BaseModel)):
        return None
    try:
        return args_class.model_json_schema()
    except Exception:  # the class itself is used for validation; the schema is informative
        return None


def agent_info(agent: AgentConfig) -> AgentInfo:
    """Describe the agent class of *agent*.

    Raises:
        ValueError: The agent class cannot be imported.
    """
    # Imported here: webui.agent_context imports this module.
    from testbench_ai_service.webui.agent_context import agent_data_sample  # noqa: PLC0415

    agent_class = import_agent_class(agent.class_path)
    data_class = getattr(agent_class, "AGENT_DATA_CLASS", None)
    return AgentInfo(
        args_schema=_args_schema(agent_class),
        context_sample=agent_data_sample(data_class) if data_class is not None else {},
        agent_class=agent_class,
    )
