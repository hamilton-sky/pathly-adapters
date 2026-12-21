# Story 2: Disjoint tasks share the tree, overlapping tasks get their own worktree

Type: task
Status: open
Blocked by: —
Test first: yes
Level: 3
Builder: backend
Touches: src/sky_tower_orchestrator/supervisor/lane_groups.py (new), src/sky_tower_orchestrator/supervisor/scheduler_status.py (new), src/sky_tower_orchestrator/supervisor/scheduler.py, src/sky_tower_orchestrator/supervisor/lane_partition.py, tests/dag_goals/test_lane_groups.py (new), tests/runner_supervisor/test_fan_out.py, tests/INDEX.md, tests/dag_goals/INDEX.md, src/sky_tower_orchestrator/supervisor/lane_workspace.py (new), src/sky_tower_orchestrator/supervisor/terminal.py, tests/runner_supervisor/test_spawn_workspace.py (new), tests/runner_supervisor/INDEX.md, src/sky_tower_orchestrator/pty_host/host.py, studio/src/main/ipc/terminal/spawnEnv.ts, studio/src/main/ipc/terminal/spawnEnv.test.ts, studio/src/main/ipc/terminal/ptyRegistry.ts, studio/src/main/ipc/terminal.ts, studio/src/main/preload/index.ts, studio/src/renderer/src/types/global.d.ts, studio/src/renderer/src/components/TerminalSpawnListener.tsx, tests/runner_supervisor/test_pty_host_project_root.py (new), src/sky_tower_orchestrator/supervisor/lane_git.py (new), src/sky_tower_orchestrator/supervisor/worktree_isolation.py (new), src/sky_tower_orchestrator/supervisor/isolation.py, .gitignore, tests/runner_supervisor/test_worktree_isolation.py (new), tests/runner_supervisor/test_isolation.py, src/sky_tower_orchestrator/supervisor/mixed_isolation.py (new), src/sky_tower_orchestrator/supervisor/lane_registry.py (new), src/sky_tower_orchestrator/supervisor/fan_out_isolation.py (new), src/sky_tower_orchestrator/supervisor/fan_out.py, src/sky_tower_orchestrator/fsm/state.py, tests/dag_goals/test_mixed_isolation.py (new), tests/fsm_flows/test_parallel_states_schema.py

spec.md Story 2. Re-plan (2026-12-21, the person's decision: one ticket per story): this ticket folds the old tickets (numbers 03, 05, 06, 07 and 08) as Parts A to E, kept whole and in their old order (each later part builds on the earlier ones). Build the parts in order. A failing check or a review finding names its part (the `### Part` heading under Done when, the `# Part` line of its check block): fix only that part. `goal-loop` still uses `isolation: lane` at the end of this ticket; ticket 11 switches it to `mixed`.

## Part A: Derive lanes on the server from the tasks' files (was 03)

Brief item 3. `AuditedLaneIsolation` (`src/sky_tower_orchestrator/supervisor/lane_partition.py`) trusts the client's `lane`
and, when one pair overlaps across lanes or one task declares nothing, runs the whole drain
serially. Derive the lanes on the server instead, so only the tasks that overlap wait for each
other.

1. **Free lines in `scheduler.py` first** (399 lines): move `_post_task_status` and `_broadcast`
   into a new `supervisor/scheduler_status.py` and import them back into `scheduler.py` under the
   same names (tests import `scheduler._post_task_status`). No behaviour change.
2. New `supervisor/lane_groups.py`: `derive(ready, running) -> dict[task_id, lane]`. Two tasks are
   in one group when their `files` overlap (`file_claims.overlaps`: a task with no `files` is the
   wildcard and overlaps every task) or they carry the same client `lane`; groups are connected
   components over ready and running tasks. A group that holds a running task is named by that
   task's lane (so `scheduler_loop`'s `in_flight_lanes` keeps blocking it); a group with none is
   named by its smallest task id. A ready task that overlaps two running tasks of different lanes
   gets one of their names, and is named again next round, so it waits until neither runs.
