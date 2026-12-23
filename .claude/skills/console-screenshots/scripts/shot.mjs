// Captures web console screenshots and videos for docs/web-console/images/ from scene files.
//
//   node shot.mjs <scene.mjs ...> [--all] [--out-dir DIR] [--keep-server]
//
// --all captures every scene in ../scenes. Without --out-dir the images replace the ones in
// docs/web-console/images/. Starts vite on the preview harness (frontend/preview.html, fixtures
// in frontend/src/dev/preview.tsx) and drives headless Edge through playwright-core.
// A scene file's default export is described in ../SKILL.md.
import { spawn, execFileSync } from 'node:child_process'
import { createRequire } from 'node:module'
import { existsSync, mkdirSync, readdirSync, rmSync } from 'node:fs'
import { createServer } from 'node:net'
import { homedir, tmpdir } from 'node:os'
import { basename, dirname, join, resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const HERE = dirname(fileURLToPath(import.meta.url))
const SCENES = resolve(HERE, '..', 'scenes')
const REPO = resolve(HERE, '..', '..', '..', '..')
const FRONTEND = join(REPO, 'frontend')
const IMAGES = join(REPO, 'docs', 'web-console', 'images')
const VIEWPORT = { width: 1440, height: 900 }

function parseArgs(argv) {
  const args = { scenes: [], outDir: IMAGES, keepServer: false }
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i]
    if (arg === '--all')
      args.scenes.push(...readdirSync(SCENES).filter((f) => f.endsWith('.mjs')).map((f) => join(SCENES, f)))
    else if (arg === '--out-dir') args.outDir = resolve(argv[++i])
    else if (arg === '--keep-server') args.keepServer = true
    else args.scenes.push(existsSync(arg) ? resolve(arg) : join(SCENES, arg.endsWith('.mjs') ? arg : `${arg}.mjs`))
  }
  if (!args.scenes.length) {
    console.error('usage: node shot.mjs <scene.mjs ...> [--all] [--out-dir DIR] [--keep-server]')
    process.exit(2)
  }
  return args
}

/** playwright-core from a cache folder outside the repo; installed on first use. */
function loadPlaywright() {
  const cache = join(process.env.LOCALAPPDATA || join(homedir(), '.cache'), 'tbai-console-shots')
  if (!existsSync(join(cache, 'node_modules', 'playwright-core'))) {
    mkdirSync(cache, { recursive: true })
    console.log(`installing playwright-core into ${cache} ...`)
    // npm is npm.cmd on Windows, which needs a shell; the shell joins the arguments unquoted.
    const windows = process.platform === 'win32'
    const prefix = windows ? `"${cache}"` : cache
    execFileSync('npm', ['install', '--prefix', prefix, '--no-audit', '--no-fund', 'playwright-core@1'], {
      stdio: 'inherit',
      shell: windows,
    })
  }
  return createRequire(join(cache, 'package.json'))('playwright-core')
}

function freePort() {
  return new Promise((ok) => {
    const server = createServer().listen(0, () => {
      const { port } = server.address()
      server.close(() => ok(port))
    })
  })
}

async function startVite() {
  const vite = join(FRONTEND, 'node_modules', 'vite', 'bin', 'vite.js')
  if (!existsSync(vite)) {
    console.error(`no ${vite}: run "npm ci" in ${FRONTEND} first`)
    process.exit(1)
  }
  const port = await freePort()
  const child = spawn(process.execPath, [vite, '--port', String(port), '--strictPort'], {
    cwd: FRONTEND,
    stdio: ['ignore', 'pipe', 'pipe'],
  })
  let log = ''
  child.stdout.on('data', (d) => (log += d))
  child.stderr.on('data', (d) => (log += d))
  const url = `http://localhost:${port}/admin/preview.html`
  for (let i = 0; i < 120; i++) {
    try {
      if ((await fetch(url)).ok) return { child, base: `http://localhost:${port}` }
    } catch {}
    await new Promise((r) => setTimeout(r, 500))
  }
  child.kill()
  throw new Error(`vite did not start:\n${log}`)
}

