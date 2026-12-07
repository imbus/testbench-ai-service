export interface SessionInfo {
  username: string
  roles: string[]
  is_admin: boolean
  tb_server_url: string
  has_user_key: boolean
}

export interface ServiceStatus {
  version: string
  host: string
  port: number
  debug: boolean
  uptime_seconds: number
  language: string
  /** When this run of the service started; a restart changes it. */
  started_at: string
  /** Whether the console can restart the service in its process. */
  can_restart: boolean
}

/** Where the service will listen once the restart it accepted is done. */
export interface RestartResponse {
  host: string
  port: number
  tls: boolean
  in_flight_tasks: number
}

export interface TestBenchStatus {
  url: string
  reachable: boolean
  detail: string | null
}

export interface ApiKeyStatus {
  name: string
  present: boolean
}

export interface AgentSummary {
  total: number
  enabled: number
  project_overrides: number
  projects: number
}

export interface ModelUsageEntry {
  provider: string
  model: string
  calls: number
  input_tokens: number
  output_tokens: number
  /** Part of `output_tokens`, not on top of it. */
  reasoning_tokens: number
  last_used: string
}

/** Token totals per model since the usage file was created. */
export interface UsageSummary {
  /** `false` when the usage file could not be read -- `models` is then empty for that reason. */
  available: boolean
  models: ModelUsageEntry[]
}

export interface StatusResponse {
  service: ServiceStatus
  testbench: TestBenchStatus
  api_keys: ApiKeyStatus[]
  agents: AgentSummary
  in_flight_tasks: number
  restart_required: string[]
  token_usage: UsageSummary
}

export type ActivityScope = 'mine' | 'service' | 'all'

export interface ActivityEntry {
  timestamp: string
  level: string
  source: string
  message: string
  scope: 'user' | 'service'
  agent: string | null
  project_key: string | null
  run_id: string | null
  exc: string | null
}

export interface ConfigResponse {
  running: Record<string, unknown>
  disk: Record<string, unknown>
  config_path: string
}

export interface ConfigIssue {
  path: string
  message: string
  toml_section: string
}

export interface FileDiff {
  path: string
  diff: string
  added: number
  removed: number
}

export interface PreviewResponse {
  valid: boolean
  issues: ConfigIssue[]
  diffs: FileDiff[]
  restart_required: string[]
  in_flight_tasks: number
  toml: string
  /** The edits change `tb_server_url`: applying them needs an Administrator
   * login at the new server. */
  server_login_required?: boolean
  /** The server that login is made at, when `server_login_required`. */
  new_tb_server_url?: string | null
}

/** Credentials for the TestBench server a config change points the service at. */
export interface ServerLogin {
  username: string
  password: string
}

export interface ApplyResponse {
  written: string[]
  backup: string | null
  restart_required: string[]
  reloaded: boolean
  in_flight_tasks: number
  reload_detail: string | null
  /** The caller's new session after a server change, or null/absent. */
  session?: SessionInfo | null
}

/** One TestBench project, named the way a `[projects."<name>"]` block keys it. */
export interface ProjectRef {
  name: string
  key: string
}

export interface ProjectsResponse {
  projects: ProjectRef[]
  fetched_at: string | null
  /**
   * `'unavailable'` means the server could not ask TestBench — either the
   * login-time fetch failed or none has happened. An empty list is then an
   * absence of information, not an answer, which is what unlocks the Projects
   * screen's free-text "add project by name" field.
   */
  source: 'testbench' | 'unavailable'
  error: string | null
}

/** Declared type of one prompt variable, straight from the prompt YAML. */
export type PromptVarType = 'string' | 'text' | 'boolean' | 'number' | 'enum'

export interface PromptVarDefinition {
  name: string
  description: string | null
  value_type: PromptVarType
  choices: string[] | null
  default_value: unknown
  required: boolean
}

export interface PromptVariantMeta {
  name: string
  description: string | null
  /** As the variant declares it. `null` means "fall back to default_model". */
  model: string | null
  vars: Record<string, PromptVarDefinition>
}

/**
 * Read-only prompt metadata. Carries no message bodies — the variant list and
 * the variable declarations are all the agent form needs.
 */
export interface PromptMeta {
  name: string
  summary: string | null
  description: string | null
  /** From the agent definition; read-only in the console (ADR 0004). */
  endpoint_path?: string | null
  class_path?: string | null
  default_model: string
  default_variant: string
  variants: PromptVariantMeta[]
}

/** One config key pointing at a prompt file. Localized by the caller. */
export type PromptUsage = { agent: string; project: string | null }