3. Scheduler seam: `scheduler_loop` keeps the running tasks' rows (`in_flight_tasks`) and, each
   round, asks `isolation.assign_lanes(ready, running)` when the isolation has it (else today's
   `lane or id`), and uses that lane everywhere it used `t.get("lane") or t["id"]`, including the
   value passed to `_worker` and `task_retry`.
4. `AuditedLaneIsolation`: `assign_lanes` = `lane_groups.derive`; `max_concurrency` = the number of
   distinct derived lanes among the ready tasks, capped by `max_workers`, with no whole-drain audit
   gate (fail closed to 1 when the derivation raises). `audit_lane_partition` stays as a read-only
   report. Fix its class docstring.

`scheduler.py` must end at or under 400 lines.

### Reference (Part A)

- spec.md § Decisions ("Server lanes"), § Edge cases
- `src/sky_tower_orchestrator/supervisor/scheduler.py` (`scheduler_loop`: search `ready_lanes =`)
- `src/sky_tower_orchestrator/supervisor/file_claims.py` (`overlaps`)
- `tests/runner_supervisor/test_fan_out.py` (`_drain_parallel`, `_max_concurrent`)

## Part B: Spawn a task in its workspace's folder, with the main project root beside it (was 05)

Brief item 5 (the server half). `scheduler._worker` receives the `TaskWorkspace` that
`isolation.acquire` returned but never uses it, and `terminal._run_stage_via_terminal` always sends
`"cwd": state.project_root`. A worktree task must run in its worktree while its board, DB and
server calls stay with the main project.

1. New `supervisor/lane_workspace.py`: a thread-safe `run_id` → `TaskWorkspace` binding with
   `bind(run_id, ws)`, `unbind(run_id)` and `folder(run_id, project_root) -> str` (the bound
   `ws.cwd`, else `project_root`), and `place(state, run_id, instructions) -> tuple[str, str]`
   returning the folder and the instructions: when the folder differs from `state.project_root`,
   the instructions end with a `## Your working folder` section that names the folder, tells the
   agent to read and change files only there, and says that the board, the server and every
   `<project_root>` value in the prompt stay with the main project root.
2. `scheduler._worker`: `bind` the task's run id to `ws` before calling `spawn_fn` and `unbind` it
   in a `finally`. (Part A freed lines; the file must stay at or under 400.)
