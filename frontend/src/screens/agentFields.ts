/**
 * Field specs for the Agents and Projects screens (design §5.4).
 *
 * These are **functions**, unlike `SERVICE_TABS` / `LLM_FIELDS` /
 * `LOGGING_FIELDS`, because the path a control writes to depends on scope: the
 * same "enabled" switch addresses `agents.<key>.enabled` globally and
 * `projects."<name>".agents.<key>.enabled` inside a project, and a project's
 * `variant` choices depend on its *agent definition*, which only the metadata
 * endpoint knows.
 *
 * Every path goes through the tokenizer's `joinPath`, so a project called
 * `Release 2.0` is quoted and a project called `My Project` is not — a
 * hand-built path for the first would address nothing, silently.
 */
import { agentPath, projectAgentPath, projectPath, type Scope } from '../api/agents'
import { joinPath } from '../api/paths'
import type { AgentArgField } from '../api/types'
import type { FieldSpec } from './fields'

/** The languages a project may pin, as the Service form offers them. */
export const LANGUAGES = ['de', 'en']

function scopedPath(scope: Scope, agentKey: string, setting: string): string {
  return scope.kind === 'global'
    ? agentPath(agentKey, setting)
    : projectAgentPath(scope.project, agentKey, setting)
}

/**
 * The editable settings of one agent, in the given scope (ADR 0004).
 *
 * Globally that is `enabled` and `agent_file`; a project may also choose a
 * `variant` of the agent definition, and its `agent_file` names its fork.
 * There is no global variant: the agent definition's `default_variant` is the
 * default.
 *
 * `variants` and `configuredVariant` come from the prompt metadata and the
 * current draft respectively. When metadata is unavailable — an agent file
 * that moved gives a clean 404 — the variant stays a free-text input rather
 * than disappearing: the operator has to be able to fix the very path that
 * caused the 404.
 */
export function AGENT_FIELDS(
  scope: Scope,
  agentKey: string,
  variants?: string[],
  configuredVariant?: string,
): FieldSpec[] {
  const enabled: FieldSpec = {
    key: scopedPath(scope, agentKey, 'enabled'),
    setting: 'enabled',
    type: 'bool',
    hint: 'Whether this agent registers its endpoint and runs',
  }
  const agentFile: FieldSpec = {
    key: scopedPath(scope, agentKey, 'agent_file'),
    setting: 'agent_file',
    type: 'text',
    hint:
      scope.kind === 'global'
        ? 'Agent definition (agent.yaml), relative to prompts_dir/<language>/'
        : 'This project’s fork of the agent definition (agent.yaml), relative to prompts_dir/<language>/',
  }
  if (scope.kind === 'global') return [enabled, agentFile]
  return [enabled, variantField(scope, agentKey, variants, configuredVariant), agentFile]
}

function variantField(
  scope: Scope,
  agentKey: string,
  variants: string[] | undefined,
  configuredVariant: string | undefined,
): FieldSpec {
  const key = scopedPath(scope, agentKey, 'variant')
  const hint =
    "Which variant of the agent definition this project uses. Empty uses the definition's default_variant."
  if (!variants) return { key, setting: 'variant', type: 'text', hint }

  // A configured variant the agent definition no longer declares is still
  // offered, so the select does not silently rewrite it to the first option
  // the moment the screen renders. It leads, because it is the value in force.
  const options =
    configuredVariant && !variants.includes(configuredVariant)
      ? [configuredVariant, ...variants]
      : variants
  return { key, setting: 'variant', type: 'select', options, allowEmpty: true, hint }
}

/**
 * A project's own settings, other than its agent overrides.
 *
 * Language only (design D8). A project's `llm_config` is rendered read-only by
 * the Projects screen instead: the model supports it, the source design's
 * screen does not offer it, and phase 3 follows the source design.
 */
export function PROJECT_FIELDS(project: string): FieldSpec[] {
  return [
    {
      key: projectPath(project, 'language'),
      type: 'select',
      options: LANGUAGES,
      hint: 'Language used to resolve this project’s prompt files',
    },
  ]
}

/**
 * Address one key of an agent's `args` table in *scope*.
 *
 * `name` is the key as `GET /agents/args` reports it, dotted for a key of a
 * nested table (`embedding.provider`). Arg names are Python identifiers, so
 * splitting on the dot never tears a name apart.
 */
export function argPath(scope: Scope, agentKey: string, name: string): string {
  const prefix =
    scope.kind === 'global' ? ['agents', agentKey] : ['projects', scope.project, 'agents', agentKey]
  return joinPath([...prefix, 'args', ...name.split('.')])
}

/** Which control an `args` key gets. `other` has none and is shown read-only. */
const ARG_TYPES: Record<Exclude<AgentArgField['type'], 'other'>, FieldSpec['type']> = {
  string: 'text',
  integer: 'number',
  number: 'number',
  boolean: 'bool',
  enum: 'select',
  list: 'list',
}

/**
 * One `args` key, as the control its `ARGS_CLASS` type calls for.
 *
 * A select may be emptied wherever an empty value has a meaning: always in a
 * project (back to inheriting) and globally unless the key is required.
 */
export function argField(scope: Scope, agentKey: string, field: AgentArgField): FieldSpec {
  const required = scope.kind === 'global' && field.required
  const hint = [field.description, required ? 'Required' : null]
    .filter((part): part is string => !!part)
    .join(' · ')
  const type: FieldSpec['type'] = field.secret
    ? 'secret'
    : field.type === 'other'
      ? 'text'
      : ARG_TYPES[field.type]
  return {
    key: argPath(scope, agentKey, field.name),
    type,
    label: field.name,
    hint,
    options: field.type === 'enum' ? (field.choices ?? []) : undefined,
    allowEmpty: field.type === 'enum' ? scope.kind === 'project' || !field.required : undefined,
  }
}
