# Keep the main project root in both spawn hosts' child environment

Type: task
Status: parked (folded into 03)
Blocked by: —
Test first: yes
Level: 3
Touches: src/sky_tower_orchestrator/pty_host/host.py, studio/src/main/ipc/terminal/spawnEnv.ts, studio/src/main/ipc/terminal/spawnEnv.test.ts, studio/src/main/ipc/terminal/ptyRegistry.ts, studio/src/main/ipc/terminal.ts, studio/src/main/preload/index.ts, studio/src/renderer/src/types/global.d.ts, studio/src/renderer/src/components/TerminalSpawnListener.tsx, tests/runner_supervisor/test_pty_host_project_root.py (new), tests/INDEX.md, tests/runner_supervisor/INDEX.md

Brief item 5 (the host half). Both spawn hosts set the child's `SKY_TOWER_PROJECT_ROOT` to the spawn's
`cwd` (`pty_host/host.py::_child_env`, `studio/src/main/ipc/terminal/spawnEnv.ts::buildSpawnEnv`).
For a worktree task `cwd` is the worktree, and the hooks that read `SKY_TOWER_PROJECT_ROOT` would then
look for the project's feedback files and features in the worktree. `TERMINAL_SPAWN` carries a
`project_root` key (spec Interfaces; the server half of brief item 5 sends it): use it.

1. `tower-pty-host`: `_child_env(cwd, run_token=None, project_root=None)` sets
   `SKY_TOWER_PROJECT_ROOT` to `project_root` when it is a non-empty string, else `cwd`; `_start` passes
   `event.get("project_root")`. Nothing else in the environment changes (the run token and chief
   secret handling stay as they are).
2. Studio: `TerminalSpawnListener` passes `data.project_root` to
   `window.tower.terminal.registerRunner` as a new optional last argument; `preload/index.ts`,
   `studio/src/renderer/src/types/global.d.ts`, the `terminal:register-runner` handler in `terminal.ts` and the
   `runnerTabMeta` type in `ptyRegistry.ts` carry it; `SpawnEnvMeta` gains `project_root?: string`
   and `buildSpawnEnv` uses it for `SKY_TOWER_PROJECT_ROOT`, else `cwd`. The spawn `cwd` itself is
   unchanged (it is already `data.cwd`, validated by `isValidCwd`).
3. A payload without `project_root` (an older server) behaves exactly as today.

## Not in this ticket

- The server sending `project_root` and the worktree `cwd`: the server half of brief item 5, in its own ticket.
- One-shot (non-runner) spawns: unchanged; they never register a runner tab.

## Done when

- `python -m pytest tests/runner_supervisor/test_pty_host_project_root.py -q -p no:cacheprovider`
  passes and covers: `_child_env` with a `project_root` sets `SKY_TOWER_PROJECT_ROOT` to it while the
  process `cwd` is the worktree; without one it is `cwd`; `SKY_TOWER_GATE_BILLED` and the run token are
  still set and the chief secret still dropped.
- `npm --prefix studio run test -- spawnEnv` passes, with cases for a meta `project_root` and for
  none.
- `npm --prefix studio run typecheck` and `node studio/node_modules/typescript/bin/tsc --noEmit -p studio/tsconfig.node.json`
  pass.
- All existing tests under `tests/runner_supervisor` still pass (`test_pty_host*.py`).

```check
$ python -m pytest tests/runner_supervisor/test_pty_host_project_root.py -q -p no:cacheprovider
exit 0
prints passed
$ npm --prefix studio run test -- spawnEnv
exit 0
$ npm --prefix studio run typecheck
exit 0
$ node studio/node_modules/typescript/bin/tsc --noEmit -p studio/tsconfig.node.json
exit 0
$ python -m pytest tests/runner_supervisor -q -p no:cacheprovider
exit 0
```

## Reference

- spec.md § Story 2, § Interfaces
- `src/sky_tower_orchestrator/pty_host/host.py` (`_start`, `_child_env`)
- `studio/src/main/ipc/terminal/spawnEnv.ts`, `spawnEnv.test.ts`
- round two learnings (18): vitest has no `@main` alias

## Answer