export type PromptTreeEntry = {
  agent: string
  file: string
  name: string | null
  variants: string[]
  ok: boolean
  error: string | null
  used_by: PromptUsage[]
}
export type PromptTreeLanguage = { lang: string; prompts: PromptTreeEntry[] }
export type PromptTreeResponse = { languages: PromptTreeLanguage[] }

export type MessageRole = 'system' | 'user' | 'assistant'
export type MessageSource = 'inline' | 'file'
export type PromptMessageDoc = {
  role: MessageRole
  source: MessageSource
  file: string | null
  content: string
  readable: boolean
  /** Client-only identity for editor tabs; assigned on load, stripped before saving. */
  uid?: string
}

export type VarValueType = 'string' | 'text' | 'boolean' | 'number' | 'enum'
export type PromptVarDecl = {
  name: string
  description: string | null
  value_type: VarValueType
  choices: string[] | null
  default_value: unknown
  required: boolean
}

export type PromptVariantDoc = {
  name: string
  description: string | null
  model: string | null
  vars: Record<string, PromptVarDecl>
  messages: PromptMessageDoc[]
  /**
   * The variant's step chain: step name to the step's messages, in run order.
   * A step name is an identifier (never integer-like), so the key order of
   * this object is the order the steps run in. Empty for a single prompt.
   */
  steps?: Record<string, PromptMessageDoc[]>
  /** The model a step names for itself, by step name; a step absent here uses the variant's. */
  step_models?: Record<string, string>
}

export type PromptDocument = {
  lang: string
  agent: string
  file: string
  name: string
  summary: string | null
  description: string | null
  /**
   * From the agent definition, read-only: changing either needs code and a
   * restart, and a save keeps the file's values (ADR 0004). Never sent back.
   */
  endpoint_path?: string | null
  class_path?: string | null
  default_model: string
  default_variant: string
  variants: PromptVariantDoc[]
  agent_context_skeleton: Record<string, unknown>
  /** Typed sample of every agent.* field the agent provides (`"<str>"` leaves). */
  agent_context_sample?: Record<string, unknown>
}

export type LintError = { line: number; column: number; message: string }
export type LintResponse = { ok: boolean; errors: LintError[] }
export type RenderedMessage = { role: string; content: string; error: string | null }
export type RenderResponse = { messages: RenderedMessage[] }
export type PromptSaveResponse = {
  written: string[]
  created: string[]
  deleted: string[]
  deletions_skipped: string | null
  backups: string[]
}

export type PromptPlanResponse = {
  created: string[]
  updated: string[]
  deleted: string[]
  deletions_skipped: string | null
}

export type PromptForkResponse = {
  lang: string
  agent: string
  file: string
  created: string[]
  config_backup: string | null
  reloaded: boolean
  reload_detail: string | null
}

export type RoutingFamily = 'chat' | 'reasoning' | 'adaptive' | 'budget' | 'fallback'

export interface CatalogueModel {
  id: string
  routing: RoutingFamily
  /** `builtin` comes from a client's routing set; only `config` is removable. */
  source: 'builtin' | 'config'
}

export interface CatalogueProvider {
  provider: string
  /** Whether a credential exists. Presence only — never a value. */
  key_present: boolean
  models: CatalogueModel[]
}

export interface ModelCatalogue {
  providers: CatalogueProvider[]
}

export interface ResolvedRoute {
  provider: string
  model: string
  /** Which credential the run actually used; `global` means the fallback hit. */
  credential_scope: 'project' | 'global'
}

/** Token counts as the provider reported them for one test run. */
export interface TokenUsage {
  /** Every prompt token, cached ones included. */
  input_tokens: number
  output_tokens: number
  /** Part of `output_tokens`, not on top of it; `null` when not reported. */
  reasoning_tokens: number | null
}

export interface PromptTestResult {
  text: string
  latency_ms: number
  /** `null` when the provider (or a custom client) reported no usage. */
  usage?: TokenUsage | null
  resolved: ResolvedRoute
}

/** One `llm_config.extra_models` entry as the LLM view edits it. */
export interface ExtraModelEntry {
  provider: string
  routing: RoutingFamily
}

export type JobStatus = 'running' | 'succeeded' | 'failed'

export interface JobProgress {
  done: number
  total: number
  text: string | null
}

/** A job without its report, as `GET /jobs` lists it. Datetimes are ISO strings. */
export interface JobSummary {
  job_id: string
  agent_key: string
  project_key: string
  project_name: string
  root_key: string | null
  /** Unique ID of the tree root the job was started on; null for jobs from before it was kept. */
  root_uid: string | null
  item_ids: string[]
  status: JobStatus
  progress: JobProgress | null
  error: string | null
  warnings: string[]
  report_type: string | null
  created_at: string
  updated_at: string
  finished_at: string | null
}

