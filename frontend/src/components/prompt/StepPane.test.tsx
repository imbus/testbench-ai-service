/** `StepPane`: a step's tools (ADR 0006), switched on and off per catalogue entry. */
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { CatalogueTool } from '../../api/types'
import { i18n } from '../../i18n'
import { StepPane, toggledTools, toolRows } from './StepPane'

beforeEach(() => i18n.changeLanguage('en'))

const CATALOGUE: CatalogueTool[] = [
  {
    name: 'read_test_case_set',
    kind: 'testbench',
    permission: 'ReadTestCaseSetDetails',
    allowed_tools: [],
    projects: null,
  },
  {
    name: 'read_requirement',
    kind: 'testbench',
    permission: 'ReadTovRequirements',
    allowed_tools: [],
    projects: null,
  },
  {
    name: 'jira',
    kind: 'mcp',
    permission: null,
    allowed_tools: ['jira_get_issue'],
    projects: null,
  },
]

function pane(tools: string[], { readOnly = false, onTools = vi.fn() } = {}) {
  render(
    <StepPane
      name="review"
      model={undefined}
      tools={tools}
      catalogue={CATALOGUE}
      messages={[]}
      position={0}
      count={1}
      otherNames={[]}
      readOnly={readOnly}
      issues={[]}
      onRename={vi.fn()}
      onModel={vi.fn()}
      onTools={onTools}
      onOpenMessage={vi.fn()}
    />,
  )
  return onTools
}

describe('toolRows and toggledTools', () => {
  it('lists the catalogue, then names it does not know', () => {
    expect(toolRows(['gone', 'jira'], CATALOGUE).map((row) => row.name)).toEqual([
      'read_test_case_set',
      'read_requirement',
      'jira',
      'gone',
    ])
  })

  it('keeps the catalogue order when a tool is switched on', () => {
    expect(toggledTools(['jira'], 'read_test_case_set', true, CATALOGUE)).toEqual([
      'read_test_case_set',
      'jira',
    ])
    expect(toggledTools(['jira', 'gone'], 'gone', false, CATALOGUE)).toEqual(['jira'])
  })
})

describe('StepPane tools', () => {
  it('shows each tool with its permission or allowed tools', () => {
    pane([])
    expect(screen.getByText(/Needs ReadTovRequirements/)).toBeInTheDocument()
    expect(screen.getByText('jira_get_issue')).toBeInTheDocument()
    expect(screen.queryByText('tool loop')).not.toBeInTheDocument()
  })

  it('switches a tool on and marks the step a tool loop', async () => {
    const onTools = pane(['jira'])
    expect(screen.getByText('tool loop')).toBeInTheDocument()

    await userEvent.click(screen.getByLabelText(/read_requirement/))

    expect(onTools).toHaveBeenCalledWith(['read_requirement', 'jira'])
  })

  it('offers an unknown name so it can be switched off', async () => {
    const onTools = pane(['read_requirment'])
    expect(screen.getByText(/the service refuses/)).toBeInTheDocument()

    await userEvent.click(screen.getByLabelText(/read_requirment/))

    expect(onTools).toHaveBeenCalledWith([])
  })

  it('cannot be changed read-only', () => {
    pane(['jira'], { readOnly: true })
    expect(screen.getByLabelText(/jira/)).toBeDisabled()
  })
})
