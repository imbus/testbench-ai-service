---
name: console-screenshots
description: Use when a change is visible in the web console (layout, labels, dialogs, pages, styling) and the images or videos in docs/web-console/images/ must be recaptured, or when a console screen has to be looked at in a real browser to check a change.
---

# Console screenshots

Images in `docs/web-console/images/` are captured from the **preview harness**
(`frontend/preview.html`, fixtures in `frontend/src/dev/preview.tsx`): the real console against
fixture answers, no running service. Each image has a **scene** in `scenes/<image>.mjs`; the
runner starts vite, drives headless Edge and writes the file.

## Steps

1. `frontend/node_modules` exists (in a fresh worktree: `npm ci` in `frontend/`).
2. Find the affected images: `grep -rn "images/" docs/web-console/*.md` shows which page embeds
   which image; pick the ones showing the changed screen.
3. Each affected image has a scene. Missing? Write `scenes/<image name>.mjs` (format below),
   starting from the closest existing scene.
4. Capture to a scratch folder first and look at every result:
   `node .claude/skills/console-screenshots/scripts/shot.mjs <scene ...> --out-dir <tmp>`.
5. Capture into the docs (no `--out-dir`), check the pages in `docs/web-console/` that embed them
   still describe what the images show, and name the updated images in the final report.

Done when every affected image is recaptured from a scene and looked at, or named as stale with
the reason it could not be captured.

## Scene format

```js
export default {
  out: 'jobs.png',                 // file name in docs/web-console/images/; .webm records a video
  route: '/admin/jobs',            // console route, opened via history.pushState
  ready: 'acme_rater',             // text to wait for before run()
  now: '2026-09-10T10:41:30Z',     // pinned clock: dates and durations render relative to now
  lang: 'en', theme: 'light',      // defaults
  query: '?login',                 // appended to preview.html (?login = signed out)
  overrides: { '/admin/api/jobs/j1': job, '/admin/api/x': { $status: 409, $body: {...} } },
  handlers: { '/admin/api/prompts/render': async ({ url, init, body }) => ({...}) },
  video: true,                     // record the whole scene into out (.webm)
  async run(page, { goto }) {},    // clicks and typing before the capture
  screenshot: { clip: {...} },     // extra page.screenshot options
  settle: 400,                     // ms to wait before the capture
}
```

`overrides` answer a path with fixed JSON; `handlers` compute the answer from the request
(`body` is the parsed JSON body). Handlers are serialised into the page: they use only their
arguments, no outer variables. Both take precedence over the preview fixtures.

## Gotchas

- Viewport 1440×900, English, light theme: every existing image uses them.
- Pin `now` whenever the screen shows a date or duration. Without it, a job of "today" shows a
  date and a running job a duration of months.
- The footer version comes from the `/status` fixture; older images may show another version.
- Prompt editor (Monaco, lazy): after opening a message wait for `.monaco-editor .view-lines`;
  type with `page.keyboard.insertText(...)` (plain typing is mangled by bracket auto-close) and
  type only a trigger character (e.g. `.`) to open completion.
- The `/admin/api/prompts/render` fixture is fixed to `generate_test_ideas`: for other agents
  answer it from the posted messages with a handler. Lint must answer per content; the save
  dialog needs a `/admin/api/prompts/{lang}/{agent}/plan` override.
- The Playwright MCP browser does not launch on this machine; this runner uses its own
  `playwright-core` (installed on first use under `%LOCALAPPDATA%/tbai-console-shots`) with the
  installed Edge.
