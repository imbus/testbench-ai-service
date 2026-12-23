# TestBench AI Service

FastAPI service that imbus TestBench calls to run AI **agents**: an agent reads TestBench data over
REST, renders a Jinja prompt, asks an LLM and writes the answer back. The package also ships a React
web console (`/admin`) and a job page (`/jobs/{id}/view`).

- Use the terms of `CONTEXT.md` in code, docs and UI text.
- For work on an agent, its `agent.yaml`, write-back templates, TestBench REST calls or rich-text
  HTML, load the skill `developing-testbench-ai-agents` first. HTML that ends up in TestBench
  follows `testbench-rich-text-html` (TestBench renders it in a Swing editor, not a browser).
- Decisions are recorded in `adr/`. Read the relevant one before changing what it covers.

## Commands

```bash
uv sync --all-extras                        # creates the venv; needed once per worktree
uv run pytest tests/unit/llm                # run what you touched; all of tests/unit takes ~6 min
uv run pytest tests/integration             # real routes, TestBench mocked
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run testbench-ai-service start --dev     # auto-reload, DEBUG log
```

In `frontend/` (Node 20+, `npm ci` once per worktree):

```bash
npx vitest run src/screens/Jobs.test.tsx    # one file; `npm test` for all
npm run build                               # tsc + Vite into testbench_ai_service/static/ (git-ignored)
npm run dev                                 # proxies /admin/api to a service on 127.0.0.1:8010
```

- `tests/prompt_engineering` calls a real LLM and costs money. Run it only when asked.
- In a worktree under `.claude/worktrees/`, uv uses `%LOCALAPPDATA%/tbai-venvs/<worktree>`: the
  SessionStart hook sets `UV_PROJECT_ENVIRONMENT` for every Bash command, because a nested `.venv`
  exceeds Windows' path limit and silently breaks the `anthropic` package. The PowerShell tool does
  not get it; run `uv` from Bash there.
- `npm run format:check` flags every file in a CRLF checkout; add `-- --end-of-line auto`.

## Routines

Pick the routine that fits the request and start it without being asked. Say in one line which one you
chose. If a skill is not installed, do the same steps without it.

| Request | Steps |
| --- | --- |
| New feature or idea | `mattpocock-skills:grilling` and `mattpocock-skills:domain-modeling` -> plan, wait for approval -> `mattpocock-skills:tdd` |
| Bug, failing test, slowness | `mattpocock-skills:diagnosing-bugs` -> failing test -> fix |
| Refactoring | related tests green first -> change in small steps -> `simplify` |
| Merge | `code-review`, see "Before every merge" |

Skip the routine for questions, text changes and edits of a few lines, or when the user says so.

## Definition of done

1. New behavior and bug fixes have a test that fails without the change.
2. The related tests, ruff and mypy show no new problems. Name what you ran and its result.
3. Texts, prompts and templates are changed in **both** `en` and `de`.
4. User-visible changes have an entry under `[Unreleased]` in `CHANGELOG.md` and updated `docs/`.
5. Web console UI changes have recaptured images in `docs/web-console/images/`, captured with the
   skill `console-screenshots`. Name the updated images; name the ones that could not be captured
   as stale.

Hooks (`.claude/hooks/checks.py`) format each edited file, and check changes before you finish. They
report only problems missing from `.claude/hooks/baseline.json`, which lists the ones that already
existed. `.claude/hooks/guards.py` keeps working documents out of `docs/` and asks for images when
console sources changed. Never add entries to get a change through. After fixing old problems, run
`python .claude/hooks/checks.py update-baseline`.

## Before every merge

Run `/code-review` on the branch against its merge target, fix the real findings and commit. Then run
`python .claude/hooks/review_gate.py record`. A hook blocks `git merge` and `gh pr merge` for commits
that are not recorded; a later commit needs a new review. Merging `main` into a feature branch is
exempt. Never record a commit that was not reviewed.

## Architecture rules the code does not make obvious

- **State**: `main.create_app()` puts all singletons on `app.state`; get them through
  `dependencies.py`, never through module globals. Config hot reload depends on it.
- **Agents**: the contract is `agents/base.py`; `agents/routes.py` is generic. An agent's endpoint and
  class come from its `agent.yaml` (ADR 0004), so changing them needs a restart.
- **Settings** resolve request > project > global. Project overrides are keyed by project *name*.
- **JWT requests** take project, TOV and cycle from the token and ignore those in the body.
- **Jobs**: report progress through `jobs.handle.current_job()`. Job and usage writes must never
  fail a run. For several items use `jobs.items.gather_items`.
- **LLM**: for JSON answers use `Agent.get_structured_ai_response`; it validates and retries once.
- **Prompt render errors do not raise**: the message becomes empty and an error is logged.
- **TestBench writes** are not retried after a read error, so nothing is written twice
  (`transport.py`).
- **Console writes** (`webui/`): send sparse edits, never the whole config, because `GET /config`
  redacts credentials. Write `config.toml` through `tomlkit` to keep comments. Pass every path from
  a request through `security.resolve_within`.

## Repository conventions

- `docs/` is the published user documentation. Never put plans, specs or ADRs there: ADRs go to
  `adr/`, plans to `plans/`, which stays uncommitted.
- `config.toml`, `prompts/`, `templates/` and `usage.sqlite` at the root are local runtime files. The
  shipped prompts and templates are under `testbench_ai_service/`.
- Work on a branch, never on `main`. Commit subjects: `fix(console): Store only the chosen language`.
- Commit locally; the user pushes. The settings and `review_gate.py` block `git push`.
