# Story 2: Disjoint tasks share the tree, overlapping tasks get their own worktree

Type: task
Status: resolved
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

Work started at `b071a6c30f3345977e97489780f277d2ce92cc99`; test-only commit `0748f6c`.

**Built**

- Part A: `supervisor/scheduler_status.py` (new: `_post_task_status`, `_broadcast`, imported back
  into `scheduler.py`), `supervisor/lane_groups.py` (new: `files_of`, `derive`, `assign`,
  `schedulable`), `supervisor/scheduler.py` (lanes from `isolation.assign_lanes` when present,
  `in_flight_tasks`, one task per lane per round, derived lane passed to `_worker`/`task_retry`),
  `supervisor/lane_partition.py` (`AuditedLaneIsolation.assign_lanes` = `derive`,
  `max_concurrency` = inner `LaneIsolation` over the derived ready lanes, 1 after a failed
  derivation; docstring rewritten), `tests/dag_goals/test_lane_groups.py`.
- Part B: `supervisor/lane_workspace.py` (new: `bind`/`unbind`/`folder`/`place`),
  `scheduler._worker` binds around the spawn, `supervisor/terminal.py` (`place` after the
  `<run_id>` substitution, payload `cwd` + `project_root`), `tests/runner_supervisor/test_spawn_workspace.py`.
- Part C: `pty_host/host.py` (`_child_env(cwd, run_token=None, project_root=None)`, `_start`
  passes `event.get("project_root")`); Studio `spawnEnv.ts` (+test), `ptyRegistry.ts`,
  `terminal.ts`, `preload/index.ts`, `global.d.ts`, `TerminalSpawnListener.tsx`;
  `tests/runner_supervisor/test_pty_host_project_root.py`.
- Part D: `supervisor/lane_git.py` (new), `supervisor/worktree_isolation.py` (new:
  `WorktreeIsolation`, `WorktreeUnavailable`, `LaneMergeConflict`, `usable`, `short`),
  `supervisor/isolation.py` (stub removed, docstrings, `WorktreeIsolation`/`MixedIsolation`
  imported at the bottom), `.gitignore`, `tests/runner_supervisor/test_worktree_isolation.py`, the
  three `TestWorktreeIsolation` tests in `test_isolation.py` rewritten in place (names kept).
- Part E: `supervisor/lane_registry.py`, `supervisor/mixed_isolation.py`,
  `supervisor/fan_out_isolation.py` (new; `fan_out._resolve_isolation` re-exported),
  `supervisor/fan_out.py`, `fsm/state.py` (`mixed` in the vocab, no `worktree` warning),
  `tests/dag_goals/test_mixed_isolation.py`; rewritten in place
  `test_parallel_states_schema.py::test_worktree_validates_but_warns_that_it_is_a_stub` and
  `test_fan_out.py::test_isolation_worktree_degrades_to_serial_rather_than_crashing`.
- `tests/INDEX.md`, `tests/dag_goals/INDEX.md`, `tests/runner_supervisor/INDEX.md` regenerated.

**Proof** (all run fresh after the last edit, each exit 0)

- Part A: `test_lane_groups.py` 14 passed (derive on disjoint, overlapping, directory, undeclared,
  `[]`, JSON text, same client lane, client lane not splitting, running lane naming, `run_lane`,
  two running lanes; the `fan_out.run_stage` lane drain: peak 3, the pair never together; run 3
  more times, all passed). `check_file_size.py`: "1093 source files checked; 16 known over 400
  lines, none new, none grown". `tests/runner_supervisor tests/dag_goals`: 862 passed (Phase D
  overlapping-pair and undeclared tests still serial).
- Part B: `test_spawn_workspace.py` 6 passed; `tests/db/test_run_history_identity.py` 6 passed.
- Part C: `test_pty_host_project_root.py` 7 passed; `npm --prefix studio run test -- spawnEnv`
  10 passed (2 new cases); `npm --prefix studio run typecheck` and the `tsconfig.node.json` tsc
  exit 0.
- Part D: `test_worktree_isolation.py` 14 passed; `test_isolation.py` 11 passed.
- Part E: `test_mixed_isolation.py` 5 passed (peak 4 with the pair in
  `.sky-tower/lanes/<goal>/<task>` and the two disjoint tasks in the root, as seen in the real
  `TERMINAL_SPAWN` payloads; `max_workers: 2` peak 2; no files / `Isolation: worktree` /
  depends on a worktree task get worktrees; non-git folder: the pair runs one after the other in
  the root, every task completes; run 3 more times, all passed);
  `test_parallel_states_schema.py test_fan_out.py` 48 passed.
