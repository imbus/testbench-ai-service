# TestBench AI Service

Domain language: `CONTEXT.md` (use its terms, avoid its _Avoid_ words). Decisions: `adr/`.
Commands for tests, lint, types and the console build: `CONTRIBUTING.md`.

## Where things go

- `docs/` is product documentation for users. ADRs go to `adr/NNNN-slug.md` (with `status:`
  frontmatter), plans to `plans/<feature>.md` (left untracked), other working notes outside the
  repo or in the job's tmp dir.
- Every feature or fix lives on its own branch from `main`. Commit locally; the user pushes.

## Changing the web console

A change visible in the console (layout, labels, dialogs, pages, styling) ships with recaptured
images in `docs/web-console/images/` (same file names, same viewport) and a check that the pages
in `docs/web-console/` still match. Name the updated images in the final report; when capturing
is impossible, name the images that are now stale. Capture them with the `console-screenshots`
skill (one scene file per image).

## Agents and TestBench HTML

Agent work (agents, `agent.yaml`, write-back, TestBench API, JSON report) starts with the
`developing-testbench-ai-agents` skill; HTML written into TestBench follows
`testbench-rich-text-html`.

## Running tests

- Run `tests/unit` and `tests/integration` as separate pytest calls (`tests/unit/test_tasks.py`
  leaks patches into a combined run).
- Prompt-engineering tests call a real LLM and are deselected by default (`-m prompt_engineering`).
- Worktrees under `.claude/worktrees/` get a uv venv on a short path
  (`%LOCALAPPDATA%/tbai-venvs/<worktree>`), set for every Bash command by the SessionStart hook: a
  nested `.venv` exceeds Windows MAX_PATH and silently loses deep `anthropic` files. The
  PowerShell tool does not get it; run `uv` from Bash there.
