/**
 * The inherit/override model behind the Agents and Projects screens.
 *
 * `config.toml` holds a global `[agents.<key>]` table plus, per project, a
 * *sparse* `[projects."<name>".agents.<key>]` override. Three states matter and
 * must stay distinguishable everywhere:
 *
 * - **inherit** — the project says nothing, and the global value applies;
 * - **override** — the project says something, and it wins;
 * - **remove** — a queued `null` edit, which the server reads as "delete the
 *   key", i.e. "go back to inheriting".
 *
 * A project that says nothing is not a project that says `false`. Collapsing
 * the two would make "this project has an opinion" unrepresentable, and the
 * operator could never take an override back off.
 *
 * Every path is built with `joinPath`, never by string concatenation: project
 * blocks are keyed by the raw TestBench project name, which may contain dots
 * (`Release 2.0`) or quotes. A hand-built path for such a name addresses
 * nothing the server recognises — silently.
 */
import { joinPath } from './paths'

/** One agent's settings, as `config.toml` spells them. */
export interface AgentSettings {
  enabled?: unknown
  endpoint_path?: unknown
  class_path?: unknown
  prompt?: Record<string, unknown>
  /** The agent variables of its `ARGS_CLASS`; a project's merge key by key. */
  args?: Record<string, unknown>
}

/** Which agent, in which scope, a screen is currently editing. */
export type Scope = { kind: 'global' } | { kind: 'project'; project: string }

function table(node: unknown): Record<string, unknown> | undefined {
  // `disk` is unvalidated TOML, so every level can be the wrong type. An
  // unexpected shape costs the operator a row, never a crashed render on a
  // config they could still fix from the Raw screen.
  return node !== null && typeof node === 'object' && !Array.isArray(node)
    ? (node as Record<string, unknown>)
    : undefined
}

/** Address a setting on the global `[agents.<key>]` table. */
export function agentPath(agentKey: string, setting?: string): string {
  const tail = setting ? setting.split('.') : []
  return joinPath(['agents', agentKey, ...tail])
}

/** Address a project's table, or a setting on it. */
export function projectPath(project: string, setting?: string): string {
  const tail = setting ? setting.split('.') : []
  return joinPath(['projects', project, ...tail])
}

/** Address a setting on a project's override of one agent. */
export function projectAgentPath(project: string, agentKey: string, setting?: string): string {
  const tail = setting ? setting.split('.') : []
  return joinPath(['projects', project, 'agents', agentKey, ...tail])
}

/** Address a setting for whichever scope is in play. */
export function scopedAgentPath(scope: Scope, agentKey: string, setting?: string): string {
  return scope.kind === 'global'
    ? agentPath(agentKey, setting)
    : projectAgentPath(scope.project, agentKey, setting)
}

function deepMerge(
  base: Record<string, unknown>,
  override: Record<string, unknown>,
): Record<string, unknown> {
  const merged: Record<string, unknown> = { ...base }
  for (const [key, value] of Object.entries(override)) {
    // `running` is a pydantic dump, so every unset optional field is present
    // as an explicit null -- a project that overrides only `enabled` still
    // carries `prompt: null`. That is "no opinion", not "erase the global
    // prompt", and the server's own merge (model_dump(exclude_unset=True))
    // never sees those keys at all.
    if (value === null) continue
    const existing = table(merged[key])
    const incoming = table(value)
    merged[key] = existing && incoming ? deepMerge(existing, incoming) : value
  }
  return merged
}

/** The project's own override table for one agent, if it has one. */
function projectOverride(
  config: Record<string, unknown>,
  agentKey: string,
  project: string,
): Record<string, unknown> | undefined {
  return table(table(table(table(config.projects)?.[project])?.agents)?.[agentKey])
}

/** The `vars` table a scope declares itself, as opposed to inherits. */
function declaredVars(
  agent: Record<string, unknown> | undefined,
): Record<string, unknown> | undefined {
  return table(table(agent?.prompt)?.vars)
}

/**
 * One agent's settings as they apply in *project*, or globally when `null`.
 *
 * Mirrors the server's merge exactly: the project override is deep-merged onto
 * the global table, so `[projects.X.agents.y.prompt] variant = "..."` changes
 * the variant and keeps the prompt's `file`. Anything the project does not
 * mention is inherited, which is what makes "inherit" the default state of
 * every control on these screens.
 */
export function effectiveAgent(
  config: Record<string, unknown>,
  agentKey: string,
  project: string | null,
): AgentSettings {
  const global = table(table(config.agents)?.[agentKey]) ?? {}
  if (project === null) return global as AgentSettings

  const override = projectOverride(config, agentKey, project)
  if (!override) return global as AgentSettings

  const merged = deepMerge(global, override)
  // `vars` is one field to the runtime, not a table it recurses into:
  // `merge_prompt_configs` replaces the whole map when the project declares
  // one. Merging per key here would show the operator inherited variables the
  // agent will never receive.
  const ownVars = declaredVars(override)
  if (ownVars) merged.prompt = { ...(table(merged.prompt) ?? {}), vars: ownVars }
  return merged as AgentSettings
}

