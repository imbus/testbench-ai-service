import { lastSegment } from '../api/paths'
import type { FieldSpec } from '../screens/fields'

/** Renders one config value as text. Phase 2 replaces this with real inputs. */
export function ReadOnlyField({ spec, value }: { spec: FieldSpec; value: unknown }) {
  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: 'minmax(180px, 260px) 1fr',
        gap: 16,
        padding: '10px 0',
        borderBottom: '1px solid var(--color-divider)',
      }}
    >
      <div>
        <div style={{ fontSize: 13, fontFamily: 'var(--font-code)' }}>
          {spec.label ?? lastSegment(spec.key)}
        </div>
        <div className="text-muted" style={{ fontSize: 11 }}>
          {spec.hint}
        </div>
      </div>
      <div style={{ fontSize: 14, wordBreak: 'break-word' }}>{display(value)}</div>
    </div>
  )
}

function display(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  // The redaction placeholder of GET /config: say "set", not the placeholder.
  if (value === '***REDACTED***') return '••••••'
  if (typeof value === 'boolean') return value ? 'true' : 'false'
  if (Array.isArray(value)) return value.length ? value.join(', ') : '—'
  // A nested table an `args` form cannot edit; `String()` would print
  // "[object Object]".
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}
