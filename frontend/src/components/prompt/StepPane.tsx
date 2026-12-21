import { useEffect, useState } from 'react'
import { InputSwitch } from 'primereact/inputswitch'
import { InputText } from 'primereact/inputtext'
import { Message } from 'primereact/message'
import { Tag } from 'primereact/tag'
import type { CatalogueTool, PromptMessageDoc } from '../../api/types'
import { STEP_NAME } from '../../state/promptDraft'
import { useTranslation } from 'react-i18next'
import { messageLabel } from './selection'

/** The console's own words for the TestBench tools; a newer tool shows its name only. */
const TOOL_DESCRIPTIONS: Record<
  string,
  | 'tool_read_test_case_set'
  | 'tool_list_sibling_test_case_sets'
  | 'tool_read_test_theme'
  | 'tool_read_requirement'
  | 'tool_read_execution_results'
  | 'tool_list_theme_test_case_sets'
> = {
  read_test_case_set: 'tool_read_test_case_set',
  list_sibling_test_case_sets: 'tool_list_sibling_test_case_sets',
  read_test_theme: 'tool_read_test_theme',
  read_requirement: 'tool_read_requirement',
  read_execution_results: 'tool_read_execution_results',
  list_theme_test_case_sets: 'tool_list_theme_test_case_sets',
}

/** Why `name` cannot be a step name next to `otherNames`, or null if it can. */
export function stepNameError(
  name: string,
  otherNames: string[],
  t: (key: 'stepNameInvalid' | 'stepNameTaken') => string,
): string | null {
  if (!STEP_NAME.test(name)) return t('stepNameInvalid')
  if (otherNames.includes(name)) return t('stepNameTaken')
  return null
}

/**
 * The tools a step can switch on, in catalogue order, and after them the names
 * the step gives that the catalogue does not know -- shown so they can be
 * switched off, since the service refuses an agent definition naming them.
 */
export function toolRows(
  chosen: string[],
  catalogue: CatalogueTool[] | undefined,
): { name: string; tool: CatalogueTool | null }[] {
  const known = catalogue ?? []
  const names = new Set(known.map((tool) => tool.name))
  return [
    ...known.map((tool) => ({ name: tool.name, tool })),
    ...chosen.filter((name) => !names.has(name)).map((name) => ({ name, tool: null })),
  ]
}

/** The step's tools with `name` switched on or off, in catalogue order. */
export function toggledTools(
  chosen: string[],
  name: string,
  on: boolean,
  catalogue: CatalogueTool[] | undefined,
): string[] {
  const next = new Set(chosen)
  if (on) next.add(name)
  else next.delete(name)
  return toolRows([...next], catalogue)
    .map((row) => row.name)
    .filter((tool) => next.has(tool))
}

/**
 * The centre pane of one prompt step (ADR 0003): its name, its model, its
 * tools (ADR 0006) and its messages. The steps themselves are added, moved and removed in the tree.
 *
 * The name is checked as it is typed but only taken on Enter or when the
 * field is left -- a rename may ask whether the steps reading this one follow
 * it, and that question belongs to the finished name, not to each keystroke.
 * Escape, or leaving the field with a name the step cannot take, puts the
 * real name back.
 */
