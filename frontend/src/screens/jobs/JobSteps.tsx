import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { JobLogLine, JobStep, StepStatus } from '../../api/types'
import { useLang } from '../../i18n'
import { formatDuration, LOCALES, STATUS_COLORS, STATUS_ICONS } from './JobDetailView'
import './JobSteps.css'

/** Seconds a step ran: to its end, or up to `now` while it is running. */
export function stepSeconds(step: JobStep, now: Date): number {
  const end = step.finished_at ? new Date(step.finished_at) : now
  return (end.getTime() - new Date(step.started_at).getTime()) / 1000
}

/** A running or failed step opens by itself; a succeeded one only on a click. */
export function openByDefault(status: StepStatus): boolean {
  return status !== 'succeeded'
}

function lineMatches(line: JobLogLine, query: string): boolean {
  return line.message.toLowerCase().includes(query)
}

function Highlight({ text, query }: { text: string; query: string }) {
  if (!query) return <>{text}</>
  const at = text.toLowerCase().indexOf(query)
  if (at < 0) return <>{text}</>
  return (
    <>
      {text.slice(0, at)}
      <mark>{text.slice(at, at + query.length)}</mark>
      {text.slice(at + query.length)}
    </>
  )
}

function Chevron() {
  return (
    <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
      <path
        d="M6 3l5 5-5 5"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  )
}

function StepIcon({ status }: { status: StepStatus }) {
  if (status === 'running') return <span className="job-step-spinner" aria-hidden="true" />
  return (
    <span aria-hidden="true" style={{ color: STATUS_COLORS[status], fontWeight: 700 }}>
      {STATUS_ICONS[status]}
    </span>
  )
}

/** A step's duration, ticking once a second while the step runs. */
function StepDuration({ step }: { step: JobStep }) {
  const running = step.status === 'running' && !step.finished_at
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    if (!running) return
    const timer = window.setInterval(() => setNow(new Date()), 1000)
    return () => window.clearInterval(timer)
  }, [running])
  return <>{formatDuration(stepSeconds(step, now))}</>
}

function StepLog({ step, query }: { step: JobStep; query: string }) {
  const { t } = useTranslation()
  const lang = useLang()
  const box = useRef<HTMLDivElement>(null)
  // Follow a running step's log, unless the reader scrolled up to read.
  const following = useRef(true)
  useLayoutEffect(() => {
    const el = box.current
    if (el && step.status === 'running' && following.current) el.scrollTop = el.scrollHeight
  }, [step.lines.length, step.status])
  const time = (iso: string) =>
    new Date(iso).toLocaleTimeString(LOCALES[lang], {
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    })
  const lines = step.lines
    .map((line, i) => ({ line, no: i + 1 }))
    .filter(({ line }) => !query || lineMatches(line, query))
  return (
    <div
      ref={box}
      className="job-step-log"
      onScroll={(e) => {
        const el = e.currentTarget
        following.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24
      }}
    >
      {lines.map(({ line, no }) => (
        <div key={no} className="job-step-line" data-level={line.level}>
          <span className="job-step-line-no">{no}</span>
          <span className="job-step-line-at">{time(line.at)}</span>
          <span className="job-step-line-msg">
            <Highlight text={line.message} query={query} />
          </span>
        </div>
      ))}
      {lines.length === 0 && (
        <div className="text-muted" style={{ padding: '2px 14px' }}>
          {query ? t('jobStepsNoMatch') : t('jobStepsNoOutput')}
        </div>
      )}
      {step.dropped > 0 && !query && (
        <div className="text-muted" style={{ padding: '2px 14px' }}>
          {t('jobStepsDropped', { count: step.dropped })}
        </div>
      )}
    </div>
  )
}

/**
 * A job's steps as a CI run shows them: one row per step whose toggle has the
 * step's status color, folding open to the step's log.
 */
export function JobSteps({ steps }: { steps: JobStep[] }) {
  const { t } = useTranslation()
  // Only what the reader toggled; everything else follows openByDefault, so a
  // step that starts running or fails while the page is open opens by itself.
  const [toggled, setToggled] = useState<Record<number, boolean>>({})
  const [search, setSearch] = useState('')
  const query = search.trim().toLowerCase()

  const isOpen = (step: JobStep, i: number) =>
    query
      ? step.lines.some((line) => lineMatches(line, query))
      : (toggled[i] ?? openByDefault(step.status))
  const allOpen = steps.every((step, i) => isOpen(step, i))
  const toggleAll = () => {
    setSearch('')
    setToggled(Object.fromEntries(steps.map((_, i) => [i, !allOpen])))
  }

  return (
    <section
      aria-label={t('jobSteps')}
      style={{
        border: '1px solid var(--color-divider)',
        background: 'var(--color-surface)',
      }}
    >
      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          gap: 8,
          justifyContent: 'space-between',
          alignItems: 'center',
          padding: '10px 14px',
          borderBottom: '1px solid var(--color-divider)',
        }}
      >
        <span className="card-kicker">{t('jobSteps')}</span>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
          <input
            id="job-steps-search"
            type="search"
            value={search}
            placeholder={t('jobStepsSearch')}
            aria-label={t('jobStepsSearch')}
            onChange={(e) => setSearch(e.target.value)}
            className="p-inputtext p-component"
            style={{ fontSize: 13, padding: '4px 8px', width: 200 }}
          />
          <button type="button" className="p-button p-button-text p-button-sm" onClick={toggleAll}>
            {allOpen ? t('jobStepsCollapseAll') : t('jobStepsExpandAll')}
          </button>
        </div>
      </div>
      {steps.map((step, i) => {
        const open = isOpen(step, i)
        const color = STATUS_COLORS[step.status]
        return (
          <div key={i} className="job-step" data-status={step.status} data-open={open}>
            <button
              type="button"
              className="job-step-row"
              aria-expanded={open}
              onClick={() => setToggled({ ...toggled, [i]: !open })}
            >
              <span className="job-step-toggle" style={{ background: color }}>
                <Chevron />
              </span>
              <StepIcon status={step.status} />
              <span style={{ fontWeight: 500, overflowWrap: 'anywhere' }}>{step.name}</span>
              <span
                className="text-muted"
                style={{ fontSize: 13, whiteSpace: 'nowrap', fontVariantNumeric: 'tabular-nums' }}
              >
                {step.status === 'running' && step.total
                  ? `${step.done ?? 0}/${step.total} · `
                  : ''}
                <StepDuration step={step} />
              </span>
            </button>
            {open && <StepLog step={step} query={query} />}
          </div>
        )
      })}
    </section>
  )
}
