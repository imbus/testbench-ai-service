"""Migrate a ``config.toml`` of the ``prompt.yaml`` era to agent definitions (ADR 0004).

Before, an agent block named ``endpoint_path``, ``class_path`` and a ``[prompt]``
table (``file``, ``variant``, ``vars``); now the agent definition (``agent.yaml``)
holds the endpoint and the class, and a block keeps only ``enabled``,
``agent_file`` and ``args``, plus ``variant`` in a project override.

``migrate_config_file`` runs once at startup, before the config is validated,
and does nothing for a config that has nothing left to migrate. Otherwise it

1. plans every change and checks it can be made, so that a refusal leaves
   every file untouched;
2. backs ``config.toml`` up as ``config.toml.bak-<timestamp>``;
3. renames each ``prompt.yaml`` under ``prompts_dir`` to ``agent.yaml`` and
   inserts ``endpoint_path`` and ``class_path`` as text, so comments survive;
   a global ``variant`` becomes ``default_variant``, global ``vars`` become
   variable defaults, and a project's ``vars`` go into the project's fork,
   which is created when the project has none (writing variable defaults
   re-renders the file, and that drops its comments);
4. rewrites ``config.toml`` through ``tomlkit``, comments preserved.

It never writes into the agent definitions shipped inside the package: when
the config disagrees with them, it stops and asks for a ``prompts_dir``.
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import tomlkit
import yaml
from tomlkit.exceptions import TOMLKitError

from testbench_ai_service.log import logger

LEGACY_FILENAME = "prompt.yaml"
AGENT_FILENAME = "agent.yaml"
LEGACY_SCHEMA = "prompt.schema.json"
AGENT_SCHEMA = "agent.schema.json"
LANGUAGES = ("en", "de")

_PACKAGE_PROMPTS_DIR = (Path(__file__).parent / "prompts").resolve()
_FIRST_DEFINITION_KEY = re.compile(r"^(default_model|default_variant|variants):", re.M)

#: The built-in agents and the file they used before agent definitions.
_BUILTIN_DIRS = {
    "test_case_set_reviewer": "test_case_set_reviewer",
    "test_case_set_describer": "test_case_set_describer",
    "defect_explainer": "defect_explainer",
}


class MigrationError(Exception):
    """The config cannot be migrated without the operator's help."""


@dataclass
class _FileEdit:
    """The changes to one agent definition file."""

    source: Path
    target: Path
    endpoint_path: str | None = None
    class_path: str | None = None
    default_variant: str | None = None
    var_defaults: dict[str, Any] = field(default_factory=dict)


@dataclass
class _ForkToCreate:
    """A project that sets ``vars`` but has no fork: one is created for it."""

    project: str
    agent_key: str
    language: str
    source: Path
    var_defaults: dict[str, Any]
    block: Any


@dataclass
class _Plan:
    edits: dict[Path, _FileEdit] = field(default_factory=dict)
    forks: list[_ForkToCreate] = field(default_factory=list)
    config_changed: bool = False
    log: list[str] = field(default_factory=list)

    def edit(self, source: Path, target: Path) -> _FileEdit:
        existing = self.edits.get(source)
        if existing is None:
            existing = self.edits[source] = _FileEdit(source=source, target=target)
        return existing


def migrate_config_file(config_path: Path, prefix: str) -> bool:
    """Migrate *config_path* and the agent definitions it names, if needed.

    Returns:
        Whether anything was changed.

    Raises:
        MigrationError: The config disagrees with a definition shipped in the
            package, or a fork that is needed cannot be created.
    """
    try:
        config_text, config_newline = _read(config_path)
        document = tomlkit.parse(config_text)
    except (TOMLKitError, OSError, UnicodeDecodeError):
        return False  # the loader reports it
    section = document.get(prefix)
    if not isinstance(section, dict):
        return False

    prompts_dir = Path(section.get("prompts_dir") or _PACKAGE_PROMPTS_DIR)
    language = str(section.get("language") or "de")
    if not prompts_dir.is_dir():
        return False  # the loader reports it

    plan = _Plan()
    endpoints = _plan_agents(section, prompts_dir, language, plan)
    _plan_projects(section, prompts_dir, language, endpoints, plan)
    _plan_legacy_files(prompts_dir, plan)

    if not plan.config_changed and not plan.edits and not plan.forks:
        return False

    backup = config_path.with_name(
        f"{config_path.name}.bak-{datetime.now().astimezone().strftime('%Y%m%d-%H%M%S')}"
    )
    shutil.copy2(config_path, backup)
    logger.warning(
        "Migrating '%s' to agent definitions (agent.yaml); a backup is at '%s'.",
        config_path,
        backup,
    )
    _migrate_schema(prompts_dir)
    for edit in plan.edits.values():
        _apply_edit(edit, prompts_dir)
    for fork in plan.forks:
        _create_fork(fork, prompts_dir, plan)
    _write(config_path, tomlkit.dumps(document), config_newline)
    for line in plan.log:
        logger.warning("Migration: %s", line)
    return True


