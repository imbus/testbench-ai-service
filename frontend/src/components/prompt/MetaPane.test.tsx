/**
 * `MetaPane`: the centre pane showing agent.yaml's own header fields (design
 * §5.6's workbench, Task 6). Its markup and behaviour are copied verbatim
 * from `PromptEditor.tsx`'s `Header` helper and default-variant `<select>`
 * block -- this test suite pins that behaviour in its new home.
 */
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import type { PromptDocument } from '../../api/types'
import { MetaPane } from './MetaPane'
import { i18n } from '../../i18n'
import { chooseOption } from '../../test/prime'

// The assertions match the English copy.
beforeEach(() => i18n.changeLanguage('en'))

const DOC: PromptDocument = {
  lang: 'de',
  agent: 'explainer',
  file: 'de/explainer/agent.yaml',
  name: 'Explainer',
  summary: 'Explains defects',
  description: 'The full description',
  endpoint_path: '/defect-explanations',
  class_path: 'testbench_ai_service.agents.defect_explainer.agent.DefectExplainer',
  default_model: 'gpt-5.5',
  default_variant: 'Thorough',
  variants: [
    {
      name: 'Thorough',
      description: 'The careful one',
      model: null,
      vars: {
        tone: {
          name: 'tone',
          description: null,
          value_type: 'string',
          choices: null,
          default_value: 'neutral',
          required: false,
        },
      },
      messages: [
        {
          role: 'system',
          source: 'file',
          file: 'sys.jinja',
          content: 'You are helpful.',
          readable: true,
        },
        {
          role: 'user',
          source: 'inline',
          file: null,
          content: 'Explain {{ agent.defect }}',
          readable: true,
        },
      ],
    },
    {
      name: 'Quick',
      description: null,
      model: null,
      vars: {},
      messages: [{ role: 'user', source: 'inline', file: null, content: 'Quick', readable: true }],
    },
  ],
  agent_context_skeleton: { defect: '' },
}

describe('MetaPane', () => {
  it('edits every header field', async () => {
    const onHeader = vi.fn()
    render(<MetaPane draft={DOC} readOnly={false} defaultVariantIssue={null} onHeader={onHeader} />)
    await userEvent.type(screen.getByLabelText('Summary'), '!')
    expect(onHeader).toHaveBeenLastCalledWith('summary', 'Explains defects!')
    await chooseOption(userEvent.setup(), 'Default variant', 'Quick')
    expect(onHeader).toHaveBeenLastCalledWith('default_variant', 'Quick')
  })

  it('marks default_variant with the server issue', () => {
    render(
      <MetaPane
        draft={DOC}
        readOnly={false}
        defaultVariantIssue="default_variant 'X' is not a variant"
        onHeader={vi.fn()}
      />,
    )
    expect(screen.getByLabelText('Default variant')).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByRole('alert')).toHaveTextContent("default_variant 'X'")
  })

  it('is read-only for a non-admin', () => {
    render(<MetaPane draft={DOC} readOnly defaultVariantIssue={null} onHeader={vi.fn()} />)
    expect(screen.getByLabelText('Name')).toHaveAttribute('readonly')
    expect(screen.getByLabelText('Default variant')).toBeDisabled()
  })

  it('shows endpoint_path and class_path read-only, with the code-and-restart note', () => {
    render(<MetaPane draft={DOC} readOnly={false} defaultVariantIssue={null} onHeader={vi.fn()} />)
    const endpoint = screen.getByLabelText('endpoint_path')
    const klass = screen.getByLabelText('class_path')
    expect(endpoint).toHaveValue('/defect-explanations')
    expect(klass).toHaveValue('testbench_ai_service.agents.defect_explainer.agent.DefectExplainer')
    // Read-only even for an admin: a save keeps the file's values (ADR 0004).
    expect(endpoint).toHaveAttribute('readonly')
    expect(klass).toHaveAttribute('readonly')
    expect(
      within(screen.getByTestId('agent-code-fields')).getByText(
        'Changing these needs code and a service restart.',
      ),
    ).toBeInTheDocument()
  })

  it('never reports a change to endpoint_path or class_path', async () => {
    const onHeader = vi.fn()
    render(<MetaPane draft={DOC} readOnly={false} defaultVariantIssue={null} onHeader={onHeader} />)
    await userEvent.type(screen.getByLabelText('endpoint_path'), 'x')
    await userEvent.type(screen.getByLabelText('class_path'), 'x')
    expect(onHeader).not.toHaveBeenCalled()
    expect(screen.getByLabelText('endpoint_path')).toHaveValue('/defect-explanations')
  })

  it('shows a dash for a definition that names no endpoint_path', () => {
    render(
      <MetaPane
        draft={{ ...DOC, endpoint_path: null, class_path: undefined }}
        readOnly={false}
        defaultVariantIssue={null}
        onHeader={vi.fn()}
      />,
    )
    expect(screen.getByLabelText('endpoint_path')).toHaveValue('—')
    expect(screen.getByLabelText('class_path')).toHaveValue('—')
  })
})
