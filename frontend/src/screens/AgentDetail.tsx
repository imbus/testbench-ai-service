import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Button } from 'primereact/button'
import { InputText } from 'primereact/inputtext'
import { Message } from 'primereact/message'
import {
  configuredProjects,
  effectiveAgent,
  overridingProjects,
  projectAgentPath,
  projectPath,
  scopedAgentPath,
  type Scope,
} from '../api/agents'
import { useForkPrompt } from '../api/mutations'
import { useConfig, useProjects, usePromptMeta } from '../api/queries'
import type { ConfigIssue, PromptForkResponse } from '../api/types'
import { AgentArgsSection } from '../components/AgentArgsSection'
import { Field } from '../components/Field'
import { Modal } from '../components/Modal'
import { ReadOnlyField } from '../components/ReadOnlyField'
import { ScopeTabs, scopeAddLabels } from '../components/ScopeTabs'
import { AgentModelPicker } from '../components/AgentModelPicker'
import type { TFunction } from 'i18next'
import { useTranslation } from 'react-i18next'
import { useDraft } from '../state/draft'
import { AGENT_FIELDS } from './agentFields'
import { valueAt } from './fields'

function issueFor(issues: ConfigIssue[], key: string): string | undefined {
  return issues.find((entry) => entry.path === key || entry.path.startsWith(key + '.'))?.message
}

/**
 * The agent definition one agent runs in *scope*: its effective language, the
 * agent file the draft points at, that file's metadata, and the variant a
 * project has chosen.
 *
 * A project's `language` override decides which prompts_dir/<lang>/ the agent
 * definition comes from, and the draft's `agent_file` is honoured before it is
 * applied, so the variant select always offers the variants of the definition
 * that will run.
 *
 * A hook, and safe to call before `running` has loaded: every value is
 * derived defensively, so callers can keep it above their early returns.
 */
function useScopedPrompt(running: Record<string, unknown>, agentKey: string, scope: Scope) {
  const draft = useDraft()
  const project = scope.kind === 'global' ? null : scope.project
  const scopedAgent = effectiveAgent(running, agentKey, project)

  const globalLanguage = String(valueAt(running, 'language') ?? 'de')
  const language =
    project === null
      ? globalLanguage
      : String(valueAt(running, projectPath(project, 'language')) ?? globalLanguage)

  const draftFile = draft.valueOf(scopedAgentPath(scope, agentKey, 'agent_file'), undefined)
  const agentFile =
    typeof draftFile === 'string' && draftFile
      ? draftFile
      : typeof scopedAgent.agent_file === 'string'
        ? scopedAgent.agent_file
        : undefined

  const meta = usePromptMeta(language, agentKey, agentFile)
  // Only a project chooses a variant; globally the definition's default applies.
  const savedVariant = project === null ? undefined : scopedAgent.variant

  return { language, meta, savedVariant, scopedAgent }
}

/**
 * One agent, in one scope.
 *
 * The scope switcher is what makes this screen serve both the global agent and
 * every project that overrides it: the same controls, addressed at a different
 * table. Choosing a scope is navigation, never an edit — writing an empty
 * override table on selection would put a change in the diff the operator
 * never asked for.
 */
