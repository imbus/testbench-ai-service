import { useEffect, useState } from 'react'
import { InputText } from 'primereact/inputtext'
import { Message } from 'primereact/message'
import { Tag } from 'primereact/tag'
import type { PromptMessageDoc } from '../../api/types'
import { STEP_NAME } from '../../state/promptDraft'
import { useTranslation } from 'react-i18next'
import { messageLabel } from './selection'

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
 * The centre pane of one prompt step (ADR 0003): its name, its model and its
 * messages. The steps themselves are added, moved and removed in the tree.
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
  messages,
  position,
  count,
  otherNames,
  readOnly,
  issues,
  onRename,
  onModel,
  onOpenMessage,
}: {
  name: string
  model: string | undefined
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