def _plan_agents(
    section: Any, prompts_dir: Path, language: str, plan: _Plan
) -> dict[str, tuple[str, str]]:
    """Plan the global agent blocks; return each agent's endpoint and class."""
    agents = section.get("agents")
    agents = agents if isinstance(agents, dict) else {}
    endpoints: dict[str, tuple[str, str]] = {}
    for key in dict.fromkeys([*_BUILTIN_DIRS, *agents]):
        block = agents.get(key)
        block = block if isinstance(block, dict) else None
        if block is not None and "agent_file" in block and not _has_legacy_keys(block):
            continue
        legacy = _legacy_prompt(block)
        old_file = _old_file(key, legacy)
        builtin = _builtin_definition(key) or {}
        endpoint = (block or {}).get("endpoint_path") or builtin.get("endpoint_path")
        class_path = (block or {}).get("class_path") or builtin.get("class_path")
        if old_file is None or not endpoint or not class_path:
            continue
        endpoints[key] = (str(endpoint), str(class_path))
        new_file = _renamed(old_file)
        found = _plan_definition_files(
            key, prompts_dir, old_file, new_file, endpoints[key], block, plan
        )
        if not found and block is not None and block.get("enabled", True):
            plan.log.append(
                f"agent '{key}': no agent definition found for '{old_file}' under "
                f"'{prompts_dir}'; only config.toml was migrated."
            )
        if block is not None:
            _rewrite_block(block, new_file)
            plan.config_changed = True
            plan.log.append(
                f"agent '{key}': endpoint_path and class_path moved into '{new_file}'; "
                f"config.toml now names agent_file = '{new_file.as_posix()}'."
            )
    return endpoints


def _plan_definition_files(  # noqa: PLR0917 - one call site, all of it is context
    key: str,
    prompts_dir: Path,
    old_file: Path,
    new_file: Path,
    endpoint_and_class: tuple[str, str],
    block: Any,
    plan: _Plan,
) -> bool:
    """Plan the edits of every language's definition of a global agent; whether any exists.

    A definition that is already an ``agent.yaml`` naming its endpoint and class
    is only changed when ``config.toml`` still carries values for it: otherwise
    it belongs to an agent migrated before, and its values are the operator's.
    """
    endpoint, class_path = endpoint_and_class
    legacy = _legacy_prompt(block)
    from_config = block is not None and _has_legacy_keys(block)
    found = False
    for source, target in _candidates(prompts_dir, old_file, new_file, LANGUAGES):
        found = True
        if source == target and not from_config and _is_complete(source):
            continue
        if _inside_package(source):
            _check_package(source, key, endpoint, class_path, legacy)
            continue
        edit = plan.edit(source, target)
        edit.endpoint_path, edit.class_path = endpoint, class_path
        if legacy and legacy.get("variant"):
            edit.default_variant = str(legacy["variant"])
        if legacy and isinstance(legacy.get("vars"), dict):
            edit.var_defaults.update(_plain(legacy["vars"]))
    return found


def _plan_projects(
    section: Any,
    prompts_dir: Path,
    language: str,
    endpoints: dict[str, tuple[str, str]],
    plan: _Plan,
) -> None:
    """Plan the project overrides: forks, their endpoint and class, ``variant`` and ``vars``."""
    projects = section.get("projects")
    if not isinstance(projects, dict):
        return
    for project_name, project in projects.items():
        if not isinstance(project, dict) or not isinstance(project.get("agents"), dict):
            continue
        project_language = str(project.get("language") or language)
        for key, block in project["agents"].items():
            if _legacy_prompt(block) is None:
                continue
            _plan_project_agent(
                section, prompts_dir, project_name, project_language, key, block, endpoints, plan
            )