- Also: `tests/consistency` 95 passed; black --check, mypy, lint-imports, bandit,
  `gen_test_index.py --check`, `check_no_mirror_reads.py` clean.

**Decisions**

- `derive` takes running rows with an optional `run_lane` (the lane the scheduler runs them
  under); the scheduler stores `{**task, "run_lane": lane}` in `in_flight_tasks`, so client-lane
  joining still uses the client `lane` and naming uses the running lane.
- The scheduler now picks at most one ready task per lane per round (`lane_groups.schedulable`):
  before, two same-lane ready tasks could both start in one round when capacity allowed; the
  old audit gate hid this by forcing concurrency 1.
- `AuditedLaneIsolation.max_concurrency` counts the ready tasks' derived lanes only, as the
  ticket says (not running ones), so a newly ready task can wait while others run, as
  `LaneIsolation` always did.
- `MixedIsolation` takes an extra optional `project_root=None` keyword (last, additive):
  `assign_lanes` has no state, and without the root it cannot know before scheduling that the
  project has no git; `acquire` cannot make a task wait (blocking it would block the scheduler
  thread that processes completions). `fan_out_isolation._resolve_isolation` gained the same
  optional last argument and `fan_out._drain` passes `state.project_root`. When the root is
  unknown and `WorktreeUnavailable` shows up only in `acquire`, that task falls back to the
  shared tree (logged as a warning if something overlapping runs there) and later rounds use the
  overlap groups.
- The registry key is the task's run id `sched_run_id(task_id, attempts)`, the same id the
  scheduler mints, since `acquire` is not handed the run id. `lane_registry` also keeps the
  goal's unlanded worktree task ids (`unlanded`/`landed`) for the dependency rule; ticket 11
  should call `lane_registry.landed(goal_id)` after landing.
