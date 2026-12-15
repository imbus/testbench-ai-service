"""The ``args`` an agent accepts, described as form fields for the console.

An agent declares its ``args`` table as a Pydantic ``ARGS_CLASS``. The console
renders that table as a form in two places: on the agent's own screen (global
and per project) and on a project's overview of all its agents. It needs a
typed field per key, not a raw JSON schema -- so the schema is translated here,
once for every agent.

Only shapes a form can edit become editable fields: strings, numbers,
booleans, string enums and string lists, each optionally nullable. Anything
else (unions of several types, lists of tables, free dicts) is reported as
``other``, which the console shows read-only with a pointer to config.toml.
One level of nested table (``args.embedding``) is flattened into dotted names,
because project overrides merge such a table key by key.
"""

from typing import Any, Literal

from pydantic import BaseModel, Field

from testbench_ai_service.models.config import AgentConfig
from testbench_ai_service.utils.redaction import looks_like_credential_key

ArgType = Literal["string", "integer", "number", "boolean", "enum", "list", "other"]

_SIMPLE_TYPES: dict[str, ArgType] = {
    "string": "string",
    "integer": "integer",
    "number": "number",
    "boolean": "boolean",
}

#: How deep nested tables are flattened; deeper ones are shown as ``other``.
_MAX_NESTING = 1


class AgentArgField(BaseModel):
    """One key of an agent's ``args`` table."""

    name: str = Field(description="Key below 'args'; dotted for a nested table.")
    type: ArgType
    title: str | None = None
    description: str | None = None
    default: Any = None
    has_default: bool = Field(
        default=False, description="Whether the agent falls back to 'default' when unset."
    )
    required: bool = Field(default=False, description="Whether the global args table must set it.")
    nullable: bool = False
    choices: list[str] | None = None
    secret: bool = Field(
        default=False, description="A credential: the console never shows its value."
    )


class AgentArgsSchema(BaseModel):
    """What the console knows about one agent's ``args``."""

    available: bool = Field(description="False when the agent class could not be imported.")
    reason: str | None = None
    fields: list[AgentArgField] = Field(default_factory=list)


class AgentArgsResponse(BaseModel):
    agents: dict[str, AgentArgsSchema]


def _deref(node: dict[str, Any], defs: dict[str, Any]) -> dict[str, Any]:
    """Follow ``$ref`` into ``$defs``; keys next to the ``$ref`` (``default``) win."""
    seen: set[str] = set()
    while "$ref" in node:
        ref = node["$ref"]
        name = ref.rsplit("/", 1)[-1] if isinstance(ref, str) else ""
        target = defs.get(name)
        if name in seen or not isinstance(target, dict):
            return {key: value for key, value in node.items() if key != "$ref"}
        seen.add(name)
        node = {**target, **{key: value for key, value in node.items() if key != "$ref"}}
    return node


def _unwrap(prop: dict[str, Any], defs: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """The single non-null shape of *prop*, and whether ``null`` is allowed too.

    A union of several non-null shapes has no form control; it comes back as
    an empty shape, which classifies as ``other``.
    """
    node = _deref(prop, defs)
    for key in ("anyOf", "oneOf"):
        options = node.get(key)
        if not isinstance(options, list):
            continue
        resolved = [_deref(option, defs) for option in options if isinstance(option, dict)]
        non_null = [option for option in resolved if option.get("type") != "null"]
        nullable = len(non_null) < len(resolved)
        return (non_null[0] if len(non_null) == 1 else {}), nullable
    return node, False


def _classify(node: dict[str, Any]) -> tuple[ArgType, list[str] | None]:
    enum = node.get("enum")
    if isinstance(enum, list):
        if enum and all(isinstance(choice, str) for choice in enum):
            return "enum", list(enum)
        return "other", None
    kind = node.get("type")
    if isinstance(kind, str) and kind in _SIMPLE_TYPES:
        return _SIMPLE_TYPES[kind], None
    if kind == "array":
        items = node.get("items")
        if isinstance(items, dict) and items.get("type") == "string":
            return "list", None
    return "other", None


def _is_table(node: dict[str, Any]) -> bool:
    return node.get("type") == "object" and isinstance(node.get("properties"), dict)


def _fields(
    schema: dict[str, Any], defs: dict[str, Any], prefix: str, depth: int
) -> list[AgentArgField]:
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return []
    required = set(schema.get("required") or [])
    fields: list[AgentArgField] = []
    for key, raw in properties.items():
        if not isinstance(raw, dict):
            continue
        name = f"{prefix}{key}"
        node, nullable = _unwrap(raw, defs)
        if _is_table(node) and depth < _MAX_NESTING:
            fields.extend(_fields(node, defs, f"{name}.", depth + 1))
            continue
        merged = _deref(raw, defs)
        kind, choices = _classify(node)
        fields.append(
            AgentArgField(
                name=name,
                type=kind,
                title=merged.get("title") or node.get("title"),
                description=merged.get("description") or node.get("description"),
                default=merged.get("default"),
                has_default="default" in merged,
                required=key in required and depth == 0,
                nullable=nullable,
                choices=choices,
                secret=looks_like_credential_key(key),
            )
        )
    return fields


def describe_args_schema(schema: dict[str, Any] | None) -> list[AgentArgField]:
    """Translate the JSON schema of an ``ARGS_CLASS`` into form fields, in schema order."""
    if not isinstance(schema, dict):
        return []
    defs = schema.get("$defs")
    return _fields(schema, defs if isinstance(defs, dict) else {}, "", 0)


def describe_agent_args(agent: AgentConfig) -> AgentArgsSchema:
    """Describe the ``args`` of *agent*, without ever raising.

    An agent whose class cannot be described is reported as unavailable with
    the reason, so one broken agent never takes the whole form down.
    """
    # Imported here: agents.info -> webui.agent_context, and the webui package
    # is imported while the config module is still loading.
    from testbench_ai_service.agents.info import agent_info  # noqa: PLC0415

    try:
        info = agent_info(agent)
    except ValueError as e:
        return AgentArgsSchema(available=False, reason=str(e))
    if info.args_schema is None:
        if getattr(info.agent_class, "ARGS_CLASS", None) is None:
            # Declares no args at all: nothing to edit, and nothing missing.
            return AgentArgsSchema(available=True)
        return AgentArgsSchema(available=False, reason="The agent's args schema is unknown.")
    return AgentArgsSchema(available=True, fields=describe_args_schema(info.args_schema))
