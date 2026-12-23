"""The Claude Code hooks in ``.claude/hooks``: the merge gate, the change tracking and the guards."""

import importlib.util
import io
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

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
guards = _load("guards")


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
            'echo "" && git merge feature',
            "# don't squash\ngit merge feature\n# won't push",
            "timeout 60 git merge feature",
            "env -i git merge feature",
            "bash <<'EOF'\ngit merge feature\nEOF",
            "cat <<EOF > notes\ndon't\nEOF\ngit merge feature",
        ],
    )
    def test_an_unreviewed_commit_is_blocked_and_a_recorded_one_is_not(self, repo, command):
        assert review_gate.gate(repo, command) == review_gate.BLOCK

        _record(repo, "feature")

        assert review_gate.gate(repo, command) == 0

    @pytest.mark.parametrize(
        "command",
        [
            "try { git merge feature } catch {}",
            "if ($?) { git merge feature }",
            "git merge `\n  --no-ff feature",
        ],
    )
    def test_the_same_in_powershell(self, repo, command):
        assert review_gate.gate(repo, command, powershell=True) == review_gate.BLOCK

        _record(repo, "feature")

        assert review_gate.gate(repo, command, powershell=True) == 0

    def test_the_previous_branch_is_resolved(self, repo):
        _git(repo, "switch", "-q", "feature")
        _git(repo, "switch", "-q", "main")
        assert review_gate.gate(repo, "git merge -") == review_gate.BLOCK

        _record(repo, "feature")

        assert review_gate.gate(repo, "git merge -") == 0

    def test_another_repository_is_left_alone(self, repo, tmp_path):
        other = tmp_path / "other"
        other.mkdir()
        _git(other, "init", "-q", "-b", "main")
        _commit(other, "a.txt")

        assert review_gate.gate(repo, "git -C ../other merge main~0") == 0
        assert review_gate.gate(repo, "cd ../other && git merge main~0") == 0

    @pytest.mark.parametrize("command", ["git merge feature", "git push origin feature"])
    def test_a_crash_blocks_a_merge_or_push(self, repo, monkeypatch, command):
        def crash(*_):
            raise IndexError

        event = {"cwd": str(repo), "tool_input": {"command": command}}
        stdin = SimpleNamespace(buffer=io.BytesIO(json.dumps(event).encode()))
        monkeypatch.setattr(review_gate.sys, "stdin", stdin)
        monkeypatch.setattr(review_gate.sys, "argv", ["review_gate.py"])
        monkeypatch.setattr(review_gate, "gate", crash)

        assert review_gate.main() == review_gate.BLOCK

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
            "cat > notes.md <<'EOF'\nThen run:\ngit merge feature\nEOF",
            'grep "" file',
            "echo done # git merge feature",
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

    @pytest.mark.parametrize(
        "command",
        [
            "git push",
            "git -c http.extraHeader=x push origin feature",
            "git --no-pager push",
            "git -C . push",
            "git commit -m x && git push",
        ],
    )
    def test_a_push_is_blocked(self, repo, command):
        assert review_gate.gate(repo, command) == review_gate.BLOCK
        assert review_gate.gate(repo, command, powershell=True) == review_gate.BLOCK

    @pytest.mark.parametrize(
        "command", ["git -C repo merge feature", "cd repo && git merge feature"]
    )
    def test_a_review_recorded_in_the_merged_repository_counts(self, repo, command):
        """The session may start outside the repository, e.g. in the folder above it."""
        _record(repo, "feature")

        assert review_gate.gate(repo.parent, command) == 0

    @pytest.mark.parametrize(
        "stdin", [b"\xff git push", b'{"tool_input": null, "note": "git merge"}']
    )
    def test_an_unreadable_event_blocks_a_merge_or_push(self, monkeypatch, stdin):
        monkeypatch.setattr(review_gate.sys, "stdin", SimpleNamespace(buffer=io.BytesIO(stdin)))
        monkeypatch.setattr(review_gate.sys, "argv", ["review_gate.py"])

        assert review_gate.main() == review_gate.BLOCK

    def test_a_message_that_mentions_push_passes(self, repo):
        assert review_gate.gate(repo, 'git commit -m "push the button"') == 0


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
        _git(repo, "remote", "add", "origin", "https://example.com/owner/name.git")
        command = 'gh pr merge --squash --subject "Title" -R owner/name 42'
        _record(repo, "HEAD")
        assert review_gate.gate(repo, command) == review_gate.BLOCK

        _record(repo, "feature")
        assert review_gate.gate(repo, command) == 0
        assert gh[-1][-2:] == ["--repo", "owner/name"]

    @pytest.mark.parametrize("command", ["git push && gh pr merge 42", "git switch x; gh pr merge"])
    def test_a_head_that_the_command_line_changes_is_blocked(self, repo, gh, command):
        _record(repo, "feature")

        assert review_gate.gate(repo, command) == review_gate.BLOCK

    def test_an_unknown_head_is_blocked_even_if_the_local_one_is_reviewed(self, repo, gh):
        _record(repo, "HEAD")

        assert review_gate.gate(repo, "gh pr merge 7") == review_gate.BLOCK


