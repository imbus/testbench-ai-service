"""The Claude Code hooks in ``.claude/hooks``: the merge gate and the change tracking."""

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
HOOKS = ROOT / ".claude" / "hooks"


def _load(name):
    spec = importlib.util.spec_from_file_location(f"claude_hook_{name}", HOOKS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checks = _load("checks")
review_gate = _load("review_gate")


def _git(repo, *args):
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    done = subprocess.run(
        ["git", *identity, *args], cwd=repo, capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


def _commit(repo, name, text="x"):
    (repo / name).write_text(text, encoding="utf-8")
    _git(repo, "add", name)
    _git(repo, "commit", "-qm", f"Change {name}")


@pytest.fixture
def repo(tmp_path):
    """A repository on ``main`` with an unmerged branch ``feature``."""
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    _commit(path, "base.txt")
    _git(path, "switch", "-qc", "feature")
    _commit(path, "feature.txt")
    _git(path, "switch", "-q", "main")
    return path


def _record(repo, ref):
    path = review_gate.records_file(repo)
    path.parent.mkdir(exist_ok=True)
    path.write_text(_git(repo, "rev-parse", ref) + "\n", encoding="utf-8")


class TestMergeGate:
    @pytest.mark.parametrize(
        "command",
        [
            "git merge feature",
            'git merge -m "Merge a && b; c" feature',
            "(git merge feature)",
            "GIT_EDITOR=true git merge feature",
            "git merge \\\n  --no-ff feature",
            "git status && git merge feature",
            "git merge feature > log 2>&1",
            "if true; then git merge feature; fi",
            "bash -c 'git merge feature'",
            "echo don't\ngit merge feature",
        ],
    )
    def test_an_unreviewed_commit_is_blocked_and_a_recorded_one_is_not(self, repo, command):
        assert review_gate.gate(repo, command) == review_gate.BLOCK

        _record(repo, "feature")

        assert review_gate.gate(repo, command) == 0

    def test_a_commit_after_the_review_is_blocked(self, repo):
        _record(repo, "feature")
        _git(repo, "switch", "-q", "feature")
        _commit(repo, "later.txt")
        _git(repo, "switch", "-q", "main")

        assert review_gate.gate(repo, "git merge feature") == review_gate.BLOCK

    @pytest.mark.parametrize(
        "command",
        ["git fetch && git merge feature", "git merge $BRANCH", "git merge origin/unknown"],
    )
    def test_a_commit_that_cannot_be_determined_is_blocked(self, repo, command):
        _record(repo, "feature")

        assert review_gate.gate(repo, command) == review_gate.BLOCK

    @pytest.mark.parametrize(
        "command",
        [
            "git status",
            "git merge --abort",
            "git merge-base main feature",
            'git commit -m "x && git merge feature"',
            "git log --merge",
        ],
    )
    def test_other_commands_pass(self, repo, command):
        assert review_gate.gate(repo, command) == 0

    @pytest.mark.parametrize("command", ["git fetch; git merge --ff-only origin/main", "git merge"])
    @pytest.mark.parametrize("branch", ["main", "feature"])
    def test_taking_in_the_remote_main_passes(self, repo, command, branch):
        _git(repo, "remote", "add", "origin", "unused")
        _git(repo, "update-ref", "refs/remotes/origin/main", "feature")
        _git(repo, "switch", "-q", branch)
        _git(repo, "branch", "-q", "--set-upstream-to=origin/main")

        assert review_gate.gate(repo, command) == 0

    def test_powershell_paths_keep_their_backslashes(self, repo):
        command = f'cd "{repo}"; git merge feature'

        assert review_gate.gate(repo.parent, command, powershell=True) == review_gate.BLOCK


class TestPullRequestGate:
    @pytest.fixture
    def gh(self, repo, monkeypatch):
        """Pull request 42 is at ``feature``; gh knows no other."""
        calls = []
        real = review_gate.output

        def output(args, cwd):
            if args[0] != "gh":
                return real(args, cwd)
            calls.append(args)
            return _git(repo, "rev-parse", "feature") if "42" in args else ""

        monkeypatch.setattr(review_gate, "output", output)
        return calls

    def test_option_values_are_not_taken_for_the_pull_request(self, repo, gh):
        command = 'gh pr merge --squash --subject "Title" -R owner/name 42'
        _record(repo, "HEAD")
        assert review_gate.gate(repo, command) == review_gate.BLOCK

        _record(repo, "feature")
        assert review_gate.gate(repo, command) == 0
        assert gh[-1][-2:] == ["--repo", "owner/name"]

    def test_an_unknown_head_is_blocked_even_if_the_local_one_is_reviewed(self, repo, gh):
        _record(repo, "HEAD")

        assert review_gate.gate(repo, "gh pr merge 7") == review_gate.BLOCK


class TestSessionChanges:
    def _changes(self, repo):
        return set(checks.session_changes(repo, checks.load_state(repo, "s")))

    def test_only_the_work_of_the_session_counts(self, repo):
        (repo / "before.txt").write_text("user's own", encoding="utf-8")
        checks.ensure_state(repo, "s")
        assert self._changes(repo) == set()

        _commit(repo, "committed.txt")
        (repo / "open.txt").write_text("x", encoding="utf-8")

        assert self._changes(repo) == {"committed.txt", "open.txt"}

    def test_the_edit_that_creates_the_state_counts(self, repo):
        (repo / "base.txt").write_text("edited", encoding="utf-8")

        checks.ensure_state(repo, "s", "base.txt")

        assert self._changes(repo) == {"base.txt"}

    def test_commits_after_a_branch_switch_count(self, repo):
        _git(repo, "branch", "other")
        _git(repo, "switch", "-q", "feature")
        checks.ensure_state(repo, "s")

        _git(repo, "switch", "-q", "other")
        _commit(repo, "on_other.txt")

        assert self._changes(repo) == {"on_other.txt"}

    def test_files_from_a_merge_do_not_count(self, repo):
        checks.ensure_state(repo, "s")
        _commit(repo, "own.txt")
        _git(repo, "merge", "-q", "--no-edit", "feature")

        assert self._changes(repo) == {"own.txt"}


class TestStop:
    @pytest.fixture
    def event(self, repo):
        checks.ensure_state(repo, "s")
        (repo / "new.py").write_text("x = 1\n", encoding="utf-8")
        return {"session_id": "s"}

    def test_skipped_checks_are_tried_again(self, repo, event, monkeypatch, capsys):
        runs = []
        results = [([], ["mypy: no .venv"]), ([], [])]

        def check_changes(*_):
            runs.append(1)
            return results[len(runs) - 1]

        monkeypatch.setattr(checks, "check_changes", check_changes)

        assert checks.on_stop(repo, event) == 0
        assert "no .venv" in json.loads(capsys.readouterr().out)["systemMessage"]
        assert checks.on_stop(repo, event) == 0
        assert checks.on_stop(repo, event) == 0
        assert len(runs) == 2

    def test_new_problems_block_once(self, repo, event, monkeypatch, capsys):
        monkeypatch.setattr(checks, "check_changes", lambda *_: (["mypy:\nbad"], []))

        assert checks.on_stop(repo, event) == checks.BLOCK
        assert "bad" in capsys.readouterr().err

    def test_type_errors_survive_a_vitest_timeout(self, repo, monkeypatch):
        def timeout(*_):
            raise checks.ToolError("timed out")

        monkeypatch.setattr(checks, "tsc_problems", lambda _: {"TS2322": [""]})
        monkeypatch.setattr(checks, "vitest_problems", timeout)

        sections, skipped = checks.check_changes(repo, {"frontend/src/a.ts": "hash"})

        assert sections == ["tsc:\nTS2322"]
        assert skipped == ["vitest: timed out"]


def test_every_hook_command_tolerates_a_missing_script():
    """Python exits with 2 for a missing script, which would block every command."""
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    commands = [
        hook["command"]
        for groups in settings["hooks"].values()
        for group in groups
        for hook in group["hooks"]
    ]

    assert commands
    assert all('[ ! -f "$f" ] ||' in command for command in commands)
