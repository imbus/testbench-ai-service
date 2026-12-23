"""Claude Code hooks: format edited files and check changes before Claude finishes.

Modes (first argument), wired up in ``.claude/settings.json``:

* ``session-start``   remember the state of the checkout, so ``stop`` can tell what changed, and
                      give Bash commands in a worktree a uv venv on a short path.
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
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

BASELINE = Path(__file__).with_name("baseline.json")
PACKAGE = "testbench_ai_service"
PRETTIER_SUFFIXES = {".ts", ".tsx", ".css"}
MAX_REPORTED = 25
TEST_TIMEOUT = 300
TOOL_TIMEOUT = 180
STATE_MAX_AGE = 14 * 24 * 3600
LOCK_TIMEOUT = 30.0  # below the 60 s of the edit hook, above hashing a large checkout
#: Time for all checks of one stop. Claude Code kills the hook at its timeout in settings.json.
STOP_BUDGET = 780
#: When the stop hook's budget ends; tools that would run past it are cut short.
deadline: float | None = None
BLOCK = 2


class ToolError(Exception):
    """A tool could not run, so its check says nothing about the code."""


class ToolTimeoutError(ToolError):
    """The tool was too slow; trying again with the same files would only take as long."""


def run(
    args: list[str], cwd: Path, timeout: float = TOOL_TIMEOUT, *, budgeted: bool = False
) -> tuple[int, str, str]:
    """*budgeted*: a check of the stop hook, so it ends with the hook's budget.

    Known limit: a timeout kills only the tool, not processes it started. On Windows, workers
    that keep its output open (vitest's forks) can hold the hook until Claude Code kills it."""
    cut_short = False
    if budgeted and deadline is not None:
        left = deadline - time.monotonic()
        if left <= 1:
            raise ToolError("not run: the stop hook's time is used up; it runs at the next stop")
        cut_short, timeout = left < timeout, min(timeout, left)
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
        if cut_short:
            raise ToolError(
                "cut short: the stop hook's time ran out; it runs at the next stop"
            ) from e
        raise ToolTimeoutError(f"timed out after {timeout} s: {' '.join(args[:4])}") from e
    except OSError as e:
        raise ToolError(f"could not start {args[0]}: {e}") from e
    return done.returncode, done.stdout, done.stderr


def git(root: Path, *args: str) -> str:
    code, out, _ = run(["git", "-c", "core.quotepath=off", *args], root)
    return out.strip() if code == 0 else ""


#: Run before every Bash command (``CLAUDE_ENV_FILE``). In ``.claude/worktrees/<name>`` uv uses
#: the venv of :func:`worktree_venv`: a ``.venv`` that deep exceeds Windows' path limit and
#: silently loses files of the ``anthropic`` package. Shell logic: the PowerShell tool ignores it.
VENV_SNIPPET = """# tbai: short uv venv per worktree (.claude/hooks/checks.py)
case "$PWD" in
  */.claude/worktrees/*)
    _tbai_wt="${PWD##*/.claude/worktrees/}"
    export UV_PROJECT_ENVIRONMENT="${LOCALAPPDATA:-$HOME/.cache}/tbai-venvs/${_tbai_wt%%/*}"
    unset VIRTUAL_ENV _tbai_wt ;;
esac
"""


def worktree_venv(root: Path) -> Path | None:
    """The venv :data:`VENV_SNIPPET` gives the worktree *root*; None outside a worktree."""
    marker = "/.claude/worktrees/"
    path = root.as_posix()
    if marker not in path:
        return None
    name = path.rsplit(marker, 1)[1].split("/")[0]
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    return Path(base) / "tbai-venvs" / name


def write_env_file() -> None:
    """Add :data:`VENV_SNIPPET` to the file Claude Code runs before each Bash command."""
    if not (env_file := os.environ.get("CLAUDE_ENV_FILE")):
        return
    path = Path(env_file)
    if VENV_SNIPPET not in (path.read_text(encoding="utf-8") if path.is_file() else ""):
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(VENV_SNIPPET)


def project_python(root: Path) -> str:
    """The project's interpreter; another checkout's may have different dependencies."""
    venvs = [root / ".venv"]
    # Second: an absolute UV_PROJECT_ENVIRONMENT may belong to the checkout the session started in.
    if configured := os.environ.get("UV_PROJECT_ENVIRONMENT"):
        venvs.append(root / configured)
    # Third: the short-path venv uv uses in a worktree (hooks do not get CLAUDE_ENV_FILE).
    if own := worktree_venv(root):
        venvs.append(own)
    for venv in venvs:
        for candidate in (venv / "Scripts" / "python.exe", venv / "bin" / "python"):
            if candidate.is_file():
                return str(candidate)
    raise ToolError("no .venv in this checkout (create it with: uv sync --all-extras)")


def run_python_tool(
    root: Path, tool: str, args: list[str], timeout: int = TOOL_TIMEOUT
) -> tuple[int, str, str]:
    code, out, err = run([project_python(root), "-m", tool, *args], root, timeout, budgeted=True)
    # Python exits with 1 then, like the tools do when they find problems.
    if f"No module named {tool}" in err:
        raise ToolError(f"{tool} is not installed (run: uv sync --all-extras)")
    return code, out, err


def node_tool(root: Path, script: str, *, main_checkout: bool = False) -> list[str]:
    """*main_checkout*: without node_modules here, use the main checkout's (fine for prettier,
    whose version is pinned; type checks and tests need this checkout's dependencies)."""
    roots = [root]
    if main_checkout and (
        common := git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
    ):
        roots.append(Path(common).parent)
    for folder in roots:
        path = folder / "frontend" / "node_modules" / script
        if path.is_file():
            return ["node", str(path)]
    raise ToolError("frontend/node_modules is missing (run: npm ci in frontend/)")


# --- Checks: each returns problems as stable strings without line numbers ------------------


def ruff_problems(root: Path, files: Iterable[str]) -> dict[str, list[str]]:
    """Problem key -> places. Formatting counts as a problem, too."""
    files = list(files)
    if not files:
        return {}
    args = ["check", "--force-exclude", "--output-format=json", *files]
    code, out, err = run_python_tool(root, "ruff", args)
    if code not in (0, 1):
        raise ToolError(f"ruff failed: {err.strip()[-300:]}")
    problems: dict[str, list[str]] = {}
    for item in json.loads(out or "[]"):
        try:
            path = Path(item["filename"]).resolve().relative_to(root).as_posix()
        except ValueError:  # e.g. reached through a junction or a subst drive
            path = Path(item["filename"]).as_posix()
        key = f"{path}: {item['code']} {item['message']}"
        problems.setdefault(key, []).append(f"line {item['location']['row']}")
    args = ["format", "--check", "--force-exclude", *files]
    _, out, _ = run_python_tool(root, "ruff", args)
    for line in out.splitlines():
        if line.startswith("Would reformat: "):
            path = line.removeprefix("Would reformat: ").replace("\\", "/")
            problems[f"{path}: not formatted (ruff format)"] = [""]
    return problems


def mypy_problems(root: Path) -> dict[str, list[str]]:
    args = ["--no-pretty", "--no-error-summary", "--no-color-output"]
    code, out, err = run_python_tool(root, "mypy", args)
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
    code, out, err = run_python_tool(root, "pytest", args, timeout)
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
    code, out, err = run(
        [*node_tool(root, "typescript/bin/tsc"), "-b"], root / "frontend", budgeted=True
    )
    return {(out or err).strip()[-2000:]: [""]} if code else {}


def vitest_problems(root: Path, files: list[str]) -> dict[str, list[str]]:
    """Failures in the Vitest files that import *files*."""
    existing = [f.removeprefix("frontend/") for f in files if (root / f).is_file()]
    if not existing:
        return {}
    vitest = node_tool(root, "vitest/vitest.mjs")
    args = ["related", "--run", "--passWithNoTests", "--reporter=dot", "--testTimeout=30000"]
    code, out, err = run(
        [*vitest, *args, *existing], root / "frontend", TEST_TIMEOUT, budgeted=True
    )
    return {(err or out).strip()[-3000:]: [""]} if code else {}


# --- Baseline ------------------------------------------------------------------------------


def load_baseline(root: Path | None = None) -> dict[str, dict[str, int]]:
    """The baseline of the checkout *root*: another worktree may be on a branch with its own."""
    own = root / ".claude" / "hooks" / "baseline.json" if root else BASELINE
    try:
        data: dict[str, dict[str, int]] = json.loads(
            (own if own.is_file() else BASELINE).read_text(encoding="utf-8")
        )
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
        # Both folders: the stop hook runs related tests from each.
        "pytest": pytest_problems(root, ["tests/unit", "tests/integration"], timeout=3600),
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


def reflog(root: Path) -> list[tuple[str, str]]:
    """Commit and action of everything that moved HEAD in this worktree, newest first."""
    lines = git(root, "log", "-g", "--format=%H %gs", "HEAD").splitlines()
    return [(line[:40], line[41:]) for line in lines]


def committed_files(root: Path, known_entries: int) -> list[str]:
    """Files of the commits made here since the reflog had *known_entries*.

    Asking the reflog for commits leaves out what a pull, merge or branch switch brought in, and
    still finds the files after a rebase.

    Known limits: the state counts entries. When ``git gc`` expires old entries during the session,
    the count is too high and the session's commits are missed; uncommitted files still count.
    Commits written by ``git rebase --continue`` are not counted, so conflicts resolved in a rebase
    are not checked.
    """
    entries = reflog(root)
    made = [
        commit
        for commit, action in entries[: max(len(entries) - known_entries, 0)]
        if action.startswith(("commit", "cherry-pick", "revert"))
    ]
    if not made:
        return []
    names = git(root, "show", "--no-renames", "--name-only", "--format=", *made)
    return [name for name in names.splitlines() if name]


def states_file(root: Path, session: str) -> Path:
    """One file per session with the state of each worktree it works in."""
    safe_name = re.sub(r"[^\w-]", "_", session)
    common_dir = root / git(root, "rev-parse", "--git-common-dir")
    return common_dir / "claude-checks" / f"{safe_name}.json"


def load_states(root: Path, session: str) -> dict[str, dict[str, Any]]:
    try:
        states: dict[str, dict[str, Any]] = json.loads(
            states_file(root, session).read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return {}
    return states


def save_state(root: Path, session: str, state: dict[str, Any]) -> None:
    path = states_file(root, session)
    path.parent.mkdir(parents=True, exist_ok=True)
    states = {**load_states(root, session), str(root): state}
    path.write_text(json.dumps(states), encoding="utf-8")


def new_state(root: Path, dirty: dict[str, str]) -> dict[str, Any]:
    return {"reflog": len(reflog(root)), "dirty": dirty, "checked": {}}


@contextmanager
def state_lock(root: Path, session: str) -> Iterator[None]:
    """Parallel edits run their hooks at the same time; one at a time reads and writes the state.

    A lock older than LOCK_TIMEOUT is left over from a killed hook and is taken over. A hook whose
    lock was taken over leaves the new owner's lock alone.

    Known limit: taking over is not atomic. When two hooks find the same stale lock at once, both
    may get it and one state update can be lost. That needs a killed hook and two parallel edits.
    """
    lock = states_file(root, session).with_suffix(".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    token = f"{os.getpid()} {time.time_ns()}"
    while True:
        try:
            handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > LOCK_TIMEOUT:
                    lock.unlink(missing_ok=True)
            except OSError:
                pass  # released meanwhile
            time.sleep(0.05)
            continue
        os.write(handle, token.encode())
        os.close(handle)
        break
    try:
        yield
    finally:
        try:
            if lock.read_text(encoding="utf-8") == token:
                lock.unlink(missing_ok=True)
        except OSError:
            pass


def ensure_state(root: Path, session: str, edited: str | None = None) -> None:
    """Remember the checkout as this session first saw it: its history and uncommitted files.

    *edited* is the file whose edit led here. It is the session's own work, although it is
    uncommitted by now, also when a parallel edit's hook took it for the user's.
    """
    with state_lock(root, session):
        state = load_states(root, session).get(str(root))
        if state and not edited:
            return
        if not state:
            state = new_state(root, digests(root, uncommitted_files(root)))
            for old in states_file(root, session).parent.glob("*.json"):
                try:
                    if time.time() - old.stat().st_mtime > STATE_MAX_AGE:
                        old.unlink(missing_ok=True)
                except OSError:
                    pass  # another session removed it
        state["dirty"].pop(edited or "", None)
        save_state(root, session, {**state, "edited": state.get("edited") or bool(edited)})


def save_checked(root: Path, session: str, checked: dict[str, str]) -> None:
    """Store what the stop hook checked, keeping what edit hooks changed while it ran."""
    with state_lock(root, session):
        state = load_states(root, session).get(str(root)) or new_state(root, {})
        save_state(root, session, {**state, "checked": checked})


def session_changes(root: Path, state: dict[str, Any]) -> dict[str, str]:
    names = uncommitted_files(root) + committed_files(root, state["reflog"])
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


def tests_naming(root: Path, path: Path) -> set[Path]:
    """Tests that name the module *path*, or for other files the folder they are in."""
    module = ".".join(path.with_suffix("").parts) if path.suffix == ".py" else path.parent.name
    tests = [*(root / "tests/unit").rglob("test_*.py"), *(root / "tests/integration").glob("*.py")]
    pattern = re.compile(rf"\b{re.escape(module)}\b")
    found = {t for t in tests if pattern.search(t.read_text(encoding="utf-8", errors="replace"))}
    return {t for t in found if t.name.startswith("test_")}


def tests_for_support(root: Path, path: Path) -> set[Path]:
    """Tests that use a changed conftest, helper or fixture file under ``tests/``.

    A conftest of ``tests`` or ``tests/unit`` gets none: its folder is the whole suite, which takes
    longer than the stop budget. It is named in the note instead.
    """
    if path.name == "conftest.py":
        whole_suite = path.parent in (Path("tests"), Path("tests/unit"))
        return set() if whole_suite else {root / path.parent}
    module = path.parent if path.name == "__init__.py" else path.with_suffix("")
    parts = module.parts
    if path.suffix == ".py":
        # "tests.helpers.x", or "from tests.helpers import x"
        pattern = rf"\b{re.escape('.'.join(parts))}\b"
        if len(parts) > 1:
            parent = re.escape(".".join(parts[:-1]))
            pattern += rf"|\bfrom {parent} import [^\n]*\b{re.escape(parts[-1])}\b"
    else:
        pattern = rf"\b{re.escape(path.name)}\b"
    tests = [
        *(root / "tests/unit").rglob("test_*.py"),
        *(root / "tests/integration").rglob("test_*.py"),
    ]
    found = re.compile(pattern)
    return {t for t in tests if found.search(t.read_text(encoding="utf-8", errors="replace"))}


def related_tests(root: Path, files: Iterable[str]) -> tuple[list[str], list[str]]:
    """Tests for the changed files, and the changed package and test support files without any.

    The naming convention of ``tests/unit`` comes first; a file without a test of that name gets
    the tests that mention it.
    """
    unit = root / "tests" / "unit"
    found: set[Path] = set()
    untested: list[str] = []
    for name in files:
        path = Path(name)
        is_test = name.startswith(("tests/unit/", "tests/integration/"))
        if is_test and re.fullmatch(r"test_.*\.py", path.name):
            found.add(root / name)
        elif path.parts[0] == "tests":
            tests = tests_for_support(root, path)
            found |= tests
            if not tests:
                untested.append(name)
        elif path.parts[0] == PACKAGE:
            tests = {t for t in tests_for_source(unit, path) if t.is_file()}
            tests = tests or tests_naming(root, path)
            found |= tests
            if not tests and path.suffix == ".py":
                untested.append(name)
    return sorted(p.relative_to(root).as_posix() for p in found if p.exists()), untested


# --- Hooks ---------------------------------------------------------------------------------


def on_edit(root: Path, event: dict[str, Any]) -> int:
    path = Path(event["tool_input"]["file_path"]).resolve()
    if not path.is_file():
        return 0
    name = path.relative_to(root).as_posix()
    ensure_state(root, event.get("session_id", "unknown"), name)
    if path.suffix == ".py":
        fix_imports = ["check", "--force-exclude", "--select=I", "--fix", "-q", name]
        run_python_tool(root, "ruff", fix_imports)
        run_python_tool(root, "ruff", ["format", "--force-exclude", "-q", name])
        found = ruff_problems(root, [name])
        # An import is often added one edit before its first use; ``stop`` checks F401.
        found = {key: places for key, places in found.items() if ": F401 " not in key}
        if new := new_problems(found, load_baseline(root).get("ruff", {})):
            print("New ruff findings in the edited file:\n" + "\n".join(new), file=sys.stderr)
            return BLOCK
    elif name.startswith("frontend/src/") and path.suffix in PRETTIER_SUFFIXES:
        prettier = node_tool(root, "prettier/bin/prettier.cjs", main_checkout=True)
        code, _, err = run(
            [*prettier, "--write", "--end-of-line=auto", name.removeprefix("frontend/")],
            root / "frontend",
        )
        if code:
            print(f"Prettier could not format {name}:\n{err.strip()[-1000:]}", file=sys.stderr)
            return BLOCK
    return 0


class Report:
    """What the checks of one worktree found: problems for Claude, notes for the user."""

    def __init__(self, root: Path, checked: dict[str, str], fingerprint: str) -> None:
        self.sections: list[str] = []
        self.notes: list[str] = []
        #: Check -> the changes it last ran on, so that nothing is checked or reported twice.
        self.checked = dict(checked)
        self.fingerprint = fingerprint
        self.baseline = load_baseline(root)

    def check(self, tool: str, find: Callable[[], dict[str, list[str]]]) -> None:
        if self.checked.get(tool) == self.fingerprint:
            return
        try:
            new = new_problems(find(), self.baseline.get(tool, {}))
        except ToolTimeoutError as e:
            self.notes.append(f"{tool} {e}")
        except ToolError as e:
            # Tried again at the next stop, but mentioned only once.
            if self.checked.get(f"{tool} note") != self.fingerprint:
                self.notes.append(f"{tool} could not run: {e}")
                self.checked[f"{tool} note"] = self.fingerprint
            return
        else:
            if new:
                more = len(new) - MAX_REPORTED
                lines = new[:MAX_REPORTED] + ([f"... and {more} more"] if more > 0 else [])
                self.sections.append("\n".join([f"{tool}:", *lines]))
        self.checked[tool] = self.fingerprint


def check_changes(root: Path, changes: dict[str, str], checked: dict[str, str]) -> Report:
    report = Report(root, checked, hashlib.sha256(json.dumps(changes).encode()).hexdigest())
    python_files = [f for f in changes if f.endswith(".py")]
    frontend_files = [f for f in changes if f.startswith("frontend/src/")]
    if python_files:
        existing = [f for f in python_files if (root / f).is_file()]
        report.check("ruff", lambda: ruff_problems(root, existing))
        report.check("mypy", lambda: mypy_problems(root))
    tests, untested = related_tests(root, changes)
    if tests:
        report.check("pytest", lambda: pytest_problems(root, tests))
    if untested and checked.get("untested") != report.fingerprint:
        report.notes.append(
            "No related tests run for " + ", ".join(untested) + "; run the tests that use them."
        )
        report.checked["untested"] = report.fingerprint
    if frontend_files:
        report.check("tsc", lambda: tsc_problems(root))
        report.check("vitest", lambda: vitest_problems(root, frontend_files))
    return report


def on_stop(root: Path, event: dict[str, Any]) -> int:
    global deadline  # noqa: PLW0603 - one budget for every tool of this run
    deadline = time.monotonic() + STOP_BUDGET
    session = event.get("session_id", "unknown")
    with state_lock(root, session):  # an edit hook may be writing it right now
        states = load_states(root, session)
    # Without a state the session came here later, e.g. into a worktree: check what is uncommitted.
    states.setdefault(str(root), new_state(root, {}))
    sections: list[str] = []
    notes: list[str] = []
    for name, state in states.items():
        checkout = Path(name)
        # Other worktrees count only if this session edited files in them.
        if not checkout.is_dir() or (checkout != root and not state.get("edited")):
            continue
        changes = session_changes(checkout, state)
        if not changes:
            continue
        report = check_changes(checkout, changes, state["checked"])
        if report.checked != state["checked"]:
            save_checked(checkout, session, report.checked)
        where = "" if checkout == root else f"In {checkout}:\n"
        sections += [where + section for section in report.sections]
        notes += [where + note for note in report.notes]

    if sections and not event.get("stop_hook_active"):
        print(
            "Problems that are not in .claude/hooks/baseline.json:\n\n"
            + "\n\n".join([*sections, *notes])
            + "\n\nFix what your change caused. If something is not from your change, leave it and"
            " say so in your reply. Do not add entries to the baseline to get past this check.",
            file=sys.stderr,
        )
        return BLOCK
    # Claude had its chance to fix them: tell the user instead of looping.
    if sections:
        notes.insert(0, "Still failing after a fix attempt:\n" + "\n\n".join(sections))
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
            write_env_file()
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
