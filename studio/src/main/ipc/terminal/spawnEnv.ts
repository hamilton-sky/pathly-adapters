// The environment a spawned PTY child runs with — one concern, kept out of terminal.ts.
//
// Every child gets the project root and an enriched PATH. A runner tab (registered before
// spawn) additionally gets SKY_TOWER_GATE_BILLED, so the interactive stop hook skips it, and —
// when the server minted one — SKY_TOWER_RUN_TOKEN, the per-run identity token. The token is
// passed through exactly as received, only into the child's env: it is never written to
// this process's own `process.env` and never logged. SKY_TOWER_CHIEF_HOOK_SECRET is removed from
// every child and set only from `chiefHookSecret`, the value chiefSecret.ts claimed for a claude
// chief's tab; it is likewise never written to `process.env`, never logged.

import { enrichedPath } from './shells'

/** The slice of a registered runner tab this module reads. */
export interface SpawnEnvMeta { run_token?: string; project_root?: string }

export function buildSpawnEnv(cwd: string, meta: SpawnEnvMeta | undefined, chiefHookSecret?: string): Record<string, string> {
  // Export SKY_TOWER_PROJECT_ROOT so the stop hook (which runs as a child of this agent PTY) can
  // find the active feature in the DB and write the BILLING_UPDATE. Without it,
  // stop_telemetry.py hits `if not project_root: sys.exit(0)` and in-app COST silently stays
  // blank. cwd IS the project root (validated by the caller); the hook forward-slash-normalizes
  // it, matching the stored fsm_events key.
  // Runner spawns are billed authoritatively by the gate → /runner/terminal/result
  // (adapter-agnostic, run-keyed). Mark them so the claude stop hook SKIPS them and can't
  // double-bill / mis-attribute via its "most recent feature" guess. Interactive claude
  // (no runner tab) carries no marker, so the hook still bills it (its only cost source).
  const env = {
    ...process.env,
    // Widened PATH — a Finder-launched Electron app inherits launchd's minimal PATH, not the
    // user's shell PATH, so without this an engine (or a tool the engine shells out to) can be
    // unresolvable even though it works in the user's terminal.
    PATH: enrichedPath(),
    // A worktree task's cwd is its worktree; the hooks still need the main project root, which
    // the TERMINAL_SPAWN payload's project_root carries (absent from an older server → cwd).
    SKY_TOWER_PROJECT_ROOT: meta?.project_root || cwd,
    ...(meta ? { SKY_TOWER_GATE_BILLED: '1' } : {}),
  } as Record<string, string>
  // A token inherited from Studio's own environment is never passed on to a child.
  delete env.SKY_TOWER_RUN_TOKEN
  if (meta?.run_token) env.SKY_TOWER_RUN_TOKEN = meta.run_token
  // Nor is a hook secret inherited from Studio's own environment: only the claimed one.
  delete env.SKY_TOWER_CHIEF_HOOK_SECRET
  if (chiefHookSecret) env.SKY_TOWER_CHIEF_HOOK_SECRET = chiefHookSecret
  return env
}

/** A runner's `project_root` from the renderer, kept only when it passes the same check the
 *  spawn `cwd` does (`isValid`, i.e. `isValidCwd`); anything else is dropped (→ cwd is used). */
export function validProjectRoot(value: unknown, isValid: (dir: string) => boolean): string | undefined {
  return typeof value === 'string' && value !== '' && isValid(value) ? value : undefined
}
