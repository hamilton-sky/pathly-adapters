# parallel-lanes — Spec

Round three of `tower/features/chief-autopilot/` ("Round three: parallel lanes in worktrees" in
its `map.md`): several builders run at once.

## Problem

The person asked (2026-10-26, again 2026-12-21) for parallel lanes "where some tasks share a tree
(e.g. backend+frontend) and some get separate worktrees, to run multiple builders at once". On
master `11bd2ba` a goal's tasks almost never run side by side:

- Shared-tree parallelism exists only in `goal-loop` (`DRAINING`, `AuditedLaneIsolation` in
  `supervisor/lane_partition.py`), and only while every ready task declares `files` and no two
  client-chosen lanes overlap. One undeclared task or one badly-laned pair turns the whole drain
  serial.
- `WorktreeIsolation` (`supervisor/isolation.py`) is a stub that raises; `isolation: worktree`
  drains serially (`fan_out._resolve_isolation`).
- The spawn's folder is always `state.project_root` (`terminal._run_stage_via_terminal` puts it
  in the `TERMINAL_SPAWN` payload), although both spawn hosts honour `cwd`.
- A loop task's proof (`supervisor/task_proof.py`) checks the floor, the frozen text and the
  check blocks, but not the footprint: a builder can edit files outside its `files`.
- `supervisor/file_claims.py` is keyed by the feature scope and refreshes a same-scope claim, so two
  goals of one feature skip the overlap check, and the first to finish drops the other's claim.
- There is no merge back (fan-in), no worktree cleanup, and team-build's `BUILDING` is one builder.

## Goal and the bar

Tasks whose declared files do not overlap build side by side in the one working tree. A task that
overlaps another task (or declares no files, or is marked `Isolation: worktree`) builds in its own
git worktree, and the supervisor merges it back one task at a time, behind the build gate. Each
task's footprint is enforced.

**The bar.** `python -m pytest tests/dag_goals/test_parallel_lanes_acceptance.py -q -p
no:cacheprovider` passes with a fake spawn host and fake agents, a real temporary git repo, and the
server in process:

- a loop goal with a backend task (`src/`), a frontend task (`studio/`) and two tasks that overlap
  on one file runs all four builders at once: the two disjoint ones in the shared tree, the
  overlapping pair in their own worktrees, observed concurrently;
- a task that edits a file outside its `files` is sent back;
- the two worktree tasks are merged one at a time behind `verify.build`, and the goal lands in the
  project tree with every task's change;
- a planted merge conflict rebuilds the task once from the new head, and a second conflict parks
  the goal for the person;
- the worktrees and lane branches are gone after `DONE`;
- two goals of one feature with overlapping files do not both run in the shared tree.

And `python -m pytest tests/ -q -p no:cacheprovider` passes in full.

## Stories

### Story 1: A task stays inside its files

**As** the person, **I want** a builder that edits a file its task did not declare to be sent
back, **so that** declared footprints are a guarantee and not a hope.