class TestSessionChanges:
    def _changes(self, repo):
        return set(checks.session_changes(repo, checks.load_states(repo, "s")[str(repo)]))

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

    def test_parallel_edits_both_count(self, repo):
        """Two edits in one message: the first hook already sees the second file changed."""
        (repo / "a.txt").write_text("edited", encoding="utf-8")
        (repo / "b.txt").write_text("edited", encoding="utf-8")

        checks.ensure_state(repo, "s", "a.txt")
        checks.ensure_state(repo, "s", "b.txt")

        assert self._changes(repo) == {"a.txt", "b.txt"}

    def test_saving_the_checks_keeps_an_edit_made_meanwhile(self, repo):
        (repo / "a.txt").write_text("user's own", encoding="utf-8")
        checks.ensure_state(repo, "s")
        # The stop hook works on its copy while an edit hook claims a.txt.
        checks.ensure_state(repo, "s", "a.txt")

        checks.save_checked(repo, "s", {"a.txt": "hash"})

        state = checks.load_states(repo, "s")[str(repo)]
        assert "a.txt" not in state["dirty"]
        assert state["edited"]
        assert state["checked"] == {"a.txt": "hash"}

    def test_a_lock_taken_over_meanwhile_is_left_to_its_new_owner(self, repo):
        lock = checks.states_file(repo, "s").with_suffix(".lock")

        with checks.state_lock(repo, "s"):
            lock.write_text("another hook", encoding="utf-8")

        assert lock.read_text(encoding="utf-8") == "another hook"

    def test_a_stale_lock_is_taken_over(self, repo, monkeypatch):
        monkeypatch.setattr(checks, "LOCK_TIMEOUT", 0.2)
        lock = checks.states_file(repo, "s").with_suffix(".lock")
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text("", encoding="utf-8")

        checks.ensure_state(repo, "s")

        assert str(repo) in checks.load_states(repo, "s")
        assert not lock.exists()

    def test_commits_after_a_branch_switch_count(self, repo):
        _git(repo, "branch", "other")
        _git(repo, "switch", "-q", "feature")
        checks.ensure_state(repo, "s")

        _git(repo, "switch", "-q", "other")
        _commit(repo, "on_other.txt")

        assert self._changes(repo) == {"on_other.txt"}

    @pytest.mark.parametrize("command", [["switch", "-q"], ["merge", "-q", "--ff-only"]])
    def test_older_commits_of_a_branch_do_not_count(self, repo, command):
        checks.ensure_state(repo, "s")

        _git(repo, *command, "feature")

        assert self._changes(repo) == set()

    def test_commits_count_after_a_rebase(self, repo):
        _commit(repo, "main2.txt")
        _git(repo, "switch", "-q", "feature")
        checks.ensure_state(repo, "s")
        _commit(repo, "own.txt")

        _git(repo, "rebase", "-q", "main")

        assert self._changes(repo) == {"own.txt"}

    def test_files_from_a_merge_do_not_count(self, repo):
        checks.ensure_state(repo, "s")
        _commit(repo, "own.txt")
        _git(repo, "merge", "-q", "--no-edit", "feature")

        assert self._changes(repo) == {"own.txt"}


