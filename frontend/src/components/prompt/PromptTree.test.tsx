import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { PromptVariantDoc } from '../../api/types'
import { PromptTree } from './PromptTree'
import { i18n } from '../../i18n'

// The assertions match the English copy.
beforeEach(() => i18n.changeLanguage('en'))

const VARIANTS: PromptVariantDoc[] = [
  {
    name: 'Thorough',
    description: null,
    model: 'gpt-5.5',
    vars: {},
    messages: [
      { role: 'system', source: 'file', file: 'sys.jinja', content: 'x', readable: true, uid: 's' },
      {
        role: 'user',
        source: 'inline',
        file: null,
        content: 'Explain {{ agent.defect }}',
        readable: true,
        uid: 'u',
      },
    ],
  },
  { name: 'Quick', description: null, model: null, vars: {}, messages: [] },
  {
    name: 'Pipeline',
    description: null,
    model: null,
    vars: {},
    messages: [],
    steps: {
      aspects: [
        {
          role: 'system',
          source: 'file',
          file: 'aspects_system.jinja',
          content: 'a',
          readable: true,
        },
        { role: 'user', source: 'file', file: 'aspects_user.jinja', content: 'b', readable: true },
      ],
      prefilter: [
        { role: 'system', source: 'inline', file: null, content: 'Screen it', readable: true },
      ],
    },
  },
]

function setup(overrides = {}) {
  const props = {
    variants: VARIANTS,
    selectedVariant: 'Thorough',
    activeTab: 'msg:u' as const,
    flagged: [],
    readOnly: false,
    onOpenMeta: vi.fn(),
    onPickVariant: vi.fn(),
    onOpenVariantSettings: vi.fn(),
    onPickMessage: vi.fn(),
    onPickStep: vi.fn(),
    onOpenStep: vi.fn(),
    onAddStep: vi.fn(),
    onMoveStep: vi.fn(),
    onRemoveStep: vi.fn(),
    onAddVariant: vi.fn(),
    onAddMessage: vi.fn(),
    onAddStepMessage: vi.fn(),
    onOpenRender: vi.fn(),
    ...overrides,
  }
  render(<PromptTree {...props} />)
  return props
}