- [ ] A loop task that declares `files` and whose attempt changes a path outside them (and
  outside what the builder stage may always write, its feedback files and the server's exports)
  fails that attempt, even when its agent reported success.
- [ ] The failed attempt's `fail_reason`, and the next attempt's prompt, contain a `## Footprint`
  section that names every such path.
- [ ] While two shared-tree tasks run at the same time, a path the other task declared is not
  charged to this task.
- [ ] A task that declares no `files` is not footprint-checked.

### Story 2: Disjoint tasks share the tree, overlapping tasks get their own worktree

**As** the person, **I want** several builders of one goal running at once, **so that** a goal
with independent backend and frontend work does not wait task by task.

- [ ] In a `goal-loop` run (default `isolation: mixed`), ready tasks whose `files` are disjoint
  from every other ready or running task's run at the same time in the project tree
  (`TERMINAL_SPAWN.cwd` is the project root).
- [ ] Two ready tasks whose `files` overlap both run at the same time, each in its own worktree
  (`TERMINAL_SPAWN.cwd` is `<root>/.sky-tower/lanes/<goal>/<task>`), on branch
  `tower/<goal>/<task>`.
- [ ] A task with no `files`, or whose text has a line `Isolation: worktree`, runs in its own
  worktree.
- [ ] At most `max_workers` tasks run at once (4 unless the flow's `parallel_states` entry says
  otherwise).
- [ ] Every `TERMINAL_SPAWN` carries `project_root` (the main project root), and the spawned
  process's `SKY_TOWER_PROJECT_ROOT` is that root, also for a worktree task.
- [ ] In a project that is not a git repository with at least one commit, tasks that would get a
  worktree run in the shared tree one overlap group at a time instead, and the run goes on.

### Story 3: Worktree tasks merge one at a time behind the build gate

**As** the person, **I want** the supervisor, not an agent, to merge worktree work, **so that**
nothing reaches the goal's result unless it merged cleanly and built.

- [ ] A worktree task's proof (floor, footprint, check blocks) runs in its worktree.
- [ ] A proven worktree task is committed on its branch and merged with `git merge --no-ff` into
  the integration branch `tower/<goal>/integration`, one task at a time per goal.
- [ ] With `verify.build` set, the integration branch advances only when `verify.build` exits 0
  in the integration worktree; when it is not set the merge alone decides.
- [ ] A merge conflict or a red `verify.build` fails the attempt with a `## Merge` section naming
  the conflicting paths or the build output, and the task runs once more in a worktree cut from
  the new integration head.
- [ ] A second conflict or red build of the same task parks the run (`status: parked`,
  `error_kind: lane_merge`) with a human escalation naming the task and its branch.

### Story 4: The goal lands in the person's tree

**As** the person, **I want** the goal's work to appear in my working tree when the drain ends,
**so that** the join gates and I see the whole result in one place.

- [ ] When the drain ends, the integration branch's changes since its base are applied to the
  project tree as uncommitted changes: `HEAD` and the index are unchanged, and no commit is made on
  the person's branch.
- [ ] The join gates (`floor_gate`, `task_checks`, `verify.test` via `command_gate`) then run on the
  project tree, which holds every task's change (shared-tree and worktree).
- [ ] When the project tree moved so that the changes do not apply cleanly, nothing is applied,
  the branch `tower/<goal>/integration` is kept, and the run parks (`error_kind:
  lane_landing`) with a human escalation that names the branch.

### Story 5: Lanes leave nothing behind

**As** the person, **I want** worktrees and lane branches removed when a goal ends, **so that**
my repository does not fill up with Sky Tower's scratch work.

- [ ] After a goal run reaches `DONE`, `git worktree list` shows no path under `.sky-tower/lanes/`,
  and no branch `tower/<goal>/...` is left.
- [ ] The same holds after the run is aborted or ends in error, except an integration branch left
  for the person (Story 4).
- [ ] A failed task's worktree stays on disk until its goal's run ends.
- [ ] At server start, lane worktrees of runs that are no longer alive are removed.
- [ ] `.sky-tower/lanes/` is listed in the repository's `info/exclude`, so lane folders never show
  in `git status` or in a proof's snapshot.

### Story 6: Goals of one feature never share files in the shared tree

**As** the person, **I want** two goals of one feature that touch the same files kept apart,
**so that** two goals never write one file in one tree.

- [ ] Starting a `single` or `team` goal whose files overlap a running goal of the same feature is
  refused with `reason: project_busy` and `holder` set to the other goal's id.
- [ ] When either of two goals of one feature ends, the other goal's claim is still held.
- [ ] A `loop` goal is never refused for overlap: its tasks that overlap a running task or another
  goal's claim run in their own worktrees instead.

### Story 7: A planner cannot turn parallelism off

**As** the person, **I want** a decompose to declare what each task writes, **so that** one
undeclared task does not silently serialise or isolate the whole goal.

- [ ] A planner run's `POST /comms/post` of a `type: task` with no `files` (absent, `null` or `[]`)
  is refused with HTTP 422 and nothing is stored.
- [ ] A task post by the person, the chief or any other role without `files` is stored as before.

### Story 8: The person and the chief see the lanes

**As** the person or the chief, **I want** to see which tasks run now, where, and what waits to
merge, **so that** I can tell a parallel run from a stuck one.

- [ ] `GET /runs/<run_id>` of a live fan-out run has a `lanes` object: the running tasks with
  `place` (`shared` or `worktree`), and the merge queue.
- [ ] A chief's run token can read it (`tower api GET /runs/<run_id>`).
- [ ] Studio's run detail page shows the lanes.

### Story 9: Several builders in team-build

**As** the person, **I want** a team-build goal's `BUILDING` to drain the task DAG in lanes when I
opt in, **so that** reviewed work gets the same speed.

- [ ] With a project-scoped `team-build` flow definition whose YAML adds
  `parallel_states: {BUILDING: {isolation: mixed}}` (stored with
  `db.queries.flow_defs.upsert_flow_definition(get_db(root), root, "team-build", "", <yaml>)`, see
  Interfaces), a team goal's `BUILDING` runs the goal's ready tasks in lanes; without it (the
  packaged `team-build.flow.yaml`), `BUILDING` is one builder as today.
- [ ] The reviewer is spawned once, after the lanes landed, and reviews the joined result.
- [ ] A `BUILDING` entered again after a failed review, with no ready task, runs the one builder
  spawn as today, so the review's failures are fixed.

### Story 10: Each new worktree is set up before anything runs in it

**As** the person, **I want** to name a command (installing dependencies, say) that the supervisor
runs in every new worktree, **so that** agents' checks and `verify.build` in a worktree do not go
red only because the worktree has nothing installed.

- [ ] With the app setting `lanes.setup` set (`PUT /db/settings/lanes.setup`), the command runs
  once in each new lane worktree before its agent is spawned, and once in the integration worktree
  before `verify.build` runs there; the agent finds what the command wrote in its `cwd`.
- [ ] A retry of a worktree task that reuses its worktree does not run the command again; a
  worktree cut again from the new integration head (after a merge failure) runs it again.
- [ ] Shared-tree tasks (in the project root) never run it; with `lanes.setup` unset or blank
  nothing runs and lanes behave as without this story.
- [ ] A command that exits non-zero, times out or cannot start spawns no agent for that task and
  parks the run (`status: parked`, `error_kind: lane_setup`) with a human escalation that holds the
  worktree folder and the command's output; the worktree is kept until the goal ends.
- [ ] A command that leaves a change git would commit (a file that is not git-ignored) is treated
  as a failure the same way, and the escalation names that file.

## Scope

In: the 15 items of the brief (footprint, goal-keyed claims, server lanes, the decompose refusal,
the spawn folder, `WorktreeIsolation`, mixed lanes, proof in the worktree, fan-in, landing, across
goals, cleanup, the lanes view, team-build lanes, docs and acceptance), and the person's later
decision: a per-worktree setup command, `lanes.setup` (Story 10).

Not in scope:

- The autopilot driver, grants and budgets, notices pushed into the chief's tab, the
  verified-completion-rate record: round four (`tower/features/chief-autopilot/map.md`).
- A private DB or FSM port per worktree: the DB and server stay shared.
- Agents resolving merge conflicts.
- Round two's cleanup tickets 26-29 (stalls to the person, the Studio chief tab, the consult UI,
  their docs), built in another thread: this plan does not touch their files.
