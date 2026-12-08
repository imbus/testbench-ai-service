import { Link, useParams } from 'react-router-dom'
import { Button } from 'primereact/button'
import { Column } from 'primereact/column'
import { DataTable } from 'primereact/datatable'
import { Tag } from 'primereact/tag'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { agentKeys, effectiveAgent, projectAgentPath, projectPath, type Scope } from '../api/agents'
import { useConfig } from '../api/queries'
import type { ConfigIssue } from '../api/types'
import { AgentArgsSection } from '../components/AgentArgsSection'
import { useScopedPrompt } from './AgentDetail'
import { useDraft } from '../state/draft'
import { valueAt } from './fields'

function table(node: unknown): Record<string, unknown> {
  return node !== null && typeof node === 'object' && !Array.isArray(node)
    ? (node as Record<string, unknown>)
    : {}
}

/** How many keys a table holds, counting each key of a nested table. */
function leafCount(node: unknown): number {
  return Object.values(table(node)).reduce<number>(
    (sum, value) =>
      sum +
      (value !== null && typeof value === 'object' && !Array.isArray(value) ? leafCount(value) : 1),
    0,
  )
}

/**
 * One project's agent variables, for every agent on one page.
 *
 * The project-scoped counterpart of the agent screen's variable section: per
 * agent its `args`, each inheriting from the global agent until the project
 * overrides it. Prompt variables are not set here: their defaults live in the
 * agent definition (agent.yaml), and the TestBench plugin sends values per run. Edits go
 * into the same draft as every other screen and are applied from the pending
 * banner.
 */
