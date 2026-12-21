import { useState } from 'react'
import { Button } from 'primereact/button'
import { InputText } from 'primereact/inputtext'
import { Message } from 'primereact/message'
import { Tag } from 'primereact/tag'
import type { PromptVariantDoc } from '../../api/types'
import { useTranslation } from 'react-i18next'
import { messageTabOf, stepSettingsTabOf, stepTabOf, type TabId } from '../../state/editorTabs'
import { FIRST_STEP, freeStepName, stepNamesOf, takenStepNames } from '../../state/promptDraft'
import { messageLabel } from './selection'
import { stepNameError } from './StepPane'
import './PromptTree.css'

const codeFont = 'var(--font-code)'
const rowButton = {
  border: 0,
  background: 'transparent',
  color: 'inherit',
  font: 'inherit',
  cursor: 'pointer',
  textAlign: 'left' as const,
}

const stepAction = { padding: '0 3px', fontSize: 12, minWidth: 0 }

/**
 * "+ step" and, once clicked, the name field of the step it adds (ADR 0003).
 *
 * The field starts with a free `step_<n>` and is checked as it is typed.
 * Enter adds the step, Escape cancels; leaving the field adds it if the name
 * is valid and cancels otherwise.
 */
function AddStep({ variant, onAdd }: { variant: PromptVariantDoc; onAdd: (name: string) => void }) {
  const { t } = useTranslation()
  const [name, setName] = useState<string | null>(null)
  const taken = takenStepNames(variant)
  const converts = stepNamesOf(variant).length === 0

  if (name === null) {
    return (
      <Button
        type="button"
        text
        className="text-muted"
        label={t('addStep')}
        title={converts ? t('addStepConvertHint', { first: FIRST_STEP }) : undefined}
        onClick={() => setName(freeStepName(taken))}
        style={{ fontSize: 12, padding: '4px 14px 6px 34px', justifyContent: 'flex-start' }}
      />
    )
  }

  const error = stepNameError(name, taken, t)
  const finish = (add: boolean) => {
    if (add && !error) onAdd(name)
    setName(null)
  }
  return (
    <div style={{ padding: '4px 14px 6px 34px', display: 'flex', flexDirection: 'column', gap: 4 }}>
      <InputText
        autoFocus
        aria-label={t('newStepName')}
        value={name}
        invalid={error !== null}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? 'new-step-error' : undefined}
        style={{ fontFamily: codeFont, fontSize: 12, padding: '3px 6px' }}
        onChange={(event) => setName(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === 'Enter') finish(true)
          if (event.key === 'Escape') finish(false)
        }}
        onBlur={() => finish(true)}
      />
      {error && (
        <Message id="new-step-error" severity="error" text={error} style={{ fontSize: 11 }} />
      )}
      {converts && (
        <span className="text-muted" style={{ fontSize: 11 }}>
          {t('addStepConvertHint', { first: FIRST_STEP })}
        </span>
      )}
    </div>
  )
}

/**
 * The Split layout's left column: agent.yaml, then variants with the selected one expanded.
 *
 * The rows stay plain buttons rather than a PrimeReact `Tree`: a variant row
 * carries its own settings button beside the expander, the open row is
 * marked with `aria-current` (not tree selection), and a `Tree` would also
 * fold the meta row and the file list into nodes that are not part of it.
 *
 * A single click opens a row in the preview tab, a double click keeps it
 * open -- VS Code's explorer. The marked row is the active tab's.
 */