- Caching or sharing installed dependencies between worktrees; a setup for the project tree or
  for shared-tree tasks.
- A real claude or codex in the acceptance test.

## Happy path

1. The person (or chief) starts a `loop` goal of four tasks: A writes `src/api.py`, B writes
   `studio/src/app.tsx`, C and D both write `src/shared.py`.
2. `DRAINING` drains through `MixedIsolation`. A and B are disjoint from everything: they spawn
   with `cwd` = the project root. C and D overlap each other: the first worktree acquire of the goal
   cuts the integration base (a commit of the project's working tree), creates the integration
   worktree, and C and D each get a worktree cut from the integration head. Four builders run.
3. Each task's attempt is proven in its own folder (floor, footprint, checks).
4. C is proven first: the supervisor commits C's worktree, takes the goal's merge lock, merges
   `tower/<goal>/C` into the integration worktree with `--no-ff --no-commit`, runs `verify.build`
   there, commits. Then D the same way.
5. The frontier is empty. The supervisor applies `git diff <base> <integration head>` to the project
   tree: A's and B's changes are already there; C's and D's arrive as uncommitted changes.
6. The `DRAINING->DONE` gates run on the project tree. The run reaches `DONE`; the lane worktrees
   and branches are removed.

Main failure path: D's merge conflicts with C's → `git merge --abort`, D's attempt fails with a
`## Merge` section, D's worktree is cut again from the new head and D runs once more. A second
conflict parks the run for the person (`error_kind: lane_merge`).

## Edge cases

| Trigger | Expected behaviour | Handled in ticket |
|---|---|---|
| A builder edits a file outside its `files` | Attempt fails; `## Footprint` names the path; retried | 01 |
| Two shared-tree tasks run at once, one edits the other's declared file | Not charged to the first (paths declared by overlapping windows are left out, as the floor scan does) | 01 |
| A task declares no `files` | No footprint check; in `mixed` it runs in a worktree; in `lane` it runs alone | 01, 03, 08 |
| Two goals of one feature, overlapping files, `single`/`team` | The second is refused `project_busy`; ending either keeps the other's claim | 02 |
| Client lanes put overlapping tasks in different lanes (`lane` isolation) | Server lanes put them in one lane; only they wait, the rest still run in parallel | 03 |
| A new ready task overlaps two running tasks of different lanes | It waits until neither runs | 03 |
| A planner posts a task without `files` | 422, nothing stored | 04 |
| Studio or `tower-pty-host` gets a spawn with `project_root` | Child `SKY_TOWER_PROJECT_ROOT` = `project_root`; a payload without it keeps today's `cwd` | 06 |
| Retry of a worktree task (same lease, proof failed) | The same worktree and branch are reused, not recreated | 07 |
| The project is not a git repo, or has no commit | No worktree; tasks that would need one run in the shared tree one overlap group at a time; logged | 07, 08 |
| A task depends on a worktree task that has not landed yet | It runs in a worktree cut from the integration head (which holds that work) | 08 |
| A worktree task depends on a shared-tree task that finished after the integration base was cut | The integration branch is refreshed with the project tree before the worktree is cut | 07 |
| The refresh itself conflicts | The run parks for the person (`lane_merge`) | 07, 10 |
| A worktree task changed nothing | Nothing to commit or merge; the task completes | 10 |
| Merge conflict or red `verify.build`, first time | `git merge --abort`; attempt fails with `## Merge`; the worktree is cut again from the new head | 10 |
| Second conflict or red build of the same task | Run parks, `error_kind: lane_merge`, human escalation, worktree kept | 10 |
| `verify.build` unset | The merge alone decides | 10 |
| No git identity configured | Commits are made with `-c user.name=Sky-Tower -c user.email=tower@localhost` | 10 |
| The person's tree moved and the landing does not apply | Nothing applied; branch kept; run parks `lane_landing` with the branch named | 11 |
| A run is aborted mid-drain | All lane worktrees and branches of the goal removed when the run ends | 13 |
| Server restarts with lane folders on disk | Orphan worktrees swept at start; integration branches are never deleted by the sweep | 13 |
| A loop goal starts while a `single` goal holds an overlapping claim | The loop goal runs; its overlapping tasks run in worktrees | 12 |
| Team-build `BUILDING` re-entered after a failed review with no ready task | The one builder spawn runs, as today | 16 |
| `lanes.setup` unset or blank | No setup runs anywhere | 18 |
| `lanes.setup` fails (non-zero exit, timeout, cannot start) in a new worktree | No agent spawned for that task; run parks `lane_setup` with the folder and output; worktree kept | 18 |
| `lanes.setup` fails in the integration worktree | The acquiring task is refused the same way; `verify.build` never runs in an unset-up tree | 18 |
| `lanes.setup` leaves a file git would commit | Treated as a failed setup naming the file, so it never rides into a merge or the landing | 18 |
| A retried worktree task reuses its worktree | Setup is not run again; a recut worktree runs it again | 18 |

## Design

```
 ready frontier ──► MixedIsolation.acquire(task)
                      │ disjoint from running + other ready,
                      │ files declared, no `Isolation: worktree`
                      ├──────────────► shared tree (cwd = project root)
                      │ else
                      ▼
               WorktreeIsolation ── integration base: commit-tree(snapshot(project))
                      │             worktree .sky-tower/lanes/<g>/<t> on tower/<g>/<t>
                      │ new worktree: lanes.setup (fail ─► park lane_setup)
                      ▼
 lane_workspace.bind(run_id, ws) ──► TERMINAL_SPAWN {cwd: ws.cwd, project_root}
                      │
 task_proof (in ws.cwd: floor, footprint, checks)
                      │ proven, worktree
                      ▼
 lane_merge (per-goal lock): commit ─► merge --no-ff --no-commit
                      │ into .sky-tower/lanes/<g>/integrate ─► verify.build
                      │ green: commit, head advances
                      │ conflict / red: abort ─► attempt fails ─► recut once
                      │                          second time ─► park lane_merge
                      ▼
 drain ends ──► lane_land: git diff base..integration | git apply
                      │ clean ─► join gates on project tree ─► DONE ─► cleanup
                      │ not clean ─► branch kept, park lane_landing
```

New modules (supervisor/ unless noted), each one concern:

- `task_footprint.py` — the paths a task's attempt changed outside its `files` (01).
- `goal_claims.py` — the goal-keyed claim gate moved out of `goal_executor.start_goal_run` (02).
- `lane_groups.py` — server-derived lanes: overlap groups over ready and running tasks (03).
- `lane_workspace.py` — `run_id` → `TaskWorkspace` binding; the spawn's folder and prompt note (05).
- `lane_git.py` — every git command lanes run (worktree add/remove/lock/unlock/list/prune, refs and
  branches, commit, merge and abort, diff/apply, exclude), built whole in 07 and called by 10, 11, 13.
- `worktree_isolation.py` — the real `WorktreeIsolation`, integration base and refresh (07).
- `mixed_isolation.py` and `lane_registry.py` — per-task placement; the process-wide record of
  running placements and merge queues (08).
- `lane_merge.py` — fan-in, wrapped around the spawn in `drain.drain_frontier` (10).
- `lane_land.py` — landing at the end of a drain (11).
- `lane_cleanup.py` — removal at goal end and the start-up sweep (13).
- `lane_setup.py` — runs `lanes.setup` in a new lane or integration worktree (18).

### Decisions

- **Where a worktree task's folder reaches the spawn** — options: (A) a `run_id`-keyed binding
  (`lane_workspace.bind`) the scheduler sets around each spawn and `_run_stage_via_terminal`
  reads; (B) a new `workspace` argument on every `spawn_fn`. Chosen: A. Why: `spawn_fn` has one
  positional signature that every fake spawn in the tests implements; B would break them all and
  `terminal.py` is at 398 lines.
- **Integration head** — options: (A) the brief's assumption, a branch from the project's `HEAD`
  at goal start; (B) merge each proven worktree task straight into the project tree under a lock;
  (C) a branch whose base is a commit of the project's working tree (`proof.tree.snapshot` +
  `git commit-tree -p HEAD`), cut when the goal's first worktree task starts, refreshed with a new
  snapshot commit (parent: the previous base) before each later worktree is cut. Chosen: C. Why: A
  hides the person's and the shared-tree tasks' uncommitted work from every worktree agent, so its
  checks run against a different tree; B runs `verify.build` in a tree other agents are editing at
  that moment, so a red build could be anyone's. C keeps the brief's integration worktree and
  lets worktree tasks see the tree as it is.
