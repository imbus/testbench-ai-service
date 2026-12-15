import { lastSegment } from '../api/paths'
import type { FieldSpec } from '../screens/fields'
import { FIELD_COLUMNS } from './Field'

/** Renders one config value as text. Phase 2 replaces this with real inputs. */
export function ReadOnlyField({
  spec,
  value,
  testId,
}: {
  spec: FieldSpec
  value: unknown
  testId?: string
}) {
  return (
    <div
      className="card-row"
      data-testid={testId}
      style={{
        display: 'grid',
        gridTemplateColumns: FIELD_COLUMNS,
        gap: 16,
        padding: '10px 0',
      }}
    >
      <div>
        <div style={{ fontSize: 13, fontFamily: 'var(--font-code)' }}>
          {spec.label ?? lastSegment(spec.key)}
        </div>
        <div className="field-hint">{spec.hint}</div>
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
