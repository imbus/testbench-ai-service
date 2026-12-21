import { TEMPLATE_EXTENSION, defaultTemplateName, emptyMessage, emptyVariant } from '../api/prompts'
import type {
  MessageRole,
  MessageSource,
  PromptDocument,
  PromptMessageDoc,
  PromptVarDecl,
  PromptVariantDoc,
} from '../api/types'

export type PromptDraftAction =
  | {
      type: 'setHeader'
      field: 'name' | 'summary' | 'description' | 'default_model' | 'default_variant'
      value: string
    }
  | { type: 'addVariant'; name: string; uid: string }
  | { type: 'renameVariant'; from: string; to: string }
  | { type: 'removeVariant'; name: string }
  | { type: 'setVariantModel'; variant: string; model: string | null }
  | { type: 'addVar'; variant: string; key: string }
  | { type: 'editVar'; variant: string; key: string; decl: PromptVarDecl }
  | { type: 'removeVar'; variant: string; key: string }
  /** Adds step `name` at the end with one empty message; a single-prompt
   * variant's messages become its first step, `step_1`, before it. */
  | { type: 'addStep'; variant: string; name: string }
  | { type: 'removeStep'; variant: string; step: string }
  /** With `rewriteReferences`, the variant's messages that read `from` read
   * `to` instead -- except in template files another variant shares (`stepUsage`). */
  | { type: 'renameStep'; variant: string; from: string; to: string; rewriteReferences?: boolean }
  | { type: 'moveStep'; variant: string; step: string; to: number }
  | { type: 'setStepModel'; variant: string; step: string; model: string | null }
  /** The tools the step names; an empty list makes it a plain request again. */
  | { type: 'setStepTools'; variant: string; step: string; tools: string[] }
  /** With `step`, `index` is into that step's messages instead of the variant's own. */
  | { type: 'addMessage'; variant: string; uid: string; step?: string }
  | { type: 'removeMessage'; variant: string; index: number; step?: string }
  | { type: 'moveMessage'; variant: string; index: number; to: number; step?: string }
  | { type: 'setMessageRole'; variant: string; index: number; role: MessageRole; step?: string }
  | { type: 'setMessageContent'; variant: string; index: number; content: string; step?: string }
  | {
      type: 'setMessageSource'
      variant: string
      index: number
      source: MessageSource
      step?: string
    }
  | { type: 'setMessageFile'; variant: string; index: number; file: string; step?: string }
  | { type: 'reset'; document: PromptDocument }

function mapVariant(
  doc: PromptDocument,
  name: string,
  change: (variant: PromptVariantDoc) => PromptVariantDoc,
): PromptDocument {
  return {
    ...doc,
    variants: doc.variants.map((variant) => (variant.name === name ? change(variant) : variant)),
  }
}

/** The message list `step` names, or the variant's own messages without one. */
function listOf(
  variant: PromptVariantDoc,
  step: string | undefined,
): PromptMessageDoc[] | undefined {
  return step === undefined ? variant.messages : variant.steps?.[step]
}

/** `variant` with `change` applied to the list `step` names (see `listOf`). */
function mapList(
  variant: PromptVariantDoc,
  step: string | undefined,
  change: (messages: PromptMessageDoc[]) => PromptMessageDoc[],
): PromptVariantDoc {
  if (step === undefined) return { ...variant, messages: change(variant.messages) }
  const messages = variant.steps?.[step]
  if (!messages) return variant
  return { ...variant, steps: { ...variant.steps, [step]: change(messages) } }
}

/**
 * What a step name must look like: the name is how later steps read the step's
 * output (`steps.<name>`), so it has to be a plain identifier. The same rule as
 * the server's `PromptStep`.
 */
export const STEP_NAME = /^[a-z_][a-z0-9_]*$/

/** The variant's step names in run order. */
export function stepNamesOf(variant: PromptVariantDoc): string[] {
  return Object.keys(variant.steps ?? {})
}

/** The name a converted single prompt's messages get. */
export const FIRST_STEP = 'step_1'

/** The step names an added step must not take: the steps there are, or --
 * on a single prompt -- the `step_1` its messages are about to become. */
export function takenStepNames(variant: PromptVariantDoc): string[] {
  const names = stepNamesOf(variant)
  return names.length > 0 ? names : [FIRST_STEP]
}

/** The first `step_<n>` name that none of `taken` uses: what a new step's name field starts with. */
export function freeStepName(taken: string[]): string {
  let n = taken.length + 1
  while (taken.includes(`step_${n}`)) n++
  return `step_${n}`
}