/** Runs in the page before preview.tsx: sets language/theme, layers overrides over its fetch. */
function initPage({ lang, theme, overrides, handlers }) {
  localStorage.setItem('tbai-console-lang', lang)
  localStorage.setItem('tbai-console-theme', theme)
  const compiled = Object.fromEntries(
    Object.entries(handlers).map(([path, src]) => [path, new Function(`return (${src})`)()]),
  )
  const json = (body, status = 200) =>
    new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
  let inner = window.fetch
  Object.defineProperty(window, 'fetch', {
    configurable: true,
    get: () => async (input, init) => {
      const url = new URL(typeof input === 'string' ? input : input.url ?? String(input), location.href)
      if (url.pathname in compiled) {
        const body = init?.body ? JSON.parse(init.body) : undefined
        const answer = await compiled[url.pathname]({ url, init, body })
        return answer instanceof Response ? answer : json(answer)
      }
      if (url.pathname in overrides) {
        const value = overrides[url.pathname]
        return value && typeof value === 'object' && '$status' in value
          ? json(value.$body ?? {}, value.$status)
          : json(value)
      }
      return inner(input, init)
    },
    set: (value) => {
      inner = value
    },
  })
}

async function goto(page, route) {
  await page.evaluate((r) => {
    history.pushState({}, '', r)
    dispatchEvent(new PopStateEvent('popstate'))
  }, route)
}

async function capture(browser, base, file, outDir) {
  const scene = (await import(pathToFileURL(file).href)).default
  const out = join(outDir, scene.out)
  const videoDir = scene.video ? join(tmpdir(), `tbai-shot-${process.pid}-${basename(file)}`) : null
  const context = await browser.newContext({
    viewport: scene.viewport ?? VIEWPORT,
    ...(videoDir ? { recordVideo: { dir: videoDir, size: scene.viewport ?? VIEWPORT } } : {}),
  })
  const page = await context.newPage()
  // Dates render relative to today (a job of today shows only the time): pin the clock.
  if (scene.now) await page.clock.setFixedTime(new Date(scene.now))
  await page.addInitScript(initPage, {
    lang: scene.lang ?? 'en',
    theme: scene.theme ?? 'light',
    overrides: scene.overrides ?? {},
    handlers: Object.fromEntries(Object.entries(scene.handlers ?? {}).map(([k, f]) => [k, f.toString()])),
  })
  await page.goto(`${base}/admin/preview.html${scene.query ?? ''}`)
  await page.waitForLoadState('networkidle')
  if (scene.route) await goto(page, scene.route)
  if (scene.ready) await page.getByText(scene.ready).first().waitFor()
  if (scene.run) await scene.run(page, { goto: (route) => goto(page, route) })
  await page.mouse.move(5, (scene.viewport ?? VIEWPORT).height - 5)
  await page.waitForTimeout(scene.settle ?? 400)
  mkdirSync(dirname(out), { recursive: true })
  if (videoDir) {
    const video = page.video()
    await context.close()
    await video.saveAs(out)
    rmSync(videoDir, { recursive: true, force: true })
  } else {
    await page.screenshot({ path: out, ...(scene.screenshot ?? {}) })
    await context.close()
  }
  console.log(`wrote ${out}`)
}

const args = parseArgs(process.argv.slice(2))
const { chromium } = loadPlaywright()
const { child, base } = await startVite()
const browser = await chromium.launch({ channel: 'msedge', headless: true })
let failed = false
try {
  for (const file of args.scenes) {
    try {
      await capture(browser, base, file, args.outDir)
    } catch (error) {
      failed = true
      console.error(`FAILED ${basename(file)}: ${error.message}`)
    }
  }
} finally {
  await browser.close()
  if (args.keepServer) console.log(`vite keeps running at ${base}/admin/preview.html (pid ${child.pid})`)
  else child.kill()
}
process.exit(failed ? 1 : 0)