class TestStop:
    """``on_stop`` with the tools replaced by *tools*: a result or an error per tool."""

    @pytest.fixture
    def runs(self):
        return []

    @pytest.fixture
    def tools(self, monkeypatch, runs):
        results: dict = {tool: {} for tool in ("ruff", "mypy", "pytest", "tsc", "vitest")}

        def fake(tool):
            def find(*_):
                runs.append(tool)
                if isinstance(results[tool], Exception):
                    raise results[tool]
                return results[tool]

            return find

        for tool in results:
            monkeypatch.setattr(checks, f"{tool}_problems", fake(tool))
        return results

    @pytest.fixture
    def event(self, repo):
        checks.ensure_state(repo, "s")
        (repo / "new.py").write_text("x = 1\n", encoding="utf-8")
        return {"session_id": "s"}

    def test_only_the_check_that_could_not_run_is_tried_again(
        self, repo, event, tools, runs, capsys
    ):
        tools["mypy"] = checks.ToolError("no .venv")

        assert checks.on_stop(repo, event) == 0
        assert "no .venv" in json.loads(capsys.readouterr().out)["systemMessage"]
        assert checks.on_stop(repo, event) == 0
        assert capsys.readouterr().out == ""
        tools["mypy"] = {}
        assert checks.on_stop(repo, event) == 0
        assert checks.on_stop(repo, event) == 0
        assert runs == ["ruff", "mypy", "mypy", "mypy"]

    def test_a_timeout_is_not_repeated_for_the_same_files(self, repo, event, tools, runs):
        tools["mypy"] = checks.ToolTimeoutError("timed out")

        checks.on_stop(repo, event)
        checks.on_stop(repo, event)

        assert runs == ["ruff", "mypy"]

    def test_the_same_problem_blocks_once(self, repo, event, tools, capsys):
        tools["ruff"] = {"new.py: F821": ["line 1"]}

        assert checks.on_stop(repo, event) == checks.BLOCK
        assert "new.py: F821  (line 1)" in capsys.readouterr().err
        assert checks.on_stop(repo, event) == 0

    def test_type_errors_survive_a_vitest_timeout(self, repo, tools):
        tools["tsc"] = {"TS2322": [""]}
        tools["vitest"] = checks.ToolTimeoutError("timed out")

        report = checks.check_changes(repo, {"frontend/src/a.ts": "hash"}, {})

        assert report.sections == ["tsc:\nTS2322"]
        assert report.notes == ["vitest timed out"]

    def test_an_edited_file_in_another_worktree_is_checked(
        self, repo, event, tools, tmp_path, capsys
    ):
        other = tmp_path / "other"
        _git(repo, "worktree", "add", "-q", str(other), "feature")
        (repo / "new.py").unlink()
        (other / "edited.py").write_text("x = 1\n", encoding="utf-8")
        checks.ensure_state(other, "s", "edited.py")
        tools["mypy"] = {"edited.py: bad": [""]}

        assert checks.on_stop(repo, event) == checks.BLOCK
        assert str(other) in capsys.readouterr().err


def test_a_missing_tool_is_not_taken_for_a_clean_result(monkeypatch):
    monkeypatch.setattr(checks, "project_python", lambda _: "python")
    monkeypatch.setattr(checks, "run", lambda *_, **__: (1, "", "python: No module named ruff"))

    with pytest.raises(checks.ToolError, match="ruff is not installed"):
        checks.ruff_problems(ROOT, ["a.py"])


