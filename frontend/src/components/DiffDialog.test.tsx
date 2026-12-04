import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { DRAFT_STORAGE_KEY, DraftProvider } from '../state/draft'
import { DiffDialog } from './DiffDialog'
import { i18n } from '../i18n'

// The assertions match the English copy.
beforeEach(() => i18n.changeLanguage('en'))

const fetchMock = vi.fn()

function jsonResponse(body: unknown, status = 200) {
  return { ok: status >= 200 && status < 300, status, json: async () => body } as Response
}

const PREVIEW_OK = {
  valid: true,
  issues: [],
  diffs: [
    {
      path: '/tmp/config.toml',
      diff: '--- /tmp/config.toml\n+++ /tmp/config.toml\n-port = 8010\n+port = 9999\n',
      added: 1,
      removed: 1,
    },
  ],
  restart_required: ['port'],
  in_flight_tasks: 0,
  toml: '[testbench-ai-service]\nport = 9999\n',
}

function renderDialog(onClose = vi.fn()) {
  window.localStorage.setItem(DRAFT_STORAGE_KEY, JSON.stringify({ port: 9999 }))
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={client}>
      <DraftProvider saved={{ port: 8010 }}>
        <DiffDialog onClose={onClose} />
      </DraftProvider>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  window.localStorage.clear()
  vi.stubGlobal('fetch', fetchMock)
  document.cookie = 'tbai_admin_csrf=token-123'
  fetchMock.mockReset()
})

