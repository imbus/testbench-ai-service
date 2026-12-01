import { type ReactNode, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { JobLogLine, JobStep, StepStatus } from '../../api/types'
import { useLang } from '../../i18n'
import { formatDuration, LOCALES, STATUS_COLORS } from './jobFormat'
import './JobSteps.css'

/** A step's color: its job status color, muted for a step that did not run. */
export const STEP_COLORS: Record<StepStatus, string> = {
  ...STATUS_COLORS,
  pending: 'var(--job-step-idle)',
  skipped: 'var(--job-step-idle)',
}

/** Whether a step ran or runs, and so has a log to fold open. */
export function hasStarted(step: JobStep): boolean {
  return step.status !== 'pending' && step.status !== 'skipped'
}

/** Seconds a step ran: to its end, or up to `now` while it is running. */
export function stepSeconds(step: JobStep, now: Date): number {
  if (!step.started_at) return 0
  const end = step.finished_at ? new Date(step.finished_at) : now
  return (end.getTime() - new Date(step.started_at).getTime()) / 1000
}

/** A running or failed step opens by itself; a succeeded one only on a click. */
export function openByDefault(status: StepStatus): boolean {
  return status === 'running' || status === 'failed'
}

function lineMatches(line: JobLogLine, query: string): boolean {
  return (
    line.message.toLowerCase().includes(query) ||
    (line.details ?? []).some((detail) => detail.toLowerCase().includes(query))
  )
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

const ICON_PATHS: Partial<Record<StepStatus, ReactNode>> = {
  succeeded: (
    <path
      d="M3 8.5l3 3 7-7"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    />
  ),
  failed: (
    <path
      d="M4 4l8 8M12 4l-8 8"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
    />
  ),
  skipped: (
    <>
      <circle cx="8" cy="8" r="6" fill="none" stroke="currentColor" strokeWidth="1.5" />
      <path d="M4 12l8-8" stroke="currentColor" strokeWidth="1.5" />
    </>
  ),
  pending: (
    <circle
      cx="8"
      cy="8"
      r="6"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeDasharray="2 2"
    />
  ),
}

/** Shape as well as color, so the status reads without telling red from green. */
function StepIcon({ status }: { status: StepStatus }) {
  return (
    <span className="job-step-icon" style={{ color: STEP_COLORS[status] }} aria-hidden="true">
      {status === 'running' ? (
        <span className="job-step-spinner" />
      ) : (
        <svg viewBox="0 0 16 16" width="16" height="16">
          {ICON_PATHS[status]}
        </svg>
      )}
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

function StepTime({ step }: { step: JobStep }) {
  const { t } = useTranslation()
  if (step.status === 'pending') return <>{t('jobStepPending')}</>
  if (step.status === 'skipped') return <>{t('jobStepSkipped')}</>
  return (
    <>
      {step.status === 'running' && step.total ? `${step.done ?? 0}/${step.total} · ` : ''}
      <StepDuration step={step} />
    </>
  )
}

function StepLog({ step, query }: { step: JobStep; query: string }) {
  const { t } = useTranslation()
  const lang = useLang()
  const box = useRef<HTMLDivElement>(null)
  // Log groups the reader folded open, by line number.
  const [openGroups, setOpenGroups] = useState<Record<number, boolean>>({})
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
      {lines.map(({ line, no }) => {
        const details = line.details ?? []
        const message = (
          <span className="job-step-line-msg">
            <Highlight text={line.message} query={query} />
          </span>
        )
        if (details.length === 0) {
          return (
            <div key={no} className="job-step-line" data-level={line.level}>
              <span className="job-step-line-no">{no}</span>
              <span className="job-step-line-at">{time(line.at)}</span>
              {message}
            </div>
          )
        }
        // A search hit inside the group opens it; otherwise the reader decides.
        const shown = query
          ? details.filter((detail) => detail.toLowerCase().includes(query))
          : details
        const open = (query && shown.length > 0) || !!openGroups[no]
        return (
          <div key={no}>
            <button
              type="button"
              className="job-step-line job-step-group"
              data-level={line.level}
              aria-expanded={open}
              onClick={() => setOpenGroups({ ...openGroups, [no]: !open })}
            >
              <span className="job-step-line-no">{no}</span>
              <span className="job-step-line-at">{time(line.at)}</span>
              {message}
            </button>
            {open &&
              shown.map((detail, i) => (
                <div key={i} className="job-step-line job-step-detail">
                  <span className="job-step-line-no" />
                  <span className="job-step-line-at" />
                  <span className="job-step-line-msg">
                    <Highlight text={detail} query={query} />
                  </span>
                </div>
              ))}
          </div>
        )
      })}
      {step.status === 'running' && !query && (
        <div className="job-step-line">
          <span className="job-step-line-no" />
          <span className="job-step-line-at" />
          <span className="text-muted">…</span>
        </div>
      )}
      {lines.length === 0 && step.status !== 'running' && (
        <div className="text-muted" style={{ padding: '2px 16px' }}>
          {query ? t('jobStepsNoMatch') : t('jobStepsNoOutput')}
        </div>
      )}
      {step.dropped > 0 && !query && (
        <div className="text-muted" style={{ padding: '2px 16px' }}>
          {t('jobStepsDropped', { count: step.dropped })}
        </div>
      )}
    </div>
  )
}

/**
 * A job's steps as a CI run shows them: one row per step whose toggle has the
 * step's status color, folding open to the step's log. Steps still to come
 * and skipped ones are listed too, greyed out and without a log.
 */
export function JobSteps({ steps }: { steps: JobStep[] }) {
  const { t } = useTranslation()
  // Only what the reader toggled; everything else follows openByDefault, so a
  // step that starts running or fails while the page is open opens by itself.
  const [toggled, setToggled] = useState<Record<number, boolean>>({})
  const [search, setSearch] = useState('')
  const query = search.trim().toLowerCase()

  const isOpen = (step: JobStep, i: number) =>
    hasStarted(step) &&
    (query
      ? step.lines.some((line) => lineMatches(line, query))
      : (toggled[i] ?? openByDefault(step.status)))
  const started = steps.map((step, i) => ({ step, i })).filter(({ step }) => hasStarted(step))
  const allOpen = started.length > 0 && started.every(({ step, i }) => isOpen(step, i))
  const toggleAll = () => {
    setSearch('')
    setToggled(Object.fromEntries(started.map(({ i }) => [i, !allOpen])))
  }

  return (
    <section aria-label={t('jobSteps')} className="job-steps">
      <div className="job-steps-head">
        <strong>{t('jobSteps')}</strong>
        <div className="job-steps-tools">
          <input
            id="job-steps-search"
            type="search"
            value={search}
            placeholder={t('jobStepsSearch')}
            aria-label={t('jobStepsSearch')}
            onChange={(e) => setSearch(e.target.value)}
            className="p-inputtext p-component"
          />
          <button
            type="button"
            className="p-button p-button-outlined p-button-sm"
            onClick={toggleAll}
          >
            {allOpen ? t('jobStepsCollapseAll') : t('jobStepsExpandAll')}
          </button>
        </div>
      </div>
      {steps.map((step, i) => {
        const open = isOpen(step, i)
        const startedStep = hasStarted(step)
        return (
          <div key={i} className="job-step" data-status={step.status} data-open={open}>
            <button
              type="button"
              className="job-step-row"
              aria-expanded={startedStep ? open : undefined}
              disabled={!startedStep}
              onClick={() => setToggled({ ...toggled, [i]: !open })}
            >
              <span
                className="job-step-toggle"
                style={startedStep ? { background: STEP_COLORS[step.status] } : undefined}
              >
                <Chevron />
              </span>
              <StepIcon status={step.status} />
              <span className="job-step-name">
                {step.name}
                {step.detail && <small>{step.detail}</small>}
              </span>
              <span className="job-step-time">
                <StepTime step={step} />
              </span>
            </button>
            {open && <StepLog step={step} query={query} />}
          </div>
        )
      })}
    </section>
  )
}
