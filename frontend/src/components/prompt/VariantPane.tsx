import { useEffect, useState } from 'react'
import { Button } from 'primereact/button'
import { InputText } from 'primereact/inputtext'
import { Message } from 'primereact/message'
import type { PromptMessageDoc, PromptVarDecl, PromptVariantDoc } from '../../api/types'
import { VarDeclTable } from '../../components/VarDeclTable'
import { STEP_NAME, stepNamesOf } from '../../state/promptDraft'
import { useTranslation } from 'react-i18next'

/** What the operator can do to a variant's step chain; absent on a read-only pane. */
export type StepActions = {
  onAdd: () => void
  onRemove: (step: string) => void
  onRename: (from: string, to: string) => void
  onMove: (step: string, to: number) => void
  onModel: (step: string, model: string | null) => void
}

/**
 * One step of the chain: its name, its own model and its place.
 *
 * The name field may hold a name the draft must not take (not an identifier,
 * or another step's), like the variant name field: only a valid one is sent,
 * and leaving the field puts the step's real name back.
 */
function StepRow({
  name,
  model,
  messages,
  position,
  count,
  otherNames,
  readOnly,
  actions,
}: {
  name: string
  model: string | undefined
  messages: PromptMessageDoc[]
  position: number
  count: number
  otherNames: string[]
  readOnly: boolean
  actions?: StepActions
}) {
  const { t } = useTranslation()
  const [draftName, setDraftName] = useState(name)
  useEffect(() => setDraftName(name), [name])
  const nameError = !STEP_NAME.test(draftName)
    ? t('stepNameInvalid')
    : otherNames.includes(draftName)
      ? t('stepNameTaken')
      : null
  const id = `step-${position}`
  const summary = messages
    .map((message) => `${message.role} · ${message.file ?? t('inlineMessage')}`)
    .join(', ')

  if (readOnly || !actions) {
    return (
      <li>
        <strong>{name}</strong>
        {model ? ` (${model})` : ''}
        {': '}
        {summary}
      </li>
    )
  }
  return (
    <li
      data-testid="variant-step"
      style={{ display: 'flex', gap: 12, alignItems: 'flex-end', flexWrap: 'wrap' }}
    >
      <span className="text-muted" style={{ fontSize: 12, paddingBottom: 8 }}>
        {position + 1}.
      </span>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
        <label htmlFor={`${id}-name`} style={{ fontSize: 12 }}>
          {t('stepName')}
        </label>
        <InputText
          id={`${id}-name`}
          value={draftName}
          invalid={nameError !== null}
          aria-invalid={nameError ? true : undefined}
          aria-describedby={nameError ? `${id}-name-error` : undefined}
          style={{ fontFamily: 'var(--font-code, monospace)' }}
          onChange={(event) => {
            const to = event.target.value
            setDraftName(to)
            if (STEP_NAME.test(to) && !otherNames.includes(to)) actions.onRename(name, to)
          }}
          onBlur={() => setDraftName(name)}
        />
        {nameError && (
          <Message
            id={`${id}-name-error`}
            severity="error"
            text={nameError}
            style={{ fontSize: 11, alignSelf: 'flex-start' }}
          />
        )}
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
        <label htmlFor={`${id}-model`} style={{ fontSize: 12 }}>
          {t('stepModel')}
        </label>
        <InputText
          id={`${id}-model`}
          value={model ?? ''}
          placeholder={t('stepModelInherit')}
          onChange={(event) => actions.onModel(name, event.target.value || null)}
        />
      </div>
      <div className="text-muted" style={{ fontSize: 12, paddingBottom: 8, flex: 1 }}>
        {summary}
      </div>
      {position > 0 && (
        <Button
          type="button"
          text
          label={t('moveUp')}
          style={{ fontSize: 12 }}
          onClick={() => actions.onMove(name, position - 1)}
        />
      )}
      {position < count - 1 && (
        <Button
          type="button"
          text
          label={t('moveDown')}
          style={{ fontSize: 12 }}
          onClick={() => actions.onMove(name, position + 1)}
        />
      )}
      {/* Hidden on the only step: the reducer keeps it, a chain needs one. */}
      {count > 1 && (
        <Button
          type="button"
          text
          severity="danger"
          label={t('remove')}
          style={{ fontSize: 12 }}
          onClick={() => actions.onRemove(name)}
        />
      )}
    </li>
  )
}

/**
 * The workbench's centre pane for a variant's own settings (design §5.6,
 * Task 6): its name, model, and `VarDeclTable`. The name/model/Remove block
 * is copied verbatim from `PromptEditor.tsx`'s `isAdmin && selectedVariantObj`
 * block -- same ids, same `data-testid="variant-actions"` -- so this pane's
 * own tests pin exactly the behaviour the old screen already had.
 */
