"""Claude Code hooks of this project. Wired up in .claude/settings.json.

Usage: python harness.py <session-start | guard-push | guard-docs | after-edit | stop>
Reads the hook event as JSON from stdin. Standard library only.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

SEGMENTS = re.compile(r"&&|\|\||[;&|\n]")
GIT_OPTIONS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}
DOCS_WORKING_DIRS = re.compile(
    r"^docs/(.+/)?(adr|adrs|decisions?|plans?|specs?|superpowers|notes)/", re.I
)
CONSOLE_SOURCE = re.compile(r"^frontend/src/(?!.*\.test\.)")
CONSOLE_IMAGES = re.compile(r"^docs/web-console/images/")
PRETTIER_FILES = re.compile(r"^frontend/src/.+\.(tsx?|jsx?|mjs|css|json|md)$")

#: Run before every Bash command (CLAUDE_ENV_FILE). Inside .claude/worktrees/<name>, uv uses a
#: venv on a short path per worktree: a nested .venv exceeds Windows MAX_PATH and silently
#: loses deep files of the anthropic package. Shell logic, so the PowerShell tool ignores it.
VENV_SNIPPET = """# tbai: short uv venv per worktree
case "$PWD" in
  */.claude/worktrees/*)
    _tbai_wt="${PWD##*/.claude/worktrees/}"
    export UV_PROJECT_ENVIRONMENT="${LOCALAPPDATA:-$HOME/.cache}/tbai-venvs/${_tbai_wt%%/*}"
    unset VIRTUAL_ENV _tbai_wt ;;
esac
"""


def project_dir(event: dict[str, Any]) -> Path:
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or ".").resolve()


def relative(event: dict[str, Any], file_path: str) -> str | None:
    try:
        return Path(file_path).resolve().relative_to(project_dir(event)).as_posix()
    except ValueError:
        return None


def decide(decision: str, reason: str) -> None:
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": decision,
                    "permissionDecisionReason": reason,
                }
            }
        )
    )


def git_subcommand(segment: str) -> str | None:
    try:
        words = shlex.split(segment, posix=True)
    except ValueError:
        words = segment.split()
    words = [w for w in words if "=" not in w or w.startswith("-")]  # drop VAR=x prefixes
    if not words or Path(words[0]).stem.lower() != "git":
        return None
    rest = iter(words[1:])
    for word in rest:
        if word in GIT_OPTIONS_WITH_VALUE:
            next(rest, None)
        elif not word.startswith("-"):
            return word
    return None


def session_start(event: dict[str, Any]) -> None:
    env_file = os.environ.get("CLAUDE_ENV_FILE")
    if not env_file:
        return
    path = Path(env_file)
    if VENV_SNIPPET not in (path.read_text(encoding="utf-8") if path.exists() else ""):
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(VENV_SNIPPET)


def guard_push(event: dict[str, Any]) -> None:
    command = event.get("tool_input", {}).get("command", "")
    if any(git_subcommand(part) == "push" for part in SEGMENTS.split(command)):
        decide(
            "deny",
            "This project never pushes from Claude: commit locally and leave the push to the user.",
        )


def guard_docs(event: dict[str, Any]) -> None:
    file_path = event.get("tool_input", {}).get("file_path") or ""
    rel = relative(event, file_path)
    if not rel or not rel.startswith("docs/"):
        return
    if DOCS_WORKING_DIRS.match(rel):
        decide(
            "deny",
            "docs/ holds product documentation only. ADRs go to adr/, plans to plans/ "
            "(untracked), other working notes outside the repo.",
        )
    elif event.get("tool_name") == "Write" and rel.endswith(".md") and not Path(file_path).exists():
        decide(
            "ask",
            f"New file {rel} in docs/: confirm it is product documentation, not a working document.",
        )


def marker(event: dict[str, Any]) -> Path:
    session = re.sub(r"[^\w-]", "", str(event.get("session_id", "unknown")))
    return Path(tempfile.gettempdir()) / f"claude-tbai-console-{session}.json"


def note_console_edit(event: dict[str, Any], rel: str) -> None:
    path = marker(event)
    state = json.loads(path.read_text()) if path.exists() else {"source": [], "images": False}
    if CONSOLE_IMAGES.match(rel):
        state["images"] = True
    elif CONSOLE_SOURCE.match(rel) and rel not in state["source"]:
        state["source"].append(rel)
    else:
        return
    path.write_text(json.dumps(state))


def ruff() -> list[str] | None:
    if found := shutil.which("ruff"):
        return [found]
    if found := shutil.which("uvx"):
        return [found, "ruff"]
    return None


def prettier(project: Path) -> Path | None:
    """Prettier of this checkout's frontend, else of the main checkout (worktrees lack node_modules)."""
    roots = [project]
    common = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        cwd=project,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    if common:
        roots.append(Path(common).parent)
    for root in roots:
        candidate = root / "frontend" / "node_modules" / "prettier" / "bin" / "prettier.cjs"
        if candidate.exists():
            return candidate
    return None


def format_python(project: Path, file_path: str) -> str | None:
    if not (cmd := ruff()):
        return None
    run = {"cwd": project, "capture_output": True, "text": True, "timeout": 60}
    subprocess.run([*cmd, "format", "--quiet", file_path], check=False, **run)
    result = subprocess.run(
        [*cmd, "check", "--output-format", "concise", file_path], check=False, **run
    )
    if result.returncode != 0 and result.stdout.strip():
        return (
            "ruff findings in the edited file (fix those your change introduced; "
            "main has older ones):\n" + result.stdout.strip()
        )
    return None


def format_frontend(project: Path, file_path: str) -> str | None:
    node = shutil.which("node")
    if not node or not (cli := prettier(project)):
        return None
    result = subprocess.run(
        [node, str(cli), "--write", "--log-level", "warn", file_path],
        cwd=project / "frontend",
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if result.returncode != 0:
        return "prettier failed on the edited file:\n" + (result.stderr or result.stdout).strip()
    return None


def after_edit(event: dict[str, Any]) -> None:
    file_path = event.get("tool_input", {}).get("file_path") or ""
    rel = relative(event, file_path)
    if not rel:
        return
    note_console_edit(event, rel)
    if not Path(file_path).exists():
        return
    project = project_dir(event)
    if rel.endswith(".py"):
        context = format_python(project, file_path)
    elif PRETTIER_FILES.match(rel):
        context = format_frontend(project, file_path)
    else:
        return
    if context:
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PostToolUse",
                        "additionalContext": context,
                    }
                }
            )
        )


def stop(event: dict[str, Any]) -> None:
    path = marker(event)
    if event.get("stop_hook_active") or not path.exists():
        return
    state = json.loads(path.read_text())
    path.unlink()
    if state["source"] and not state["images"]:
        files = ", ".join(state["source"][:5])
        print(
            json.dumps(
                {
                    "decision": "block",
                    "reason": f"Console files changed this session ({files}) but no image in "
                    "docs/web-console/images/ was updated. If the change is visible in the "
                    "console, recapture the affected images with the console-screenshots skill; "
                    "otherwise say in one line why none are affected.",
                }
            )
        )


HANDLERS = {
    "session-start": session_start,
    "guard-push": guard_push,
    "guard-docs": guard_docs,
    "after-edit": after_edit,
    "stop": stop,
}


def main() -> int:
    handler = HANDLERS.get(sys.argv[1] if len(sys.argv) > 1 else "")
    if handler is None:
        print(__doc__, file=sys.stderr)
        return 1
    handler(json.load(sys.stdin))
    return 0


if __name__ == "__main__":
    sys.exit(main())
