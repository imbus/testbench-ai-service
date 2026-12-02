/**
 * A project's agent variables: per agent its prompt variables and its `args`,
 * inheriting from the global agent until the project overrides them.
 */
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DraftProvider, useDraft } from '../state/draft'
import type { AgentArgsResponse, ConfigResponse } from '../api/types'
import { ProjectAgents } from './ProjectAgents'
import { i18n } from '../i18n'

beforeEach(() => i18n.changeLanguage('en'))

const DISK = {
  language: 'de',
  agents: {
    finder: {
      enabled: true,
      endpoint_path: '/f',
      class_path: 'a.F',
      prompt: { file: 'f.yaml' },
      args: { max_candidates: 10, rm_password: '***REDACTED***' },
    },
    reviewer: { enabled: true, endpoint_path: '/r', class_path: 'a.R', prompt: { file: 'r.yaml' } },
  },
  projects: {
    'Release 2.0': { agents: { finder: { args: { max_aspects: 5 } } } },
  },
}

const CONFIG: ConfigResponse = { running: DISK, disk: DISK, config_path: 'C:/svc/config.toml' }

const ARGS: AgentArgsResponse = {
  agents: {
    finder: {
      available: true,
      reason: null,
      fields: [
        {
          name: 'max_candidates',
          type: 'integer',
          title: null,
          description: 'Most sets passed on.',
          default: 15,
          has_default: true,
          required: false,
          nullable: false,
          choices: null,
          secret: false,
        },
        {
          name: 'max_aspects',
          type: 'integer',
          title: null,
          description: null,
          default: 12,
          has_default: true,
          required: false,
          nullable: false,
          choices: null,
          secret: false,
        },
        {
          name: 'min_confidence',
          type: 'enum',
          title: null,
          description: null,
          default: 'low',
          has_default: true,
          required: false,
          nullable: false,
          choices: ['high', 'medium', 'low'],
          secret: false,
        },
        {
          name: 'rm_password',
          type: 'string',
          title: null,
          description: null,
          default: null,
          has_default: true,
          required: false,
          nullable: true,
          choices: null,
          secret: true,
        },
      ],
    },
    reviewer: { available: true, reason: null, fields: [] },
  },
}

let fetchMock: ReturnType<typeof vi.fn>

beforeEach(() => {
  window.localStorage.clear()
  fetchMock = vi.fn(async (url: string) => {
    if (url.startsWith('/admin/api/config')) return ok(CONFIG)
    if (url.startsWith('/admin/api/agents/args')) return ok(ARGS)
    if (url.includes('/meta')) {
      return ok({
        name: 'P',
        summary: null,
        description: null,
        default_model: 'm',
        default_variant: 'V',
        variants: [{ name: 'V', description: null, model: null, vars: {} }],
      })
    }
    return { ok: false, status: 404, json: async () => ({ detail: 'no' }) } as Response
  })
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

function ok(body: unknown) {
  return { ok: true, status: 200, json: async () => body } as Response
}

function Edits() {
  const draft = useDraft()
  return <span data-testid="edits">{JSON.stringify(draft.edits)}</span>
}

function edits(): Record<string, unknown> {
  return JSON.parse(screen.getByTestId('edits').textContent ?? '{}')
}

function renderPage({ isAdmin = true, project = 'Release 2.0' } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[`/admin/projects/${encodeURIComponent(project)}/agents`]}>
        <DraftProvider saved={DISK}>
          <Routes>
            <Route
              path="/admin/projects/:project/agents"
              element={<ProjectAgents isAdmin={isAdmin} issues={[]} />}
            />
          </Routes>
          <Edits />
        </DraftProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

async function openFinder(user = userEvent.setup()) {
  await waitFor(() => expect(screen.getByTestId('project-agent-finder')).toBeInTheDocument())
  await user.click(
    within(screen.getByTestId('project-agent-finder')).getByRole('button', { name: /finder/ }),
  )
  return await screen.findByTestId('agent-args-finder')
}

describe('ProjectAgents', () => {
  it('lists every agent of the config, with the project name decoded', async () => {
    renderPage()
    await waitFor(() => expect(screen.getByTestId('project-agents')).toBeInTheDocument())
    expect(screen.getByRole('heading', { name: 'Release 2.0' })).toBeInTheDocument()
    expect(screen.getByTestId('project-agent-finder')).toBeInTheDocument()
    expect(screen.getByTestId('project-agent-reviewer')).toBeInTheDocument()
  })

  it('counts the overrides the project sets for an agent', async () => {
    renderPage()
    await waitFor(() => expect(screen.getByTestId('project-agent-finder')).toBeInTheDocument())
    expect(
      within(screen.getByTestId('project-agent-finder')).getByText('1 override'),
    ).toBeInTheDocument()
    expect(
      within(screen.getByTestId('project-agent-reviewer')).getByText('inherits global'),
    ).toBeInTheDocument()
  })

  it('shows an inherited arg empty, with the global value as the note', async () => {
    renderPage()
    const section = await openFinder()
    const input = within(section).getByLabelText('max_candidates') as HTMLInputElement
    expect(input.value).toBe('')
    expect(input.placeholder).toBe('10')
    expect(within(section).getAllByTestId('inherit-note')[0].textContent).toMatch(/Global: 10/)
  })

  it("falls back to the agent's default where the global table says nothing", async () => {
    renderPage()
    const section = await openFinder()
    const row = within(section)
      .getByLabelText('min_confidence')
      .closest('[data-testid="field-row"]')!
    expect(row.textContent).toMatch(/agent default: low/)
  })

  it('shows the value the project overrides', async () => {
    renderPage()
    const section = await openFinder()
    expect((within(section).getByLabelText('max_aspects') as HTMLInputElement).value).toBe('5')
  })

  it('queues an override at the project path, quoting the project name', async () => {
    const user = userEvent.setup()
    renderPage()
    const section = await openFinder(user)
    await user.type(within(section).getByLabelText('max_candidates'), '3')
    expect(edits()).toEqual({ 'projects."Release 2.0".agents.finder.args.max_candidates': 3 })
  })

  it('never shows or writes back a credential', async () => {
    const user = userEvent.setup()
    renderPage()
    const section = await openFinder(user)
    const secret = within(section).getByLabelText('rm_password') as HTMLInputElement
    expect(secret.type).toBe('password')
    expect(secret.value).toBe('')
    expect(screen.queryByText('***REDACTED***')).not.toBeInTheDocument()
    await user.type(secret, 'pw')
    expect(edits()).toEqual({ 'projects."Release 2.0".agents.finder.args.rm_password': 'pw' })
    await user.clear(secret)
    expect(edits()).toEqual({})
  })

  it('says so for an agent without args', async () => {
    const user = userEvent.setup()
    renderPage()
    await waitFor(() => expect(screen.getByTestId('project-agent-reviewer')).toBeInTheDocument())
    await user.click(
      within(screen.getByTestId('project-agent-reviewer')).getByRole('button', {
        name: /reviewer/,
      }),
    )
    expect(await screen.findByText('This agent has no agent variables.')).toBeInTheDocument()
  })

  it('is read-only for a non-admin', async () => {
    renderPage({ isAdmin: false })
    const section = await openFinder()
    expect(within(section).queryByRole('textbox')).not.toBeInTheDocument()
    expect(within(section).getByText('5')).toBeInTheDocument()
  })
})
