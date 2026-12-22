# ruff: noqa: INP001 - a script, not a package
"""Claude Code hook: no merge of a commit that ``/code-review`` has not seen.

* no argument: PreToolUse hook for shell commands. Blocks (exit code 2) ``git merge`` and
  ``gh pr merge`` unless the commit to be merged is recorded as reviewed. A commit it cannot
  determine is blocked, too. Blocks every ``git push``: the user pushes.
* ``record``:  records HEAD as reviewed. Run it once the findings are dealt with and committed.

Any later commit needs a new review. The records live in the repository's common git directory, so
all worktrees share them and nothing is committed. This is a reminder, not a security boundary:
``git pull`` and merges made outside Claude Code (a terminal, the GitHub website) are not checked.
Neither are commands hidden in backticks, ``$(...)`` inside quotes, ``iex``/``Invoke-Expression``,
``cmd /c``, a heredoc piped into a shell or ``bash -ec``, merges through a git alias or ``gh api``,
and Bash ``$'...'`` strings may confuse the parser. A ``cd`` in a subshell or undone by ``popd``
still counts for later commands, and ``git merge main`` passes even after the same command line
moved ``main``. Without a ``python`` on PATH the hook cannot run.
"""

import json
import re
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
SHELLS = {"bash", "sh", "pwsh", "powershell"}
BLOCK = 2


