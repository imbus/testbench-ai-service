# ruff: noqa: INP001 - a script, not a package
"""Claude Code hooks: format edited files and check changes before Claude finishes.

Modes (first argument), wired up in ``.claude/settings.json``:

* ``session-start``   remember the state of the checkout, so ``stop`` can tell what changed.
* ``edit``            format the edited file and report new lint errors in it.
* ``stop``            run ruff, mypy and the related tests on what the session changed.
* ``update-baseline`` not a hook: rewrite ``baseline.json`` (takes minutes, runs all unit tests).

``baseline.json`` lists the problems the code already had. Only problems missing from it are
reported. Exit code 2 hands stderr to Claude; every other outcome lets it carry on.

Standard library only: hooks run under any ``python``, the tools under the project's own.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

BASELINE = Path(__file__).with_name("baseline.json")
PACKAGE = "testbench_ai_service"
PRETTIER_SUFFIXES = {".ts", ".tsx", ".css"}
MAX_REPORTED = 25
TEST_TIMEOUT = 300
TOOL_TIMEOUT = 180
STATE_MAX_AGE = 14 * 24 * 3600
BLOCK = 2


class ToolError(Exception):
    """A tool could not run, so its check says nothing about the code."""


def run(args: list[str], cwd: Path, timeout: int = TOOL_TIMEOUT) -> tuple[int, str, str]:
    try:
        done = subprocess.run(
            args,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            env={**os.environ, "PYTHONIOENCODING": "utf-8", "NO_COLOR": "1"},
        )
    except subprocess.TimeoutExpired as e:
        raise ToolError(f"timed out after {timeout} s: {' '.join(args[:4])}") from e
    except OSError as e:
        raise ToolError(f"could not start {args[0]}: {e}") from e
    return done.returncode, done.stdout, done.stderr


def git(root: Path, *args: str) -> str:
    code, out, _ = run(["git", "-c", "core.quotepath=off", *args], root)
    return out.strip() if code == 0 else ""


def project_python(root: Path) -> str:
    """The project's interpreter; another checkout's may have different dependencies."""
    venvs = [root / ".venv"]
    if configured := os.environ.get("UV_PROJECT_ENVIRONMENT"):
        venvs.insert(0, root / configured)
    for venv in venvs:
        for candidate in (venv / "Scripts" / "python.exe", venv / "bin" / "python"):
            if candidate.is_file():
                return str(candidate)
    raise ToolError("no .venv in this checkout (create it with: uv sync --all-extras)")


def node_tool(root: Path, script: str) -> list[str]:
    path = root / "frontend" / "node_modules" / script
    if not path.is_file():
        raise ToolError("frontend/node_modules is missing (run: npm ci in frontend/)")
    return ["node", str(path)]


# --- Checks: each returns problems as stable strings without line numbers ------------------


def ruff_problems(root: Path, files: Iterable[str]) -> dict[str, list[str]]:
    """Problem key -> places. Formatting counts as a problem, too."""
    files = list(files)
    if not files:
        return {}
    ruff = [project_python(root), "-m", "ruff"]
    code, out, err = run([*ruff, "check", "--force-exclude", "--output-format=json", *files], root)
    if code not in (0, 1):
        raise ToolError(f"ruff failed: {err.strip()[-300:]}")
    problems: dict[str, list[str]] = {}
    for item in json.loads(out or "[]"):
        path = Path(item["filename"]).relative_to(root).as_posix()
        key = f"{path}: {item['code']} {item['message']}"
        problems.setdefault(key, []).append(f"line {item['location']['row']}")
    _, out, _ = run([*ruff, "format", "--check", "--force-exclude", *files], root)
    for line in out.splitlines():
        if line.startswith("Would reformat: "):
            path = line.removeprefix("Would reformat: ").replace("\\", "/")
            problems[f"{path}: not formatted (ruff format)"] = [""]
    return problems


def mypy_problems(root: Path) -> dict[str, list[str]]:
    args = ["--no-pretty", "--no-error-summary", "--no-color-output"]
    code, out, err = run([project_python(root), "-m", "mypy", *args], root)
    if code not in (0, 1):
        raise ToolError(f"mypy failed: {(err or out).strip()[-300:]}")
    problems: dict[str, list[str]] = {}
    for line in out.splitlines():
        if match := re.match(r"(.+?):(\d+)(?::\d+)?: error: (.*)", line):
            path = match[1].replace("\\", "/")
            problems.setdefault(f"{path}: {match[3]}", []).append(f"line {match[2]}")
    return problems


def pytest_problems(
    root: Path, targets: Iterable[str], timeout: int = TEST_TIMEOUT
) -> dict[str, list[str]]:
    targets = list(targets)
    if not targets:
        return {}
    args = ["-q", "-rfE", "--tb=no", "-W", "ignore", *targets]
    code, out, err = run([project_python(root), "-m", "pytest", *args], root, timeout)
    problems: dict[str, list[str]] = {}
    for line in out.splitlines():
        if match := re.match(r"(?:FAILED|ERROR) (tests\S*/.*?)(?: - (.*))?$", line):
            problems[match[1]] = [match[2] or ""]
    # 5: no tests collected, e.g. all deselected.
    if code not in (0, 5) and not problems:
        raise ToolError(f"pytest failed: {(err or out).strip()[-300:]}")
    return problems


def tsc_problems(root: Path) -> dict[str, list[str]]:
    """Type errors of the frontend. It has no baseline: it is clean."""
    code, out, err = run([*node_tool(root, "typescript/bin/tsc"), "-b"], root / "frontend")
    return {(out or err).strip()[-2000:]: [""]} if code else {}


def vitest_problems(root: Path, files: list[str]) -> dict[str, list[str]]:
    """Failures in the Vitest files that import *files*."""
    existing = [f.removeprefix("frontend/") for f in files if (root / f).is_file()]
    if not existing:
        return {}
    vitest = node_tool(root, "vitest/vitest.mjs")
    args = ["related", "--run", "--passWithNoTests", "--reporter=dot", "--testTimeout=30000"]
    code, out, err = run([*vitest, *args, *existing], root / "frontend", TEST_TIMEOUT)
    return {(err or out).strip()[-3000:]: [""]} if code else {}


# --- Baseline ------------------------------------------------------------------------------


def load_baseline() -> dict[str, dict[str, int]]:
    try:
        data: dict[str, dict[str, int]] = json.loads(BASELINE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data


def new_problems(found: dict[str, list[str]], known: dict[str, int]) -> list[str]:
    """Problems beyond the known number of each; lines help to find them."""
    return [
        f"{key}" + (f"  ({', '.join(filter(None, places))})" if any(places) else "")
        for key, places in found.items()
        if len(places) > known.get(key, 0)
    ]


def update_baseline(root: Path) -> int:
    found = {
        "ruff": ruff_problems(root, ["."]),
        "mypy": mypy_problems(root),
        "pytest": pytest_problems(root, ["tests/unit"], timeout=3600),
    }
    counts = {
        tool: {key: len(places) for key, places in sorted(problems.items())}
        for tool, problems in found.items()
    }
    BASELINE.write_text(json.dumps(counts, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print({tool: Counter(problems).total() for tool, problems in counts.items()})
    return 0


# --- What the session changed --------------------------------------------------------------


def digest(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return "missing"


def digests(root: Path, names: Iterable[str]) -> dict[str, str]:
    return {name: digest(root / name) for name in sorted(set(names))}


def uncommitted_files(root: Path) -> list[str]:
    names = git(root, "diff", "--name-only", "--no-renames", "HEAD").splitlines()
    return names + git(root, "ls-files", "--others", "--exclude-standard").splitlines()


def committed_files(root: Path, base: str) -> list[str]:
    """Files of the commits made since *base*, without what merges and pulls brought in."""
    args = ["log", "--first-parent", "--no-merges", "--no-renames", "--name-only", "--format="]
    revisions = [f"{base}..HEAD"]
    if git(root, "rev-parse", "--verify", "--quiet", "origin/main"):
        revisions.append("^origin/main")
    return [name for name in git(root, *args, *revisions).splitlines() if name]


def state_file(root: Path, session: str) -> Path:
    git_dir = root / git(root, "rev-parse", "--git-dir")
    safe_name = re.sub(r"[^\w-]", "_", session)
    return git_dir / "claude-checks" / f"{safe_name}.json"


def load_state(root: Path, session: str) -> dict[str, Any] | None:
    try:
        state: dict[str, Any] = json.loads(state_file(root, session).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return state


def ensure_state(root: Path, session: str, edited: str | None = None) -> None:
    """Remember the checkout as this session first saw it: its commit and uncommitted files.

    *edited* is the file whose edit led here. It is the session's own work, although it is
    uncommitted by now.
    """
    if load_state(root, session):
        return
    dirty = digests(root, uncommitted_files(root))
    dirty.pop(edited or "", None)
    save_state(root, session, {"base": git(root, "rev-parse", "HEAD"), "dirty": dirty})
    for old in state_file(root, session).parent.glob("*.json"):
        if time.time() - old.stat().st_mtime > STATE_MAX_AGE:
            old.unlink(missing_ok=True)


def save_state(root: Path, session: str, state: dict[str, Any]) -> None:
    path = state_file(root, session)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state), encoding="utf-8")


def is_ancestor(root: Path, commit: str) -> bool:
    return bool(commit) and git(root, "merge-base", commit, "HEAD") == commit


def session_base(root: Path, base: str) -> str:
    """The commit this session's work starts from: *base*, or where it switched branches."""
    if is_ancestor(root, base):
        return base
    for line in git(root, "log", "-g", "--format=%H %gs", "HEAD").splitlines():
        commit, _, action = line.partition(" ")
        if action.startswith("checkout: moving"):
            return commit if is_ancestor(root, commit) else "HEAD"
    return "HEAD"