export function PromptTree({
  variants,
  selectedVariant,
  activeTab,
  flagged,
  invalidVariants = [],
  invalidSteps = [],
  readOnly,
  onOpenMeta,
  onPickVariant,
  onOpenVariantSettings,
  onPickMessage,
  onPickStep,
  onOpenStep,
  onAddStep,
  onMoveStep,
  onRemoveStep,
  onAddVariant,
  onAddMessage,
  onAddStepMessage,
  onOpenRender,
}: {
  variants: PromptVariantDoc[]
  selectedVariant: string
  activeTab: TabId | null
  flagged: number[]
  /** Variants a save 422 named (e.g. "needs at least one message") -- marked on their row. */
  invalidVariants?: string[]
  /** Steps of the open variant the step chain check flagged. */
  invalidSteps?: string[]
  readOnly: boolean
  onOpenMeta: (pin: boolean) => void
  onPickVariant: (name: string) => void
  onOpenVariantSettings: (name: string, pin: boolean) => void
  onPickMessage: (index: number, pin: boolean) => void
  /** Opens message `index` of step `step`. */
  onPickStep: (step: string, index: number, pin: boolean) => void
  /** Opens step `step`'s own pane: its name and model. */
  onOpenStep: (step: string, pin: boolean) => void
  /** Adds step `name` at the end of the open variant's chain. */
  onAddStep: (name: string) => void
  onMoveStep: (step: string, to: number) => void
  /** Asks for the removal of step `step`; the caller decides whether to confirm. */
  onRemoveStep: (step: string) => void
  onAddVariant: () => void
  onAddMessage: () => void
  /** Adds a message to step `step` of the open variant. */
  onAddStepMessage: (step: string) => void
  /** Opens the variant's render preview tab. No handler, no row: the render
   * endpoint is admin-gated, and the preview renders nothing without it. */
  onOpenRender?: (pin: boolean) => void
}) {
  const { t } = useTranslation()
  const files = [
    ...new Set(
      variants.flatMap((v) =>
        [...v.messages, ...Object.values(v.steps ?? {}).flat()]
          .filter((m) => m.source === 'file' && m.file)
          .map((m) => m.file as string),
      ),
    ),
  ]

  return (
    // No aria-label: `t('variants')` already names the toolbar's variant select,
    // and a second element with that label makes getByLabelText ambiguous.
    <nav
      data-testid="prompt-tree"
      style={{
        width: 250,
        flex: 'none',
        borderRight: '1px solid var(--color-divider)',
        display: 'flex',
        flexDirection: 'column',
        overflow: 'auto',
        fontSize: 13,
      }}
    >
      <button
        type="button"
        aria-current={activeTab === 'meta' || undefined}
        onClick={() => onOpenMeta(false)}
        onDoubleClick={() => onOpenMeta(true)}
        style={{
          ...rowButton,
          padding: '8px 14px',
          display: 'flex',
          flexDirection: 'column',
          background: activeTab === 'meta' ? 'var(--color-surface)' : 'transparent',
        }}
      >
        <span style={{ fontFamily: codeFont, fontSize: 12 }}>agent.yaml</span>
        <span className="text-muted" style={{ fontSize: 11 }}>
          {t('promptMetaHint')}
        </span>
      </button>

      <div
        className="text-muted"
        style={{
          display: 'flex',
          alignItems: 'center',
          padding: '10px 14px 4px',
          fontSize: 11,
          letterSpacing: '.08em',
          textTransform: 'uppercase',
        }}
      >
        <span>{t('variants')}</span>
        <div style={{ flex: 1 }} />
        {!readOnly && (
          <Button
            type="button"
            text
            label="+"
            aria-label={t('newVariantDefault')}
            title={t('newVariantDefault')}
            style={{ padding: '0 4px', fontSize: 12 }}
            onClick={onAddVariant}
          />
        )}
      </div>

      {variants.map((variant) => {
        const open = variant.name === selectedVariant
        const invalid = invalidVariants.includes(variant.name)
        return (
          <div key={variant.name} style={{ display: 'flex', flexDirection: 'column' }}>
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                padding: '6px 14px',
                gap: 6,
                background:
                  open && activeTab === 'variant' ? 'var(--color-surface)' : 'transparent',
              }}
            >
              <button
                type="button"
                aria-expanded={open}
                aria-invalid={invalid || undefined}
                onClick={() => onPickVariant(variant.name)}
                style={{
                  ...rowButton,
                  fontWeight: 500,
                  padding: 0,
                  flex: 1,
                  display: 'flex',
                  alignItems: 'center',
                  gap: 6,
                  color: invalid ? 'var(--color-danger)' : 'inherit',
                }}
              >
                <span aria-hidden style={{ fontSize: 10 }}>
                  {open ? '▾' : '▸'}
                </span>
                {variant.name}
              </button>
              {variant.model && (
                <span className="text-muted" style={{ fontFamily: codeFont, fontSize: 11 }}>
                  {variant.model}
                </span>
              )}
              <Button
                type="button"
                text
                label="⚙"
                aria-label={`${t('variantSettings')}: ${variant.name}`}
                title={t('variantSettings')}
                onClick={() => onOpenVariantSettings(variant.name, false)}
                onDoubleClick={() => onOpenVariantSettings(variant.name, true)}
                style={{ padding: '0 4px', fontSize: 12 }}
              />
            </div>
            {open &&
              variant.messages.map((message, index) => {
                const current = activeTab === messageTabOf(message, index)
                return (
                  <button
                    key={index}
                    type="button"
                    aria-current={current || undefined}
                    aria-invalid={flagged.includes(index) || undefined}
                    onClick={() => onPickMessage(index, false)}
                    onDoubleClick={() => onPickMessage(index, true)}
                    style={{
                      ...rowButton,
                      fontSize: 12,
                      padding: '5px 14px 5px 34px',
                      display: 'flex',
                      gap: 6,
                      alignItems: 'center',
                      background: current ? 'var(--color-surface)' : 'transparent',
                    }}
                  >
                    <Tag
                      severity="secondary"
                      value={message.role}
                      style={{ padding: '0 5px', fontSize: 10 }}
                    />
                    <span
                      style={{
                        fontFamily: codeFont,
                        flex: 1,
                        overflow: 'hidden',
                        textOverflow: 'ellipsis',
                        whiteSpace: 'nowrap',
                      }}
                    >
                      {messageLabel(message, t('emptyMessage'))}
                    </span>
                    {flagged.includes(index) && (
                      <span aria-hidden style={{ color: 'var(--color-danger)' }}>
                        ●
                      </span>
                    )}
                  </button>
                )
              })}
            {/* A step chain: one node per step, in run order, with its messages
                below it. The steps are added, moved and removed here (ADR 0003);
                messages are added here, moved and removed in their tab. */}
            {open &&
              Object.entries(variant.steps ?? {}).map(([step, messages], position, all) => {
                const stepTab = stepSettingsTabOf(step)
                const stepCurrent = activeTab === stepTab
                const stepInvalid = invalidSteps.includes(step)
                const last = all.length === 1
                return (
                  <div
                    key={step}
                    role="group"
                    aria-label={`${t('variantStep')}: ${step}`}
                    style={{ display: 'flex', flexDirection: 'column' }}
                  >
                    <div
                      className="prompt-tree-row"
                      style={{
                        display: 'flex',
                        alignItems: 'center',
                        gap: 4,
                        padding: '4px 14px 2px 34px',
                        background: stepCurrent ? 'var(--color-surface)' : 'transparent',
                      }}
                    >
                      <button
                        type="button"
                        aria-current={stepCurrent || undefined}
                        aria-invalid={stepInvalid || undefined}
                        onClick={() => onOpenStep(step, false)}
                        onDoubleClick={() => onOpenStep(step, true)}
                        style={{
                          ...rowButton,
                          padding: 0,
                          flex: 1,
                          minWidth: 0,
                          fontSize: 12,
                          fontFamily: codeFont,
                          display: 'flex',
                          gap: 6,
                          alignItems: 'center',
                          color: stepInvalid ? 'var(--color-danger)' : 'inherit',
                        }}
                      >
                        <span className="text-muted" style={{ fontFamily: 'inherit' }}>
                          {position + 1}.
                        </span>
                        <span style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>{step}</span>
                        {variant.step_models?.[step] && (
                          <span className="text-muted" style={{ fontSize: 11 }}>
                            {variant.step_models[step]}
                          </span>
                        )}
                        {(variant.step_tools?.[step]?.length ?? 0) > 0 && (
                          <span
                            className="text-muted"
                            data-testid={`step-tools-${step}`}
                            title={variant.step_tools?.[step]?.join(', ')}
                            style={{
                              fontSize: 11,
                              display: 'inline-flex',
                              gap: 2,
                              alignItems: 'center',
                            }}
                          >
                            <svg viewBox="0 0 16 16" width="11" height="11" aria-hidden="true">
                              <path
                                d="M10.5 2a3.5 3.5 0 0 0-3.3 4.6L2.5 11.3a1.4 1.4 0 0 0 2 2l4.7-4.7A3.5 3.5 0 0 0 13.9 5l-2 2-1.9-.5-.5-1.9 2-2A3.5 3.5 0 0 0 10.5 2z"
                                fill="none"
                                stroke="currentColor"
                                strokeWidth="1.4"
                                strokeLinejoin="round"
                              />
                            </svg>
                            {variant.step_tools?.[step]?.length}
                          </span>
                        )}
                        {stepInvalid && (
                          <span aria-hidden style={{ color: 'var(--color-danger)' }}>
                            ●
                          </span>
                        )}
                      </button>
                      {!readOnly && (
                        <span className="prompt-tree-actions" style={{ display: 'flex' }}>
                          <Button
                            type="button"
                            text
                            label="↑"
                            aria-label={`${t('moveStepUp')}: ${step}`}
                            title={t('moveStepUp')}
                            disabled={position === 0}
                            onClick={() => onMoveStep(step, position - 1)}
                            style={stepAction}
                          />
                          <Button
                            type="button"
                            text
                            label="↓"
                            aria-label={`${t('moveStepDown')}: ${step}`}
                            title={t('moveStepDown')}
                            disabled={position === all.length - 1}
                            onClick={() => onMoveStep(step, position + 1)}
                            style={stepAction}
                          />
                          {/* A disabled button shows no tooltip, so its wrapper carries it. */}
                          <span title={last ? t('removeStepLast') : t('removeStep')}>
                            <Button
                              type="button"
                              text
                              severity="danger"
                              label="🗑"
                              aria-label={`${t('removeStep')}: ${step}`}
                              disabled={last}
                              onClick={() => onRemoveStep(step)}
                              style={stepAction}
                            />
                          </span>
                        </span>
                      )}
                    </div>
                    {messages.map((message, index) => {
                      const tab = stepTabOf(step, index)
                      const current = activeTab === tab
                      return (
                        <button
                          key={index}
                          type="button"
                          aria-current={current || undefined}
                          onClick={() => onPickStep(step, index, false)}
                          onDoubleClick={() => onPickStep(step, index, true)}
                          style={{
                            ...rowButton,
                            fontSize: 12,
                            padding: '5px 14px 5px 44px',
                            display: 'flex',
                            gap: 6,
                            alignItems: 'center',
                            background: current ? 'var(--color-surface)' : 'transparent',
                          }}
                        >
                          <Tag
                            severity="secondary"
                            value={message.role}
                            style={{ padding: '0 5px', fontSize: 10 }}
                          />
                          <span
                            style={{
                              fontFamily: codeFont,
                              flex: 1,
                              overflow: 'hidden',
                              textOverflow: 'ellipsis',
                              whiteSpace: 'nowrap',
                            }}
                          >
                            {messageLabel(message, t('emptyMessage'))}
                          </span>
                        </button>
                      )
                    })}
                    {!readOnly && (
                      <Button
                        type="button"
                        text
                        className="text-muted"
                        label={t('addMessageShort')}
                        aria-label={`${t('addMessageShort')} (${step})`}
                        onClick={() => onAddStepMessage(step)}
                        style={{
                          fontSize: 12,
                          padding: '4px 14px 6px 44px',
                          justifyContent: 'flex-start',
                        }}
                      />
                    )}
                  </div>
                )
              })}
            {/* A variant uses either messages or steps, never both. */}
            {open && !readOnly && Object.keys(variant.steps ?? {}).length === 0 && (
              <Button
                type="button"
                text
                className="text-muted"
                label={t('addMessageShort')}
                onClick={onAddMessage}
                style={{ fontSize: 12, padding: '4px 14px 6px 34px', justifyContent: 'flex-start' }}
              />
            )}
            {open && !readOnly && (
              <AddStep key={variant.name} variant={variant} onAdd={onAddStep} />
            )}
            {/* Not gated on readOnly: rendering is not an edit. */}
            {open && onOpenRender && (
              <button
                type="button"
                aria-current={activeTab === 'render' || undefined}
                onClick={() => onOpenRender(false)}
                onDoubleClick={() => onOpenRender(true)}
                style={{
                  ...rowButton,
                  fontSize: 12,
                  padding: '5px 14px 5px 34px',
                  display: 'flex',
                  gap: 6,
                  alignItems: 'center',
                  background: activeTab === 'render' ? 'var(--color-surface)' : 'transparent',
                }}
              >
                <span aria-hidden className="text-muted" style={{ fontSize: 10 }}>
                  ▶
                </span>
                {t('render')}
              </button>
            )}
          </div>
        )
      })}

      <div style={{ flex: 1 }} />
      <div
        data-testid="tree-files"
        className="text-muted"
        style={{ padding: '10px 14px', borderTop: '1px solid var(--color-divider)', fontSize: 11 }}
      >
        {t('promptFiles')}:{' '}
        <span style={{ fontFamily: codeFont }}>{files.length ? files.join(', ') : '—'}</span>
      </div>
    </nav>
  )
}