3. `terminal._run_stage_via_terminal`: take `cwd, instructions = lane_workspace.place(...)` after
   the `<run_id>` substitution, put `cwd` in the payload's `cwd` and add `"project_root":
   state.project_root`. The file is at 398 lines and must stay at or under 400.
4. The binding is by run id, not a new `spawn_fn` argument, so every existing fake spawn keeps
   working (spec Decisions).

`LaneIsolation` gives `cwd = state.project_root`, so nothing changes for today's drains: the
payload gains `project_root` and the prompt gains nothing.

### Reference (Part B)

- spec.md § Story 2, § Decisions ("Where a worktree task's folder reaches the spawn"), § Interfaces
- `src/sky_tower_orchestrator/supervisor/terminal.py` (search `"cwd": state.project_root`)
- `src/sky_tower_orchestrator/supervisor/isolation.py` (`TaskWorkspace`, `LaneIsolation`)
- `tests/runner_supervisor/test_spawn_run_token.py` (how a test reads a `TERMINAL_SPAWN` payload)

## Part C: Keep the main project root in both spawn hosts' child environment (was 06)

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

### Reference (Part C)

- spec.md § Story 2, § Interfaces
- `src/sky_tower_orchestrator/pty_host/host.py` (`_start`, `_child_env`)
- `studio/src/main/ipc/terminal/spawnEnv.ts`, `spawnEnv.test.ts`
- round two learnings (18): vitest has no `@main` alias

## Part D: Make `WorktreeIsolation` real: a git worktree per task, cut from the goal's integration head (was 07)

Brief item 6. `WorktreeIsolation` in `src/sky_tower_orchestrator/supervisor/isolation.py` raises `NotImplementedError("P3")`
and its docstring promises a private DB and port, which this round does not do (the DB and server
stay shared). Build it.

1. New `supervisor/lane_git.py`, the one home of every git command lanes run (spec Design), so
   ticket 09 Part B, ticket 11 and ticket 13 call it instead of running git themselves. Each runs with an argv list in
   a given folder (commits with `-c user.name=Sky-Tower -c user.email=tower@localhost`, so a repo
   with no identity still works) with the repo-redirecting variables scrubbed (reuse
   `proof.tree._git_run`, do not copy it), returning the completed process or None:
   - worktree: `add -B`, `remove --force`, `lock`, `unlock`, `list --porcelain`, `prune`;
   - refs and branches: `rev-parse`, `update-ref` (set and `-d`), `branch -D`, a branch list by
     prefix (`for-each-ref --format=%(refname:short) refs/heads/tower/<goal>/`);
   - commits: `add -A` + `commit` (with `--allow-empty` off: "nothing to commit" is a result, not
     an error), `commit-tree`;
   - merges: `merge --no-ff` (with and without `--no-commit`), `merge --abort`, and the conflicting
     paths (`diff --name-only --diff-filter=U`);
   - patches: `diff --binary <a> <b>`, `apply --check`, `apply` (patch text on stdin);
   - `ensure_excluded(root)`, which adds the line `.sky-tower/lanes/` once to
     `$(git rev-parse --git-common-dir)/info/exclude`.
   The Done when tests exercise each group once on a temporary repo.
2. New `supervisor/worktree_isolation.py`, `WorktreeIsolation(goal_id, project_root, max_workers=4)` implementing
   the `Isolation` protocol. Names: `<goal>`/`<task>` = first 8 characters of the ids.
   - The integration base, on the goal's first `acquire` (after `ensure_excluded`, so no lane
     folder is ever in a snapshot): `snapshot = proof.tree.snapshot(root)`,
     `base = git commit-tree <snapshot> -p HEAD -m "tower: base of <goal>"`; the integration
     worktree `<root>/.sky-tower/lanes/<goal>/integrate` on branch `tower/<goal>/integration` at
     `base`. Before each later new worktree, refresh it: a new snapshot commit whose parent is the
     previous base is merged into the integration worktree (`--no-ff`), so a worktree task sees the
     project tree's work done since (spec Decisions, "Integration head"). Keep the latest base in
     the ref `refs/tower/<goal>/base` (`git update-ref`), so a later drain of the same goal reuses
     the existing integration worktree and ticket 11 lands `refs/tower/<goal>/base..integration`.
     A refresh that conflicts is aborted and `acquire` raises
     `LaneMergeConflict` (a new exception in this module; Part E turns it into a refused lease,
     ticket 09 Part B parks the run on it).
   - `acquire(task, state)`: `git worktree add -B tower/<goal>/<task> <root>/.sky-tower/lanes/<goal>/<task>
     <integration head>`, then `git worktree lock`; returns `TaskWorkspace(cwd=<worktree>,
     env=<the shared DB path and FSM port, as LaneIsolation>, lease_id=<task id>)`. Idempotent: an
     `acquire` of a task whose worktree exists (a retry) returns the same workspace without
     recreating it.
   - `recut(task_id)`: this part builds it (ticket 09 Part B only calls it). It marks the task so its
     next `acquire` unlocks and removes the task's worktree (`worktree remove --force`), and
     re-adds it with `add -B` on the same branch at the current integration head, then locks it;
     the mark is cleared by that `acquire`. A `recut` of a task with no worktree is a no-op.
   - `release(ws, success)`: unlock; on success nothing more (ticket 09 Part B merges, ticket 13
     removes); on failure keep the worktree for inspection.
   - `max_concurrency(ready_lanes)`: the configured `max_workers` (default 4).
   - When `root` is not the top of a git work tree with a commit, `usable(root)` is False and
     `acquire` raises `WorktreeUnavailable`; Part E falls back on it.
3. `isolation.py`: the stub goes; `WorktreeIsolation` stays importable from `isolation` (import it
   from the new module at the bottom of `isolation.py`), and the docstrings say the DB and server
   are shared and point at this feature, not at `tower/plans/comms-board/...`.
4. Add `.sky-tower/lanes/` to this repo's `.gitignore`.

### Reference (Part D)

- spec.md § Design, § Decisions ("Integration head", "Ignoring `.sky-tower/lanes/`"), § Interfaces
- map.md § Decisions so far (the git docs relied on)
- `src/sky_tower_orchestrator/proof/tree.py` (`snapshot`, `_git_run`, `_is_top`)

## Part E: Pick the shared tree or an own worktree per task (`isolation: mixed`) (was 08)

Brief item 7. Add the isolation that decides per task, every time a task is acquired, whether it
builds in the project tree or in its own worktree, and caps the workers.

1. New `supervisor/lane_registry.py`: a process-wide, thread-safe record of running placements,
   keyed by the task's run id: `{run_id (the FSM run), project_root, goal_id, task_id, text, files,
   place: "shared"|"worktree", path, branch}`, with `add`, `remove`, `shared_running(project_root)`
   (the footprints in the shared tree of every run in that project) and `running(run_id)`. Ticket 09 Part B
   adds the merge queue, ticket 14 Part A reads it.
2. New `supervisor/mixed_isolation.py`, `MixedIsolation(board, scope, goal_id, max_workers=4,
   all_worktree=False)`:
   - `assign_lanes(ready, running)`: every task its own lane (worktrees let overlapping tasks run
     at once); it keeps the ready list so `acquire` can see the other ready tasks.
   - `acquire(task, state)`: a worktree (`WorktreeIsolation(goal_id, state.project_root)`, one per
     isolation) when `all_worktree`, or the task has no `files`, or its text has a line
     `Isolation: worktree`, or its `files` overlap another ready task's or a running task's of any
     goal in the same project (`lane_registry.shared_running` plus this goal's worktree tasks), or
     overlap a path the goal's integration branch changed and has not landed, or it depends on a
     task of this goal that ran in a worktree and has not landed. Else the shared tree
     (`LaneIsolation`). Record the placement in `lane_registry`.
   - When `WorktreeIsolation` raises `WorktreeUnavailable` (no git, no commit), fall back to the
     shared tree for that task but only when nothing overlapping runs in it; otherwise make the
     task wait by giving `assign_lanes` the overlap groups of Part A for the rest of the drain.
     Log the reason once.
   - When `WorktreeIsolation` raises `LaneMergeConflict` (the integration refresh conflicted),
     `acquire` must not raise into `scheduler_loop`: it returns the project-root workspace and
     marks the lease refused in `lane_registry` (`refused(run lease) -> reason`); ticket 09 Part B's
     wrapper fails such an attempt without spawning and parks the run.
   - `release`: remove the placement and delegate. `max_concurrency`: `min(max_workers,
     len(ready ∪ running))`, never less than 1.
3. `fan_out._resolve_isolation` moves to a new `supervisor/fan_out_isolation.py` (re-exported from
   `fan_out` under the same name; `fan_out.py` is at 395 lines and must stay at or under 400):
   `mixed` → `MixedIsolation`; `worktree` → `MixedIsolation(all_worktree=True)` (no more
   degrade-to-serial warning); `max_workers` from the entry, else 4 for these two. `lane` and
   `serial` unchanged.
4. `src/sky_tower_orchestrator/fsm/state.py`: `mixed` joins `_ISOLATION_VOCAB`; `worktree` no longer warns; the comments say
   so. Rewrite in place (do not delete: the floor guard fails a deleted test)
   `test_parallel_states_schema.py::test_worktree_validates_but_warns_that_it_is_a_stub` (no
   warning now) and `test_fan_out.py::test_isolation_worktree_degrades_to_serial_rather_than_crashing`
   (a `worktree` drain on a non-git temp folder still finishes every task).

The packaged `goal-loop` keeps `isolation: lane` here: ticket 11 switches it once worktree work
can land.

### Reference (Part E)

- spec.md § Story 2, § Decisions ("Which tasks get a worktree in `mixed`"), § Edge cases
- `src/sky_tower_orchestrator/supervisor/fan_out.py` (`_resolve_isolation`)
- `lane_groups.py` (Part A), `worktree_isolation.py` (Part D),
  `lane_workspace.py` (Part B)

## Not in this ticket

Each part's own list. An item that names another part of this ticket is built there, not in this part.

### Part A (was 03)

- Placing overlapping tasks in worktrees (`mixed`): Part E. With `lane` isolation overlapping
  tasks still wait for each other in the one tree.
- Refusing a decompose task without `files`: ticket 04.

### Part B (was 05)

- The spawn hosts setting `SKY_TOWER_PROJECT_ROOT` from `project_root`: Part C.
- Proving a task in its workspace's folder: ticket 09 Part A. Creating worktrees: Part D.

### Part C (was 06)

- The server sending `project_root` and the worktree `cwd`: the server half of brief item 5, Part B.
- One-shot (non-runner) spawns: unchanged; they never register a runner tab.

### Part D (was 07)

- Choosing which tasks get a worktree: Part E. Merging: ticket 09 Part B. Landing: ticket 11. Removing
  worktrees and branches at goal end: ticket 13.

### Part E (was 08)

- Proving a worktree task in its worktree: ticket 09 Part A. Merging and the merge queue: ticket 09 Part B.
- Other goals' claims as running footprints: ticket 02 Part B.

## Done when

Each part keeps its own items and its own check block (its first line names the part). A check that two parts share runs once, in the first part's block, and the later part's block says so.

### Part A: Derive lanes on the server from the tasks' files (was 03)

- `python -m pytest tests/dag_goals/test_lane_groups.py -q -p no:cacheprovider` passes and covers:
  `derive` on disjoint, overlapping, directory-containing, undeclared and same-client-lane tasks;
  a running task's lane names its group; a drain through `fan_out.run_stage` with `isolation: lane`
  of four tasks (two disjoint, two overlapping on one file in different client lanes) runs the two
  disjoint ones and one of the pair at once (peak 3) and never runs the pair together.
- `python scripts/check_file_size.py` passes.
- All existing tests under `tests/runner_supervisor` and `tests/dag_goals` still pass (the Phase D
  tests in `test_fan_out.py`: an overlapping pair and one undeclared task among two still drain
  serially).

```check
# Part A (was 03)
$ python -m pytest tests/dag_goals/test_lane_groups.py -q -p no:cacheprovider
exit 0
prints passed
$ python scripts/check_file_size.py
exit 0
$ python -m pytest tests/runner_supervisor tests/dag_goals -q -p no:cacheprovider
exit 0
```

### Part B: Spawn a task in its workspace's folder, with the main project root beside it (was 05)

- `python -m pytest tests/runner_supervisor/test_spawn_workspace.py -q -p no:cacheprovider` passes
  and covers: a drain through `scheduler_loop` with a stub isolation whose workspace has `cwd` =
  another folder broadcasts a `TERMINAL_SPAWN` whose `cwd` is that folder, whose `project_root` is
  the state's, and whose `prompt` ends with `## Your working folder` naming the folder; with
  `LaneIsolation` the payload's `cwd` and `project_root` are both the project root and the prompt
  has no such section; the binding is gone after the spawn returns or raises.