export function StepPane({
  name,
  model,
  tools,
  catalogue,
  messages,
  position,
  count,
  otherNames,
  readOnly,
  issues,
  onRename,
  onModel,
  onTools,
  onOpenMessage,
}: {
  name: string
  model: string | undefined
  /** The tools the step names; with any, it runs as a tool loop. */
  tools: string[]
  /** What a step can name, from `GET /tools`; undefined while it loads. */
  catalogue: CatalogueTool[] | undefined
  messages: PromptMessageDoc[]
  position: number
  count: number
  /** The variant's other step names: the new name must not be one of them. */
  otherNames: string[]
  readOnly: boolean
  /** What the step chain check found on this step, ready to show. */
  issues: string[]
  onRename: (to: string) => void
  onModel: (model: string | null) => void
  onTools: (tools: string[]) => void
  onOpenMessage: (index: number, pin: boolean) => void
}) {
  const { t } = useTranslation()
  const [draftName, setDraftName] = useState(name)
  useEffect(() => setDraftName(name), [name])
  const nameError = stepNameError(draftName, otherNames, t)

  const commit = () => {
    if (draftName === name) return
    if (nameError) setDraftName(name)
    else onRename(draftName)
  }

  return (
    <div
      data-testid="step-pane"
      style={{ padding: '20px 24px', display: 'flex', flexDirection: 'column', gap: 16 }}
    >
      <div>
        <h4 style={{ margin: 0 }}>
          {t('variantStep')} · <span style={{ fontFamily: 'var(--font-code)' }}>{name}</span>
        </h4>
        <div className="text-muted" style={{ fontSize: 12, marginTop: 4 }}>
          {t('stepPosition', { position: position + 1, count })}
        </div>
      </div>

      {issues.map((issue) => (
        <Message
          key={issue}
          severity="error"
          text={issue}
          style={{ fontSize: 12, justifyContent: 'flex-start' }}
        />
      ))}

      <div style={{ display: 'flex', gap: 12, alignItems: 'flex-start', flexWrap: 'wrap' }}>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <label htmlFor="step-name" style={{ fontSize: 12 }}>
            {t('stepName')}
          </label>
          <InputText
            id="step-name"
            value={draftName}
            readOnly={readOnly}
            invalid={nameError !== null}
            aria-invalid={nameError ? true : undefined}
            aria-describedby={nameError ? 'step-name-error' : undefined}
            style={{ fontFamily: 'var(--font-code, monospace)' }}
            onChange={(event) => setDraftName(event.target.value)}
            onKeyDown={(event) => {
              // preventDefault: the rename dialog takes the focus at once, and the
              // same Enter must not then press its first button.
              if (event.key === 'Enter') {
                event.preventDefault()
                commit()
              }
              if (event.key === 'Escape') setDraftName(name)
            }}
            onBlur={commit}
          />
          {nameError && (
            <Message
              id="step-name-error"
              severity="error"
              text={nameError}
              style={{ fontSize: 11, alignSelf: 'flex-start' }}
            />
          )}
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <label htmlFor="step-model" style={{ fontSize: 12 }}>
            {t('stepModel')}
          </label>
          <InputText
            id="step-model"
            value={model ?? ''}
            readOnly={readOnly}
            placeholder={t('stepModelInherit')}
            onChange={(event) => onModel(event.target.value || null)}
          />
        </div>
      </div>

      <section
        data-testid="step-tools"
        style={{ display: 'flex', flexDirection: 'column', gap: 6 }}
      >
        <h5 style={{ margin: 0 }}>
          {t('stepTools')}
          {tools.length > 0 && (
            <Tag
              severity="info"
              value={t('stepToolLoop')}
              style={{ marginLeft: 8, padding: '0 6px', fontSize: 10 }}
            />
          )}
        </h5>
        <div className="text-muted" style={{ fontSize: 12 }}>
          {t('stepToolsHint')}
        </div>
        {toolRows(tools, catalogue).map(({ name: tool, tool: info }) => {
          const id = `step-tool-${tool}`
          return (
            <div key={tool} style={{ display: 'flex', gap: 8, alignItems: 'flex-start' }}>
              <InputSwitch
                inputId={id}
                checked={tools.includes(tool)}
                disabled={readOnly}
                onChange={(event) => onTools(toggledTools(tools, tool, !!event.value, catalogue))}
              />
              <label
                htmlFor={id}
                style={{ fontSize: 12, display: 'flex', flexDirection: 'column' }}
              >
                <span style={{ fontFamily: 'var(--font-code)' }}>
                  {tool}
                  {info?.kind === 'mcp' && (
                    <span className="text-muted" style={{ fontFamily: 'inherit' }}>
                      {' '}
                      · {t('stepToolMcp')}
                    </span>
                  )}
                </span>
                <span className="text-muted" style={{ fontSize: 11 }}>
                  {info === null
                    ? t('stepToolUnknown')
                    : info.kind === 'testbench'
                      ? t('stepToolPermission', {
                          description: TOOL_DESCRIPTIONS[tool] ? t(TOOL_DESCRIPTIONS[tool]) : '',
                          permission: info.permission ?? '',
                        })
                      : [
                          info.allowed_tools.length
                            ? info.allowed_tools.join(', ')
                            : t('stepToolNoneAllowed'),
                          info.projects
                            ? t('stepToolProjects', { projects: info.projects.join(', ') })
                            : '',
                        ]
                          .filter(Boolean)
                          .join(' · ')}
                </span>
              </label>
            </div>
          )
        })}
        {catalogue && !catalogue.some((tool) => tool.kind === 'mcp') && (
          <div className="text-muted" style={{ fontSize: 11 }}>
            {t('stepToolNoMcp')}
          </div>
        )}
      </section>

      <section style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
        <h5 style={{ margin: 0 }}>{t('stepMessages')}</h5>
        {messages.map((message, index) => (
          <button
            key={index}
            type="button"
            onClick={() => onOpenMessage(index, false)}
            onDoubleClick={() => onOpenMessage(index, true)}
            style={{
              border: 0,
              background: 'transparent',
              color: 'inherit',
              font: 'inherit',
              cursor: 'pointer',
              textAlign: 'left',
              display: 'flex',
              gap: 6,
              alignItems: 'center',
              padding: '4px 0',
              fontSize: 12,
            }}
          >
            <Tag
              severity="secondary"
              value={message.role}
              style={{ padding: '0 5px', fontSize: 10 }}
            />
            <span style={{ fontFamily: 'var(--font-code)' }}>
              {message.source === 'file' && message.file
                ? message.file
                : `${t('inlineMessage')} · ${messageLabel(message, t('emptyMessage'))}`}
            </span>
          </button>
        ))}
      </section>

      <div className="text-muted" style={{ fontSize: 12 }}>
        {t('variantStepsHint')}
      </div>
    </div>
  )
}
