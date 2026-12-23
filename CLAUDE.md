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
is impossible, name the images that are now stale.

Capturing on this machine: the Playwright MCP browser does not launch here. Use `playwright-core`
from a scratch folder with `chromium.launch({ channel: 'msedge', headless: true })`, viewport
1440×900, `localStorage` `tbai-console-lang=en` and `tbai-console-theme=light`. Serve with vite
and open `/admin/preview.html` (fixtures in `frontend/src/dev/preview.tsx`); switch routes with
`history.pushState` + `popstate`; override API answers per scene by wrapping `window.fetch` in an
init script. Monaco is lazy: wait for `.monaco-editor .view-lines`, type with
`keyboard.insertText`.

## Agents and TestBench HTML

Agent work (agents, `agent.yaml`, write-back, TestBench API, JSON report) starts with the
`developing-testbench-ai-agents` skill; HTML written into TestBench follows
`testbench-rich-text-html`.

## Running tests

- Run `tests/unit` and `tests/integration` as separate pytest calls (`tests/unit/test_tasks.py`
  leaks patches into a combined run).
- Prompt-engineering tests call a real LLM and are deselected by default (`-m prompt_engineering`).
- In a worktree under `.claude/worktrees/`, set `UV_PROJECT_ENVIRONMENT` to a short path (e.g. the
  job's tmp dir) before `uv sync`/`uv run`: Windows MAX_PATH silently drops deep `anthropic` files
  from a nested `.venv`, and tests then fail with `ModuleNotFoundError: anthropic.types.beta…`.