export function VariantPane({
  variant,
  otherNames,
  readOnly,
  canRemove,
  onRename,
  onModel,
  onRemove,
  onAddVar,
  onEditVar,
  onRemoveVar,
  steps,
}: {
  variant: PromptVariantDoc
  /** The document's other variant names. The reducer finds a variant by
   * name, so a rename may never pass through one of these. */
  otherNames: string[]
  readOnly: boolean
  /** False on a document's only variant: the reducer keeps the last one
   * (a prompt needs a variant), so Remove there could only be a no-op. */
  canRemove: boolean
  onRename: (to: string) => void
  onModel: (model: string | null) => void
  onRemove: () => void
  onAddVar: (key: string) => void
  onEditVar: (key: string, decl: PromptVarDecl) => void
  onRemoveVar: (key: string) => void
  /** Edits the step chain; without it the steps are listed read-only. */
  steps?: StepActions
}) {
  const { t } = useTranslation()
  const stepNames = stepNamesOf(variant)
  // The field may hold a name the draft must not take (empty, or another
  // variant's). Only a valid one is sent; leaving the field puts the
  // variant's real name back.
  const [name, setName] = useState(variant.name)
  useEffect(() => setName(variant.name), [variant.name])
  const nameError = !name.trim()
    ? t('variantNameEmpty')
    : otherNames.includes(name)
      ? t('variantNameTaken')
      : null

  return (
    <div
      style={{
        padding: '20px 24px',
        display: 'flex',
        flexDirection: 'column',
        gap: 16,
        overflow: 'auto',
      }}
    >
      <h4 style={{ margin: 0 }}>
        {t('variantSettings')} · {variant.name}
      </h4>

      {!readOnly && (
        <div
          data-testid="variant-actions"
          style={{ display: 'flex', gap: 12, alignItems: 'flex-end', flexWrap: 'wrap' }}
        >
          <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
            <label htmlFor="variant-name" style={{ fontSize: 12 }}>
              {t('variantName')}
            </label>
            <InputText
              id="variant-name"
              value={name}
              invalid={nameError !== null}
              aria-invalid={nameError ? true : undefined}
              aria-describedby={nameError ? 'variant-name-error' : undefined}
              onChange={(event) => {
                const to = event.target.value
                setName(to)
                if (to.trim() && !otherNames.includes(to)) onRename(to)
              }}
              onBlur={() => setName(variant.name)}
            />
            {nameError && (
              <Message
                id="variant-name-error"
                severity="error"
                text={nameError}
                style={{ fontSize: 11, alignSelf: 'flex-start' }}
              />
            )}
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
            <label htmlFor="variant-model" style={{ fontSize: 12 }}>
              {t('variantModel')}
            </label>
            <InputText
              id="variant-model"
              value={variant.model ?? ''}
              onChange={(event) => onModel(event.target.value || null)}
            />
          </div>
          {canRemove && <Button type="button" text label={t('remove')} onClick={onRemove} />}
        </div>
      )}

      <VarDeclTable
        vars={variant.vars}
        readOnly={readOnly}
        onAdd={onAddVar}
        onEdit={onEditVar}
        onRemove={onRemoveVar}
      />

      {(stepNames.length > 0 || (!readOnly && steps)) && (
        <section
          data-testid="variant-steps"
          style={{ display: 'flex', flexDirection: 'column', gap: 8 }}
        >
          <h5 style={{ margin: 0 }}>{t('variantSteps')}</h5>
          <div className="text-muted" style={{ fontSize: 12 }}>
            {stepNames.length > 0 ? t('variantStepsHint') : t('variantSingleHint')}
          </div>
          {stepNames.length > 0 && (
            <ul
              style={{
                margin: 0,
                paddingLeft: readOnly || !steps ? 18 : 0,
                listStyle: readOnly || !steps ? undefined : 'none',
                display: 'flex',
                flexDirection: 'column',
                gap: 8,
              }}
            >
              {stepNames.map((step, position) => (
                // Keyed by position: a rename must not remount the field being typed in.
                <StepRow
                  key={position}
                  name={step}
                  model={variant.step_models?.[step]}
                  messages={variant.steps?.[step] ?? []}
                  position={position}
                  count={stepNames.length}
                  otherNames={stepNames.filter((other) => other !== step)}
                  readOnly={readOnly}
                  actions={steps}
                />
              ))}
            </ul>
          )}
          {!readOnly && steps && (
            <Button
              type="button"
              text
              label={t('addStep')}
              style={{ alignSelf: 'flex-start', fontSize: 12 }}
              onClick={steps.onAdd}
            />
          )}
        </section>
      )}
    </div>
  )
}