/**
 * The prompt variables *project* inherits from the global agent — none once it
 * declares a `vars` table of its own, since the runtime replaces the map
 * rather than merging it. Globally there is nothing to inherit from but the
 * prompt YAML's own defaults, which this does not know about.
 */
export function inheritedVars(
  config: Record<string, unknown>,
  agentKey: string,
  project: string | null,
): Record<string, unknown> {
  if (project === null) return {}
  if (declaredVars(projectOverride(config, agentKey, project))) return {}
  return declaredVars(table(table(config.agents)?.[agentKey])) ?? {}
}

/**
 * The names of the projects that override *agentKey*, in config order.
 *
 * An empty override table counts: `[projects.Alpha.agents.x]` with nothing
 * under it is still a block the operator wrote, and hiding it would make the
 * Agents list disagree with the file.
 */
export function overridingProjects(config: Record<string, unknown>, agentKey: string): string[] {
  const projects = table(config.projects)
  if (!projects) return []
  return Object.keys(projects).filter(
    (name) => table(table(table(projects[name])?.agents)?.[agentKey]) !== undefined,
  )
}

/** Every agent key the config declares, in config order. */
export function agentKeys(config: Record<string, unknown>): string[] {
  return Object.keys(table(config.agents) ?? {})
}

/** Every project name the config declares a block for, in config order. */
export function configuredProjects(config: Record<string, unknown>): string[] {
  return Object.keys(table(config.projects) ?? {})
}

/** Address a setting on a project's own `[projects.<name>.llm_config]` table. */
export function projectLlmPath(project: string, setting?: string): string {
  const tail = setting ? setting.split('.') : []
  return joinPath(['projects', project, 'llm_config', ...tail])
}

/** Address an LLM setting for whichever scope is in play. */
export function scopedLlmPath(scope: Scope, setting?: string): string {
  const tail = setting ? setting.split('.') : []
  return scope.kind === 'global'
    ? joinPath(['llm_config', ...tail])
    : projectLlmPath(scope.project, setting)
}

/**
 * The names of the projects that override `llm_config`, in config order.
 *
 * An empty table counts, for the same reason it does in `overridingProjects`:
 * `[projects.Alpha.llm_config]` with nothing under it is still a block the
 * operator wrote, and hiding it would make the scope strip disagree with the
 * file.
 */
export function llmOverridingProjects(config: Record<string, unknown>): string[] {
  const projects = table(config.projects)
  if (!projects) return []
  return Object.keys(projects).filter(
    (name) => table(table(projects[name])?.llm_config) !== undefined,
  )
}

/** Address one agent's entry in a scope's `llm_config.agent_models`. */
export function agentModelPath(scope: Scope, agentKey: string): string {
  const head = scope.kind === 'global' ? [] : ['projects', scope.project]
  return joinPath([...head, 'llm_config', 'agent_models', agentKey])
}

function modelName(value: unknown): string | undefined {
  return typeof value === 'string' && value !== '' ? value : undefined
}

/**
 * The model one agent runs on in *scope*, mirroring the server's
 * `get_llm_config(agent_key=...)`: an `agent_models` entry at any level beats
 * `llm_config.model` at any level, and the prompt's own model comes last.
 *
 * `read` looks a path up -- through the draft, so a pending pick shows before
 * it is applied. `own` is what the scope itself states; `inherited` is what
 * would apply without it, and `source` where that inherited model is set.
 */
export function effectiveAgentModel(
  read: (path: string) => unknown,
  scope: Scope,
  agentKey: string,
  promptModel: string | undefined,
): {
  own: string | undefined
  inherited: string | undefined
  source: InheritedModelSource | undefined
} {
  const global: Scope = { kind: 'global' }
  const candidates: [InheritedModelSource, unknown][] =
    scope.kind === 'global'
      ? [['llmModel', read(joinPath(['llm_config', 'model']))]]
      : [
          ['globalAgent', read(agentModelPath(global, agentKey))],
          ['projectModel', read(projectLlmPath(scope.project, 'model'))],
          ['llmModel', read(joinPath(['llm_config', 'model']))],
        ]
  if (promptModel) candidates.push(['prompt', promptModel])
  const found = candidates.find(([, value]) => modelName(value) !== undefined)
  return {
    own: modelName(read(agentModelPath(scope, agentKey))),
    inherited: found ? modelName(found[1]) : undefined,
    source: found?.[0],
  }
}

/**
 * Where an agent's inherited model is set: the global `agent_models` entry,
 * the project's `llm_config.model`, the global `llm_config.model`, or the
 * prompt variant.
 */
export type InheritedModelSource = 'globalAgent' | 'projectModel' | 'llmModel' | 'prompt'