class TestStopBudget:
    """Claude Code kills the stop hook at its timeout; then nothing is reported at all."""

    SLEEP = (sys.executable, "-c", "import time; time.sleep(5)")

    def test_the_budget_ends_before_the_hook_is_killed(self):
        settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
        (group,) = settings["hooks"]["Stop"]

        assert group["hooks"][0]["timeout"] >= checks.STOP_BUDGET + 60

    def test_a_tool_cut_short_runs_again_at_the_next_stop(self, monkeypatch, tmp_path):
        monkeypatch.setattr(checks, "deadline", time.monotonic() + 0.5)

        with pytest.raises(checks.ToolError) as error:
            checks.run(list(self.SLEEP), tmp_path, budgeted=True)

        assert not isinstance(error.value, checks.ToolTimeoutError)

    def test_no_tool_starts_once_the_budget_is_used(self, monkeypatch, tmp_path):
        monkeypatch.setattr(checks, "deadline", time.monotonic() - 1)
        started = time.monotonic()

        with pytest.raises(checks.ToolError) as error:
            checks.run(list(self.SLEEP), tmp_path, budgeted=True)

        assert not isinstance(error.value, checks.ToolTimeoutError)
        assert time.monotonic() - started < 1

    def test_git_ignores_the_budget(self, monkeypatch, repo):
        monkeypatch.setattr(checks, "deadline", time.monotonic() - 1)

        assert checks.git(repo, "rev-parse", "--is-inside-work-tree") == "true"


class TestRelatedTests:
    @pytest.mark.parametrize(
        ("changed", "expected"),
        [
            ("testbench_ai_service/llm/factory.py", "tests/unit/llm/test_factory.py"),
            (
                "testbench_ai_service/agents/test_case_set_job.py",
                "tests/unit/agents/test_case_set_reviewer/test_service.py",
            ),
            (
                "tests/integration/test_general_routes.py",
                "tests/integration/test_general_routes.py",
            ),
            ("tests/integration/conftest.py", "tests/integration"),
            ("tests/fixtures/path_vectors.json", "tests/unit/webui/test_paths.py"),
        ],
    )
    def test_finds_tests(self, changed, expected):
        tests, untested = checks.related_tests(ROOT, [changed])

        assert expected in tests
        assert untested == []

    @pytest.mark.parametrize(
        "name",
        [
            "tests/helpers/__init__.py",
            # Their folder is the whole suite: about 6 minutes, more than the stop budget.
            "tests/conftest.py",
            "tests/unit/conftest.py",
        ],
    )
    def test_names_test_support_it_does_not_run(self, name):
        assert checks.related_tests(ROOT, [name]) == ([], [name])

    def test_names_files_without_tests(self):
        name = "testbench_ai_service/no_such_module.py"

        assert checks.related_tests(ROOT, [name]) == ([], [name])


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


def test_the_baseline_covers_every_test_folder_the_stop_hook_runs(monkeypatch, tmp_path):
    folders = []
    monkeypatch.setattr(checks, "BASELINE", tmp_path / "baseline.json")
    monkeypatch.setattr(checks, "ruff_problems", lambda *_: {})
    monkeypatch.setattr(checks, "mypy_problems", lambda *_: {})
    monkeypatch.setattr(
        checks, "pytest_problems", lambda _root, files, **_: folders.extend(files) or {}
    )

    checks.update_baseline(tmp_path)

    assert set(folders) == {"tests/unit", "tests/integration"}


def test_each_worktree_is_checked_against_its_own_baseline(tmp_path):
    baseline = tmp_path / ".claude" / "hooks" / "baseline.json"
    baseline.parent.mkdir(parents=True)
    baseline.write_text('{"mypy": {"old.py: error": 1}}', encoding="utf-8")

    assert checks.load_baseline(tmp_path) == {"mypy": {"old.py: error": 1}}


