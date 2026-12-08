import React, { useState } from 'react'
import { PromptActionConfig } from '../../../shared/PromptActionConfig/PromptActionConfig'
import { resolvePrompt, type PromptPreset } from '../../../shared/PromptActionConfig/presetTypes'
import { useMergedPresets, type PromptLibraryRef } from '../../../shared/PromptActionConfig/useMergedPresets'
import { deresolveFile } from '../../../shared/PromptActionConfig/promptOverride'
import { type EditorCli, savePreset } from '../editorCli'
import styles from './PromptPeekModal.module.css'

interface Props {
  title: string
  fileName: string
  /** Resolved file path (with forward slashes) used for {{FILE}} substitution. */
  filePath: string
  storageKey: string
  presets: PromptPreset[]
  /** When set, merges the user's DB-backed library prompts into the dropdown + enables "＋ Save". */
  library?: PromptLibraryRef
  selectedPreset: string
  presetPersistKey: string
  cli: EditorCli
  onCliChange: (cli: EditorCli) => void
  onClose: () => void
  onUseOnce: (prompt: string) => void
  onPresetChange: (name: string) => void
}

export default function PromptPeekModal({
  title,
  fileName,
  filePath,
  storageKey,
  presets,
  library,
  selectedPreset,
  presetPersistKey,
  cli,
  onCliChange,
  onClose,
  onUseOnce,
  onPresetChange,
}: Props) {
  const norm = filePath.replace(/\\/g, '/')
  const [extra, setExtra] = useState('')
  // Merge the built-in presets with the user's DB-backed library prompts; the merged
  // array drives BOTH the dropdown and selection resolution (spawn uses the editable text).
  const { presets: mergedPresets, addPreset } = useMergedPresets(presets, library)

  // Migration: if a legacy override exists in localStorage, load it as the editable text
  // for the current preset so it is never silently discarded.
  const [prompt, setPrompt] = useState<string>(() => {
    const fromPreset = (): string => {
      const preset = presets.find((p) => p.name === selectedPreset) ?? presets[0]
      return resolvePrompt(preset.prompt, { FILE: norm })
    }
    try {
      const saved = localStorage.getItem(storageKey)
      // Resolved on load: a saved override now holds {{FILE}} (see handleSaveDefault), so
      // showing it raw would put a literal token in front of the user.
      if (saved) return resolvePrompt(saved, { FILE: norm })
      return fromPreset()
    } catch {
      return fromPreset()
    }
  })

  function handleSelectPreset(name: string) {
    const preset = mergedPresets.find((p) => p.name === name) ?? mergedPresets[0]
    const resolved = resolvePrompt(preset.prompt, { FILE: norm })
    setPrompt(resolved)
    savePreset(presetPersistKey, name)
    onPresetChange(name)
  }

  function handleReset() {
    const defaultPreset = presets[0]
    const resolved = resolvePrompt(defaultPreset.prompt, { FILE: norm })
    setPrompt(resolved)
    savePreset(presetPersistKey, defaultPreset.name)
    onPresetChange(defaultPreset.name)
    try { localStorage.removeItem(storageKey) } catch { /* ignore */ }
  }

  function handleSaveDefault() {
    // The editable text shows {{FILE}} already substituted, so persist it with the literal
    // path turned back into the token — a saved default is reused for EVERY file, and a baked
    // path made later runs read the file that happened to be open when it was saved.
    try { localStorage.setItem(storageKey, deresolveFile(prompt, norm)) } catch { /* ignore */ }
    savePreset(presetPersistKey, selectedPreset)
    onClose()
  }

  function handleUseOnce() {
    const eff = extra.trim()
      ? `${prompt}\n\n--- ADDITIONAL INSTRUCTIONS ---\n${extra.trim()}`
      : prompt
    // De-resolved here too: a one-shot outlives the modal, so if the open file changes before
    // it is spawned the token follows the new file instead of pinning the old one. Every
    // consumer runs it back through resolvePrompt.
    onUseOnce(deresolveFile(eff, norm))
    onClose()
  }

  return (
    <div className={styles.backdrop} onClick={onClose}>
      <div className={styles.card} onClick={(e) => e.stopPropagation()}>
        <div className={styles.caption}>
          <span className={styles.title}>{title}</span>
          <span className={styles.fileName}>{fileName}</span>
        </div>
        <PromptActionConfig
          heading=""
          presetLabel="PRESET"
          presets={mergedPresets}
          selectedPreset={selectedPreset}
          promptText={prompt}
          extra={extra}
          cli={cli}
          primaryLabel="Use once"
          secondaryLabel="Save default"
          onSelectPreset={handleSelectPreset}
          onPromptTextChange={setPrompt}
          onExtraChange={setExtra}
          onCliChange={onCliChange}
          onReset={handleReset}
          onPrimary={handleUseOnce}
          onSecondary={handleSaveDefault}
          onAddPreset={library ? (name) => addPreset(name, deresolveFile(prompt, norm)) : undefined}
        />
      </div>
    </div>
  )
}