def session_changes(root: Path, state: dict[str, Any]) -> dict[str, str]:
    names = uncommitted_files(root) + committed_files(root, session_base(root, state["base"]))
    dirty = state["dirty"]
    return {f: h for f, h in digests(root, names).items() if dirty.get(f) != h}


def tests_for_source(unit: Path, path: Path) -> set[Path]:
    """Tests for a file of the package, e.g. ``llm/factory.py`` -> ``llm/test_factory.py``."""
    parts = path.parts[1:-1]
    found: set[Path] = set()
    if path.suffix == ".py":
        found.update(unit.joinpath(*parts).glob(f"test_{path.stem}*.py"))
        found.update(unit.glob(f"test_{path.stem}*.py"))
    area = parts[0] if parts else ""
    if area in ("prompts", "templates"):
        found.update({unit / "test_agent_definitions.py", unit / "test_prompt_data_tags.py"})
    # agents/<agent>/..., prompts/<lang>/<agent>/... and templates/<lang>/<agent>/...
    position = {"agents": 1, "prompts": 2, "templates": 2}.get(area)
    if position and len(parts) > position:
        found.update((unit / "agents" / parts[position]).rglob("test_*.py"))
    return found


def related_tests(root: Path, files: Iterable[str]) -> list[str]:
    """Test files for changed files, found by the naming convention of ``tests/unit``."""
    unit = root / "tests" / "unit"
    found: set[Path] = set()
    for name in files:
        path = Path(name)
        if name.startswith("tests/unit/") and re.fullmatch(r"test_.*\.py", path.name):
            found.add(root / name)
        elif path.parts[0] == PACKAGE:
            found |= tests_for_source(unit, path)
    return sorted(p.relative_to(root).as_posix() for p in found if p.is_file())