- **How the goal lands** — options: (A) `git merge --no-ff` of the integration branch into the
  person's branch; (B) `git apply` of `git diff --binary <latest base> <integration head>` to the
  working tree, after `git apply --check`. Chosen: B. Why: the person decided goal work lands in the
  working tree; shared-tree tasks land as uncommitted changes today, and A would put commits the
  person did not make on their branch and fail on their uncommitted changes. Plain `git apply`
  touches neither the index nor `HEAD` (docs: https://git-scm.com/docs/git-apply).
- **Ignoring `.sky-tower/lanes/`** — options: (A) the supervisor edits the project's `.gitignore`;
  (B) it adds the line to `$GIT_COMMON_DIR/info/exclude`. Chosen: B (and this repo's own
  `.gitignore` gets the line too). Why: B never changes a tracked file of the person's (so no diff
  for the floor gate to read), and it is git's place for patterns one user's workflow needs (docs:
  https://git-scm.com/docs/gitignore).
- **Server lanes** — options: (A) write a derived `lane` into the task row at post time; (B)
  derive overlap groups each scheduling round from the ready and running tasks' `files`. Chosen:
  B. Why: groups change as the frontier grows; A would need to rewrite other rows' lanes on every
  post. A client `lane` still joins tasks into one group (a planner's explicit "run these one at a
  time" is kept); it can no longer split overlapping tasks apart.
- **Which tasks get a worktree in `mixed`** — a task goes to a worktree when its `files` overlap
  another ready or running task's of any goal in the same project, or another goal's active claim,
  or files the goal's integration branch changed and has not landed, or when it depends on a
  worktree task that has not landed, declares no `files`, or has the line `Isolation: worktree`;
  else the shared tree. Why: overlapping tasks are the ones that would otherwise wait, and
  the dependency and integration rules keep a shared-tree task from missing work only the
  integration branch holds.
- **team-build opt-in** — options: (A) a new app setting; (B) a new packaged flow
  `team-build-lanes`; (C) the flow's own `parallel_states.BUILDING` entry, in a project-scoped
  `team-build` row of `flow_definitions` (the DB row `fsm_ops._load_flow` reads for the run's
  project before the packaged file; written by `upsert_flow_definition` with the project root, or
  by Studio's flow editor). Chosen: C. Why: it needs no new switch, is per flow (the brief allows
  "per goal or flow setting"), and the packaged team-build stays one builder by default.
- **Lane setup** (the person's decision, 2026-12-21) — options for where `lanes.setup` runs:
  (A) inside `WorktreeIsolation` right after a worktree is added, before `acquire` returns it;
  (B) as a first step of the spawn wrapper, before the agent. Chosen: A. Why: the integration
  worktree has no spawn of its own, so only A also covers it before `verify.build`, and A keeps
  "once per new worktree" in the one place that knows a worktree is new (a retry's re-`acquire`
  does not recreate it). A failure reuses the refused-lease park path of a refresh conflict.
  Options for what setup may leave behind: (A) anything; (B) only git-ignored files, else it
  fails. Chosen: B. Why: `lane_merge` commits everything in a worktree and the landing applies
  it to the person's tree, so a non-ignored setup output would ride into the goal's result.
  Setting store and runner are `verify.build`'s (`_get_setting`, `proof.command.run_command`,
  `verify.timeout_seconds`): no new route or write path.
- **Lanes view** — options: `GET /runs/<run_id>` or `GET /chief/notices`. Chosen: `GET
  /runs/<run_id>`. Why: the Monitor's run page and the chief (`tower api`) both read it already;
  notices are for runs that ended.
- **Docs** — the brief's item 15 is its own ticket (17), which the person approved; docstrings a
  ticket makes false are fixed in that ticket.

## Interfaces

- `POST /comms/post` (planner run token, `type: task`, `files` absent, `null` or `[]`) → 422
  `{"error": "task declares no files", "reason": "a decompose must post each task with the files
  it will write", "task": "<first line>"}`; nothing stored. Any other caller: unchanged.
- Task text: a line `Isolation: worktree` puts the task in its own worktree.
- Flow YAML `parallel_states.<STATE>.isolation`: `lane | serial | worktree | mixed` (`mixed` is
  new; `worktree` now means every task in its own worktree, no warning). `max_workers` defaults to
  4 for `mixed` and `worktree`. Packaged `goal-loop.flow.yaml`: `DRAINING: {isolation: mixed}`.
- `TERMINAL_SPAWN` payload: `cwd` is the task's folder; new key `project_root`, always the main
  project root. Spawn hosts (Studio `terminal:register-runner` / `buildSpawnEnv`, `tower-pty-host`
  `_child_env`): `SKY_TOWER_PROJECT_ROOT` = `project_root`, else `cwd`.
- A worktree task's prompt ends with a `## Your working folder` section naming the worktree path
  and saying the board, the server and `<project_root>` calls stay with the main project root.
- Names: `<goal>` and `<task>` are the first 8 characters of the goal's and the task's ids.
  Worktree `<root>/.sky-tower/lanes/<goal>/<task>` on branch `tower/<goal>/<task>`; integration
  worktree `<root>/.sky-tower/lanes/<goal>/integrate` on branch `tower/<goal>/integration`. The
  integration branch's latest base commit is kept in the ref `refs/tower/<goal>/base`.
- `supervisor.isolation.WorktreeIsolation(goal_id, project_root, max_workers=4)`, `supervisor.mixed_isolation.
  MixedIsolation(board, scope, goal_id, max_workers=4, all_worktree=False)`: the `Isolation`
  protocol (`acquire(task, state) -> TaskWorkspace`, `release(ws, success=...)`,
  `max_concurrency(ready_lanes)`), plus `assign_lanes(ready, running) -> {task_id: lane}`.
- team-build opt-in (Story 9): a `flow_definitions` row named `team-build` for the project,
  written with `sky_tower_orchestrator.db.queries.flow_defs.upsert_flow_definition(conn, project_root,
  "team-build", "", flow_yaml)` (`conn = sky_tower_orchestrator.db.connection.get_db(project_root)`),
  where `flow_yaml` is the packaged `team-build.flow.yaml` text plus
  `parallel_states: {BUILDING: {isolation: mixed}}`. `fan_out.load_flow_config("team-build",
  project_root)` (through `fsm_ops._load_flow`) reads that row before the packaged file, so the
  run's `BUILDING` takes the fan-out branch. No new route or setting; `PUT /flows/<name>` writes a
  global (not project) row and is not the opt-in path this plan tests.
- Settings read: `verify.build` (fan-in), `verify.test` (join, as today), `floor.enabled`, and
  the new `lanes.setup` (a command; unset or blank = skip), written like the others with
  `PUT /db/settings/lanes.setup`. `supervisor.lane_setup.run_setup(folder)` runs it and raises
  `supervisor.lane_setup.LaneSetupFailed` (`folder`, `exit_code`, `output`).
- Fail and park signals: a task attempt's `fail_reason` holds `## Footprint` or `## Merge`
  sections; a parked run has `error_kind` `lane_merge`, `lane_landing` or `lane_setup` and a human
  escalation on the goal's board.
- `GET /runs/<run_id>` gains `lanes`: `null` for a run with no live fan-out, else
  `{"max_workers": int, "running": [{"task_id", "text", "place": "shared"|"worktree", "path",
  "branch"}], "merge_queue": [{"task_id", "state": "waiting"|"merging"}]}`.
- `start_goal_run(...)` refusal `{"ok": false, "reason": "project_busy", "holder": <goal id or
  claim key>}` for `single`/`team` goals only.
- `supervisor.lane_cleanup.sweep_lanes()` runs at server start.

## Migration and compatibility

- `goal-loop` changes from `lane` to `mixed` (ticket 11): on a git project, a task without `files`
  now runs in a worktree and its work lands at the drain's end instead of in place. On a
  non-git project it behaves as `lane` with server lanes.
- `isolation: lane` keeps the shared tree only, now with server lanes instead of the all-or-nothing
  audit (`audit_lane_partition` stays as a report).
- `file_claims` keys change from feature scope to goal id; the in-memory registry is cleared on
  restart anyway, so there is nothing to migrate.
- The `TERMINAL_SPAWN` field is additive; a spawn host without it keeps today's behaviour.

## Risks

- Worktrees have no installed dependencies (`node_modules`, a venv) unless the person sets
  `lanes.setup` (Story 10); without it a `verify.build` that needs them goes red in the
  integration worktree on real projects. A slow setup (a full `npm ci`) delays each worktree
  task's start; caching is out of scope.
- Abort removes merged-but-unlanded work (the brief says remove on abort). The escalation path
  (park) keeps branches; abort does not.
- Concurrent git commands in sibling worktrees share one object store; git documents only a low
  risk from concurrent `git gc` (docs: https://git-scm.com/docs/git-gc). Lane worktrees are locked
  while an agent runs (`git worktree lock`), so a sweep cannot remove one mid-run.
- Files at the 400-line ratchet: `scheduler.py` (399), `terminal.py` (398), `fan_out.py` (395),
  `task_proof.py` (382), `goal_executor.py` (baseline 492). Each ticket that touches one names how
  it stays inside.
- Round two's cleanup tickets 26-29 run in another thread and may touch the root and layer
  `CLAUDE.md`s and Studio's Monitor: ticket 17 and ticket 15 re-read those files before editing.

## UI

Studio's run detail page (`RunDetailPage`) gets a **Lanes** tab, shown when `lanes` is not null:

```
┌ Lanes ─────────────────────────────────── 3 of 4 workers ┐
│ RUNNING                                                    │
│  ● shared    a1b2c3d4  Add the parser endpoint             │
│  ● shared    e5f6a7b8  Show the parser page                │
│  ● worktree  c9d0e1f2  Rename shared helpers               │
│              .sky-tower/lanes/0f1e2d3c/c9d0e1f2               │
│              tower/0f1e2d3c/c9d0e1f2                      │
│ MERGE QUEUE                                                │
│  merging     11223344  Move the shared constants           │
│  waiting     55667788  Split shared.py                     │
└────────────────────────────────────────────────────────────┘
```

Empty states: "No task is running" and "Nothing waits to merge".