class TestRobustness:
    @staticmethod
    def _venv(folder):
        for python in (folder / "Scripts" / "python.exe", folder / "bin" / "python"):
            python.parent.mkdir(parents=True, exist_ok=True)
            python.write_text("", encoding="utf-8")

    def test_the_checkouts_own_venv_comes_first(self, monkeypatch, tmp_path):
        self._venv(tmp_path / "checkout" / ".venv")
        self._venv(tmp_path / "short")
        monkeypatch.setenv("UV_PROJECT_ENVIRONMENT", str(tmp_path / "short"))

        python = checks.project_python(tmp_path / "checkout")

        assert Path(python).is_relative_to(tmp_path / "checkout")

    def test_the_configured_venv_serves_a_checkout_without_one(self, monkeypatch, tmp_path):
        self._venv(tmp_path / "short")
        monkeypatch.setenv("UV_PROJECT_ENVIRONMENT", str(tmp_path / "short"))

        python = checks.project_python(tmp_path / "checkout")

        assert Path(python).is_relative_to(tmp_path / "short")

    def test_a_path_in_another_form_does_not_crash_ruff(self, monkeypatch, tmp_path):
        found = [{"filename": "X:/junction/a.py", "code": "F401", "message": "unused",
                  "location": {"row": 3}}]  # fmt: skip
        monkeypatch.setattr(checks, "run_python_tool", lambda *_, **__: (1, json.dumps(found), ""))

        problems = checks.ruff_problems(tmp_path, ["a.py"])

        assert any("F401 unused" in key for key in problems)

    def test_a_state_file_removed_meanwhile_does_not_crash(self, repo, monkeypatch):
        old = checks.states_file(repo, "other").with_suffix(".json")
        old.parent.mkdir(parents=True, exist_ok=True)
        old.write_text("{}", encoding="utf-8")
        real_stat = Path.stat

        def stat(path, *args, **kwargs):
            if path == old:
                raise FileNotFoundError(path)  # another session removed it
            return real_stat(path, *args, **kwargs)

        monkeypatch.setattr(Path, "stat", stat)

        checks.ensure_state(repo, "s")

        assert str(repo) in checks.load_states(repo, "s")


class TestWorktreeVenv:
    def test_a_worktree_gets_a_venv_named_after_it(self, monkeypatch, tmp_path):
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
        root = Path("E:/repo/.claude/worktrees/feat+x/.claude/worktrees/inner")

        assert checks.worktree_venv(root) == tmp_path / "tbai-venvs" / "inner"

    def test_the_main_checkout_keeps_its_own(self):
        assert checks.worktree_venv(Path("E:/repo")) is None

    @pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
    def test_the_bash_snippet_gives_the_same_venv(self, monkeypatch, tmp_path):
        worktree = tmp_path / ".claude" / "worktrees" / "feat+x"
        (worktree / "sub").mkdir(parents=True)
        env_file = tmp_path / "env.sh"
        env_file.write_text(checks.VENV_SNIPPET, encoding="utf-8", newline="\n")
        script = f'. "{env_file.as_posix()}"; printf %s "$UV_PROJECT_ENVIRONMENT"'
        env = {"PATH": "/usr/bin:/bin", "LOCALAPPDATA": "C:/local", "VIRTUAL_ENV": "x"}

        done = subprocess.run(
            ["bash", "-c", script],
            cwd=worktree / "sub",
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )

        assert done.stdout == "C:/local/tbai-venvs/feat+x"

    def test_project_python_finds_the_worktree_venv(self, monkeypatch, tmp_path):
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
        monkeypatch.delenv("UV_PROJECT_ENVIRONMENT", raising=False)
        TestRobustness._venv(tmp_path / "local" / "tbai-venvs" / "wt")

        python = checks.project_python(tmp_path / ".claude" / "worktrees" / "wt")

        assert Path(python).is_relative_to(tmp_path / "local" / "tbai-venvs" / "wt")

    def test_the_env_file_gets_the_snippet_once(self, monkeypatch, tmp_path):
        env_file = tmp_path / "env.sh"
        monkeypatch.setenv("CLAUDE_ENV_FILE", str(env_file))

        checks.write_env_file()
        checks.write_env_file()

        assert env_file.read_text(encoding="utf-8").count("tbai-venvs") == 1


