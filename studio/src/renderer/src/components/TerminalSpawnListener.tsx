import { useEffect } from 'react'
import { useRunnerStore } from '../store/runnerStore'
import { useProjectStore } from '../store/projectStore'
import { useTerminalStore } from '../store/terminalStore'
import { useToastStore } from '../store/toastStore'
import { attachProgress } from './shared/RunPill/progress'
import type { TerminalTab } from '../types/terminal'
import { apiFetch, SKY_TOWER_API_BASE } from '../lib/config'
import * as xtermRegistry from './Terminal/xtermRegistry'

// A chief's run id (`open_chief` spawns it with tab_id = run_id).
const CHIEF_RUN_RE = /^chief-[0-9a-f]{12}$/

/** A chief whose spawn the main process refused (its hook secret could not be claimed, or too
 *  many engines run) tells the person why, in a toast; other tabs keep the console line only. */
export function toastRefusedChiefSpawn(runId: string, err: unknown): void {
  if (!CHIEF_RUN_RE.test(runId)) return
  const raw = err instanceof Error ? err.message : String(err)
  // A main-process throw arrives as "Error invoking remote method '…': Error: <message>".
  const reason = raw.replace(/^Error invoking remote method '[^']+': (Error: )?/, '')
  useToastStore.getState().push(`The chief could not open. ${reason}`, 'error', { duration: 12000 })
}

/**
 * App-level terminal lifecycle listener — the ONE place that opens and kills PTYs.
 *
 * Subscribes to /events/spawn for the app's lifetime, independent of which panel
 * is shown or whether the chat is open. Renders nothing.
 *
 * This previously lived inside useHQ (the chat hook), which is only mounted when
 * the chat panel is open. That meant a board run started from the CommandCenter
 * with the chat closed had no listener — TERMINAL_SPAWN was dropped and the
 * terminal never opened. Mounting this at app level fixes that: the spawn channel
 * is topic-independent AND view-independent.
 */
