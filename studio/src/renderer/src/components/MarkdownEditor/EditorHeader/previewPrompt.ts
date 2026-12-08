// The prompt the Diagram / Analyze / Split confirm-preview shows. No React, so it lives
// outside EditorHeader.tsx (already over the 400-line ratchet: extend by adding a file).
//
// Precedence mirrors the spawn path (diagramRun.resolveDiagramPrompt,
// useEditorAnalysisAction.resolveAnalysisPrompt, useEditorAgentActions.resolveSplitPrompt):
// stored override > the action's default, with {{FILE}}/{{SIDECAR}} substituted, then the
// shared stale-override guard.
//
// THE WARNING BELONGS HERE, not at the spawn. The preview's text is handed to the spawn as the
// one-shot (`submitPendingRun` -> `handleDiagram(prompt)`), so by the time the spawn resolves
// it the stale override has already been swapped for the default and the guard sees a prompt
// that is perfectly good. Warning only at the spawn would silently ignore the user's saved
// prompt forever. The spawn's own toast still covers the paths that do NOT go through a
// preview (HQ's diagram_artifact, which reads the override directly).

import { resolvePrompt } from '../../shared/PromptActionConfig/presetTypes'
import { pickPrompt, staleOverrideMessage } from '../../shared/PromptActionConfig/promptOverride'
import { useToastStore } from '../../../store/toastStore'
import { DIAGRAM_PRESETS, STORAGE_KEY_DIAGRAM } from './diagramPresets'
import { ANALYZE_LENSES } from './actionPresets'
import { buildSplitPrompt, STORAGE_KEY_SPLIT, STORAGE_KEY_ANALYZE } from '../../Editor/commentUtils'
import { sidecarPathFor } from '../diagramTypes'
import { analysisSidecarPathFor } from '../analysisTypes'

function storedPrompt(key: string): string | null {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

/**
 * Resolve one action's preview prompt: the stored override when it still names *filePath*,
 * else the action's default built fresh for it. Warns once when an override is dropped.
 */
function previewPrompt(
  action: string,
  filePath: string,
  storageKey: string,
  vars: Record<string, string>,
  fresh: () => string,
): string {
  const stored = storedPrompt(storageKey)
  const picked = pickPrompt(stored ? resolvePrompt(stored, vars) : null, fresh, filePath)
  if (picked.staleOverride) {
    useToastStore.getState().push(staleOverrideMessage(action), 'error', { category: 'agent_done' })
  }
  return picked.prompt
}

export function buildDiagramPreviewPrompt(filePath: string, presetName: string): string {
  const norm = filePath.replace(/\\/g, '/')
  const vars = { FILE: norm, SIDECAR: sidecarPathFor(norm) }
  const preset = DIAGRAM_PRESETS.find((p) => p.name === presetName) ?? DIAGRAM_PRESETS[0]
  return previewPrompt('Diagram', filePath, STORAGE_KEY_DIAGRAM, vars, () =>
    resolvePrompt(preset.prompt, vars),
  )
}

export function buildAnalyzePreviewPrompt(filePath: string, presetName: string): string {
  const norm = filePath.replace(/\\/g, '/')
  const vars = { FILE: norm, SIDECAR: analysisSidecarPathFor(norm) }
  const lens = ANALYZE_LENSES.find((l) => l.name === presetName) ?? ANALYZE_LENSES[0]
  return previewPrompt('Analyze', filePath, STORAGE_KEY_ANALYZE, vars, () =>
    resolvePrompt(lens.prompt, vars),
  )
}

/**
 * Split's preview. It used to show the stored override RAW — which now reads as a literal
 * `{{FILE}}`, since the modal persists the token — so it resolves and guards like the others.
 * The default stays the bare builder (the spawn may compose a richer prompt; the preview has
 * always shown the builder's text).
 */
export function buildSplitPreviewPrompt(filePath: string): string {
  const norm = filePath.replace(/\\/g, '/')
  return previewPrompt('AI Split', filePath, STORAGE_KEY_SPLIT, { FILE: norm }, () =>
    buildSplitPrompt(filePath),
  )
}