/** `report` is stored as the agent returned it; its shape depends on `report_type`. */
export interface JobDetail extends JobSummary {
  /** The report as JSON text exactly as stored; numbers past 2^53 survive only here. */
  report_json?: string | null
  report: unknown
  /** Absent from a service from before steps were kept. */
  steps?: JobStep[]
}

/**
 * A step has its job's three states and two more: `pending`, announced by the
 * agent but not started, and `skipped`, when the job ended before it started.
 */
export type StepStatus = JobStatus | 'pending' | 'skipped'

export interface JobLogLine {
  at: string
  level: 'info' | 'warning' | 'error'
  message: string
  /** Lines folding out below this one, like a log group. */
  details?: string[]
}

/** One phase of a job with what the service logged during it. */
export interface JobStep {
  name: string
  /** A short line under the name, e.g. what the step works on. */
  detail?: string | null
  status: StepStatus
  /** Absent while the step is pending and when it was skipped. */
  started_at: string | null
  finished_at: string | null
  /** The job's progress while the step ran. */
  done: number | null
  total: number | null
  lines: JobLogLine[]
  /** Log lines left out once the step's log was full. */
  dropped: number
}

export type AspectKind = 'happy_path' | 'negative' | 'boundary' | 'non_functional'
export type EvidenceStrength = 'full' | 'partial'
export type CoverageStatus = 'covered' | 'weak' | 'missing'
export type WeakReason = 'only_partial' | 'set_not_released'
export type NoEvidenceReason = 'no_test_cases' | 'no_matching_aspect' | 'interpretation_failed'

export interface Aspect {
  id: string
  statement: string
  kind: AspectKind
  source_quote: string
}

export interface CoverageEvidence {
  set_key: string
  test_case_key: string
  strength: EvidenceStrength
  evidence: string
}

export interface SuggestedTest {
  title: string
  description: string
}

export interface AspectCoverage {
  aspect: Aspect
  status: CoverageStatus
  weak_reason: WeakReason | null
  evidence: CoverageEvidence[]
  gap_reason: string | null
  suggested_test: SuggestedTest | null
}

export interface SetWithoutEvidence {
  set_key: string
  reason: NoEvidenceReason
}

/** Report of the `coverage_checker` agent (`report_type === 'coverage_checker'`). */
export interface CoverageResult {
  requirement_key: string
  aspects: AspectCoverage[]
  sets_without_evidence: SetWithoutEvidence[]
  skipped_comments: string[]
  reduced_mode: boolean
  incomplete: boolean
  no_linked_tests?: boolean
  set_paths: Record<string, string>
}

export type Confidence = 'high' | 'medium' | 'low'

export interface AspectEvidence {
  aspect_id: string
  test_case_key: string
  strength: EvidenceStrength
  evidence: string
}

export interface LinkCandidate {
  set_key: string
  /** Missing in reports stored before it was added. */
  set_unique_id?: string
  set_title: string
  path: string
  spec_status: string
  confidence: Confidence
  covered_aspect_ids: string[]
  evidence: AspectEvidence[]
  already_linked_to: string[]
}

/** Report of the `link_finder` agent (`report_type === 'link_finder'`). */
export interface LinkFinderResult {
  requirement_key: string
  aspects: Record<string, string>
  candidates: LinkCandidate[]
  sets_screened: number
  sets_detailed: number
  empty_sets: string[]
  failed_sets: string[]
  skipped_comments: string[]
  reduced_mode: boolean
  incomplete: boolean
  set_paths: Record<string, string>
}

/** The shape of one `args` key, as `GET /agents/args` reports it. */
export type AgentArgType = 'string' | 'integer' | 'number' | 'boolean' | 'enum' | 'list' | 'other'

/** One key of an agent's `args` table, taken from the agent's `ARGS_CLASS`. */
export interface AgentArgField {
  /** Key below `args`; dotted for a nested table (`embedding.provider`). */
  name: string
  type: AgentArgType
  title: string | null
  description: string | null
  default: unknown
  /** Whether the agent falls back to `default` when the key is unset. */
  has_default: boolean
  /** Whether the global `args` table must set it. */
  required: boolean
  nullable: boolean
  choices: string[] | null
  /** A credential: the console never shows its value. */
  secret: boolean
}

export interface AgentArgsSchema {
  /** False when the agent class could not be described (`reason` says why). */
  available: boolean
  reason: string | null
  fields: AgentArgField[]
}

export interface AgentArgsResponse {
  agents: Record<string, AgentArgsSchema>
}
