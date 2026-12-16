# ruff: noqa: INP001 - a script, not a package
"""Claude Code hook: no merge of a commit that ``/code-review`` has not seen.

* no argument: PreToolUse hook for shell commands. Blocks (exit code 2) ``git merge`` and
  ``gh pr merge`` unless the commit to be merged is recorded as reviewed. A commit it cannot
  determine is blocked, too.
* ``record``:  records HEAD as reviewed. Run it once the findings are dealt with and committed.

Any later commit needs a new review. The records live in the repository's common git directory, so
all worktrees share them and nothing is committed. This is a reminder, not a security boundary:
``git pull`` and merges made outside Claude Code (a terminal, the GitHub website) are not checked.
"""

import json
import re
import shlex
import subprocess
import sys
from itertools import pairwise
from pathlib import Path

#: Merging these brings in nothing new: what is on main went through its own review.
MAIN = {"refs/heads/main", "refs/remotes/origin/main"}
GIT_OPTIONS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}
MERGE_OPTIONS = {
    *("-m", "-F", "-s", "-X", "--file", "--strategy", "--strategy-option", "--into-name"),
}
GH_OPTIONS = {
    *("-A", "--author-email", "-b", "--body", "-F", "--body-file", "--match-head-commit"),
    *("-t", "--subject", "-R", "--repo"),
}
NOT_A_NEW_MERGE = {"--abort", "--continue", "--quit"}
#: Git commands after which a ref may name another commit than it does now, before they ran.
MOVES_REFS = {
    *("fetch", "pull", "commit", "rebase", "reset", "cherry-pick", "revert", "am", "branch"),
    *("update-ref", "tag", "remote"),
}
#: Words that may stand before a command.
PREFIXES = {
    "if",
    "then",
    "else",
    "do",
    "while",
    "until",
    "!",
    "{",
    "time",
    "exec",
    "command",
    "env",
}
SHELLS = {"bash", "sh", "pwsh", "powershell"}
SEPARATORS = "();<>|&\n"
BLOCK = 2