describe('DiffDialog', () => {
  it('previews on open and shows the diff', async () => {
    fetchMock.mockResolvedValue(jsonResponse(PREVIEW_OK))

    renderDialog()

    expect(await screen.findByText(/-port = 8010/)).toBeInTheDocument()
    expect(screen.getByText(/\+port = 9999/)).toBeInTheDocument()
  })

  it('names the file it would write', async () => {
    fetchMock.mockResolvedValue(jsonResponse(PREVIEW_OK))

    renderDialog()

    expect(await screen.findByText(/\/tmp\/config\.toml/)).toBeInTheDocument()
  })

  it('warns that the change needs a restart', async () => {
    fetchMock.mockResolvedValue(jsonResponse(PREVIEW_OK))

    renderDialog()

    await screen.findByText(/Needs a restart:/)
    // Scoped to the restart line: /port/ alone also matches the diff body,
    // and Testing Library throws on multiple matches.
    expect(screen.getByText(/Needs a restart:/).textContent).toContain('port')
  })

  it('applies and closes on success', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(PREVIEW_OK)).mockResolvedValueOnce(
      jsonResponse({
        written: ['/tmp/config.toml'],
        backup: '/tmp/config.toml.bak',
        restart_required: [],
        reloaded: true,
        in_flight_tasks: 0,
      }),
    )
    const onClose = vi.fn()
    renderDialog(onClose)

    await screen.findByText(/-port = 8010/)
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }))

    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(fetchMock.mock.calls[1][0]).toBe('/admin/api/config/apply')
  })

  it('clears the draft after a successful apply', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(PREVIEW_OK)).mockResolvedValueOnce(
      jsonResponse({
        written: ['/tmp/config.toml'],
        backup: null,
        restart_required: [],
        reloaded: true,
        in_flight_tasks: 0,
      }),
    )
    renderDialog()

    await screen.findByText(/-port = 8010/)
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }))

    await waitFor(() => expect(window.localStorage.getItem(DRAFT_STORAGE_KEY)).toBeNull())
  })

  it('shows the validation issues and offers no apply when the draft is invalid', async () => {
    fetchMock.mockResolvedValue(
      jsonResponse({
        valid: false,
        issues: [{ path: 'port', message: 'Input should be a valid integer', toml_section: '[x]' }],
        diffs: [],
        restart_required: [],
        in_flight_tasks: 0,
        toml: '',
      }),
    )

    renderDialog()

    expect(await screen.findByText(/Input should be a valid integer/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Apply' })).not.toBeInTheDocument()
  })

  it('warns about in-flight agent runs', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ ...PREVIEW_OK, in_flight_tasks: 2 }))

    renderDialog()

    expect(await screen.findByText(/2 agent runs are still in flight/)).toBeInTheDocument()
  })

  it('closes without applying', async () => {
    fetchMock.mockResolvedValue(jsonResponse(PREVIEW_OK))
    const onClose = vi.fn()
    renderDialog(onClose)

    await screen.findByText(/-port = 8010/)
    await userEvent.click(screen.getByRole('button', { name: 'Close' }))

    expect(onClose).toHaveBeenCalled()
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('reports a failed apply and keeps the dialog open', async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse(PREVIEW_OK))
      .mockResolvedValueOnce(jsonResponse({ detail: 'Cannot write /tmp/config.toml' }, 400))
    const onClose = vi.fn()
    renderDialog(onClose)

    await screen.findByText(/-port = 8010/)
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Cannot write /tmp/config.toml')
    expect(onClose).not.toHaveBeenCalled()
  })

  it('renders the summary message and every field-level reason from a structured 422 apply rejection', async () => {
    // Guards the field-level reasons, not just the summary: an untested
    // rendering path here is one refactor away from silently reverting to
    // "the configuration is not valid" with no field named — the exact
    // regression the preview/apply issue plumbing exists to prevent.
    fetchMock.mockResolvedValueOnce(jsonResponse(PREVIEW_OK)).mockResolvedValueOnce(
      jsonResponse(
        {
          detail: {
            message: 'The configuration is not valid and was not written.',
            issues: [
              {
                path: 'logging.file.file_name',
                message: 'directory does not exist: /nope',
                toml_section: '[testbench-ai-service.logging.file]',
              },
              {
                path: 'port',
                message: 'Input should be a valid integer',
                toml_section: '[testbench-ai-service]',
              },
            ],
          },
        },
        422,
      ),
    )
    renderDialog()

    await screen.findByText(/-port = 8010/)
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The configuration is not valid and was not written.',
    )
    const dirIssue = screen.getByText(/directory does not exist: \/nope/)
    expect(dirIssue.closest('li')).toHaveTextContent('logging.file.file_name')
    const portIssue = screen.getByText(/Input should be a valid integer/)
    expect(portIssue.closest('li')).toHaveTextContent('port')
  })

  it('still shows a plain string apply-rejection detail (the non-structured branch)', async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse(PREVIEW_OK))
      .mockResolvedValueOnce(jsonResponse({ detail: 'Cannot write /tmp/config.toml' }, 400))
    renderDialog()

    await screen.findByText(/-port = 8010/)
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Cannot write /tmp/config.toml')
  })

  it('shows the message from an apply rejection whose detail is an object without issues, without crashing', async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse(PREVIEW_OK))
      .mockResolvedValueOnce(jsonResponse({ detail: { message: 'Unexpected error' } }, 500))
    renderDialog()

    await screen.findByText(/-port = 8010/)
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Unexpected error')
  })

  it('shows the backup path alongside the reload detail when a reload fails for another reason', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(PREVIEW_OK)).mockResolvedValueOnce(
      jsonResponse({
        written: ['/tmp/config.toml'],
        backup: '/tmp/config.toml.bak',
        restart_required: [],
        reloaded: false,
        reload_detail: 'Could not open the log file for writing.',
        in_flight_tasks: 0,
      }),
    )
    const onClose = vi.fn()
    renderDialog(onClose)

    await screen.findByText(/-port = 8010/)
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }))

    expect(await screen.findByText(/Could not open the log file for writing\./)).toBeInTheDocument()
    expect(screen.getByText(/\/tmp\/config\.toml\.bak/)).toBeInTheDocument()
    expect(onClose).not.toHaveBeenCalled()
  })

  it('renders the valid issue and does not crash when a structured 422 issues array contains a null entry', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(PREVIEW_OK)).mockResolvedValueOnce(
      jsonResponse(
        {
          detail: {
            message: 'The configuration is not valid and was not written.',
            issues: [
              null,
              { path: 'port', message: 'Input should be a valid integer', toml_section: '[x]' },
            ],
          },
        },
        422,
      ),
    )
    renderDialog()

    await screen.findByText(/-port = 8010/)
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The configuration is not valid and was not written.',
    )
    const portIssue = screen.getByText(/Input should be a valid integer/)
    expect(portIssue.closest('li')).toHaveTextContent('port')
  })

  it('skips a structured 422 issue entry with no message rather than rendering an empty row', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(PREVIEW_OK)).mockResolvedValueOnce(
      jsonResponse(
        {
          detail: {
            message: 'The configuration is not valid and was not written.',
            issues: [
              { path: 'port', toml_section: '[x]' },
              { path: 'host', message: 'Input should be a valid string', toml_section: '[x]' },
            ],
          },
        },
        422,
      ),
    )
    renderDialog()

    await screen.findByText(/-port = 8010/)
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }))

    expect(await screen.findByText(/Input should be a valid string/)).toBeInTheDocument()
    expect(screen.getAllByRole('listitem')).toHaveLength(1)
  })

  it('falls back to just the summary message when every structured 422 issue entry is malformed', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(PREVIEW_OK)).mockResolvedValueOnce(
      jsonResponse(
        {
          detail: {
            message: 'The configuration is not valid and was not written.',
            issues: [null, { toml_section: '[x]' }, { path: 'port' }],
          },
        },
        422,
      ),
    )
    renderDialog()

    await screen.findByText(/-port = 8010/)
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The configuration is not valid and was not written.',
    )
    expect(screen.queryByRole('list')).not.toBeInTheDocument()
  })
})

