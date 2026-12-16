# ruff: noqa: INP001 - a script, not a package
"""Claude Code hook: no merge of a commit that ``/code-review`` has not seen.

* no argument: PreToolUse hook for shell commands. Blocks (exit code 2) ``git merge`` and
  ``gh pr merge`` unless the commit to be merged is recorded as reviewed.
* ``record``:  records HEAD as reviewed. Run it once the findings are dealt with and committed.

Any later commit needs a new review. The records live in the repository's common git directory, so
all worktrees share them and nothing is committed. Merges made outside Claude Code (a terminal, the
GitHub website) do not pass through this hook.
"""

import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

MAIN = {"main", "origin/main"}
OPTIONS_WITH_VALUE = {"-m", "-F", "-s", "-X", "--file", "--strategy", "--strategy-option"}
NOT_A_NEW_MERGE = {"--abort", "--continue", "--quit"}
BLOCK = 2
GIT_MERGE = re.compile(
    r"git((?:\s+-[cC]\s+(?:\"[^\"]*\"|'[^']*'|\S+)|\s+--\S+)*)\s+merge(?:\s+(.*))?$"
)
GH_MERGE = re.compile(r"gh\s+pr\s+merge(?:\s+(.*))?$")


def output(args: list[str], cwd: Path) -> str:
    try:
        done = subprocess.run(
            args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=20, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def words(text: str | None) -> list[str]:
    try:
        return shlex.split(text or "")
    except ValueError:
        return (text or "").split()


def operands(args: list[str]) -> list[str]:
    """The arguments that are neither options nor the value of one."""
    found: list[str] = []
    skip = False
    for arg in args:
        if skip:
            skip = False
        elif arg in OPTIONS_WITH_VALUE:
            skip = True
        elif not arg.startswith("-"):
            found.append(arg)
    return found


def records_file(cwd: Path) -> Path:
    return cwd / output(["git", "rev-parse", "--git-common-dir"], cwd) / "claude-checks/reviewed"


def commits_from_git_merge(options: str, rest: str | None, cwd: Path) -> dict[str, str]:
    """What a ``git merge`` brings in: name -> commit. Empty if it needs no review."""
    args = words(rest)
    if NOT_A_NEW_MERGE & set(args):
        return {}
    global_options = words(options)
    if "-C" in global_options:
        cwd = cwd / global_options[global_options.index("-C") + 1]
    on_main = output(["git", "branch", "--show-current"], cwd) == "main"
    commits = {}
    for ref in operands(args) or ["@{upstream}"]:
        commit = output(["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], cwd)
        # Updating a feature branch from main brings in nothing new to review.
        if commit and (on_main or ref not in MAIN):
            commits[ref] = commit
    return commits


def commits_from_gh_merge(rest: str | None, cwd: Path) -> dict[str, str]:
    pull_request = operands(words(rest))[:1]
    view = ["gh", "pr", "view", *pull_request, "--json", "headRefOid", "-q", ".headRefOid"]
    commit = output(view, cwd) or output(["git", "rev-parse", "HEAD"], cwd)
    return {f"pull request {pull_request[0]}" if pull_request else "this pull request": commit}


def commits_to_merge(command: str, cwd: Path) -> dict[str, str]:
    commits: dict[str, str] = {}
    for part in re.split(r"&&|\|\||[;|\n]", command):
        if match := GIT_MERGE.match(part.strip()):
            commits |= commits_from_git_merge(match[1], match[2], cwd)
        elif match := GH_MERGE.match(part.strip()):
            commits |= commits_from_gh_merge(match[1], cwd)
    return commits


def record(cwd: Path) -> int:
    if output(["git", "status", "--porcelain", "--untracked-files=no"], cwd):
        print("Commit your changes first: only a commit can be recorded.", file=sys.stderr)
        return 1
    commit = output(["git", "rev-parse", "HEAD"], cwd)
    path = records_file(cwd)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as file:
        file.write(commit + "\n")
    print(f"Recorded {commit[:10]} as reviewed.")
    return 0


def gate(cwd: Path, command: str) -> int:
    commits = commits_to_merge(command, cwd)
    if not commits:
        return 0
    path = records_file(cwd)
    reviewed = path.read_text(encoding="utf-8").split() if path.is_file() else []
    missing = [f"{ref} ({sha[:10]})" for ref, sha in commits.items() if sha not in reviewed]
    if not missing:
        return 0
    print(
        f"Merge blocked: no /code-review is recorded for {', '.join(missing)}.\n"
        "On the branch to be merged: run the code-review skill against its merge target, fix the"
        " real findings, commit, then run: python .claude/hooks/review_gate.py record\n"
        "Never record a commit that was not reviewed.",
        file=sys.stderr,
    )
    return BLOCK


def main() -> int:
    if sys.argv[1:] == ["record"]:
        return record(Path.cwd())
    event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    command = event.get("tool_input", {}).get("command", "")
    return gate(Path(event.get("cwd") or Path.cwd()), command)


if __name__ == "__main__":
    sys.exit(main())
