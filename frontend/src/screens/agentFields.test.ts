/**
 * `AGENT_FIELDS` and `PROJECT_FIELDS` (design §5.4, ADR 0004).
 *
 * These are functions, not constants, because the path a control writes to
 * depends on scope: the same "enabled" switch addresses
 * `agents.<key>.enabled` globally and
 * `projects."<name>".agents.<key>.enabled` in a project.
 */
import { describe, expect, it } from 'vitest'
import { AGENT_FIELDS, PROJECT_FIELDS } from './agentFields'

const GLOBAL = { kind: 'global' as const }
const PROJECT = { kind: 'project' as const, project: 'Release 2.0' }

// --- AGENT_FIELDS -------------------------------------------------------

describe('AGENT_FIELDS', () => {
  it('offers enabled and agent_file in global scope, and no variant', () => {
    // The global variant left config.toml: the agent definition's
    // default_variant is the default.
    const keys = AGENT_FIELDS(GLOBAL, 'reviewer', ['Thorough']).map((f) => f.key)
    expect(keys).toEqual(['agents.reviewer.enabled', 'agents.reviewer.agent_file'])
  })

  it('addresses the project override table in project scope, quoting the name', () => {
    const keys = AGENT_FIELDS(PROJECT, 'reviewer').map((f) => f.key)
    expect(keys).toEqual([
      'projects."Release 2.0".agents.reviewer.enabled',
      'projects."Release 2.0".agents.reviewer.variant',
      'projects."Release 2.0".agents.reviewer.agent_file',
    ])
  })

  it('names each setting independently of its scope', () => {
    expect(AGENT_FIELDS(PROJECT, 'reviewer').map((f) => f.setting)).toEqual([
      'enabled',
      'variant',
      'agent_file',
    ])
  })

  it('names agent.yaml in the agent_file hint', () => {
    const file = AGENT_FIELDS(GLOBAL, 'reviewer').find((f) => f.setting === 'agent_file')
    expect(file?.hint).toBe('Agent definition (agent.yaml), relative to prompts_dir/<language>/')
  })

  it('offers no endpoint_path or class_path', () => {
    // ADR 0004: both live in the agent definition, not in config.toml. The
    // prompt editor shows them read-only.
    for (const scope of [GLOBAL, PROJECT]) {
      const keys = AGENT_FIELDS(scope, 'reviewer').map((f) => f.key)
      expect(keys.some((key) => key.endsWith('endpoint_path'))).toBe(false)
      expect(keys.some((key) => key.endsWith('class_path'))).toBe(false)
    }
  })

  it('types enabled as a switch', () => {
    const enabled = AGENT_FIELDS(GLOBAL, 'reviewer')[0]
    expect(enabled.type).toBe('bool')
    expect(enabled.hint).not.toBe('')
  })

  it('makes the project variant a select when metadata names the variants', () => {
    const fields = AGENT_FIELDS(PROJECT, 'reviewer', ['Thorough', 'Quick'])
    const variant = fields.find((f) => f.setting === 'variant')
    expect(variant?.type).toBe('select')
    expect(variant?.allowEmpty).toBe(true)
    expect(variant?.options).toEqual(['Thorough', 'Quick'])
  })

  it('falls back to free text when the prompt metadata could not be read', () => {
    // A 404 on the metadata endpoint (an agent file that moved) must still
    // leave the field editable, or the operator cannot fix the path that
    // caused the 404 in the first place.
    const variant = AGENT_FIELDS(PROJECT, 'reviewer').find((f) => f.setting === 'variant')
    expect(variant?.type).toBe('text')
    expect(variant?.options).toBeUndefined()
  })

  it('keeps the variant a select when the configured value is not among the variants', () => {
    // A stale variant name must still be selectable, or the form would
    // silently rewrite it to the first option on the operator's behalf.
    const variant = AGENT_FIELDS(PROJECT, 'reviewer', ['Thorough'], 'Gone').find(
      (f) => f.setting === 'variant',
    )
    expect(variant?.options).toEqual(['Gone', 'Thorough'])
  })

  it('does not duplicate a configured variant that is already declared', () => {
    const variant = AGENT_FIELDS(PROJECT, 'reviewer', ['Thorough', 'Quick'], 'Quick').find(
      (f) => f.setting === 'variant',
    )
    expect(variant?.options).toEqual(['Thorough', 'Quick'])
  })
})

// --- PROJECT_FIELDS -----------------------------------------------------

describe('PROJECT_FIELDS', () => {
  it('offers the language override, keyed by the raw project name', () => {
    expect(PROJECT_FIELDS('Release 2.0').map((f) => f.key)).toEqual([
      'projects."Release 2.0".language',
    ])
  })

  it('types language as a select over the supported languages', () => {
    const language = PROJECT_FIELDS('Alpha')[0]
    expect(language.type).toBe('select')
    expect(language.options).toEqual(['de', 'en'])
  })

  it('offers no llm_config — D8 keeps the per-project surface to language and agents', () => {
    expect(PROJECT_FIELDS('Alpha').some((f) => f.key.includes('llm_config'))).toBe(false)
  })
})