export function ProjectAgents({
  isAdmin,
  issues = [],
}: {
  isAdmin: boolean
  issues?: ConfigIssue[]
}) {
  const { t } = useTranslation()
  const { project = '' } = useParams()
  const config = useConfig()
  const draft = useDraft()
  const [open, setOpen] = useState<Record<string, boolean>>({})

  if (config.isLoading) return <div style={{ padding: 28 }}>…</div>
  if (config.isError || !config.data) {
    const detail = (config.error as Error)?.message
    return (
      <div role="alert" style={{ padding: 28 }}>
        <div>{t('configError')}</div>
        {detail && (
          <div className="text-muted" style={{ fontSize: 12, marginTop: 4 }}>
            {detail}
          </div>
        )}
      </div>
    )
  }

  const disk = config.data.disk ?? {}
  const running = config.data.running ?? {}
  const keys = agentKeys(running)
  const scope: Scope = { kind: 'project', project }
  const prefix = (agentKey: string) => projectAgentPath(project, agentKey) + '.'
  const hasPending = (agentKey: string) =>
    Object.keys(draft.edits).some((path) => path.startsWith(prefix(agentKey)))
  const hasIssue = (agentKey: string) =>
    issues.some((entry) => entry.path.startsWith(prefix(agentKey)))
  // Until the operator toggles it, an agent is open exactly when it needs
  // attention: a validation issue, or edits still waiting to be applied.
  const isOpen = (agentKey: string) =>
    open[agentKey] ?? (hasIssue(agentKey) || hasPending(agentKey))
  const allOpen = keys.length > 0 && keys.every(isOpen)

  const rows = keys.map((agentKey) => ({
    agentKey,
    overrides: leafCount(table(valueAt(disk, projectAgentPath(project, agentKey))).args),
    enabled: effectiveAgent(running, agentKey, project).enabled === true,
    pending: hasPending(agentKey),
    expanded: isOpen(agentKey),
  }))
  type Row = (typeof rows)[number]

  return (
    <div
      data-testid="project-agents"
      style={{ padding: '24px 32px', display: 'flex', flexDirection: 'column', gap: 18 }}
    >
      <div>
        <Link to="/admin/projects" style={{ fontSize: 12 }}>
          ← {t('projects')}
        </Link>
        <div style={{ display: 'flex', alignItems: 'flex-end', gap: 16, flexWrap: 'wrap' }}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <h2
              className="page-title"
              style={{ margin: 0, fontSize: 30, overflowWrap: 'anywhere' }}
            >
              {project}
            </h2>
            <div className="text-muted" style={{ fontSize: 12 }}>
              {t('projectAgentVarsSub')}
            </div>
            <div className="text-muted" style={{ fontSize: 12, fontFamily: 'var(--font-code)' }}>
              [testbench-ai-service.{projectPath(project, 'agents')}] · {config.data.config_path}
            </div>
          </div>
          {keys.length > 0 && (
            <Button
              type="button"
              text
              size="small"
              label={allOpen ? t('collapseAll') : t('expandAll')}
              onClick={() => setOpen(Object.fromEntries(keys.map((key) => [key, !allOpen])))}
            />
          )}
        </div>
      </div>

      {keys.length === 0 && (
        <div className="text-muted" style={{ fontSize: 13 }}>
          {t('noAgents')}
        </div>
      )}

      {keys.length > 0 && (
        <div className="blueprint card-surface" style={{ padding: '4px 14px' }}>
          <i className="corner tl" />
          <i className="corner tr" />
          <i className="corner bl" />
          <i className="corner br" />
          <DataTable
            value={rows}
            dataKey="agentKey"
            size="small"
            // Cells read the draft and the expansion state through their
            // closures; Prime's cell memo would keep showing the old values.
            cellMemo={false}
            expandedRows={Object.fromEntries(
              rows.filter((row) => row.expanded).map((row) => [row.agentKey, true]),
            )}
            rowExpansionTemplate={(row: Row) => (
              <div
                id={`project-agent-body-${row.agentKey}`}
                style={{ padding: '0 0 4px 44px', display: 'flex', flexDirection: 'column' }}
              >
                <AgentArgsSection
                  scope={scope}
                  agentKey={row.agentKey}
                  disk={disk}
                  running={running}
                  issues={issues}
                  isAdmin={isAdmin}
                  framed={false}
                />
              </div>
            )}
            pt={{
              bodyRow: (options) => {
                // Prime passes the row's index in `context` at runtime; its
                // typings only declare `scrollable` there.
                const index = (options?.context as { index?: number } | undefined)?.index
                const row = index === undefined ? undefined : rows[index]
                const props = {
                  'data-testid': `project-agent-${row?.agentKey}`,
                  // A disabled agent dims as a whole row, as on the Agents list.
                  style: { opacity: row?.enabled === false ? 0.6 : 1 },
                }
                return props
              },
            }}
          >
            <Column
              style={{ width: 32 }}
              body={(row: Row) => (
                <button
                  type="button"
                  className="tb-expander"
                  aria-expanded={row.expanded}
                  aria-controls={`project-agent-body-${row.agentKey}`}
                  aria-label={`${row.agentKey} · ${t('agentArgs')}`}
                  onClick={() =>
                    setOpen((current) => ({ ...current, [row.agentKey]: !row.expanded }))
                  }
                >
                  <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
                    <path
                      d="M6 4l4 4-4 4"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="1.6"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </button>
              )}
            />
            <Column
              header="Agent"
              body={(row: Row) => (
                <AgentHeading running={running} agentKey={row.agentKey} project={project} />
              )}
            />
            <Column
              header={t('agentArgs')}
              body={(row: Row) => (
                <span style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                  {row.overrides > 0 ? (
                    <Tag value={t('overrideCount', { count: row.overrides })} />
                  ) : (
                    <Tag severity="secondary" value={t('inheritsGlobal')} />
                  )}
                  {row.pending && <Tag severity="warning" value={t('pendingChanges')} />}
                </span>
              )}
            />
            <Column
              header={t('agentsOn')}
              style={{ width: 120 }}
              body={(row: Row) =>
                row.enabled ? (
                  <span className="text-muted" style={{ fontSize: 12 }}>
                    {t('agentsOn')}
                  </span>
                ) : (
                  <Tag severity="secondary" value={t('agentOff')} />
                )
              }
            />
            <Column
              style={{ width: 120, textAlign: 'right' }}
              body={(row: Row) => (
                <Link
                  to={`/admin/agents/${encodeURIComponent(row.agentKey)}`}
                  style={{ fontSize: 12, whiteSpace: 'nowrap' }}
                >
                  {t('openAgent')}
                </Link>
              )}
            />
          </DataTable>
        </div>
      )}
    </div>
  )
}

/**
 * An agent's name as the Agents list shows it: the agent definition's name in
 * the project's language, with the key under it. The key alone when the
 * definition cannot be read, rather than the key twice.
 */
function AgentHeading({
  running,
  agentKey,
  project,
}: {
  running: Record<string, unknown>
  agentKey: string
  project: string
}) {
  const { meta } = useScopedPrompt(running, agentKey, { kind: 'project', project })
  const name = meta.data?.name
  return (
    <h3 style={{ margin: 0, minWidth: 0, overflowWrap: 'anywhere' }}>
      <span
        style={{
          display: 'block',
          fontFamily: 'var(--font-heading)',
          fontWeight: 600,
          fontSize: 17,
        }}
      >
        {name ?? agentKey}
      </span>
      {name && (
        <span
          className="text-muted"
          style={{
            display: 'block',
            fontSize: 11,
            fontWeight: 400,
            fontFamily: 'var(--font-code)',
          }}
        >
          {agentKey}
        </span>
      )}
    </h3>
  )
}