describe('DiffDialog — changing the TestBench server', () => {
  const PREVIEW_SERVER = {
    ...PREVIEW_OK,
    restart_required: [],
    server_login_required: true,
    diffs: [
      {
        path: '/tmp/config.toml',
        diff: '-tb_server_url = "https://old:9443/api/"\n+tb_server_url = "https://new:9443/api/"\n',
        added: 1,
        removed: 1,
      },
    ],
  }

  it('asks for an Administrator login at the new server before it lets the change apply', async () => {
    fetchMock.mockResolvedValue(jsonResponse(PREVIEW_SERVER))

    renderDialog()

    expect(await screen.findByText(/sign in there as an Administrator/i)).toBeInTheDocument()
    const apply = screen.getByRole('button', { name: 'Apply' })
    expect(apply).toBeDisabled()

    await userEvent.type(screen.getByLabelText('Username'), 'b.admin')
    await userEvent.type(screen.getByLabelText('Password'), 'secret')

    expect(apply).toBeEnabled()
  })

  it('sends the login along with the edits', async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(PREVIEW_SERVER)).mockResolvedValueOnce(
      jsonResponse({
        written: ['/tmp/config.toml'],
        backup: null,
        restart_required: [],
        reloaded: true,
        in_flight_tasks: 0,
        reload_detail: null,
        session: {
          username: 'b.admin',
          roles: ['Administrator'],
          is_admin: true,
          tb_server_url: 'https://new:9443/api/',
          has_user_key: true,
        },
      }),
    )
    const onClose = vi.fn()
    renderDialog(onClose)

    await screen.findByText(/sign in there as an Administrator/i)
    await userEvent.type(screen.getByLabelText('Username'), 'b.admin')
    await userEvent.type(screen.getByLabelText('Password'), 'secret')
    await userEvent.click(screen.getByRole('button', { name: 'Apply' }))

    await waitFor(() => expect(onClose).toHaveBeenCalled())
    const body = JSON.parse(fetchMock.mock.calls[1][1].body)
    expect(body.server_login).toEqual({ username: 'b.admin', password: 'secret' })
  })

  it('asks for no login when the server stays the same', async () => {
    fetchMock.mockResolvedValue(jsonResponse(PREVIEW_OK))

    renderDialog()

    await screen.findByText(/-port = 8010/)
    expect(screen.queryByLabelText('Password')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Apply' })).toBeEnabled()
  })
})
