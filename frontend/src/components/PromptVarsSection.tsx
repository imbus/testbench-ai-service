import { useTranslation } from 'react-i18next'
import {
  effectiveAgent,
  inheritedVars,
  projectPath,
  scopedAgentPath,
  type Scope,
} from '../api/agents'
import { usePromptMeta } from '../api/queries'
import type { ConfigIssue, PromptVarDefinition } from '../api/types'
import { promptVarField, promptVarPath, varDefault } from '../screens/agentFields'
import { valueAt } from '../screens/fields'
import { useDraft } from '../state/draft'
import { Field } from './Field'
import { ReadOnlyField } from './ReadOnlyField'

function issueFor(issues: ConfigIssue[], key: string): string | undefined {
  return issues.find((entry) => entry.path === key || entry.path.startsWith(key + '.'))?.message
}

/**
 * The prompt one agent runs in *scope*: its effective language, the prompt
 * file the draft points at, that file's metadata, and the selected variant.
 *
 * A project's `language` override decides which prompts_dir/<lang>/ its prompt
 * comes from, and the draft's `prompt.file` is honoured before it is applied,
 * so the form always reads the declarations of the prompt that will run.
 *
 * A hook, and safe to call before `running` has loaded: every value is
 * derived defensively, so callers can keep it above their early returns.
 */
export function useScopedPrompt(running: Record<string, unknown>, agentKey: string, scope: Scope) {
  const draft = useDraft()
  const project = scope.kind === 'global' ? null : scope.project
  const scopedAgent = effectiveAgent(running, agentKey, project)

  const globalLanguage = String(valueAt(running, 'language') ?? 'de')
  const language =
    project === null
      ? globalLanguage
      : String(valueAt(running, projectPath(project, 'language')) ?? globalLanguage)

  const draftFile = draft.valueOf(scopedAgentPath(scope, agentKey, 'prompt.file'), undefined)
  const promptFile =
    typeof draftFile === 'string' && draftFile
      ? draftFile
      : typeof scopedAgent.prompt?.file === 'string'
        ? (scopedAgent.prompt.file as string)
        : undefined

  const meta = usePromptMeta(language, agentKey, promptFile)

  const savedVariant = scopedAgent.prompt?.variant
  const variant = String(
    draft.valueOf(scopedAgentPath(scope, agentKey, 'prompt.variant'), savedVariant) ??
      meta.data?.default_variant ??
      '',
  )
  const selected = meta.data?.variants?.find((entry) => entry.name === variant)

  return { language, promptFile, meta, savedVariant, variant, selected, scopedAgent }
}

/**
 * One agent's prompt variables (`prompt.vars`) in one scope, each typed by
 * its declaration in the selected variant of the prompt YAML.
 */
export function PromptVarsSection({
  scope,
  agentKey,
  disk,
  running,
  issues,
  isAdmin,
  testId = 'agent-vars',
}: {
  scope: Scope
  agentKey: string
  disk: Record<string, unknown>
  running: Record<string, unknown>
  issues: ConfigIssue[]
  isAdmin: boolean
  testId?: string
}) {
  const { t } = useTranslation()
  const project = scope.kind === 'global' ? null : scope.project
  const { meta, selected, scopedAgent } = useScopedPrompt(running, agentKey, scope)
  const declared = selected?.vars ?? {}

  // Variables set in config that the selected variant does not declare. Hiding
  // them would leave values in the file the operator can neither see nor
  // remove.
  const configured = Object.keys(
    (scopedAgent.prompt?.vars as Record<string, unknown> | undefined) ?? {},
  )
  const undeclared = meta.data ? configured.filter((name) => !(name in declared)) : []

  // What an unset variable falls back to in this scope. Empty in global scope,
  // and empty in a project that declares any vars of its own: the runtime
  // replaces the whole map rather than merging it key by key, so the global
  // values do not reach such a project at all.
  const inheritable = inheritedVars(running, agentKey, project)
  const varsReplaced =
    scope.kind === 'project' &&
    Object.keys(inheritable).length === 0 &&
    Object.keys(
      (effectiveAgent(running, agentKey, null).prompt?.vars as Record<string, unknown>) ?? {},
    ).length > 0

  return (
    <section className="blueprint" data-testid={testId} style={{ padding: '10px 14px' }}>
      <i className="corner tl" />
      <i className="corner tr" />
      <i className="corner bl" />
      <i className="corner br" />
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 10, marginBottom: 6 }}>
        <h3 style={{ margin: 0, fontSize: 16 }}>{t('promptVars')}</h3>
        <span className="text-muted" style={{ fontSize: 11, fontFamily: 'var(--font-code)' }}>
          prompt.vars
        </span>
      </div>
      {varsReplaced && (
        <div data-testid="vars-replaced" className="text-muted" style={{ fontSize: 12 }}>
          {t('varsReplaceGlobal')}
        </div>
      )}
      {Object.keys(declared).length === 0 && undeclared.length === 0 ? (
        <div className="text-muted" style={{ fontSize: 12 }}>
          {t('noPromptVars')}
        </div>
      ) : (
        <>
          {Object.entries(declared).map(([name, definition]) => (
            <VarField
              key={name}
              scope={scope}
              agentKey={agentKey}
              varName={name}
              definition={definition}
              disk={disk}
              inheritable={inheritable}
              issues={issues}
              isAdmin={isAdmin}
            />
          ))}
          {undeclared.map((name) => (
            <div key={name} data-testid={`undeclared-${name}`}>
              <ReadOnlyField
                spec={{
                  key: promptVarPath(scope, agentKey, name),
                  type: 'text',
                  label: name,
                  hint: t('notDeclaredByVariant'),
                }}
                value={(scopedAgent.prompt?.vars as Record<string, unknown> | undefined)?.[name]}
              />
            </div>
          ))}
        </>
      )}
    </section>
  )
}

/**
 * One prompt variable, typed by its declaration in the prompt YAML.
 *
 * An unset variable inherits twice over: from the project's global override if
 * there is one, and from the prompt's own `default_value` if there is not. The
 * note names whichever applies, so the operator can see what the agent will
 * actually receive.
 */
function VarField({
  scope,
  agentKey,
  varName,
  definition,
  disk,
  inheritable,
  issues,
  isAdmin,
}: {
  scope: Scope
  agentKey: string
  varName: string
  definition: PromptVarDefinition
  disk: Record<string, unknown>
  /** The variables this scope inherits, already resolved by `inheritedVars`. */
  inheritable: Record<string, unknown>
  issues: ConfigIssue[]
  isAdmin: boolean
}) {
  const { t } = useTranslation()
  const spec = promptVarField(scope, agentKey, varName, definition)
  const saved = valueAt(disk, spec.key)

  const fromGlobal = inheritable[varName]
  const inheritedValue =
    scope.kind === 'project' ? (fromGlobal ?? varDefault(definition)) : varDefault(definition)
  const label =
    scope.kind === 'project' && fromGlobal !== undefined ? t('globalScope') : t('promptDefault')

  if (!isAdmin) return <ReadOnlyField spec={spec} value={saved ?? inheritedValue} />

  return (
    <Field
      spec={spec}
      saved={saved}
      issue={issueFor(issues, spec.key)}
      inheritedFrom={{ value: inheritedValue, label }}
    />
  )
}