# --- Hooks ---------------------------------------------------------------------------------


def on_edit(root: Path, event: dict[str, Any]) -> int:
    path = Path(event["tool_input"]["file_path"]).resolve()
    if not path.is_file():
        return 0
    name = path.relative_to(root).as_posix()
    ensure_state(root, event.get("session_id", "unknown"), name)
    if path.suffix == ".py":
        ruff = [project_python(root), "-m", "ruff"]
        run([*ruff, "check", "--force-exclude", "--select=I", "--fix", "-q", name], root)
        run([*ruff, "format", "--force-exclude", "-q", name], root)
        found = ruff_problems(root, [name])
        # An import is often added one edit before its first use; ``stop`` checks F401.
        found = {key: places for key, places in found.items() if ": F401 " not in key}
        if new := new_problems(found, load_baseline().get("ruff", {})):
            print("New ruff findings in the edited file:\n" + "\n".join(new), file=sys.stderr)
            return BLOCK
    elif name.startswith("frontend/src/") and path.suffix in PRETTIER_SUFFIXES:
        prettier = node_tool(root, "prettier/bin/prettier.cjs")
        code, _, err = run(
            [*prettier, "--write", "--end-of-line=auto", name.removeprefix("frontend/")],
            root / "frontend",
        )
        if code:
            print(f"Prettier could not format {name}:\n{err.strip()[-1000:]}", file=sys.stderr)
            return BLOCK
    return 0