/** `steps` rebuilt from `[name, messages]` pairs, keeping their order. */
function stepsFrom(entries: [string, PromptMessageDoc[]][]): Record<string, PromptMessageDoc[]> {
  return Object.fromEntries(entries)
}

function withoutStepModel<V>(
  models: Record<string, V> | undefined,
  step: string,
): Record<string, V> | undefined {
  if (!models || !(step in models)) return models
  const rest = { ...models }
  delete rest[step]
  return rest
}

/** Every message of a variant: its own, then each step's. */
export function allMessages(variant: PromptVariantDoc): PromptMessageDoc[] {
  return [...variant.messages, ...Object.values(variant.steps ?? {}).flat()]
}

/** Jinja's expression and statement blocks: a step is only read in there. */
const JINJA_BLOCK = /\{\{[\s\S]*?\}\}|\{%[\s\S]*?%\}/g

/** `steps.<name>` or `steps["<name>"]` / `steps['<name>']`, not part of a longer name. */
const STEP_READ = /(?<![\w.])steps\s*(?:\.\s*([A-Za-z_]\w*)|\[\s*(['"])([^'"]*)\2\s*\])/g

/**
 * The step names a template reads, as the server's `step_references` finds
 * them: `steps.<name>` and `steps["<name>"]` inside `{{ }}` and `{% %}`. Text
 * around the blocks is not read, so prose that mentions `steps.x` is not a
 * reference.
 */
export function stepReferences(content: string): Set<string> {
  const names = new Set<string>()
  for (const block of content.match(JINJA_BLOCK) ?? []) {
    for (const match of block.matchAll(STEP_READ)) names.add(match[1] ?? match[3])
  }
  return names
}

/** `content` with every read of step `from` reading step `to` instead. */
export function rewriteStepReferences(content: string, from: string, to: string): string {
  return content.replace(JINJA_BLOCK, (block) =>
    block.replace(
      STEP_READ,
      (read, attr: string | undefined, quote: string | undefined, key: string | undefined) => {
        if ((attr ?? key) !== from) return read
        return attr !== undefined
          ? `${read.slice(0, read.length - attr.length)}${to}`
          : read.replace(`${quote}${key}${quote}`, `${quote}${to}${quote}`)
      },
    ),
  )
}

/** The template files a message of another variant also points at. */
function filesSharedWithOthers(doc: PromptDocument, variantName: string): Set<string> {
  const files = new Set<string>()
  for (const variant of doc.variants) {
    if (variant.name === variantName) continue
    for (const message of allMessages(variant)) {
      if (message.source === 'file' && message.file) files.add(message.file)
    }
  }
  return files
}

/** Who reads step `step` of a variant, for the rename and remove dialogs. */
export type StepUsage = {
  /** The other steps whose messages read it, in run order. */
  readers: string[]
  /** How many of the variant's messages read it. */
  messages: number
  /** Template files that read it but that another variant shares: a rename
   * leaves them alone, since that variant may have a step of the same name. */
  sharedFiles: string[]
}

export function stepUsage(doc: PromptDocument, variantName: string, step: string): StepUsage {
  const variant = doc.variants.find((v) => v.name === variantName)
  const shared = filesSharedWithOthers(doc, variantName)
  const usage: StepUsage = { readers: [], messages: 0, sharedFiles: [] }
  for (const [name, messages] of Object.entries(variant?.steps ?? {})) {
    for (const message of messages) {
      if (!stepReferences(message.content).has(step)) continue
      usage.messages += 1
      if (name !== step && !usage.readers.includes(name)) usage.readers.push(name)
      if (message.source === 'file' && message.file && shared.has(message.file)) {
        if (!usage.sharedFiles.includes(message.file)) usage.sharedFiles.push(message.file)
      }
    }
  }
  return usage
}

/** Whether a message holds anything a removal would lose. */
export function hasContent(message: PromptMessageDoc): boolean {
  return message.content.trim() !== '' || (message.source === 'file' && !!message.file)
}

/** What makes a step chain fail on save, found before the save is tried. */
export type StepIssue =
  | { step: string; kind: 'empty' }
  | { step: string; kind: 'reference'; ref: string; reason: 'self' | 'later' | 'unknown' }

/**
 * The chain's configuration errors, as `step_reference_errors` and
 * `PromptStep` report them on save: a step without a message, and a step that
 * reads its own output, a later step's or one the variant does not have.
 */
export function stepChainIssues(variant: PromptVariantDoc): StepIssue[] {
  const names = stepNamesOf(variant)
  const issues: StepIssue[] = []
  names.forEach((step, position) => {
    const messages = variant.steps?.[step] ?? []
    if (messages.length === 0) issues.push({ step, kind: 'empty' })
    const read = new Set(messages.flatMap((m) => [...stepReferences(m.content)]))
    for (const ref of [...read].sort()) {
      if (names.slice(0, position).includes(ref)) continue
      const reason = ref === step ? 'self' : names.includes(ref) ? 'later' : 'unknown'
      issues.push({ step, kind: 'reference', ref, reason })
    }
  })
  return issues
}

/**
 * Set a message's content, propagating to every other message that shares its
 * template file.
 *
 * `build_write_set` guarantees two messages naming the same `file` start out
 * with identical content, and 409s a save otherwise. A template file has one
 * body, so editing it through any message that points at it must change every
 * message across the whole document that points at it -- not just the one at
 * `(variant, index)` -- or the draft can drift into two bodies for one file
 * and the save will 409.
 */
function setMessageContent(
  doc: PromptDocument,
  variantName: string,
  index: number,
  content: string,
  step?: string,
): PromptDocument {
  const variant = doc.variants.find((v) => v.name === variantName)
  const target = variant ? listOf(variant, step)?.[index] : undefined
  if (!target) return doc

  if (target.source !== 'file' || !target.file) {
    return mapVariant(doc, variantName, (v) =>
      mapList(v, step, (messages) => messages.map((m, i) => (i === index ? { ...m, content } : m))),
    )
  }

  // Step messages included: a step may share its template with a message.
  const file = target.file
  const sync = (messages: PromptMessageDoc[]) =>
    messages.map((m) => (m.source === 'file' && m.file === file ? { ...m, content } : m))
  return {
    ...doc,
    variants: doc.variants.map((v) => ({
      ...v,
      messages: sync(v.messages),
      ...(v.steps
        ? {
            steps: Object.fromEntries(
              Object.entries(v.steps).map(([name, messages]) => [name, sync(messages)]),
            ),
          }
        : {}),
    })),
  }
}

export function promptDraftReducer(
  state: PromptDocument,
  action: PromptDraftAction,
): PromptDocument {
  switch (action.type) {
    case 'reset':
      return action.document

    case 'setHeader':
      return { ...state, [action.field]: action.value }

    case 'addVariant': {
      const variant = emptyVariant(action.name)
      return {
        ...state,
        variants: [
          ...state.variants,
          { ...variant, messages: variant.messages.map((m) => ({ ...m, uid: action.uid })) },
        ],
      }
    }

    case 'renameVariant': {
      // Variants are found by name, so two of one name would from then on be
      // renamed together; PromptDefinition refuses both cases on save.
      if (!action.to.trim()) return state
      if (action.to !== action.from && state.variants.some((v) => v.name === action.to))
        return state
      const renamed = mapVariant(state, action.from, (v) => ({ ...v, name: action.to }))
      // A rename that left default_variant behind would fail validation on save.
      return state.default_variant === action.from
        ? { ...renamed, default_variant: action.to }
        : renamed
    }

    case 'removeVariant': {
      // PromptDefinition requires at least one variant.
      if (state.variants.length <= 1) return state
      const variants = state.variants.filter((v) => v.name !== action.name)
      const defaultGone = state.default_variant === action.name
      return {
        ...state,
        variants,
        default_variant: defaultGone ? variants[0].name : state.default_variant,
      }
    }

    case 'setVariantModel':
      return mapVariant(state, action.variant, (v) => ({ ...v, model: action.model }))

    case 'addVar':
      return mapVariant(state, action.variant, (v) => ({
        ...v,
        vars: {
          ...v.vars,
          [action.key]: {
            name: action.key,
            description: null,
            value_type: 'string',
            choices: null,
            default_value: null,
            required: false,
          },
        },
      }))

    case 'editVar':
      return mapVariant(state, action.variant, (v) => ({
        ...v,
        vars: {
          ...v.vars,
          // PromptVariableDefinition.validate_choices enforces both edges: `choices`
          // is refused on any non-enum type, and required (non-empty) on `enum`. The
          // reducer clears them on the non-enum side; on the enum side it normalises
          // null/absent to an empty-but-present array so the form has something to
          // render and the "enum needs choices" validation (VarDeclTable) can surface.
          [action.key]:
            action.decl.value_type === 'enum'
              ? { ...action.decl, choices: action.decl.choices ?? [] }
              : { ...action.decl, choices: null },
        },
      }))

    case 'removeVar':
      return mapVariant(state, action.variant, (v) => {
        const vars = { ...v.vars }
        delete vars[action.key]
        return { ...v, vars }
      })

    case 'addStep':
      return mapVariant(state, action.variant, (v) => {
        // Steps are found by name, so the new one must be valid and free.
        if (!STEP_NAME.test(action.name) || takenStepNames(v).includes(action.name)) return v
        if (stepNamesOf(v).length > 0) {
          return { ...v, steps: { ...v.steps, [action.name]: [emptyMessage()] } }
        }
        // A variant has either messages or steps: its messages become the first step.
        return {
          ...v,
          messages: [],
          steps: stepsFrom([
            // Step messages are named by position (`stepTabOf`), so they carry no uid.
            [FIRST_STEP, v.messages.map(({ uid: _uid, ...message }) => message)],
            [action.name, [emptyMessage()]],
          ]),
        }
      })

    case 'removeStep':
      return mapVariant(state, action.variant, (v) => {
        const names = stepNamesOf(v)
        // A chain keeps at least one step, or the variant would have no prompt.
        if (names.length <= 1 || !names.includes(action.step)) return v
        return {
          ...v,
          steps: stepsFrom(Object.entries(v.steps ?? {}).filter(([name]) => name !== action.step)),
          step_models: withoutStepModel(v.step_models, action.step),
          step_tools: withoutStepModel(v.step_tools, action.step),
        }
      })

    case 'renameStep': {
      const variant = state.variants.find((v) => v.name === action.variant)
      if (!variant) return state
      const names = stepNamesOf(variant)
      // Steps are found by name, so the new one must be valid and free.
      if (!names.includes(action.from) || action.from === action.to) return state
      if (!STEP_NAME.test(action.to) || names.includes(action.to)) return state
      const shared = action.rewriteReferences ? filesSharedWithOthers(state, action.variant) : null
      const rewrite = (message: PromptMessageDoc): PromptMessageDoc =>
        shared && !(message.source === 'file' && message.file && shared.has(message.file))
          ? { ...message, content: rewriteStepReferences(message.content, action.from, action.to) }
          : message
      const model = variant.step_models?.[action.from]
      const tools = variant.step_tools?.[action.from]
      return mapVariant(state, action.variant, (v) => ({
        ...v,
        steps: stepsFrom(
          Object.entries(v.steps ?? {}).map(([name, messages]) => [
            name === action.from ? action.to : name,
            messages.map(rewrite),
          ]),
        ),
        step_models:
          model === undefined
            ? v.step_models
            : { ...withoutStepModel(v.step_models, action.from), [action.to]: model },
        step_tools:
          tools === undefined
            ? v.step_tools
            : { ...withoutStepModel(v.step_tools, action.from), [action.to]: tools },
      }))
    }

    case 'moveStep':
      return mapVariant(state, action.variant, (v) => {
        const entries = Object.entries(v.steps ?? {})
        const index = entries.findIndex(([name]) => name === action.step)
        if (index < 0 || action.to < 0 || action.to >= entries.length) return v
        const [moved] = entries.splice(index, 1)
        entries.splice(action.to, 0, moved)
        return { ...v, steps: stepsFrom(entries) }
      })

    case 'setStepModel':
      return mapVariant(state, action.variant, (v) => {
        if (!v.steps?.[action.step]) return v
        return {
          ...v,
          step_models: action.model
            ? { ...v.step_models, [action.step]: action.model }
            : withoutStepModel(v.step_models, action.step),
        }
      })

    case 'setStepTools':
      return mapVariant(state, action.variant, (v) => {
        if (!v.steps?.[action.step]) return v
        const tools = [...new Set(action.tools)]
        return {
          ...v,
          step_tools: tools.length
            ? { ...v.step_tools, [action.step]: tools }
            : withoutStepModel(v.step_tools, action.step),
        }
      })

    case 'addMessage':
      return mapVariant(state, action.variant, (v) =>
        action.step === undefined
          ? { ...v, messages: [...v.messages, { ...emptyMessage(), uid: action.uid }] }
          : mapList(v, action.step, (messages) => [...messages, emptyMessage()]),
      )

    case 'removeMessage':
      return mapVariant(state, action.variant, (v) =>
        mapList(v, action.step, (messages) =>
          // PromptVariant and PromptStep each require at least one message.
          messages.length <= 1 ? messages : messages.filter((_, i) => i !== action.index),
        ),
      )

    case 'moveMessage':
      return mapVariant(state, action.variant, (v) =>
        mapList(v, action.step, (list) => {
          // Both ends must be bounds-checked: an out-of-range `index` makes
          // `splice(index, 1)` remove nothing, so `moved` is `undefined` and gets
          // inserted -- corrupting the array with an undefined message.
          if (action.index < 0 || action.index >= list.length) return list
          if (action.to < 0 || action.to >= list.length) return list
          const messages = [...list]
          const [moved] = messages.splice(action.index, 1)
          messages.splice(action.to, 0, moved)
          return messages
        }),
      )

    case 'setMessageRole':
      return mapVariant(state, action.variant, (v) =>
        mapList(v, action.step, (messages) =>
          messages.map((m, i) => (i === action.index ? { ...m, role: action.role } : m)),
        ),
      )

    case 'setMessageContent':
      return setMessageContent(state, action.variant, action.index, action.content, action.step)

    case 'setMessageSource':
      return mapVariant(state, action.variant, (v) => {
        const current = listOf(v, action.step)?.[action.index]
        if (!current || current.source === action.source) return v
        const replace = (next: PromptMessageDoc) =>
          mapList(v, action.step, (messages) =>
            messages.map((m, i) => (i === action.index ? next : m)),
          )
        // The body survives the switch in both directions: it is the same text,
        // and losing it would make the toggle destructive.
        if (action.source !== 'file') {
          return replace({ ...current, source: 'inline', file: null, readable: true })
        }

        // Moving to file: deduplicate the generated filename.
        // Collect every filename already used across all variants, steps included.
        const usedFiles = new Set<string>()
        for (const variant of state.variants) {
          for (const msg of allMessages(variant)) {
            if (msg.source === 'file' && msg.file) usedFiles.add(msg.file)
          }
        }

        // Generate a unique filename, suffixing if necessary.
        const owner = action.step === undefined ? v.name : `${v.name}_${action.step}`
        let filename = defaultTemplateName(owner, current.role)
        if (usedFiles.has(filename)) {
          const extensionPattern = new RegExp(`\\${TEMPLATE_EXTENSION}$`)
          const baseName = filename.replace(extensionPattern, '')
          let suffix = 2
          while (usedFiles.has(`${baseName}_${suffix}${TEMPLATE_EXTENSION}`)) {
            suffix++
          }
          filename = `${baseName}_${suffix}${TEMPLATE_EXTENSION}`
        }

        return replace({
          ...current,
          source: 'file',
          file: filename,
          // A file the draft is about to create is readable by construction.
          readable: true,
        })
      })

    case 'setMessageFile':
      // Deliberately permissive: this backs a controlled text input. A no-op on
      // collision would freeze the field mid-typing the moment a prefix matched,
      // which is worse than the problem. The operator typing a name that another
      // message already uses is a deliberate act, and the server's own message is
      // clear and actionable: "A file has one body: point one of them at a
      // different file, or make the two bodies identical". The plan endpoint
      // surfaces that refusal in the confirm dialog before anything is written.
      return mapVariant(state, action.variant, (v) =>
        mapList(v, action.step, (messages) =>
          messages.map((m, i) =>
            i === action.index && m.source === 'file' ? { ...m, file: action.file } : m,
          ),
        ),
      )

    default:
      return state
  }
}

/** A message as the YAML holds it: an inline body lives there, a file body does not. */
function yamlMessage(m: PromptMessageDoc) {
  return {
    role: m.role,
    source: m.source,
    file: m.file,
    text: m.source === 'inline' ? m.content : null,
  }
}

/** Everything except the file-backed message bodies -- i.e. what the YAML holds. */
function yamlShape(doc: PromptDocument): string {
  return JSON.stringify({
    name: doc.name,
    summary: doc.summary,
    description: doc.description,
    default_model: doc.default_model,
    default_variant: doc.default_variant,
    variants: doc.variants.map((v) => ({
      name: v.name,
      description: v.description,
      model: v.model,
      vars: v.vars,
      messages: v.messages.map(yamlMessage),
      steps: Object.entries(v.steps ?? {}).map(([step, messages]) => [
        step,
        v.step_models?.[step] ?? null,
        v.step_tools?.[step] ?? [],
        messages.map(yamlMessage),
      ]),
    })),
  })
}

export function isDirty(original: PromptDocument, draft: PromptDocument): boolean {
  return changedFiles(original, draft).length > 0
}

/**
 * Which files a save would write, as the confirm dialog lists them.
 *
 * The YAML is named when anything outside a file-backed body changed; each
 * template is named only when its own body did.
 */
export function changedFiles(original: PromptDocument, draft: PromptDocument): string[] {
  const files: string[] = []
  if (yamlShape(original) !== yamlShape(draft)) files.push(draft.file)

  const before = new Map<string, string>()
  for (const variant of original.variants) {
    for (const message of allMessages(variant)) {
      if (message.source === 'file' && message.file) before.set(message.file, message.content)
    }
  }
  for (const variant of draft.variants) {
    for (const message of allMessages(variant)) {
      if (message.source !== 'file' || !message.file) continue
      if (before.get(message.file) !== message.content && !files.includes(message.file)) {
        files.push(message.file)
      }
    }
  }
  return files
}

let uidCounter = 0

/** A fresh client-only message identity. Callers pass it INTO actions, so the reducer stays pure. */
export function newMessageUid(): string {
  uidCounter += 1
  return `m${uidCounter}`
}

/**
 * Gives every message a client-only `uid` for the editor tabs.
 *
 * `previous` is the draft being replaced on the SAME route -- the reload after
 * a save. The saved document equals that draft position for position, so its
 * uids are adopted by (variant name, index) and open tabs survive the save.
 */
export function withMessageUids(
  doc: PromptDocument,
  previous?: PromptDocument | null,
): PromptDocument {
  return {
    ...doc,
    variants: doc.variants.map((variant) => {
      const before = previous?.variants.find((v) => v.name === variant.name)?.messages ?? []
      return {
        ...variant,
        messages: (variant.messages ?? []).map((message, index) => ({
          ...message,
          uid: before[index]?.uid ?? newMessageUid(),
        })),
      }
    }),
  }
}

/** The variants as the server takes them: without the client-only `uid`. */
export function withoutMessageUids(variants: PromptVariantDoc[]): PromptVariantDoc[] {
  return variants.map((variant) => ({
    ...variant,
    messages: variant.messages.map(({ role, source, file, content, readable }) => ({
      role,
      source,
      file,
      content,
      readable,
    })),
  }))
}

function sameMessage(a: PromptMessageDoc, b: PromptMessageDoc): boolean {
  return a.role === b.role && a.source === b.source && a.file === b.file && a.content === b.content
}

/** Whether the message differs from the loaded message with the same uid; a new message is dirty. */
export function isMessageDirty(original: PromptDocument, message: PromptMessageDoc): boolean {
  for (const variant of original.variants) {
    const before = variant.messages.find((m) => m.uid === message.uid)
    if (before) return !sameMessage(before, message)
  }
  return true
}

/** Whether message `index` of step `step` differs from the loaded one. A step
 * message is named by its step and position -- matched within the variant of
 * the same name -- so one in a renamed step or at a new position reads as changed. */
export function isStepMessageDirty(
  original: PromptDocument,
  variant: string,
  step: string,
  index: number,
  message: PromptMessageDoc,
): boolean {
  const before = original.variants.find((v) => v.name === variant)?.steps?.[step]?.[index]
  return !before || !sameMessage(before, message)
}

/** Whether agent.yaml's own header fields changed. */
export function isMetaDirty(original: PromptDocument, draft: PromptDocument): boolean {
  return (['name', 'summary', 'description', 'default_model', 'default_variant'] as const).some(
    (field) => original[field] !== draft[field],
  )
}

/** Whether the variant's settings changed. Matched by name, so a renamed variant is dirty. */
export function isVariantDirty(original: PromptDocument, variant: PromptVariantDoc): boolean {
  const before = original.variants.find((v) => v.name === variant.name)
  if (!before) return true
  return (
    before.model !== variant.model ||
    before.description !== variant.description ||
    JSON.stringify(before.vars) !== JSON.stringify(variant.vars) ||
    JSON.stringify(stepNamesOf(before)) !== JSON.stringify(stepNamesOf(variant)) ||
    JSON.stringify(before.step_models ?? {}) !== JSON.stringify(variant.step_models ?? {}) ||
    JSON.stringify(before.step_tools ?? {}) !== JSON.stringify(variant.step_tools ?? {})
  )
}