- `python scripts/check_file_size.py` passes.
- All existing tests under `tests/runner_supervisor` and `tests/dag_goals` still pass.

```check
# Part B (was 05)
$ python -m pytest tests/runner_supervisor/test_spawn_workspace.py -q -p no:cacheprovider
exit 0
prints passed
# also Part B's check, run once in Part A's block: python scripts/check_file_size.py
# also Part B's check, run once in Part A's block: python -m pytest tests/runner_supervisor tests/dag_goals -q -p no:cacheprovider
# added in the re-plan: Quick no longer runs tests/db, and this test imports terminal.py's re-export of _record_spawn_identity
$ python -m pytest tests/db/test_run_history_identity.py -q -p no:cacheprovider
exit 0
```

### Part C: Keep the main project root in both spawn hosts' child environment (was 06)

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
# Part C (was 06)
$ python -m pytest tests/runner_supervisor/test_pty_host_project_root.py -q -p no:cacheprovider
exit 0
prints passed
$ npm --prefix studio run test -- spawnEnv
exit 0
$ npm --prefix studio run typecheck
exit 0
$ node studio/node_modules/typescript/bin/tsc --noEmit -p studio/tsconfig.node.json
exit 0
# also Part C's check, covered by Part A's block, whose run of tests/runner_supervisor tests/dag_goals holds it: python -m pytest tests/runner_supervisor -q -p no:cacheprovider
```

### Part D: Make `WorktreeIsolation` real: a git worktree per task, cut from the goal's integration head (was 07)

- `python -m pytest tests/runner_supervisor/test_worktree_isolation.py -q -p no:cacheprovider`
  passes and covers, on a real temporary git repo: the first `acquire` creates the integration
  worktree and branch from a base commit that holds an uncommitted and an untracked file of the
  project tree, and the task worktree with that content; `git worktree list --porcelain` shows the
  task worktree locked; a second `acquire` of the same task returns the same `cwd` without
  recreating it; after the integration branch gains a commit, `recut(task)` then `acquire(task)`
  returns the same `cwd` whose worktree `HEAD` is the new integration head and which no longer
  holds a file the task had written there, and a further `acquire` does not recreate it again;
  after the project tree gains a file, a new task's worktree has it (refresh);
  `.sky-tower/lanes/` is in `info/exclude` exactly once and `git status --porcelain` of the project
  does not list it; a non-repo folder raises `WorktreeUnavailable`; the project's `HEAD`, index and
  branch are unchanged throughout; `lane_git` merges a clean branch with `--no-ff --no-commit`,
  reports the conflicting paths of a planted conflict and leaves the tree as before after
  `merge --abort`; `update-ref` sets and `-d` deletes `refs/tower/<goal>/base`; the branch list
  of a goal returns its `tower/<goal>/...` branches and not another goal's; and a `diff --binary` patch passes `apply --check` on a clean tree and fails it
  on a tree that changed the same line.
- `python -m pytest tests/runner_supervisor/test_isolation.py -q -p no:cacheprovider` passes, each of
  its `TestWorktreeIsolation` stub tests rewritten in place to assert the real behaviour (none
  deleted: the floor guard fails a deleted test).
- `python scripts/check_file_size.py` passes.

```check
# Part D (was 07)
$ python -m pytest tests/runner_supervisor/test_worktree_isolation.py -q -p no:cacheprovider
exit 0
prints passed
$ python -m pytest tests/runner_supervisor/test_isolation.py -q -p no:cacheprovider
exit 0
# also Part D's check, run once in Part A's block: python scripts/check_file_size.py
```

### Part E: Pick the shared tree or an own worktree per task (`isolation: mixed`) (was 08)

- `python -m pytest tests/dag_goals/test_mixed_isolation.py -q -p no:cacheprovider` passes and
  covers, on a real temporary git repo with a stub spawn that holds each task until released:
  four ready tasks (one writing a backend file, one a frontend file, two writing one shared
  file) run at once, the first
  two with `TERMINAL_SPAWN.cwd` = the project root, the pair each in its own
  `.sky-tower/lanes/<goal>/<task>`; `max_workers: 2` caps the peak at 2; a task with no `files` and one
  with `Isolation: worktree` get worktrees; a task whose dependency ran in a worktree gets one; on a
  non-git folder the pair runs one after the other in the project folder and every task completes.
- `python -m pytest tests/fsm_flows/test_parallel_states_schema.py tests/runner_supervisor/test_fan_out.py -q -p no:cacheprovider` passes.
- `python scripts/check_file_size.py` passes.

```check
# Part E (was 08)
$ python -m pytest tests/dag_goals/test_mixed_isolation.py -q -p no:cacheprovider
exit 0
prints passed
$ python -m pytest tests/fsm_flows/test_parallel_states_schema.py tests/runner_supervisor/test_fan_out.py -q -p no:cacheprovider
exit 0
# also Part E's check, run once in Part A's block: python scripts/check_file_size.py
```

## Answer