describe('PromptTree', () => {
  it("lists only the selected variant's messages, by file or first line", () => {
    setup()
    const tree = screen.getByTestId('prompt-tree')
    expect(within(tree).getByRole('button', { name: /sys\.jinja/ })).toBeInTheDocument()
    expect(
      within(tree).getByRole('button', { name: /Explain \{\{ agent\.defect \}\}/ }),
    ).toHaveAttribute('aria-current', 'true')
  })

  it('picks a variant, a message, the meta row and the settings', async () => {
    const props = setup()
    await userEvent.click(screen.getByRole('button', { name: 'Quick' }))
    expect(props.onPickVariant).toHaveBeenCalledWith('Quick')
    await userEvent.click(screen.getByRole('button', { name: /sys\.jinja/ }))
    expect(props.onPickMessage).toHaveBeenCalledWith(0, false)
    await userEvent.click(screen.getByRole('button', { name: /prompt\.yaml/ }))
    expect(props.onOpenMeta).toHaveBeenCalledWith(false)
    await userEvent.click(screen.getByRole('button', { name: 'Variant settings: Thorough' }))
    expect(props.onOpenVariantSettings).toHaveBeenCalledWith('Thorough', false)
  })

  it('pins on a double click', async () => {
    const props = setup()
    await userEvent.dblClick(screen.getByRole('button', { name: /sys\.jinja/ }))
    expect(props.onPickMessage).toHaveBeenLastCalledWith(0, true)
    await userEvent.dblClick(screen.getByRole('button', { name: /prompt\.yaml/ }))
    expect(props.onOpenMeta).toHaveBeenLastCalledWith(true)
  })

  it('marks the row of the active tab', () => {
    setup({ activeTab: 'meta' })
    expect(screen.getByRole('button', { name: /prompt\.yaml/ })).toHaveAttribute(
      'aria-current',
      'true',
    )
    expect(screen.getByRole('button', { name: /Explain/ })).not.toHaveAttribute('aria-current')
  })

  it('flags a message with lint errors', () => {
    setup({ flagged: [0] })
    expect(screen.getByRole('button', { name: /sys\.jinja/ })).toHaveAttribute(
      'aria-invalid',
      'true',
    )
  })

  it('marks a variant a save refusal named', () => {
    setup({ invalidVariants: ['Quick'] })
    expect(screen.getByRole('button', { name: 'Quick' })).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByRole('button', { name: 'Thorough' })).not.toHaveAttribute('aria-invalid')
  })

  it('renders a selected variant with no messages', () => {
    setup({ selectedVariant: 'Quick', activeTab: 'variant' })
    expect(screen.getByRole('button', { name: '+ message' })).toBeInTheDocument()
  })

  it('lists the referenced template files', () => {
    setup()
    expect(
      screen.getByText(/^sys\.jinja,/, { selector: '[data-testid="tree-files"] *' }),
    ).toBeInTheDocument()
  })

  it('hides every add button in a read-only session', () => {
    setup({ readOnly: true })
    expect(screen.queryByRole('button', { name: '+ message' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'New variant' })).not.toBeInTheDocument()
  })

  // Rendering is not an edit, so a read-only session sees the row too.
  it('opens the render tab from a row under the open variant', async () => {
    const props = setup({ readOnly: true })
    const row = screen.getByRole('button', { name: 'Render' })
    await userEvent.click(row)
    expect(props.onOpenRender).toHaveBeenLastCalledWith(false)
    await userEvent.dblClick(row)
    expect(props.onOpenRender).toHaveBeenLastCalledWith(true)
    expect(row).not.toHaveAttribute('aria-current')
  })

  it('marks the render row while the render tab is active', () => {
    setup({ activeTab: 'render' })
    expect(screen.getByRole('button', { name: 'Render' })).toHaveAttribute('aria-current', 'true')
  })

  it('has no render row without a handler', () => {
    setup({ onOpenRender: undefined })
    expect(screen.queryByRole('button', { name: 'Render' })).not.toBeInTheDocument()
  })

  it("lists a multi-step variant's messages per step and opens them", async () => {
    const props = setup({ selectedVariant: 'Pipeline', activeTab: 'step:1:aspects' })
    const aspects = screen.getByRole('group', { name: 'Step: aspects' })
    expect(within(aspects).getByRole('button', { name: /aspects_user\.jinja/ })).toHaveAttribute(
      'aria-current',
      'true',
    )
    await userEvent.click(
      within(screen.getByRole('group', { name: 'Step: prefilter' })).getByRole('button', {
        name: /Screen it/,
      }),
    )
    expect(props.onPickStep).toHaveBeenCalledWith('prefilter', 0, false)
    await userEvent.dblClick(within(aspects).getByRole('button', { name: /aspects_system\.jinja/ }))
    expect(props.onPickStep).toHaveBeenLastCalledWith('aspects', 0, true)
    // A variant has messages or steps, never both.
    expect(screen.queryByRole('button', { name: '+ message' })).not.toBeInTheDocument()
    expect(
      screen.getByText(/aspects_system\.jinja/, { selector: '[data-testid="tree-files"] *' }),
    ).toBeInTheDocument()
  })
})