def _plan_project_agent(  # noqa: PLR0917 - one call site, all of it is context
    section: Any,
    prompts_dir: Path,
    project_name: str,
    project_language: str,
    key: str,
    block: Any,
    endpoints: dict[str, tuple[str, str]],
    plan: _Plan,
) -> None:
    """Plan one project override that still has a ``[prompt]`` table."""
    legacy = block["prompt"]
    endpoint, class_path = endpoints.get(key, (None, None))
    var_defaults = _plain(legacy["vars"]) if isinstance(legacy.get("vars"), dict) else {}
    file = legacy.get("file")
    if file:
        old_file = Path(str(file))
        new_file = _renamed(old_file)
        for source, target in _candidates(prompts_dir, old_file, new_file, (project_language,)):
            if _inside_package(source):
                raise MigrationError(
                    f"Project '{project_name}' points agent '{key}' at '{source}', a file "
                    "shipped with the service, which the migration does not change. Set "
                    "prompts_dir to a directory of your own and copy the prompts there "
                    "(testbench-ai-service init --prompts-dir)."
                )
            edit = plan.edit(source, target)
            if endpoint and class_path:
                edit.endpoint_path, edit.class_path = endpoint, class_path
            edit.var_defaults.update(var_defaults)
        block["agent_file"] = new_file.as_posix()
    elif var_defaults:
        fork_source = _global_definition(section, key, prompts_dir, project_language)
        if fork_source is None or _inside_package(prompts_dir / project_language):
            raise MigrationError(
                f"Project '{project_name}' sets prompt variables for agent '{key}'. They now "
                "live in the agent definition, so the project needs a fork of its own, and it "
                "cannot be created under the prompts shipped with the service. Set prompts_dir "
                "to a directory of your own and copy the prompts there "
                "(testbench-ai-service init --prompts-dir)."
            )
        plan.forks.append(
            _ForkToCreate(project_name, key, project_language, fork_source, var_defaults, block)
        )
    if legacy.get("variant"):
        block["variant"] = str(legacy["variant"])
    del block["prompt"]
    plan.config_changed = True
    plan.log.append(f"project '{project_name}', agent '{key}': [prompt] table migrated.")


def _plan_legacy_files(prompts_dir: Path, plan: _Plan) -> None:
    """Rename any ``prompt.yaml`` left under *prompts_dir*, such as an unconfigured fork.

    Such a file belongs to no agent the config names, so there is nothing to
    fill in its ``endpoint_path`` and ``class_path`` from: it is only renamed,
    and it needs them before an agent can use it.
    """
    if _inside_package(prompts_dir):
        return
    for source in prompts_dir.glob(f"*/*/{LEGACY_FILENAME}"):
        if source in plan.edits:
            continue
        plan.edit(source, source.with_name(AGENT_FILENAME))


def _read(path: Path) -> tuple[str, str]:
    """The text of *path* and the line ending it uses, so a rewrite can keep it."""
    raw = path.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in raw else "\n"
    return raw.replace("\r\n", "\n"), newline


def _write(path: Path, text: str, newline: str) -> None:
    path.write_text(text, encoding="utf-8", newline=newline)