def output(args: list[str], cwd: Path) -> str:
    try:
        done = subprocess.run(
            args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=20, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def tokenize(text: str, escape: str) -> list[str]:
    lexer = shlex.shlex(text, posix=True, punctuation_chars=SEPARATORS)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    lexer.escape = escape
    return list(lexer)


def simple_commands(command: str, powershell: bool = False) -> list[list[str]]:
    """Split a command line into its commands, each as a list of words; quotes are respected."""
    escape = "`" if powershell else "\\"
    command = command.replace("\r\n", "\n").replace(escape + "\n", " ")
    try:
        tokens = tokenize(command, escape)
    except ValueError:
        # An odd quote, e.g. an apostrophe in a heredoc: read each line for itself.
        tokens = []
        for line in command.split("\n"):
            try:
                tokens += [*tokenize(line, escape), "\n"]
            except ValueError:
                tokens += [*re.sub(r"([;|&()])", r" \1 ", line).split(), "\n"]
    commands: list[list[str]] = [[]]
    for token in tokens:
        if not set(token) <= set(SEPARATORS):
            commands[-1].append(token)
            continue
        if token[0] in "<>" and commands[-1] and commands[-1][-1].isdigit():
            commands[-1].pop()  # the 2 of "2>&1"
        commands.append([])
    return [words for words in map(strip_prefixes, commands) if words]


def strip_prefixes(words: list[str]) -> list[str]:
    while words and (words[0] in PREFIXES or re.match(r"\w+=", words[0])):
        words = words[1:]
    return words


def split_options(
    args: list[str], with_value: set[str], *, leading: bool = False
) -> tuple[dict[str, str], list[str]]:
    """Option -> value, and the operands. *leading* stops at the first operand."""
    options: dict[str, str] = {}
    operands: list[str] = []
    rest = iter(args)
    for arg in rest:
        if arg in with_value:
            options[arg] = next(rest, "")
        elif arg.startswith("-"):
            name, _, value = arg.partition("=")
            options[name] = value
        else:
            operands.append(arg)
            if leading:
                return options, [*operands, *rest]
    return options, operands


def directory(cwd: Path, name: str) -> Path:
    """*name* relative to *cwd*; Git Bash writes ``E:/x`` as ``/e/x``."""
    if sys.platform == "win32":
        name = re.sub(r"^/([a-zA-Z])(?=/|$)", r"\1:/", name)
    return cwd / name


def program(words: list[str]) -> str:
    return re.split(r"[/\\]", words[0])[-1].lower().removesuffix(".exe")


class Merges:
    """The merges of one command line: what is merged -> its commit, "" if unknown."""

    def __init__(self, cwd: Path) -> None:
        self.cwd = cwd
        self.refs_moved = False
        self.switched = False
        self.commits: dict[str, str] = {}

    def read(self, command: str, powershell: bool = False) -> None:
        for words in simple_commands(command, powershell):
            name = program(words)
            if name in ("cd", "pushd", "set-location") and len(words) > 1:
                self.cwd = directory(self.cwd, words[-1])
            elif name == "git":
                self.git(words[1:])
            elif name == "gh":
                self.gh(words[1:])
            elif name in SHELLS:
                for flag, script in pairwise(words):
                    if flag.lower() in ("-c", "-lc", "-command"):
                        self.read(script, name in ("pwsh", "powershell"))

    def git(self, args: list[str]) -> None:
        options, rest = split_options(args, GIT_OPTIONS, leading=True)
        subcommand = rest[0] if rest else ""
        self.refs_moved |= subcommand in MOVES_REFS
        self.switched |= subcommand in ("switch", "checkout")
        if subcommand != "merge":
            return
        cwd = directory(self.cwd, options.get("-C", "."))
        merge_options, refs = split_options(rest[1:], MERGE_OPTIONS)
        if NOT_A_NEW_MERGE & set(merge_options):
            return
        for ref in refs or ["@{upstream}"]:
            unknown = self.switched and not refs
            full_name = output(["git", "rev-parse", "--symbolic-full-name", ref], cwd)
            if full_name in MAIN and not unknown:
                continue
            verify = ["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"]
            self.commits[ref] = "" if unknown or self.refs_moved else output(verify, cwd)

    def gh(self, args: list[str]) -> None:
        options, operands = split_options(args, GH_OPTIONS)
        if operands[:2] != ["pr", "merge"] or "--disable-auto" in options:
            return
        pull_request = operands[2:3]
        view = ["gh", "pr", "view", *pull_request, "--json", "headRefOid", "-q", ".headRefOid"]
        if repository := options.get("-R") or options.get("--repo"):
            view += ["--repo", repository]
        label = f"pull request {pull_request[0]}" if pull_request else "this pull request"
        self.commits[label] = output(view, self.cwd)


def records_file(cwd: Path) -> Path:
    return cwd / output(["git", "rev-parse", "--git-common-dir"], cwd) / "claude-checks/reviewed"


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


def gate(cwd: Path, command: str, powershell: bool = False) -> int:
    merges = Merges(cwd)
    merges.read(command, powershell)
    path = records_file(cwd)
    reviewed = path.read_text(encoding="utf-8").split() if path.is_file() else []
    unknown = [ref for ref, commit in merges.commits.items() if not commit]
    missing = [
        f"{ref} ({commit[:10]})"
        for ref, commit in merges.commits.items()
        if commit and commit not in reviewed
    ]
    if unknown:
        print(
            f"Merge blocked: cannot tell which commit {', '.join(unknown)} is. Run the merge as a"
            " command of its own, after any fetch or commit, and name the branch directly.",
            file=sys.stderr,
        )
    if missing:
        print(
            f"Merge blocked: no /code-review is recorded for {', '.join(missing)}.\n"
            "On the branch to be merged: run the code-review skill against its merge target, fix"
            " the real findings, commit, then run: python .claude/hooks/review_gate.py record\n"
            "Never record a commit that was not reviewed.",
            file=sys.stderr,
        )
    return BLOCK if unknown or missing else 0


def main() -> int:
    if sys.argv[1:] == ["record"]:
        return record(Path.cwd())
    event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    command = event.get("tool_input", {}).get("command", "")
    powershell = event.get("tool_name") == "PowerShell"
    return gate(Path(event.get("cwd") or Path.cwd()), command, powershell)


if __name__ == "__main__":
    sys.exit(main())