export function TerminalSpawnListener(): null {
  useEffect(() => {
    let es: EventSource | null = null
    let retry = 0
    let reconnectTimeout: ReturnType<typeof setTimeout> | null = null

    // Unified per-spawn progress: every headless board/runner agent gets the SAME start →
    // per-line → done toasts the Markdown Editor already shows (via the shared attachProgress),
    // instead of a separate ad-hoc mechanism. Keyed by tab so onExit can finish + clean up.
    const progressByTab = new Map<string, { stop: () => void; label: string }>()
    const exitUnsub = window.tower.terminal.onExit((tabId: string, exitCode?: number) => {
      const entry = progressByTab.get(tabId)
      if (!entry) return
      entry.stop()
      progressByTab.delete(tabId)
      const ok = !exitCode
      useToastStore.getState().push(
        ok ? `Agent done · ${entry.label}` : `Agent failed · ${entry.label} (exit ${exitCode})`,
        ok ? 'success' : 'error',
        { category: 'agent_done' },
      )
    })

    const openTerminal = (data: Record<string, unknown>): void => {
      const tab_id = data.tab_id as string
      const run_id = data.run_id as string
      const topic = (data.topic as string | undefined) ?? ''   // from the event, NOT the active UI
      const adapter = data.adapter as string
      const label = (data.label as string | undefined) ?? adapter
      // Use || (not ??) so an empty-string cwd falls back to the project root — an
      // empty cwd makes node-pty fail silently and the run times out. runnerStore.projectRoot
      // is only set during an FSM pipeline run, so for board/goal runs fall back to the
      // canonical selected project (projectStore) before giving up.
      const cwd =
        (data.cwd as string | undefined) ||
        useRunnerStore.getState().projectRoot ||
        useProjectStore.getState().projectPath ||
        ''
      const prompt = (data.prompt as string | undefined) ?? ''
      const isInteractive = !!(data.interactive as boolean | undefined)
      if (useTerminalStore.getState().tabs.some((t) => t.id === tab_id)) return   // idempotent — never double-open
      if (!cwd) console.warn('[spawn] no working directory for', tab_id, '— PTY may fail to start')
      useTerminalStore.getState().addTab(tab_id, label, 'left', adapter as TerminalTab['kind'], undefined, undefined, prompt)
      useTerminalStore.getState().openTab(tab_id)
      // Unified progress toasts for HEADLESS board/runner agents (the silent ones) — the same
      // attachProgress the Markdown Editor uses: start now, per-line milestones while it runs,
      // and a done/failed toast on exit (handled by onExit above). Interactive REPLs are visible,
      // so skip them.
      if (!isInteractive) {
        useToastStore.getState().push(`Agent started · ${label}`, 'info', { category: 'phase_summary' })
        const stopProgress = attachProgress(tab_id, () => {}, (line) =>
          useToastStore.getState().push(`${label}: ${line}`, 'info', { category: 'phase_summary' }))
        progressByTab.set(tab_id, { stop: stopProgress, label })
      }
      useTerminalStore.setState((st) => ({
        tabs: st.tabs.map((t) => t.id === tab_id ? { ...t, runnerOwned: true } : t),
      }))
      useRunnerStore.getState().attachTerminalToStage(tab_id, 'terminal')
      if (prompt) useRunnerStore.getState().recordStagePrompt(prompt)
      const argv = Array.isArray(data.argv) ? (data.argv as string[]) : undefined
      const initialInput = isInteractive && prompt ? prompt : undefined
      // Carry the run kind (board one-shot → 'single', FSM pipeline → 'flow') so the Monitor
      // categorizes it correctly instead of tagging every registered runner tab 'flow'.
      const category = data.category as 'flow' | 'loop' | 'single' | 'consult' | undefined
      // The per-run identity token (best-effort mint → may be absent). Handed to the main
      // process only, which puts it in the child env; never stored in the renderer or logged.
      const runToken = typeof data.run_token === 'string' && data.run_token ? data.run_token : undefined
      // The main project root, beside a worktree task's cwd (parallel-lanes): the child's
      // SKY_TOWER_PROJECT_ROOT. Absent from an older server's payload → cwd, as before.
      const projectRoot = typeof data.project_root === 'string' && data.project_root ? data.project_root : undefined
      void window.tower.terminal.registerRunner(tab_id, topic, run_id, label, category, runToken, projectRoot)
        .then(() => window.tower.terminal.spawn(tab_id, cwd, undefined, argv, initialInput))
        .then(() => {
          useTerminalStore.getState().updateTabStatus(tab_id, 'running')
          apiFetch('/runner/terminal/started', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ tab_id, run_id, topic, pid: 0 }),
          }).catch((err) => console.error('[spawn] /runner/terminal/started failed', err))
        })
        .catch((err) => {
          console.error('[spawn] PTY spawn failed for', tab_id, 'cwd=', cwd, err)
          toastRefusedChiefSpawn(run_id, err)
        })
    }

    const killTerminal = (tabId: string | undefined): void => {
      const id = tabId ?? useRunnerStore.getState().activeRunnerTabId
      if (!id) return
      void window.tower.terminal.kill(id).catch(() => { /* PTY may already be gone */ })
      xtermRegistry.dispose(id)
      useTerminalStore.getState().closeTab(id)
    }

    const connect = (): void => {
      try {
        es = new EventSource(`${SKY_TOWER_API_BASE}/events/spawn`)
        es.onopen = () => { retry = 0 }
        es.onmessage = (e: MessageEvent) => {
          try {
            const data = JSON.parse(e.data as string) as Record<string, unknown> & { type: string }
            if (data.type === 'TERMINAL_SPAWN') {
              openTerminal(data)
            } else if (data.type === 'TERMINAL_KILL') {
              killTerminal(data.tab_id as string | undefined)
            } else if (data.type === 'TERMINAL_SIGNAL' && data.signal === 'term') {
              killTerminal(data.tab_id as string | undefined)
            }
          } catch { /* ignore parse errors */ }
        }
        es.onerror = () => {
          es?.close()
          es = null
          const delay = Math.min(3000 * Math.pow(2, retry), 30000)
          retry += 1
          reconnectTimeout = setTimeout(connect, delay)
        }
      } catch { /* EventSource not available — silently skip */ }
    }

    connect()
    return () => {
      if (reconnectTimeout !== null) clearTimeout(reconnectTimeout)
      es?.close()
      exitUnsub()
      progressByTab.forEach((e) => e.stop())
      progressByTab.clear()
    }
  }, [])

  return null
}
