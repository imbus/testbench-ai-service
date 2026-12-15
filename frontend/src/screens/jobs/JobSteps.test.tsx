import { fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'
import type { JobStep } from '../../api/types'
import { i18n } from '../../i18n'
import { JobSteps, openByDefault, stepSeconds } from './JobSteps'

beforeEach(() => i18n.changeLanguage('en'))

function step(name: string, status: JobStep['status'], messages: string[] = []): JobStep {
  return {
    name,
    status,
    started_at: '2026-11-27T10:00:00+00:00',
    finished_at: status === 'running' ? null : '2026-11-27T10:00:42+00:00',
    done: status === 'running' ? 2 : null,
    total: status === 'running' ? 9 : null,
    lines: messages.map((message) => ({
      at: '2026-11-27T10:00:01+00:00',
      level: message.startsWith('!') ? 'error' : 'info',
      message,
    })),
    dropped: 0,
  }
}

function idle(name: string, status: 'pending' | 'skipped'): JobStep {
  return { ...step(name, status), started_at: null, finished_at: null, done: null, total: null }
}

const rows = () => [...document.querySelectorAll<HTMLElement>('.job-step-row')]

describe('openByDefault', () => {
  it('opens running and failed steps, not succeeded, pending or skipped ones', () => {
    expect(openByDefault('running')).toBe(true)
    expect(openByDefault('failed')).toBe(true)
    expect(openByDefault('succeeded')).toBe(false)
    expect(openByDefault('pending')).toBe(false)
    expect(openByDefault('skipped')).toBe(false)
  })
})

describe('stepSeconds', () => {
  it('measures a finished step to its end and a running one up to now', () => {
    expect(stepSeconds(step('a', 'succeeded'), new Date('2030-01-01'))).toBe(42)
    expect(stepSeconds(step('a', 'running'), new Date('2026-11-27T10:00:05+00:00'))).toBe(5)
  })

  it('is zero for a step that never started', () => {
    expect(stepSeconds(idle('a', 'pending'), new Date('2030-01-01'))).toBe(0)
  })
})

describe('JobSteps', () => {
  it('shows each step with its toggle in the status color, failed and running steps open', () => {
    const { container } = render(
      <JobSteps
        steps={[
          step('Prepare', 'succeeded', ['agent started']),
          step('Write back', 'failed', ['!locked by anna']),
          step('Sets', 'running', ['set 2 done']),
        ]}
      />,
    )
    const toggles = container.querySelectorAll<HTMLElement>('.job-step-toggle')
    expect([...toggles].map((t) => t.style.background)).toEqual([
      'var(--color-success)',
      'var(--color-danger)',
      'var(--color-warning)',
    ])
    expect(rows().map((r) => r.getAttribute('aria-expanded'))).toEqual(['false', 'true', 'true'])
    expect(screen.queryByText('agent started')).toBeNull()
    expect(screen.getByText('!locked by anna').closest('.job-step-line')).toHaveAttribute(
      'data-level',
      'error',
    )
    expect(screen.getByText(/2\/9/)).toBeInTheDocument()
  })

  it('folds a step open and closed on a click', () => {
    render(<JobSteps steps={[step('Prepare', 'succeeded', ['agent started'])]} />)
    fireEvent.click(rows()[0])
    expect(screen.getByText('agent started')).toBeInTheDocument()
    fireEvent.click(rows()[0])
    expect(screen.queryByText('agent started')).toBeNull()
  })

  it('opens every step with lines matching the search and shows only those lines', () => {
    render(
      <JobSteps
        steps={[
          step('Prepare', 'succeeded', ['loaded 12 requirements', 'model chosen']),
          step('Ideas', 'succeeded', ['REQ-101: 6 ideas']),
        ]}
      />,
    )
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'requirements' } })
    expect(rows().map((r) => r.getAttribute('aria-expanded'))).toEqual(['true', 'false'])
    expect(screen.getByText('requirements', { selector: 'mark' })).toBeInTheDocument()
    expect(screen.queryByText('model chosen')).toBeNull()
  })

  it('expands and collapses all steps', () => {
    render(<JobSteps steps={[step('A', 'succeeded', ['a']), step('B', 'succeeded', ['b'])]} />)
    fireEvent.click(screen.getByRole('button', { name: 'Expand all' }))
    expect(rows().map((r) => r.getAttribute('aria-expanded'))).toEqual(['true', 'true'])
    fireEvent.click(screen.getByRole('button', { name: 'Collapse all' }))
    expect(rows().map((r) => r.getAttribute('aria-expanded'))).toEqual(['false', 'false'])
  })

  it('says when a step logged nothing and how many lines were left out', () => {
    render(<JobSteps steps={[{ ...step('Run', 'failed'), dropped: 3 }]} />)
    expect(screen.getByText('No output.')).toBeInTheDocument()
    expect(screen.getByText('3 more lines left out')).toBeInTheDocument()
  })

  it('lists steps still to come and skipped ones greyed out, without a log', () => {
    render(
      <JobSteps
        steps={[
          step('Write back', 'failed', ['!locked']),
          idle('Report', 'skipped'),
          idle('Later', 'pending'),
        ]}
      />,
    )
    const [, skipped, pending] = rows()
    expect(skipped).toBeDisabled()
    expect(pending).toBeDisabled()
    expect(skipped).toHaveTextContent('skipped')
    expect(pending).toHaveTextContent('waiting')
    expect(skipped.closest('.job-step')).toHaveAttribute('data-status', 'skipped')
    fireEvent.click(screen.getByRole('button', { name: 'Collapse all' }))
    expect(rows()[0]).toHaveAttribute('aria-expanded', 'false')
  })

  it("shows a step's detail under its name", () => {
    render(<JobSteps steps={[{ ...step('Load', 'succeeded'), detail: 'Theme Login' }]} />)
    expect(screen.getByText('Theme Login').tagName).toBe('SMALL')
  })

  it('folds a log group open on a click and opens it for a search hit inside', () => {
    const load = step('Load', 'running')
    load.lines = [
      {
        at: '2026-11-27T10:00:01+00:00',
        level: 'info',
        message: '2 requirements loaded',
        details: ['REQ-1 Login', 'REQ-2 Logout'],
      },
    ]
    render(<JobSteps steps={[load]} />)
    const group = screen.getByRole('button', { name: /2 requirements loaded/ })
    expect(group).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByText('REQ-1 Login')).toBeNull()
    fireEvent.click(group)
    expect(screen.getByText('REQ-1 Login')).toBeInTheDocument()

    fireEvent.click(group)
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: 'logout' } })
    expect(screen.queryByText('REQ-1 Login')).toBeNull()
    expect(screen.getByText('Logout', { selector: 'mark' })).toBeInTheDocument()
  })
})
