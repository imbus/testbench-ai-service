import { Message } from 'primereact/message'
import { useTranslation } from 'react-i18next'
import { effectiveAgent, type Scope } from '../api/agents'
import { useAgentArgs } from '../api/queries'
import type { AgentArgField, ConfigIssue } from '../api/types'
import { argField, argPath } from '../screens/agentFields'
import { valueAt } from '../screens/fields'
import { useDraft } from '../state/draft'
import { Field } from './Field'
import { ReadOnlyField } from './ReadOnlyField'

function issueFor(issues: ConfigIssue[], key: string): string | undefined {
  return issues.find((entry) => entry.path === key || entry.path.startsWith(key + '.'))?.message
}

function table(node: unknown): Record<string, unknown> {
  return node !== null && typeof node === 'object' && !Array.isArray(node)
    ? (node as Record<string, unknown>)
    : {}
}

/**
 * One agent's `args` table, in one scope (the agent variables of config.toml).
 *
 * Which keys exist, their types and defaults come from the agent's
 * `ARGS_CLASS` (`GET /agents/args`); the values from the config. In a project
 * every key inherits from the global table, key by key -- the runtime merges a
 * project's `args` over the global ones the same way -- and falls back to the
 * agent's own default where the global table says nothing either.
 *
 * Keys the form cannot edit (a type without a control, or a key the agent does
 * not declare) are still shown read-only: hiding them would leave values in
 * the file the operator can neither see nor remove.
 */
export function AgentArgsSection({
  scope,
  agentKey,
  disk,
  running,
  issues,
  isAdmin,
  framed = true,
}: {
  scope: Scope
  agentKey: string
  disk: Record<string, unknown>
  running: Record<string, unknown>
  issues: ConfigIssue[]
  isAdmin: boolean
  /**
   * Off where the section is already the body of an agent's card (a project's
   * agent variables screen): no frame and no heading of its own, so the
   * fields do not sit in a card inside a card.
   */
  framed?: boolean
}) {
  const { t } = useTranslation()
  const schemas = useAgentArgs()
  const schema = schemas.data?.agents[agentKey]
  const scopedArgs = table(
    effectiveAgent(running, agentKey, scope.kind === 'global' ? null : scope.project).args,
  )

  const body = () => {
    if (schemas.isLoading) return <div className="text-muted">…</div>
    if (schemas.isError) {
      return (
        <Message
          severity="warn"
          text={`${t('agentArgsError')} ${(schemas.error as Error)?.message ?? ''}`.trim()}
          style={{ alignSelf: 'flex-start', fontSize: 12 }}
        />
      )
    }
    if (!schema || !schema.available) {
      return (
        <>
          <Message
            data-testid="agent-args-unavailable"
            severity="warn"
            text={`${t('agentArgsUnavailable')} ${schema?.reason ?? ''}`.trim()}
            style={{ alignSelf: 'flex-start', fontSize: 12 }}
          />
          {Object.entries(scopedArgs).map(([name, value]) => (
            <ReadOnlyField
              key={name}
              spec={{
                key: argPath(scope, agentKey, name),
                type: 'text',
                label: name,
                hint: t('editInConfigToml'),
              }}
              value={value}
            />
          ))}
        </>
      )
    }

    const declared = new Set(schema.fields.map((field) => field.name.split('.')[0]))
    const undeclared = Object.keys(scopedArgs).filter((name) => !declared.has(name))

    if (schema.fields.length === 0 && undeclared.length === 0) {
      return (
        <div className="text-muted" style={{ fontSize: 12 }}>
          {t('noAgentArgs')}
        </div>
      )
    }

    return (
      <>
        {schema.fields.map((field) => (
          <ArgField
            key={field.name}
            scope={scope}
            agentKey={agentKey}
            field={field}
            disk={disk}
            running={running}
            issues={issues}
            isAdmin={isAdmin}
          />
        ))}
        {undeclared.map((name) => (
          // No wrapper: the row is the card's direct row, so the last one
          // can drop its divider at the card's edge (.card-row).
          <ReadOnlyField
            key={name}
            testId={`undeclared-arg-${name}`}
            spec={{
              key: argPath(scope, agentKey, name),
              type: 'text',
              label: name,
              hint: t('argNotDeclared'),
            }}
            value={scopedArgs[name]}
          />
        ))}
      </>
    )
  }

  if (!framed) {
    return (
      <section
        data-testid={`agent-args-${agentKey}`}
        aria-label={t('agentArgs')}
        style={{ display: 'flex', flexDirection: 'column' }}
      >
        {body()}
      </section>
    )
  }

  return (
    <section
      className="blueprint card-surface"
      data-testid={`agent-args-${agentKey}`}
      style={{ padding: '10px 14px', display: 'flex', flexDirection: 'column' }}
    >
      <i className="corner tl" />
      <i className="corner tr" />
      <i className="corner bl" />
      <i className="corner br" />
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 10, marginBottom: 6 }}>
        <h3 style={{ margin: 0, fontSize: 16 }}>{t('agentArgs')}</h3>
        <span className="text-muted" style={{ fontSize: 11, fontFamily: 'var(--font-code)' }}>
          args
        </span>
      </div>
      {body()}
    </section>
  )
}

/**
 * One `args` key. Unset, it inherits: in a project from the global table (as
 * the draft has it, so a pending global change shows here before it is
 * applied), and otherwise from the agent's own default. The note names which.
 */
function ArgField({
  scope,
  agentKey,
  field,
  disk,
  running,
  issues,
  isAdmin,
}: {
  scope: Scope
  agentKey: string
  field: AgentArgField
  disk: Record<string, unknown>
  running: Record<string, unknown>
  issues: ConfigIssue[]
  isAdmin: boolean
}) {
  const { t } = useTranslation()
  const draft = useDraft()
  const spec = argField(scope, agentKey, field)
  const saved = valueAt(disk, spec.key)

  const globalKey = argPath({ kind: 'global' }, agentKey, field.name)
  const fromGlobal =
    scope.kind === 'project' ? draft.valueOf(globalKey, valueAt(disk, globalKey)) : undefined
  const fallback = field.has_default ? field.default : undefined
  const inheritedFrom =
    fromGlobal !== undefined && fromGlobal !== null
      ? { value: fromGlobal, label: t('globalScope') }
      : field.has_default || scope.kind === 'project'
        ? { value: fallback, label: t('agentDefault') }
        : undefined

  if (field.type === 'other' || !isAdmin) {
    const current = saved ?? inheritedFrom?.value ?? valueAt(running, spec.key)
    return (
      <ReadOnlyField
        spec={{
          ...spec,
          hint:
            field.type === 'other'
              ? [spec.hint, t('editInConfigToml')].filter(Boolean).join(' · ')
              : spec.hint,
        }}
        value={current}
      />
    )
  }

  return (
    <Field
      spec={spec}
      saved={saved}
      issue={issueFor(issues, spec.key)}
      inheritedFrom={inheritedFrom}
    />
  )
}
