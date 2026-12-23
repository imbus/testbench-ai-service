"""Claude Code hooks: where documents go, and screenshots after a console change.

Modes (first argument), wired up in ``.claude/settings.json``:

* ``guard-docs``   PreToolUse of Write/Edit: no working documents (ADRs, plans, specs) under
                   ``docs/``; a new ``docs/*.md`` needs the user's confirmation.
* ``after-edit``   PostToolUse of Write/Edit: note console sources and images the session edits.
* ``stop``         remind once when console sources changed but no image in
                   ``docs/web-console/images/`` did.

Reads the hook event as JSON from stdin. Standard library only.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

DOCS_WORKING_DIRS = re.compile(
    r"^docs/(.+/)?(adr|adrs|decisions?|plans?|specs?|superpowers|notes)/", re.I
)
CONSOLE_SOURCE = re.compile(r"^frontend/src/(?!.*\.test\.)")
CONSOLE_IMAGES = re.compile(r"^docs/web-console/images/")


def relative(event: dict[str, Any], file_path: str) -> str | None:
    """*file_path* relative to the checkout it is in: a session that entered a worktree edits
    files below ``.claude/worktrees/<name>`` of the folder it started in."""
    if not file_path:
        return None
    path = Path(file_path).resolve()
    folder = path.parent
    while not folder.is_dir() and folder != folder.parent:  # a new file in a new folder
        folder = folder.parent
    top = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=folder,
        capture_output=True,
        text=True,
        check=False,
    ).stdout.strip()
    root = Path(top or os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or ".").resolve()
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return None


def decide(decision: str, reason: str) -> None:
    hook = {"hookEventName": "PreToolUse", "permissionDecision": decision}
    print(json.dumps({"hookSpecificOutput": {**hook, "permissionDecisionReason": reason}}))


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


def after_edit(event: dict[str, Any]) -> None:
    rel = relative(event, event.get("tool_input", {}).get("file_path") or "")
    if not rel:
        return
    path = marker(event)
    state = json.loads(path.read_text()) if path.exists() else {"source": [], "images": False}
    if CONSOLE_IMAGES.match(rel):
        state["images"] = True
    elif CONSOLE_SOURCE.match(rel) and rel not in state["source"]:
        state["source"].append(rel)
    else:
        return
    path.write_text(json.dumps(state))


def stop(event: dict[str, Any]) -> None:
    path = marker(event)
    if event.get("stop_hook_active") or not path.exists():
        return
    state = json.loads(path.read_text())
    path.unlink()
    if state["source"] and not state["images"]:
        files = ", ".join(state["source"][:5])
        reason = (
            f"Console files changed this session ({files}) but no image in "
            "docs/web-console/images/ was updated. If the change is visible in the console, "
            "recapture the affected images with the console-screenshots skill; otherwise say in "
            "one line why none are affected."
        )
        print(json.dumps({"decision": "block", "reason": reason}))


HANDLERS = {"guard-docs": guard_docs, "after-edit": after_edit, "stop": stop}


def main() -> int:
    handler = HANDLERS.get(sys.argv[1] if len(sys.argv) > 1 else "")
    if handler is None:
        print(__doc__, file=sys.stderr)
        return 1
    handler(json.load(sys.stdin))
    return 0


if __name__ == "__main__":
    sys.exit(main())
