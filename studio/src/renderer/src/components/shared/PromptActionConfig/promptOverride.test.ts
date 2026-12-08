import { describe, it, expect } from 'vitest'
import { deresolveFile, normPath, pickPrompt, staleOverrideMessage, targetsFile } from './promptOverride'
import { resolvePrompt } from './presetTypes'

// Regression guard for the cross-file editor prompt. The peek modal shows the prompt with
// {{FILE}} substituted but {{SIDECAR}} still a token; "Save default" persisted that verbatim,
// so a saved override carried a LITERAL path for whichever file was open. Later runs
// re-substituted only the sidecar, so the agent was told to read the OLD file and write the
// CURRENT file's sidecar — it refused rather than diagram the wrong document.

const DIAGRAM_PRESET = 'Read the file at: {{FILE}}\nRead the existing sidecar (if any) at: {{SIDECAR}}'

const vars = (file: string) => ({ FILE: file, SIDECAR: `${file}.diagrams.json` })

describe('deresolveFile', () => {
  it('turns the literal path back into {{FILE}} so a saved prompt is file-agnostic', () => {
    const shown = resolvePrompt(DIAGRAM_PRESET, vars('/proj/a/simulator.md'))
    expect(shown).toContain('/proj/a/simulator.md')

    const saved = deresolveFile(shown, '/proj/a/simulator.md')
    expect(saved).not.toContain('simulator.md')
    expect(saved).toContain('{{FILE}}')
  })

  it('round-trips: a saved prompt resolves onto whatever file it is next run on', () => {
    const saved = deresolveFile(resolvePrompt(DIAGRAM_PRESET, vars('/proj/a/simulator.md')), '/proj/a/simulator.md')
    const reused = resolvePrompt(saved, vars('/proj/b/spec.md'))

    expect(reused).toContain('/proj/b/spec.md')
    expect(reused).toContain('/proj/b/spec.md.diagrams.json')
    expect(reused).not.toContain('simulator')
  })

  it('replaces every occurrence, not just the first', () => {
    const out = deresolveFile('read /x/f.md then write /x/f.md', '/x/f.md')
    expect(out).toBe('read {{FILE}} then write {{FILE}}')
  })

  it('de-resolves a literal sidecar path into a token that still points at the sidecar', () => {
    // The sidecar path is the file path plus a known suffix, so this stays correct.
    const saved = deresolveFile('append to /x/f.md.diagrams.json', '/x/f.md')
    expect(saved).toBe('append to {{FILE}}.diagrams.json')
    expect(resolvePrompt(saved, vars('/y/g.md'))).toBe('append to /y/g.md.diagrams.json')
  })

  it('makes the real poisoned value reusable again', () => {
    // The shape that reached the agent, as a saved override: the open file baked into the
    // FILE line, {{SIDECAR}} still a token. De-resolving against the file it was saved on
    // restores it, so the next run reads the file it is actually run on.
    const poisoned = 'Read the file at: /proj/a/simulator.md\nSidecar: {{SIDECAR}}'
    const repaired = deresolveFile(poisoned, '/proj/a/simulator.md')
    const reused = resolvePrompt(repaired, vars('/proj/b/spec.md'))

    expect(targetsFile(reused, '/proj/b/spec.md')).toBe(true)
    expect(reused).not.toContain('simulator')
  })

  it('normalises backslashes, so a Windows path is de-resolved too', () => {
    const shown = resolvePrompt(DIAGRAM_PRESET, vars(normPath('C:\\proj\\f.md')))
    expect(deresolveFile(shown, 'C:\\proj\\f.md')).toContain('{{FILE}}')
  })

  it('leaves the prompt alone for an empty path', () => {
    expect(deresolveFile('text', '')).toBe('text')
  })
})

describe('targetsFile', () => {
  it('accepts a prompt that names the file being run on', () => {
    expect(targetsFile(resolvePrompt(DIAGRAM_PRESET, vars('/x/f.md')), '/x/f.md')).toBe(true)
  })

  it('rejects the poisoned shape: the old file baked in, the new sidecar substituted', () => {
    // Exactly what reached the agent: FILE = a path that is not the file being run on.
    const poisoned = 'Read the file at: /other/simulator.md\nSidecar: /x/spec.md.diagrams.json'
    expect(targetsFile(poisoned, '/x/spec.md')).toBe(false)
  })

  it('does not accept the sidecar path as a mention of the file', () => {
    // The sidecar IS the file path plus a suffix, so a plain substring test passed the
    // poisoned prompt and the guard caught nothing. Found by the test above.
    expect(targetsFile('Sidecar: /x/spec.md.diagrams.json', '/x/spec.md')).toBe(false)
    expect(targetsFile('Sidecar: /x/spec.md.analyses.json', '/x/spec.md')).toBe(false)
  })

  it('does not accept a different file that merely ends with this path', () => {
    expect(targetsFile('Read the file at: /other/x/spec.md', '/x/spec.md')).toBe(false)
  })

  it('still accepts the file at a sentence end or inside punctuation', () => {
    expect(targetsFile('read /x/f.md.', '/x/f.md')).toBe(true)
    expect(targetsFile('read (/x/f.md)', '/x/f.md')).toBe(true)
    expect(targetsFile('read "/x/f.md"', '/x/f.md')).toBe(true)
    expect(targetsFile('read /x/f.md', '/x/f.md')).toBe(true)
  })

  it('accepts the real preset shape, which names both the file and its sidecar', () => {
    expect(targetsFile(resolvePrompt(DIAGRAM_PRESET, vars('/x/spec.md')), '/x/spec.md')).toBe(true)
  })

  it('matches a backslash path against its forward-slash form', () => {
    expect(targetsFile('read C:/proj/f.md', 'C:\\proj\\f.md')).toBe(true)
  })

  it('accepts a Windows path at the very start of the prompt', () => {
    expect(targetsFile('C:/proj/f.md is the file', 'C:/proj/f.md')).toBe(true)
  })

  it('rejects an empty path rather than matching everything', () => {
    expect(targetsFile('anything', '')).toBe(false)
  })
})

describe('pickPrompt', () => {
  const fresh = () => 'FRESH /x/f.md'

  it('keeps a reusable prompt that still names the file', () => {
    expect(pickPrompt('about /x/f.md', fresh, '/x/f.md')).toEqual({
      prompt: 'about /x/f.md',
      staleOverride: false,
    })
  })

  it('drops a prompt that names another file, and reports it as stale', () => {
    expect(pickPrompt('about /other/g.md', fresh, '/x/f.md')).toEqual({
      prompt: 'FRESH /x/f.md',
      staleOverride: true,
    })
  })

  it('builds fresh without flagging staleness when there is no candidate', () => {
    for (const empty of [null, undefined, '']) {
      expect(pickPrompt(empty, fresh, '/x/f.md')).toEqual({ prompt: 'FRESH /x/f.md', staleOverride: false })
    }
  })

  it('does not build the fresh prompt when the candidate is kept', () => {
    let built = 0
    const counted = () => { built += 1; return 'FRESH' }
    pickPrompt('about /x/f.md', counted, '/x/f.md')
    expect(built).toBe(0)
  })
})

describe('staleOverrideMessage', () => {
  it('names the action and points at the way out', () => {
    const msg = staleOverrideMessage('Diagram')
    expect(msg).toContain('Diagram')
    expect(msg).toContain('Reset to default')
  })
})