- `WorktreeIsolation` raises `WorktreeUnavailable` for any failed git step too (with git's stderr),
  so `mixed` falls back rather than crashing a drain. The refresh is skipped when the project
  tree's snapshot equals the base's tree. `lane_git.commit_all` runs the person's commit hooks
  like any commit (round 1: `--no-verify` dropped; the floor guard read it as a suppression).
- `scheduler_status._broadcast` logs at debug instead of a bare `pass` on a failed broadcast.
- `terminal.py`: to stay at 400 lines, the 4-line run_id comment was rewrapped into 3 lines.

**Shortcuts taken**

- `lane_registry` and the unlanded set are in memory (cleared on restart, like `file_claims`).
- The non-git fallback in `mixed` uses overlap groups for the rest of the drain only after it
  knows (from `project_root`, or after a first `WorktreeUnavailable`); a task that met the
  failure first in `acquire` runs in the shared tree even beside an overlapping one (logged).
- `MixedIsolation` checks the integration branch's changed paths with a `git diff --name-only`
  per acquire once the integration worktree exists; fine for a handful of tasks.

**For later tickets**

- Ticket 09 Part B: `lane_registry.refused(sched_run_id(...))` holds the reason of a lease
  refused by a refresh conflict; `lane_registry.remove` (called by `MixedIsolation.release`)
  clears it. `WorktreeIsolation.recut(task_id)` exists; the `WorktreeIsolation` of a drain is
  `MixedIsolation._worktree`.
- Ticket 11: `lane_git.diff_binary`/`apply_check`/`apply`, `WorktreeIsolation.base_ref` and
  `integration_branch`; call `lane_registry.landed(goal_id)` after landing.
- Ticket 13: `lane_git.goal_branches`, `worktree_unlock`/`worktree_remove` (remove uses one
  `--force`, so unlock first), `delete_ref`, `worktree_prune`.
- Ticket 17 (docs): `src/sky_tower_orchestrator/CLAUDE.md` still describes
  `AuditedLaneIsolation`'s whole-drain audit gate and the `WorktreeIsolation` stub; not in this
  ticket's `Touches:`, so left for the docs ticket.
- Tests that run a drain should stub `runner.embeddings.embed` (see learnings): without network
  the first prompt build in a process spends ~10 s retrying the model download.


**Review fixes (round 2)** (work started at `d3eac7c`; test-only commit `94662da`)

1. blocker (runtime `WorktreeUnavailable` let an overlapping pair share the tree): a shared
   placement that has no worktree to fall back on is still recorded, and waits on its worker
   thread (`MixedIsolation.wait_turn` -> `lane_registry.wait_turn`, called by `scheduler._worker`
   before the spawn when the isolation has it; stops on `abort_check`) until every overlapping
   shared placement recorded before it is removed. After `_unavailable` is set the shared choice
   still goes through the overlap check (`claim_shared`). Waiting cannot happen in `acquire`: the
   earlier task's release runs on the same scheduler thread. Test:
   `test_when_worktrees_fail_at_runtime_an_overlapping_pair_still_waits` (failed: the pair
   overlapped; now they run one after the other, both in the root).
2. major (circular import): the bottom-of-module imports in `isolation.py` became a module
   `__getattr__` that imports `worktree_isolation`/`mixed_isolation` on first use, so
   `from .isolation import WorktreeIsolation` still works. Test:
   `test_each_module_imports_first_in_a_fresh_interpreter[worktree_isolation|mixed_isolation]`
   (subprocess, `PYTHONPATH=src`).
3. major (check-then-act across goals): `lane_registry.claim_shared(key, placement)` checks the
   overlap and records under the one lock; `MixedIsolation.acquire` uses it for every shared
   choice and goes to a worktree when it is refused. Test:
   `test_two_goals_never_both_place_overlapping_tasks_in_the_shared_tree` (two goals, a barrier
   and a slowed decision: before, both cwds were the root; now exactly one).
4. minor (`add -B` dropped unlanded integration commits): when the integration folder is not a
   worktree but `tower/<goal>/integration` exists, it is checked out again as it is
   (`lane_git.worktree_checkout`, after `worktree prune`) and refreshed; `-B` is only used when the
   branch does not exist. Test: `test_a_lost_integration_folder_keeps_the_branchs_unlanded_commits`.
5. minor (a plain folder taken for a worktree): "exists" is now `git worktree list --porcelain`
   (`lane_git.worktree_paths`) plus the folder; a leftover non-worktree folder is moved aside to
   `<path>.stale-<n>` (kept, not deleted) and the worktree is added. `recut` uses the same check.
   Test: `test_a_leftover_plain_folder_is_not_handed_back_as_a_worktree`.
6. minor (unvalidated `projectRoot` in `terminal:register-runner`): new
   `spawnEnv.validProjectRoot(value, isValidCwd)` keeps it only when it passes the cwd check, else
   the env falls back to `cwd`. Test: `validProjectRoot` cases in `spawnEnv.test.ts`.
7. minor (`LaneIsolation` counts ready lanes only): noted, not changed (pre-existing; the ticket
   says `max_concurrency` counts the ready tasks' derived lanes).

Proof (fresh, after the last edit, each exit 0): `test_lane_groups.py` 14 passed;
`tests/runner_supervisor tests/dag_goals` 868 passed; `test_spawn_workspace.py`,
`test_run_history_identity.py`, `test_pty_host_project_root.py`, `test_worktree_isolation.py`,
`test_isolation.py`, `test_mixed_isolation.py`, `test_parallel_states_schema.py`, `test_fan_out.py`
and `tests/consistency` 198 passed; `test_mixed_isolation.py` 3 more runs, 7 passed each;
`npm --prefix studio run test -- spawnEnv` 12 passed; studio typecheck and the
`tsconfig.node.json` tsc exit 0; `check_file_size.py` "none new, none grown" (`scheduler.py` 372,
`terminal.py` untouched); black, mypy, lint-imports, bandit, `gen_test_index.py --check`
(indexes regenerated), `check_no_mirror_reads.py` clean.

Shortcuts: a waiting fallback task holds a worker slot while it waits (it was already claimed);
`wait_turn` polls every 0.5 s besides the condition notify, so an abort is seen within that.
For later tickets: `lane_registry` placements now carry a `seq` key; ticket 09 Part B's refused
lease is still recorded as a shared placement (it waits its turn like any other before failing).

**Review fixes (round 3)** (work started at `22615b9`; test-only commit `fa20cf0`)

1. major (an aborted drain leaks `lane_registry` placements): `scheduler_loop` now releases,
   after its loop, every lease still in `workspaces` with `success=False` (only non-empty after an
   abort break: abort_check or `_ABORT_SENTINEL`); a failed release is logged, not swallowed. So
   `MixedIsolation.release` removes the placement and a later overlapping task neither waits
   forever in `wait_turn` nor gets pushed to a worktree. The released task's worker thread may
   still be running its spawn: an aborted run's spawns are being stopped anyway, and its later
   completion is never read. Test:
   `test_an_aborted_drain_leaves_no_placement_behind` (two disjoint shared tasks, the quick one
   sets the abort while the other is held; failed with `[['src/shared.py']] == []`, now
   `shared_running(root)` is empty and a new overlapping task's `wait_turn(stop=lambda: True)` is
   True).
2. minor (symlink at a lane path): `WorktreeIsolation._is_worktree` is False for a symlink, so
   `acquire` moves the link aside (`os.replace` moves the link, not its target) and adds a real
   worktree. Test: `test_a_symlink_at_a_lane_path_is_not_handed_back_as_a_worktree` (failed: the
   link was handed back as `cwd`; now the cwd is a real worktree on `tower/<goal>/task0009` and the
   linked worktree is untouched).
3. minor (lazy `__getattr__`): no change, as the review says.

Proof (fresh, after the last edit, each exit 0): `test_mixed_isolation.py` +
`test_worktree_isolation.py` 27 passed; `test_lane_groups.py` 14 passed; `test_spawn_workspace.py`
+ `test_run_history_identity.py` + `test_pty_host_project_root.py` 19 passed; `test_isolation.py`
11 passed; `test_parallel_states_schema.py` + `test_fan_out.py` 48 passed;
`tests/runner_supervisor tests/dag_goals` 870 passed; `tests/consistency` 95 passed;
`check_file_size.py` "none new, none grown" (`scheduler.py` 380); `gen_test_index.py --check` clean
after regenerating the two indexes. Studio files untouched this round, so the vitest/typecheck
checks were not re-run.

**Review fixes (round 5)** (work started at `7bd0056`; test-only commit `72b5dac`)

1. blocker (a task waiting its turn spawned after an abort): `lane_registry.wait_turn` now
   returns False when `key`'s placement disappears while it waits (the abort release removed
   it) and checks `stop()` again after every wake before it may return True; a key unknown or
   not shared on entry still returns True as before. `scheduler._worker` also checks
   `abort_check()` after `wait_turn` and before `spawn_fn`, and fails the attempt without
   spawning. Test: `test_a_task_waiting_its_turn_never_spawns_after_an_abort` (another goal's
   shared placement holds `src/shared.py`, the waiter overlaps it, a quick disjoint task's spawn
   sets the abort): failed at `72b5dac` with the waiter's run id in `spawned`, now passes (3 of 3
   runs). The reviewer's probe `/tmp/rv03r4/probe_abort_waiter.py` now prints
   `waiter spawns after abort: []`.
