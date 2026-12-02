import { Link, useParams } from 'react-router-dom'
import { Button } from 'primereact/button'
import { Tag } from 'primereact/tag'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { agentKeys, effectiveAgent, projectAgentPath, projectPath, type Scope } from '../api/agents'
import { useConfig } from '../api/queries'
import type { ConfigIssue } from '../api/types'
import { AgentArgsSection } from '../components/AgentArgsSection'
import { PromptVarsSection } from '../components/PromptVarsSection'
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
 * The project-scoped counterpart of the agent screen's variable sections:
 * per agent its prompt variables (`prompt.vars`) and its `args`, each
 * inheriting from the global agent until the project overrides it. Edits go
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

      {keys.map((agentKey) => {
        const override = table(valueAt(disk, projectAgentPath(project, agentKey)))
        const overrides = leafCount(override.args) + leafCount(table(override.prompt).vars)
        const enabled = effectiveAgent(running, agentKey, project).enabled === true
        const pending = hasPending(agentKey)
        const expanded = isOpen(agentKey)
        return (
          <section
            key={agentKey}
            className="blueprint"
            data-testid={`project-agent-${agentKey}`}
            style={{ padding: '10px 14px', display: 'flex', flexDirection: 'column', gap: 12 }}
          >
            <i className="corner tl" />
            <i className="corner tr" />
            <i className="corner bl" />
            <i className="corner br" />
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
              <button
                type="button"
                aria-expanded={expanded}
                aria-controls={`project-agent-body-${agentKey}`}
                onClick={() => setOpen((current) => ({ ...current, [agentKey]: !expanded }))}
                style={{
                  all: 'unset',
                  cursor: 'pointer',
                  display: 'flex',
                  alignItems: 'center',
                  gap: 8,
                  flex: 1,
                  minWidth: 0,
                }}
              >
                <span aria-hidden="true" style={{ width: 12 }}>
                  {expanded ? '▾' : '▸'}
                </span>
                <h3
                  className="card-title"
                  style={{
                    margin: 0,
                    fontSize: 17,
                    fontFamily: 'var(--font-code)',
                    overflowWrap: 'anywhere',
                  }}
                >
                  {agentKey}
                </h3>
              </button>
              {!enabled && <Tag severity="secondary" value={t('agentOff')} />}
              {pending && <Tag severity="warning" value={t('pendingChanges')} />}
              {overrides > 0 ? (
                <Tag value={t('overrideCount', { count: overrides })} />
              ) : (
                <Tag severity="secondary" value={t('inheritsGlobal')} />
              )}
              <Link to={`/admin/agents/${encodeURIComponent(agentKey)}`} style={{ fontSize: 12 }}>
                {t('openAgent')}
              </Link>
            </div>
            {expanded && (
              <div
                id={`project-agent-body-${agentKey}`}
                style={{ display: 'flex', flexDirection: 'column', gap: 12 }}
              >
                <PromptVarsSection
                  scope={scope}
                  agentKey={agentKey}
                  disk={disk}
                  running={running}
                  issues={issues}
                  isAdmin={isAdmin}
                  testId={`agent-vars-${agentKey}`}
                />
                <AgentArgsSection
                  scope={scope}
                  agentKey={agentKey}
                  disk={disk}
                  running={running}
                  issues={issues}
                  isAdmin={isAdmin}
                />
              </div>
            )}
          </section>
        )
      })}
    </div>
  )
}