export function AgentDetail({
  isAdmin,
  issues = [],
}: {
  isAdmin: boolean
  issues?: ConfigIssue[]
}) {
  const { t } = useTranslation()
  const { agentKey = '' } = useParams()
  const config = useConfig()
  const projects = useProjects()
  const draft = useDraft()
  const navigate = useNavigate()
  const [project, setProject] = useState<string | null>(null)
  const [forkOpen, setForkOpen] = useState(false)
  const [forkDirectory, setForkDirectory] = useState('')

  // Every hook is called here, above the early returns below. This component
  // stays mounted across the loading -> loaded transition, and a hook called
  // only on some renders of the same instance corrupts React's hook order --
  // a hard crash, not a lint nit. So the values `usePromptMeta` needs are
  // derived defensively from a possibly-absent config instead.
  const running = config.data?.running ?? {}
  const disk = config.data?.disk ?? {}
  const globalAgent = effectiveAgent(running, agentKey, null)
  const scope: Scope = project === null ? { kind: 'global' } : { kind: 'project', project }
  const { language, meta, savedVariant, scopedAgent } = useScopedPrompt(running, agentKey, scope)
  const fork = useForkPrompt(language, agentKey)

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

  if (Object.keys(globalAgent).length === 0) {
    return (
      <div style={{ padding: 28 }}>
        <Message data-testid="unknown-agent" severity="error" text={t('unknownAgent')} />
      </div>
    )
  }

  const variantNames = meta.data?.variants?.map((entry) => entry.name)

  const overriders = overridingProjects(running, agentKey)
  const known = [
    ...(projects.data?.projects ?? []).map((entry) => entry.name),
    ...configuredProjects(running),
  ]
  const addable = [...new Set(known)].filter((name) => !overriders.includes(name))
  const tabs = [...new Set(project !== null ? [...overriders, project] : overriders)]

  /**
   * What this control falls back to when the current scope says nothing. A
   * project's `variant` has no global counterpart: it falls back to the agent
   * definition's `default_variant`.
   */
  const inherited = (setting: string) =>
    scope.kind === 'global'
      ? undefined
      : setting === 'variant'
        ? { value: meta.data?.default_variant, label: t('promptDefault') }
        : {
            value: valueAt(globalAgent as Record<string, unknown>, setting),
            label: t('globalScope'),
          }

  return (
    <div
      data-testid="agent-detail"
      style={{
        padding: '24px 32px',
        display: 'flex',
        flexDirection: 'column',
        gap: 18,
      }}
    >
      <div>
        <h2 className="page-title" style={{ margin: 0, fontSize: 30 }}>
          {meta.data?.name ?? agentKey}
        </h2>
        <div className="text-muted" style={{ fontSize: 12, fontFamily: 'var(--font-code)' }}>
          {agentKey} · {config.data.config_path}
        </div>
      </div>

      <ScopeTabs
        projects={tabs}
        selected={project}
        addable={addable}
        onSelect={setProject}
        globalLabel={t('globalScope')}
        addLabels={scopeAddLabels(t)}
      />

      {meta.isError && (
        <Message
          data-testid="meta-unavailable"
          severity="warn"
          text={t('promptMetaUnavailable')}
          style={{ alignSelf: 'flex-start', fontSize: 12 }}
        />
      )}

      <div className="blueprint card-surface" data-testid="agent-settings" style={{ padding: '4px 14px' }}>
        <i className="corner tl" />
        <i className="corner tr" />
        <i className="corner bl" />
        <i className="corner br" />
        {AGENT_FIELDS(
          scope,
          agentKey,
          variantNames,
          savedVariant ? String(savedVariant) : undefined,
        ).map((spec) => {
          // From the spec, not from the shape of its path: a field added to
          // AGENT_FIELDS would otherwise be silently read as another one.
          const setting = spec.setting ?? ''
          return isAdmin ? (
            <Field
              key={spec.key}
              spec={spec}
              saved={valueAt(disk, spec.key)}
              issue={issueFor(issues, spec.key)}
              inheritedFrom={inherited(setting)}
            />
          ) : (
            <ReadOnlyField
              key={spec.key}
              spec={spec}
              value={valueAt(scopedAgent as Record<string, unknown>, setting)}
            />
          )
        })}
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
              llm_config.agent_models
            </div>
            <div className="text-muted" style={{ fontSize: 11 }}>
              {t('agentModelHint')}
            </div>
          </div>
          <div>
            <AgentModelPicker
              agentKey={agentKey}
              scope={scope}
              disk={disk}
              running={running}
              language={language}
              readOnly={!isAdmin}
            />
          </div>
        </div>
      </div>

      <AgentArgsSection
        scope={scope}
        agentKey={agentKey}
        disk={disk}
        running={running}
        issues={issues}
        isAdmin={isAdmin}
      />

      {scope.kind === 'project' && isAdmin && (
        <div style={{ display: 'flex', gap: 20, flexWrap: 'wrap' }}>
          <div>
            <Button
              type="button"
              text
              size="small"
              label={t('removeAllOverrides')}
              onClick={() => draft.unsetSubtree(projectAgentPath(scope.project, agentKey))}
            />
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
            <Button
              type="button"
              text
              size="small"
              label={t('forkPrompt')}
              // config.toml has one writer at a time. The fork writes it directly,
              // so a browser holding unapplied edits would make the pending count
              // disagree with the file the moment the fork lands.
              disabled={draft.changeCount > 0}
              onClick={() => setForkOpen(true)}
            />
            {draft.changeCount > 0 && (
              <span className="text-muted" style={{ fontSize: 11 }}>
                {t('forkBlockedByDraft')}
              </span>
            )}
          </div>
        </div>
      )}

      {forkOpen && scope.kind === 'project' && (
        <ForkPromptDialog
          t={t}
          project={scope.project}
          directory={forkDirectory}
          onDirectoryChange={setForkDirectory}
          pending={fork.isPending}
          error={fork.error instanceof Error ? fork.error.message : null}
          onCancel={() => {
            setForkOpen(false)
            setForkDirectory('')
            fork.reset()
          }}
          onConfirm={() => {
            fork.mutate(
              { project: scope.project, directory: forkDirectory.trim() || undefined },
              {
                onSuccess: (response: PromptForkResponse) => {
                  setForkOpen(false)
                  setForkDirectory('')
                  navigate(`/admin/prompts/${response.lang}/${response.agent}`)
                },
              },
            )
          }}
        />
      )}
    </div>
  )
}

/**
 * Confirms forking the current prompt for one project (spec §5.8, §3.8).
 *
 * The directory field is left empty rather than prefilled: the server decides
 * the default name (it slugifies the project, dedupes against what already
 * exists, and may accept an override), and nothing client-side can predict
 * that before the call is made. `error` renders the server's own text — a 400
 * for a name that slugified to nothing is exactly what this field exists to
 * let the operator recover from.
 */
function ForkPromptDialog({
  t,
  project,
  directory,
  onDirectoryChange,
  pending,
  error,
  onCancel,
  onConfirm,
}: {
  t: TFunction
  project: string
  directory: string
  onDirectoryChange: (value: string) => void
  pending: boolean
  error: string | null
  onCancel: () => void
  onConfirm: () => void
}) {
  return (
    <Modal label={t('forkPromptTitle')}>
      <h3 style={{ margin: 0 }}>{t('forkPromptTitle')}</h3>
      <p style={{ margin: 0, fontSize: 13 }}>{t('forkPromptBody')}</p>
      <div className="text-muted" style={{ fontSize: 12 }}>
        {project}
      </div>
      <label style={{ display: 'flex', flexDirection: 'column', gap: 4, fontSize: 13 }}>
        {t('forkDirectoryLabel')}
        <InputText
          type="text"
          value={directory}
          onChange={(event) => onDirectoryChange(event.target.value)}
        />
      </label>

      {/* `Message` carries role="alert". */}
      {error && <Message severity="error" text={error} style={{ justifyContent: 'flex-start' }} />}

      <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
        <Button type="button" outlined label={t('cancel')} onClick={onCancel} />
        <Button
          type="button"
          label={pending ? t('forking') : t('confirm')}
          onClick={onConfirm}
          disabled={pending}
        />
      </div>
    </Modal>
  )
}