def _is_complete(path: Path) -> bool:
    """Whether the agent definition at *path* names its endpoint and class."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError):
        return False
    return (
        isinstance(data, dict) and bool(data.get("endpoint_path")) and bool(data.get("class_path"))
    )


def _legacy_prompt(block: Any) -> Any:
    if not isinstance(block, dict):
        return None
    legacy = block.get("prompt")
    return legacy if isinstance(legacy, dict) else None


def _has_legacy_keys(block: Any) -> bool:
    return any(key in block for key in ("endpoint_path", "class_path", "prompt"))


def _old_file(key: str, legacy: Any) -> Path | None:
    if legacy is not None and legacy.get("file"):
        return Path(str(legacy["file"]))
    if key in _BUILTIN_DIRS:
        return Path(_BUILTIN_DIRS[key]) / LEGACY_FILENAME
    return None


def _renamed(file: Path) -> Path:
    return file.with_name(AGENT_FILENAME) if file.name == LEGACY_FILENAME else file


def _candidates(
    prompts_dir: Path, old_file: Path, new_file: Path, languages: tuple[str, ...]
) -> list[tuple[Path, Path]]:
    """The existing files *old_file* names, each with the path it is renamed to.

    A file that was already renamed (only the config was left) counts too, as
    its own target.
    """

    def existing(base: Path) -> tuple[Path, Path] | None:
        old, new = base / old_file, base / new_file
        if old.is_file():
            return old, new
        if new.is_file():
            return new, new
        return None

    if old_file.is_absolute():
        hit = existing(Path())
        return [hit] if hit else []
    found = [hit for lang in languages if (hit := existing(prompts_dir / lang))]
    if not found and (hit := existing(prompts_dir)):
        # prompts_dir/<file> is the fallback both resolvers use, e.g. for "<lang>/<fork>/..."
        found.append(hit)
    return found


def _inside_package(path: Path) -> bool:
    return path.resolve().is_relative_to(_PACKAGE_PROMPTS_DIR)


def _builtin_definition(key: str) -> dict[str, Any] | None:
    directory = _BUILTIN_DIRS.get(key)
    if directory is None:
        return None
    path = _PACKAGE_PROMPTS_DIR / "en" / directory / AGENT_FILENAME
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else None


def _check_package(source: Path, key: str, endpoint: Any, class_path: Any, legacy: Any) -> None:
    """Refuse a change the config asks for in a file shipped with the package."""
    shipped = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    problems = []
    if shipped.get("endpoint_path") != endpoint:
        problems.append(f"endpoint_path '{endpoint}' (shipped: '{shipped.get('endpoint_path')}')")
    if shipped.get("class_path") != class_path:
        problems.append(f"class_path '{class_path}' (shipped: '{shipped.get('class_path')}')")
    if legacy is not None and legacy.get("variant"):
        problems.append(f"prompt.variant '{legacy['variant']}'")
    if legacy is not None and legacy.get("vars"):
        problems.append("prompt.vars")
    if problems:
        raise MigrationError(
            f"Agent '{key}' sets {', '.join(problems)} in config.toml. These now live in the "
            f"agent definition, but '{source}' is shipped with the service and the migration "
            "does not change it. Set prompts_dir to a directory of your own and copy the "
            "prompts there (testbench-ai-service init --prompts-dir), then start again."
        )


def _plain(value: Any) -> Any:
    """A tomlkit value as plain Python."""
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return getattr(value, "unwrap", lambda: value)()


def _rewrite_block(block: Any, new_file: Path) -> None:
    """Drop the legacy keys from a global agent block and name its ``agent_file``."""
    for key in ("endpoint_path", "class_path"):
        if key in block:
            del block[key]
    if "prompt" in block:
        del block["prompt"]
    block["agent_file"] = new_file.as_posix()


def _global_definition(section: Any, key: str, prompts_dir: Path, language: str) -> Path | None:
    """The agent's own definition in *language*, as it will be after the migration."""
    agents = section.get("agents") or {}
    block = agents.get(key) if isinstance(agents, dict) else None
    file = (block or {}).get("agent_file") if isinstance(block, dict) else None
    if file is None and key in _BUILTIN_DIRS:
        file = Path(_BUILTIN_DIRS[key]) / AGENT_FILENAME
    if file is None:
        return None
    for path in (prompts_dir / language / str(file), prompts_dir / str(file)):
        if path.is_file() or path.with_name(LEGACY_FILENAME).is_file():
            return path
    return None


def _migrate_schema(prompts_dir: Path) -> None:
    """Put the agent definition schema into *prompts_dir* in place of the prompt schema."""
    if _inside_package(prompts_dir):
        return
    legacy = prompts_dir / LEGACY_SCHEMA
    if legacy.is_file():
        shutil.copy2(_PACKAGE_PROMPTS_DIR / AGENT_SCHEMA, prompts_dir / AGENT_SCHEMA)
        legacy.unlink()
        logger.warning("Migration: '%s' replaced by '%s'.", legacy, prompts_dir / AGENT_SCHEMA)