2. minor (abort release frees a still-running shared task's placement): comment added above the
   abort release loop in `scheduler_loop`: the agent lives until the abort kills its terminal,
   so another goal may claim that tree in the window; a waiting task is woken and does not spawn.

Proof (fresh, after the last edit, each exit 0): `test_mixed_isolation.py` 9 passed (3 runs);
`test_lane_groups.py`, `test_spawn_workspace.py`, `test_run_history_identity.py`,
`test_pty_host_project_root.py`, `test_worktree_isolation.py`, `test_isolation.py`,
`test_parallel_states_schema.py`, `test_fan_out.py` and `tests/consistency` 206 passed;
`tests/runner_supervisor tests/dag_goals` 871 passed; `check_file_size.py` "none new, none grown"
(`scheduler.py` 387, `lane_registry.py` 161); `black --check src/ tests/` clean; mypy on the two
changed modules clean; `gen_test_index.py --check` clean after regenerating
`tests/dag_goals/INDEX.md`. Studio files untouched, so the vitest/typecheck checks were not re-run.

## Review findings (round 1, floor guard)

floor guard: the diff weakens the bar instead of meeting it
suppress: src/sky_tower_orchestrator/supervisor/lane_git.py: return run(folder, *IDENTITY, "commit", "--no-verify", "-q", "-m", message)
if a finding is intended, the ticket needs a line like: Floor: allow <category>

## Review findings (round 2, single review)

Reviewed ticket 03 over b071a6c..5b64220 ($END = 5b64220 = HEAD). Worktree clean before and after; probes in /tmp/probe03 against throwaway repos. Read the ticket at base plus Review findings (round 1); not the Answer.

SPEC
- Part A test_lane_groups / check_file_size / tests/runner_supervisor + tests/dag_goals: MET (conductor)
- Part B test_spawn_workspace / tests/db/test_run_history_identity: MET (conductor)
- Part C test_pty_host_project_root / vitest spawnEnv / studio typecheck / tsc node config: MET (conductor)
- Part D test_worktree_isolation / test_isolation: MET (conductor)
- Part E test_mixed_isolation / test_parallel_states_schema + test_fan_out: MET (conductor)
- acceptance: Story 2's five tests fail because they assume goal-loop defaults to isolation: mixed, which is ticket 11's switch; not charged here. Story 1 test_a_path_the_other_running_task_declared_is_not_charged also fails, not this ticket's.
- round 1 floor finding (commit --no-verify): fixed.
- scope: OK (learnings.md/map.md are flow bookkeeping).
- test first: OK (0748f6c).

QUALITY
1. blocker src/sky_tower_orchestrator/supervisor/mixed_isolation.py (acquire, WorktreeUnavailable branch): when worktree creation fails at runtime, overlapping tasks run together in the shared tree. Spec: fall back to the shared tree "only when nothing overlapping runs in it; otherwise make the task wait". Code logs a warning and runs it anyway; later acquires in the round see _unavailable and skip the overlap check. Probe (WorktreeIsolation.acquire raising WorktreeUnavailable, tasks A and B both files ["x.py"]): lanes {'aaaa':'aaaa','bbbb':'bbbb'} maxconc 2; sched both; both cwd = project root; shared running [['x.py'], ['x.py']]. Also lets another goal's task run beside an overlapping shared task. Fix: on WorktreeUnavailable, if the task overlaps a running shared placement or one acquired this round, refuse/wait; after _unavailable is set still check overlap on acquire.
2. major supervisor/isolation.py + worktree_isolation.py / mixed_isolation.py: circular import. Fresh interpreter `import ...worktree_isolation` or `...mixed_isolation` fails ("cannot import name ... from partially initialized module") because isolation.py imports them back at the bottom. Fix: move TaskWorkspace/LaneIsolation to a module that imports nothing back, or lazy module __getattr__ re-export; add a subprocess test importing each module first.
3. major mixed_isolation.py + lane_registry.py: shared-tree decision is check-then-act (_worktree_reason reads shared_running; add runs later, no common lock). Two goals' scheduler threads can both place overlapping tasks in the shared tree. Fix: atomic registry claim_shared(key, placement) under _lock; fall back to a worktree when refused.
4. minor worktree_isolation.py (_create_integration): `worktree add -B` resets an existing integration branch to a new base, dropping unlanded commits. Reuse the existing branch when it exists.
5. minor worktree_isolation.py (acquire): os.path.isdir(path) treated as "worktree exists"; a leftover plain folder would be handed back. Check `worktree list --porcelain`, else recreate.
6. minor studio/src/main/ipc/terminal.ts (terminal:register-runner): projectRoot goes into SKY_TOWER_PROJECT_ROOT without the isValidCwd check cwd gets. Validate or drop.
7. minor lane_partition.py (max_concurrency): pre-existing LaneIsolation counting (ready lanes minus running) can make a new disjoint task wait; noted only.

LEVEL: 3
REVIEW: FAIL

## Review findings (round 3, single review)

Review round 2 of ticket 03 ($END = eb3e144 = HEAD). Worktree unchanged; probes in /tmp/rv03r3.

SPEC
- Part A (test_lane_groups, check_file_size, tests/runner_supervisor + tests/dag_goals): MET (conductor)
- Part B (test_spawn_workspace, tests/db/test_run_history_identity): MET (conductor)
- Part C (test_pty_host_project_root, vitest spawnEnv, studio typecheck, tsc node config): MET (conductor)
- Part D (test_worktree_isolation, test_isolation): MET (conductor)
- Part E (test_mixed_isolation, test_parallel_states_schema + test_fan_out): MET (conductor); re-ran 25 passed.
- acceptance: Story 2 tests assuming goal-loop defaults to mixed are ticket 11's; Stories 5-7 later. Not charged.
- round 1 floor finding: fixed. Round 2 findings 1-6: fixed (wait_turn; lazy __getattr__ imports verified in fresh interpreters; claim_shared under one lock; integration branch reused; worktree list --porcelain check; validProjectRoot). 7 noted only.
- scope: OK. test first: OK (0748f6c, 94662da before eb3e144).

QUALITY
1. major supervisor/mixed_isolation.py + lane_registry.py (with scheduler.py abort path): an aborted drain leaves its placements in the process-wide lane_registry forever; a later overlapping task waits in wait_turn forever (non-git) or is pushed to a worktree as "overlaps a running task" (git). scheduler_loop breaks on abort (abort_check / _ABORT_SENTINEL) without isolation.release for in-flight workspaces. Probe /tmp/rv03r3/leak.py: goal1 task A files ["x.py"] placed shared, never released; new drain task B files ["x.py"] still blocked in wait_turn after 5 s. Fix: on abort release every lease still in workspaces (success=False), or have the mixed drain drop its own _leases at drain end; test: abort mid-drain, then shared_running(root) empty and a new overlapping task not blocked.
2. minor worktree_isolation.py (_is_worktree / acquire): realpath compare lets a symlink at .sky-tower/lanes/<goal>/<task> pointing to another worktree pass and be handed back as cwd. Fix: refuse a symlink (os.path.islink) and move it aside.
3. minor isolation.py: lazy __getattr__ instead of bottom import is a reasonable deviation; no change.

LEVEL: 3
REVIEW: FAIL

## Review findings (round 4, gate (quick))

gate: output in /home/user/pl3/.feature-flow/lanes/parallel-lanes/lane-1/.feature-flow/state/gate-parallel-lanes.log
gate: attempt output in /home/user/pl3/.feature-flow/state/gate-attempts/gate-parallel-lanes.log.d/tmpgtt41rdd.log
gate: Build: python -m build --wheel && npm --prefix studio run typecheck
gate: Quick: python -m pytest tests/consistency $(git diff --name-only --diff-filter=d d1e41bf -- "tests/*test_*.py") -q -x -p no:cacheprovider
gate: Lint: black --check src/ tests/ && mypy src/ --ignore-missing-imports --no-strict-optional && python scripts/check_file_size.py && python scripts/check_no_mirror_reads.py && python scripts/gen_test_index.py --check && lint-imports && bandit -q -r src/ -ll -x src/sky_tower_data/ && python scripts/check_adapters.py && python scripts/check_entry_points.py
gate: Lint failed after 1s. the last lines of its output:
would reformat /home/user/pl3/.feature-flow/lanes/parallel-lanes/lane-1/src/sky_tower_orchestrator/supervisor/scheduler.py
would reformat /home/user/pl3/.feature-flow/lanes/parallel-lanes/lane-1/tests/dag_goals/test_mixed_isolation.py

Oh no! 💥 💔 💥
2 files would be reformatted, 787 files would be left unchanged.

## Review findings (round 5, single review)

Review round 3 of ticket 03 ($END = 0827e51 = HEAD). Worktree clean before and after; probes in /tmp/rv03r4.

SPEC
- Part A (test_lane_groups, check_file_size, tests/runner_supervisor + tests/dag_goals): MET (conductor)
- Part B (test_spawn_workspace, tests/db/test_run_history_identity): MET (conductor)
- Part C (test_pty_host_project_root, vitest spawnEnv, studio typecheck, tsc node config): MET (conductor)
- Part D (test_worktree_isolation, test_isolation): MET (conductor); re-ran with test_mixed_isolation: 27 passed.
- Part E (test_mixed_isolation, test_parallel_states_schema + test_fan_out): MET (conductor)
- acceptance: failures are Story 1 attempts==1, Story 2 mixed-default (ticket 11), Stories 5-7; none charged here.
- earlier findings: round 3 #1 (aborted drain leak) fixed; #2 (symlink) fixed; round 4 (black) fixed.
- scope: OK. test first: OK (fa20cf0 before 9ffe752).

QUALITY
1. blocker supervisor/lane_registry.py (wait_turn) with scheduler.py's abort release: a task waiting its turn still spawns its agent after the run was aborted, in the shared tree beside another goal's overlapping running task. The abort release removes the waiter's placement; wait_turn wakes, finds `mine` None and returns True before checking stop(); _worker calls spawn_fn. Probe /tmp/rv03r4/probe_abort_waiter.py (non-git folder; other goal's shared placement holds src/shared.py; waiter on src/shared.py; quick task on src/api.py whose spawn sets abort): 3/3 runs `waiter spawns after abort: [('sched-…#1', True)]`. Orphan agent, claimed task, completion to an unread queue. Fix: in wait_turn a key that disappears while waiting returns False; check stop() before returning True; _worker checks abort_check() after wait_turn and before spawn_fn. Test: abort while a task waits behind another goal's overlapping shared task; spawn_fn never called for it.
2. minor scheduler.py (abort release): removes a running shared task's placement while its agent may still be alive until abort kills it; another goal may claim the shared tree in that window. Acceptable if abort always kills terminals; note it in a comment/docstring.

LEVEL: 3
REVIEW: FAIL
