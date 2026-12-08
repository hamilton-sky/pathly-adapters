import { describe, it, expect, beforeEach, vi } from 'vitest'
import { buildAnalyzePreviewPrompt, buildDiagramPreviewPrompt, buildSplitPreviewPrompt } from './previewPrompt'
import { STORAGE_KEY_DIAGRAM } from './diagramPresets'
import { STORAGE_KEY_ANALYZE, STORAGE_KEY_SPLIT } from '../../Editor/commentUtils'
import { useToastStore } from '../../../store/toastStore'

// The preview is where a stale override has to be REPORTED. Its text is handed to the spawn as
// the one-shot, so by then the override has already been swapped for the default and the
// spawn's own guard sees a perfectly good prompt — warning only there would silently ignore
// the user's saved prompt forever. These tests pin that.

const FILE = '/proj/b/spec.md'
const OTHER = '/proj/a/simulator.md'

// The exact poisoned shape: the file that was open baked into the FILE line, {{SIDECAR}}
// still a token, so only the sidecar follows the file being run on.
const poisoned = (sidecarToken: string) => `Read the file at: ${OTHER}\nSidecar: ${sidecarToken}`

const store: Record<string, string> = {}

beforeEach(() => {
  for (const k of Object.keys(store)) delete store[k]
  vi.stubGlobal('localStorage', {
    getItem: (k: string) => store[k] ?? null,
    setItem: (k: string, v: string) => { store[k] = v },
    removeItem: (k: string) => { delete store[k] },
  })
  useToastStore.setState({ toasts: [] })
})

const toastTexts = (): string[] => useToastStore.getState().toasts.map((t) => t.message)

describe('buildDiagramPreviewPrompt', () => {
  it('uses the default and warns when the saved override names another file', () => {
    store[STORAGE_KEY_DIAGRAM] = poisoned('{{SIDECAR}}')

    const prompt = buildDiagramPreviewPrompt(FILE, '')

    expect(prompt).toContain(FILE)
    expect(prompt).not.toContain(OTHER)
    expect(toastTexts().join(' ')).toContain('Diagram')
  })

  it('keeps a file-agnostic override and stays quiet', () => {
    store[STORAGE_KEY_DIAGRAM] = 'Read the file at: {{FILE}}\nSidecar: {{SIDECAR}}'

    const prompt = buildDiagramPreviewPrompt(FILE, '')

    expect(prompt).toBe(`Read the file at: ${FILE}\nSidecar: ${FILE}.diagrams.json`)
    expect(toastTexts()).toEqual([])
  })

  it('uses the preset and stays quiet when nothing is saved', () => {
    const prompt = buildDiagramPreviewPrompt(FILE, '')

    expect(prompt).toContain(FILE)
    expect(prompt).not.toContain('{{')
    expect(toastTexts()).toEqual([])
  })
})

describe('buildAnalyzePreviewPrompt', () => {
  it('uses the lens default and warns on a stale override', () => {
    store[STORAGE_KEY_ANALYZE] = poisoned('{{SIDECAR}}')

    const prompt = buildAnalyzePreviewPrompt(FILE, '')

    expect(prompt).toContain(FILE)
    expect(prompt).not.toContain(OTHER)
    expect(toastTexts().join(' ')).toContain('Analyze')
  })
})

describe('buildSplitPreviewPrompt', () => {
  it('resolves a saved override instead of showing a literal {{FILE}}', () => {
    // Split used to return the stored value RAW; the modal now persists the token.
    store[STORAGE_KEY_SPLIT] = 'Split the file at {{FILE}} into sections.'

    const prompt = buildSplitPreviewPrompt(FILE)

    expect(prompt).toBe(`Split the file at ${FILE} into sections.`)
    expect(prompt).not.toContain('{{FILE}}')
    expect(toastTexts()).toEqual([])
  })

  it('falls back to the builder and warns on a stale override', () => {
    store[STORAGE_KEY_SPLIT] = `Split the file at ${OTHER} into sections.`

    const prompt = buildSplitPreviewPrompt(FILE)

    expect(prompt).toContain(FILE)
    expect(prompt).not.toContain(OTHER)
    expect(toastTexts().join(' ')).toContain('AI Split')
  })
})