def output(args: list[str], cwd: Path) -> str:
    try:
        done = subprocess.run(
            args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=20, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


class CommandLine:
    """Splits a command line into its simple commands, each as a list of words.

    Knows quotes, line continuations, comments, heredocs, redirections and grouping of Bash and
    PowerShell, so that text which only mentions a merge is not taken for one.
    """

    def __init__(self, text: str, powershell: bool = False) -> None:
        self.text = text.replace("\r\n", "\n")
        self.powershell = powershell
        self.escape = "`" if powershell else "\\"
        self.position = 0
        self.word: str | None = None
        self.skip_word = False
        self.heredocs: list[str] = []
        self.commands: list[list[str]] = [[]]
        while self.position < len(self.text):
            self.step()
        self.end_command()
        self.commands = [words for words in self.commands if words]

    def step(self) -> None:
        char = self.text[self.position]
        redirection = re.compile(r"&?[<>]+&?").match(self.text, self.position)
        if char == self.escape:
            following = self.text[self.position + 1 : self.position + 2]
            self.position += 2
            if following != "\n":
                self.add(following)
        elif char in "'\"":
            self.quoted(char)
        elif char in " \t":
            self.position += 1
            self.end_word()
        elif char == "#" and self.word is None:
            end = self.text.find("\n", self.position)
            self.position = end if end >= 0 else len(self.text)
        elif redirection:
            self.redirect(redirection[0])
        elif char in "();|&\n" or self.is_powershell_brace(char):
            self.position += 1
            self.end_command()
            if char == "\n":
                self.skip_heredocs()
        else:
            self.position += 1
            self.add(char)

    def is_powershell_brace(self, char: str) -> bool:
        word = self.word or ""
        in_revision = word.endswith("@") if char == "{" else "@{" in word
        return self.powershell and char in "{}" and not in_revision

    def quoted(self, quote: str) -> None:
        if self.powershell and self.word == "@":
            end = self.text.find(f"\n{quote}@", self.position)
            stop = end if end >= 0 else len(self.text)
            self.word = self.text[self.position + 1 : stop]
            self.position = stop + 3
            return
        self.add("")
        self.position += 1
        while self.position < len(self.text) and self.text[self.position] != quote:
            if quote == '"' and self.text[self.position] == self.escape:
                self.position += 1
            self.add(self.text[self.position : self.position + 1])
            self.position += 1
        self.position += 1

    def redirect(self, operator: str) -> None:
        if self.word is not None and self.word.isdigit():
            self.word = None  # the 2 of "2>&1"
        self.end_word()
        self.position += len(operator)
        if operator == "<<" and not self.powershell:
            delimiter = re.compile(r"-?[ \t]*(['\"]?)([^\s'\";|&()<>]+)\1").match(
                self.text, self.position
            )
            if delimiter:
                self.position = delimiter.end()
                # What a shell reads from a heredoc are commands.
                if not any(program(word) in SHELLS for word in self.commands[-1]):
                    self.heredocs.append(delimiter[2])
                return
        self.skip_word = True

    def skip_heredocs(self) -> None:
        for delimiter in self.heredocs:
            end = re.compile(rf"^\t*{re.escape(delimiter)}$", re.MULTILINE).search(
                self.text, self.position
            )
            self.position = end.end() if end else len(self.text)
        self.heredocs = []

    def add(self, text: str) -> None:
        self.word = (self.word or "") + text

    def end_word(self) -> None:
        if self.word is None:
            return
        if self.skip_word:
            self.skip_word = False
        elif self.word in ("{", "}"):
            self.commands.append([])
        else:
            self.commands[-1].append(self.word)
        self.word = None

    def end_command(self) -> None:
        self.end_word()
        self.skip_word = False
        self.commands.append([])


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
        elif arg.startswith("-") and arg != "-":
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


def program(word: str) -> str:
    return re.split(r"[/\\]", word)[-1].lower().removesuffix(".exe")


def common_dir(cwd: Path) -> Path | None:
    """The git directory all worktrees of the repository at *cwd* share."""
    name = output(["git", "rev-parse", "--git-common-dir"], cwd)
    return (cwd / name).resolve() if name else None


class Merges:
    """The merges of one command line: what is merged -> its commit, "" if unknown."""

    def __init__(self, cwd: Path) -> None:
        self.cwd = cwd
        self.repository = common_dir(cwd)
        self.refs_moved = False
        self.switched = False
        self.pushed = False
        #: Where merges run; a review is recorded in the repository it was made for.
        self.repositories: set[Path] = set()
        self.commits: dict[str, str] = {}

    def read(self, command: str, powershell: bool = False) -> None:
        for words in CommandLine(command, powershell).commands:
            if words[0].lower() in ("cd", "pushd", "set-location") and len(words) > 1:
                self.cwd = directory(self.cwd, words[-1])
                continue
            # Anywhere in the command: wrappers such as "timeout 60" or "env -i" come first.
            for index, word in enumerate(words):
                name, args = program(word), words[index + 1 :]
                if name == "git":
                    self.git(args, piped="xargs" in words[:index])
                elif name == "gh":
                    self.gh(args)
                elif name == "eval":
                    self.read(" ".join(args), powershell)
                elif name in SHELLS:
                    self.shell(name, args)
                else:
                    continue
                break

    def shell(self, name: str, args: list[str]) -> None:
        for flag, script in pairwise(args):
            if flag.lower() in ("-c", "-lc", "-command"):
                self.read(script, name in ("pwsh", "powershell"))

    def git(self, args: list[str], *, piped: bool = False) -> None:
        options, rest = split_options(args, GIT_OPTIONS, leading=True)
        subcommand = rest[0] if rest else ""
        self.refs_moved |= subcommand in MOVES_REFS
        self.switched |= subcommand in ("switch", "checkout")
        self.pushed |= subcommand == "push"
        if subcommand != "merge":
            return
        cwd = directory(self.cwd, options.get("-C", "."))
        merge_options, refs = split_options(rest[1:], MERGE_OPTIONS)
        self.repositories.add(cwd)
        repository = common_dir(cwd)
        # Outside any repository there is nothing to compare with: check the merge.
        other_repository = None not in (repository, self.repository) and (
            repository != self.repository
        )
        if NOT_A_NEW_MERGE & set(merge_options) or other_repository:
            return
        for name in refs or ["@{upstream}"]:
            ref = "@{-1}" if name == "-" else name
            depends_on_branch = ref.startswith("@{") or ref == "HEAD"
            unknown = piped or (self.switched and depends_on_branch)
            full_name = output(["git", "rev-parse", "--symbolic-full-name", ref], cwd)
            if full_name in MAIN and not unknown:
                continue
            verify = ["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"]
            self.commits[name] = "" if unknown or self.refs_moved else output(verify, cwd)

    def gh(self, args: list[str]) -> None:
        options, operands = split_options(args, GH_OPTIONS)
        if operands[:2] != ["pr", "merge"] or "--disable-auto" in options:
            return
        pull_request = operands[2:3]
        view = ["gh", "pr", "view", *pull_request, "--json", "headRefOid", "-q", ".headRefOid"]
        if repository := options.get("-R") or options.get("--repo"):
            if repository.lower() not in output(["git", "remote", "-v"], self.cwd).lower():
                return
            view += ["--repo", repository]
        label = f"pull request {pull_request[0]}" if pull_request else "this pull request"
        unknown = self.pushed or (self.switched and not pull_request)
        self.commits[label] = "" if unknown else output(view, self.cwd)


def records_file(cwd: Path) -> Path:
    return (common_dir(cwd) or cwd) / "claude-checks" / "reviewed"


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
    if merges.pushed:
        # Settings deny "git push *", but a pattern misses forms like "git -c x=y push".
        print("git push blocked: in this project the user pushes. Commit locally.", file=sys.stderr)
        return BLOCK
    reviewed: list[str] = []
    for place in {cwd, *merges.repositories}:
        path = records_file(place)
        reviewed += path.read_text(encoding="utf-8").split() if path.is_file() else []
    unknown = [ref for ref, commit in merges.commits.items() if not commit]
    missing = [
        f"{ref} ({commit[:10]})"
        for ref, commit in merges.commits.items()
        if commit and commit not in reviewed
    ]
    if unknown:
        print(
            f"Merge blocked: cannot tell which commit {', '.join(unknown)} is. Run the merge as a"
            " command of its own, after any fetch, commit or push, and name the branch directly.",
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
    raw = sys.stdin.buffer.read()
    try:
        event = json.loads(raw.decode("utf-8"))
        command = event["tool_input"].get("command", "")
        powershell = event.get("tool_name") == "PowerShell"
        return gate(Path(event.get("cwd") or Path.cwd()), command, powershell)
    except Exception as e:  # a crash would let the command run
        print(f"review_gate.py failed: {e!r}", file=sys.stderr)
        return BLOCK if b"merge" in raw or b"push" in raw else 1


if __name__ == "__main__":
    sys.exit(main())