describe('PromptTree steps', () => {
  const pipeline = () => setup({ selectedVariant: 'Pipeline', activeTab: 'stepcfg:prefilter' })

  it("opens a step's pane from its node and marks it while open", async () => {
    const props = pipeline()
    const node = screen.getByRole('button', { name: /^2\.\s*prefilter/ })
    expect(node).toHaveAttribute('aria-current', 'true')
    await userEvent.click(screen.getByRole('button', { name: /^1\.\s*aspects/ }))
    expect(props.onOpenStep).toHaveBeenCalledWith('aspects', false)
    await userEvent.dblClick(node)
    expect(props.onOpenStep).toHaveBeenLastCalledWith('prefilter', true)
  })

  it('moves a step up or down, never past either end', async () => {
    const props = pipeline()
    expect(screen.getByRole('button', { name: 'Move step up: aspects' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Move step down: prefilter' })).toBeDisabled()
    await userEvent.click(screen.getByRole('button', { name: 'Move step down: aspects' }))
    expect(props.onMoveStep).toHaveBeenCalledWith('aspects', 1)
    await userEvent.click(screen.getByRole('button', { name: 'Move step up: prefilter' }))
    expect(props.onMoveStep).toHaveBeenLastCalledWith('prefilter', 0)
  })

  it('asks to remove a step, but never the only one', async () => {
    const props = pipeline()
    await userEvent.click(screen.getByRole('button', { name: 'Remove step: aspects' }))
    expect(props.onRemoveStep).toHaveBeenCalledWith('aspects')

    const one = VARIANTS[2].steps!
    setup({
      variants: [{ ...VARIANTS[2], name: 'One', steps: { only: one.prefilter } }],
      selectedVariant: 'One',
    })
    const remove = screen.getByRole('button', { name: 'Remove step: only' })
    expect(remove).toBeDisabled()
    expect(remove.parentElement).toHaveAttribute('title', 'A variant needs at least one step.')
  })

  it('adds a named step from a checked name field', async () => {
    const props = pipeline()
    await userEvent.click(screen.getByRole('button', { name: '+ step' }))
    const field = screen.getByRole('textbox', { name: 'Name of the new step' })
    expect(field).toHaveValue('step_3')

    await userEvent.clear(field)
    await userEvent.type(field, 'aspects')
    expect(screen.getByText('Another step already has this name.')).toBeInTheDocument()
    await userEvent.type(field, '{Enter}')
    expect(props.onAddStep).not.toHaveBeenCalled()

    await userEvent.click(screen.getByRole('button', { name: '+ step' }))
    await userEvent.clear(screen.getByRole('textbox', { name: 'Name of the new step' }))
    await userEvent.type(
      screen.getByRole('textbox', { name: 'Name of the new step' }),
      'answer{Enter}',
    )
    expect(props.onAddStep).toHaveBeenCalledWith('answer')
    expect(screen.queryByRole('textbox', { name: 'Name of the new step' })).not.toBeInTheDocument()
  })

  it('cancels the new step with Escape', async () => {
    const props = pipeline()
    await userEvent.click(screen.getByRole('button', { name: '+ step' }))
    await userEvent.type(screen.getByRole('textbox', { name: 'Name of the new step' }), '{Escape}')
    expect(props.onAddStep).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: '+ step' })).toBeInTheDocument()
  })

  it("says that a single prompt's messages become step_1", async () => {
    setup()
    await userEvent.click(screen.getByRole('button', { name: '+ step' }))
    expect(screen.getByRole('textbox', { name: 'Name of the new step' })).toHaveValue('step_2')
    expect(screen.getByText("The variant's messages become step step_1.")).toBeInTheDocument()
  })

  it('marks a step the chain check flagged', () => {
    setup({ selectedVariant: 'Pipeline', invalidSteps: ['prefilter'] })
    expect(screen.getByRole('button', { name: /^2\.\s*prefilter/ })).toHaveAttribute(
      'aria-invalid',
      'true',
    )
  })

  it('offers no step actions in a read-only session', () => {
    setup({ selectedVariant: 'Pipeline', readOnly: true })
    expect(screen.getByRole('button', { name: /^1\.\s*aspects/ })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Move step/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Remove step/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '+ step' })).not.toBeInTheDocument()
  })
})