def _apply_edit(edit: _FileEdit, prompts_dir: Path) -> None:
    text, newline = _read(edit.source)
    text = text.replace(LEGACY_SCHEMA, AGENT_SCHEMA)
    if edit.endpoint_path is not None and edit.class_path is not None:
        text = _set_top_level(text, "endpoint_path", edit.endpoint_path)
        text = _set_top_level(text, "class_path", edit.class_path)
    if edit.default_variant is not None:
        text = _set_default_variant(text, edit.default_variant, edit.source)
    if edit.var_defaults:
        text = _with_var_defaults(text, edit.var_defaults, edit.target, prompts_dir)
    _write(edit.target, text, newline)
    if edit.source != edit.target:
        edit.source.unlink()
    logger.warning("Migration: wrote agent definition '%s'.", edit.target)


def _set_top_level(text: str, key: str, value: str) -> str:
    """Set a top-level scalar *key*, inserting it before the first prompt key if absent."""
    line = f"{key}: {json.dumps(value, ensure_ascii=False)}"
    existing = re.compile(rf"^{key}:.*$", re.M)
    if existing.search(text):
        return existing.sub(lambda _: line, text, count=1)
    match = _FIRST_DEFINITION_KEY.search(text)
    if match is None:
        return f"{text.rstrip()}\n{line}\n"
    return f"{text[: match.start()]}{line}\n{text[match.start() :]}"


def _set_default_variant(text: str, variant: str, source: Path) -> str:
    data = yaml.safe_load(text) or {}
    names = [v.get("name") for v in data.get("variants") or [] if isinstance(v, dict)]
    if variant not in names:
        logger.warning(
            "Migration: '%s' has no variant '%s'; its default_variant is left as it is.",
            source,
            variant,
        )
        return text
    return _set_top_level(text, "default_variant", variant)


def _with_var_defaults(
    text: str, var_defaults: dict[str, Any], target: Path, prompts_dir: Path
) -> str:
    """Set the default value of every variable *var_defaults* names, in every variant."""
    # Imported here: webui imports the service config, which imports this module.
    from testbench_ai_service.webui.prompt_io import (  # noqa: PLC0415
        document_to_yaml,
        schema_header,
    )

    data = yaml.safe_load(text) or {}
    applied = set()
    for variant in data.get("variants") or []:
        for name, declaration in (variant.get("vars") or {}).items():
            if name in var_defaults and isinstance(declaration, dict):
                declaration["default_value"] = var_defaults[name]
                applied.add(name)
    for name in sorted(set(var_defaults) - applied):
        logger.warning(
            "Migration: '%s' declares no variable '%s'; its value from config.toml is dropped.",
            target,
            name,
        )
    logger.warning(
        "Migration: prompt variables written into '%s'; comments in that file were dropped.",
        target,
    )
    return document_to_yaml(data, header=schema_header(target, prompts_dir))


def _create_fork(fork: _ForkToCreate, prompts_dir: Path, plan: _Plan) -> None:
    # Imported here: webui imports the service config, which imports this module.
    from fastapi import HTTPException  # noqa: PLC0415

    from testbench_ai_service.webui.fork import build_fork  # noqa: PLC0415

    try:
        fork_plan = build_fork(
            prompts_dir, fork.source, fork.language, fork.agent_key, None, fork.project
        )
    except HTTPException as e:
        raise MigrationError(
            f"Could not create a fork of agent '{fork.agent_key}' for project "
            f"'{fork.project}' to hold its prompt variables: {e.detail}"
        ) from e
    fork_plan.target_dir.mkdir(parents=True)
    for path, content in fork_plan.files.items():
        if isinstance(content, bytes):
            path.write_bytes(content)
        elif path.name == AGENT_FILENAME:
            text = _with_var_defaults(content, fork.var_defaults, path, prompts_dir)
            _write(path, text, "\n")
        else:
            _write(path, content, "\n")
    fork.block["agent_file"] = fork_plan.config_value
    plan.log.append(
        f"project '{fork.project}', agent '{fork.agent_key}': created fork "
        f"'{fork_plan.config_value}' for its prompt variables."
    )