def check_changes(root: Path, changes: dict[str, str]) -> tuple[list[str], list[str]]:
    """Return a section per check with new problems, and the checks that could not run."""
    python_files = [f for f in changes if f.endswith(".py")]
    existing = [f for f in python_files if (root / f).is_file()]
    frontend_files = [f for f in changes if f.startswith("frontend/src/")]
    tests = related_tests(root, changes)
    baseline = load_baseline()
    sections: list[str] = []
    skipped: list[str] = []

    def check(tool: str, find: Callable[[], dict[str, list[str]]]) -> None:
        try:
            new = new_problems(find(), baseline.get(tool, {}))
        except ToolError as e:
            skipped.append(f"{tool}: {e}")
            return
        if new:
            more = [f"... and {len(new) - MAX_REPORTED} more"] if len(new) > MAX_REPORTED else []
            sections.append("\n".join([f"{tool}:", *new[:MAX_REPORTED], *more]))

    if python_files:
        check("ruff", lambda: ruff_problems(root, existing))
        check("mypy", lambda: mypy_problems(root))
    if tests:
        check("pytest", lambda: pytest_problems(root, tests))
    if frontend_files:
        check("tsc", lambda: tsc_problems(root))
        check("vitest", lambda: vitest_problems(root, frontend_files))
    return sections, skipped


def on_stop(root: Path, event: dict[str, Any]) -> int:
    session = event.get("session_id", "unknown")
    # Without a state the session came here later, e.g. into a worktree: check what is uncommitted.
    state = load_state(root, session) or {"base": git(root, "rev-parse", "HEAD"), "dirty": {}}
    changes = session_changes(root, state)
    fingerprint = hashlib.sha256(json.dumps(changes).encode()).hexdigest()
    if not changes or state.get("checked") == fingerprint:
        return 0
    sections, skipped = check_changes(root, changes)
    if not skipped:
        save_state(root, session, {**state, "checked": fingerprint})

    skipped_note = "Checks that could not run: " + "; ".join(skipped) if skipped else ""
    if sections and not event.get("stop_hook_active"):
        print(
            "Problems that are not in .claude/hooks/baseline.json:\n\n"
            + "\n\n".join([*sections, skipped_note]).strip()
            + "\n\nFix what your change caused. If something is not from your change, leave it and"
            " say so in your reply. Do not add entries to the baseline to get past this check.",
            file=sys.stderr,
        )
        return BLOCK
    # Claude had its chance to fix them: tell the user instead of looping.
    notes = ["Still failing after a fix attempt:\n" + "\n\n".join(sections)] if sections else []
    if skipped_note:
        notes.append(skipped_note)
    if notes:
        print(json.dumps({"systemMessage": "\n".join(notes)}))
    return 0


def main() -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "update-baseline":
        return update_baseline(Path(git(Path.cwd(), "rev-parse", "--show-toplevel")).resolve())
    event = json.load(sys.stdin)
    folder = Path(event.get("cwd") or Path.cwd())
    if mode == "edit":
        # The file may be in another worktree than the session.
        folder = Path(event.get("tool_input", {}).get("file_path") or folder).parent
    top = git(folder, "rev-parse", "--show-toplevel") if folder.is_dir() else ""
    if not top or not (Path(top) / PACKAGE).is_dir():
        return 0
    root = Path(top).resolve()
    try:
        if mode == "session-start":
            ensure_state(root, event.get("session_id", "unknown"))
        elif mode == "edit":
            return on_edit(root, event)
        elif mode == "stop":
            return on_stop(root, event)
    except ToolError:
        # ``stop`` reports missing tools; an edit must not fail because of them.
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