def test_prettier_falls_back_to_the_main_checkouts_node_modules(monkeypatch, tmp_path):
    main, worktree = tmp_path / "main", tmp_path / "main" / ".claude" / "worktrees" / "wt"
    prettier = main / "frontend" / "node_modules" / "prettier" / "bin" / "prettier.cjs"
    prettier.parent.mkdir(parents=True)
    prettier.write_text("", encoding="utf-8")
    worktree.mkdir(parents=True)
    monkeypatch.setattr(checks, "git", lambda *_: str(main / ".git"))

    assert checks.node_tool(worktree, "prettier/bin/prettier.cjs", main_checkout=True)[1] == str(
        prettier
    )
    with pytest.raises(checks.ToolError):
        checks.node_tool(worktree, "typescript/bin/tsc")


class TestGuards:
    @pytest.fixture(autouse=True)
    def project(self, monkeypatch, tmp_path):
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
        monkeypatch.setattr(guards.tempfile, "gettempdir", lambda: str(tmp_path))
        (tmp_path / "docs").mkdir()
        (tmp_path / "docs" / "cli.md").write_text("x", encoding="utf-8")
        return tmp_path

    def _run(self, handler, event, capsys):
        handler(event)
        out = capsys.readouterr().out
        return json.loads(out) if out else None

    @pytest.mark.parametrize("path", ["docs/adr/0001-x.md", "docs/superpowers/plans/p.md"])
    def test_working_documents_in_docs_are_denied(self, project, capsys, path):
        event = {"tool_name": "Write", "tool_input": {"file_path": str(project / path)}}

        answer = self._run(guards.guard_docs, event, capsys)

        assert answer["hookSpecificOutput"]["permissionDecision"] == "deny"

    def test_a_new_docs_page_needs_confirmation(self, project, capsys):
        event = {"tool_name": "Write", "tool_input": {"file_path": str(project / "docs/new.md")}}

        answer = self._run(guards.guard_docs, event, capsys)

        assert answer["hookSpecificOutput"]["permissionDecision"] == "ask"

    @pytest.mark.parametrize("path", ["docs/cli.md", "adr/0007-x.md"])
    def test_product_docs_and_adrs_pass(self, project, capsys, path):
        event = {"tool_name": "Edit", "tool_input": {"file_path": str(project / path)}}

        assert self._run(guards.guard_docs, event, capsys) is None

    def _edit(self, project, path):
        guards.after_edit({"session_id": "s", "tool_input": {"file_path": str(project / path)}})

    def test_console_changes_without_images_are_reminded_once(self, project, capsys):
        self._edit(project, "frontend/src/screens/Jobs.tsx")

        first = self._run(guards.stop, {"session_id": "s"}, capsys)
        second = self._run(guards.stop, {"session_id": "s"}, capsys)

        assert first["decision"] == "block"
        assert "frontend/src/screens/Jobs.tsx" in first["reason"]
        assert second is None

    def test_files_in_an_entered_worktree_count_from_its_own_root(self, project, capsys):
        worktree = project / ".claude" / "worktrees" / "wt"
        worktree.mkdir(parents=True)
        _git(worktree, "init", "-q")
        adr = {"tool_name": "Write", "tool_input": {"file_path": str(worktree / "docs/adr/x.md")}}

        denied = self._run(guards.guard_docs, adr, capsys)
        self._edit(project, ".claude/worktrees/wt/frontend/src/screens/Jobs.tsx")
        reminder = self._run(guards.stop, {"session_id": "s"}, capsys)

        assert denied["hookSpecificOutput"]["permissionDecision"] == "deny"
        assert "frontend/src/screens/Jobs.tsx" in reminder["reason"]

    @pytest.mark.parametrize("path", ["docs/web-console/images/jobs.png", None])
    def test_updated_images_or_only_tests_need_no_reminder(self, project, capsys, path):
        self._edit(project, "frontend/src/screens/Jobs.test.tsx")
        if path:
            self._edit(project, "frontend/src/screens/Jobs.tsx")
            self._edit(project, path)

        assert self._run(guards.stop, {"session_id": "s"}, capsys) is None
