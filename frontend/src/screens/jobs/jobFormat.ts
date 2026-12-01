import type { JobStatus } from '../../api/types'
import type { Lang } from '../../i18n'

// Kept apart from JobDetailView, which imports JobSteps: JobSteps reads these
// while its module loads, before a circular import would have set them.

export const STATUS_COLORS: Record<JobStatus, string> = {
  succeeded: 'var(--color-success)',
  running: 'var(--color-warning)',
  failed: 'var(--color-danger)',
}

export const LOCALES: Record<Lang, string> = { de: 'de-DE', en: 'en-GB' }

/** "42s", "1m 38s", "1h 05m": the smaller unit is padded so a column lines up. */
export function formatDuration(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const secs = total % 60
  if (hours) return `${hours}h ${String(minutes).padStart(2, '0')}m`
  if (minutes) return `${minutes}m ${String(secs).padStart(2, '0')}s`
  return `${secs}s`
}
