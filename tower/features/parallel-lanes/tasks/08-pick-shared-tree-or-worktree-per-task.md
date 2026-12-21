# Pick the shared tree or an own worktree per task (`isolation: mixed`)

Type: task
Status: parked (folded into 03)
Blocked by: 03, 05, 07
Test first: yes
Level: 3
Builder: backend
Touches: src/sky_tower_orchestrator/supervisor/mixed_isolation.py (new), src/sky_tower_orchestrator/supervisor/lane_registry.py (new), src/sky_tower_orchestrator/supervisor/fan_out_isolation.py (new), src/sky_tower_orchestrator/supervisor/fan_out.py, src/sky_tower_orchestrator/fsm/state.py, tests/dag_goals/test_mixed_isolation.py (new), tests/runner_supervisor/test_fan_out.py, tests/fsm_flows/test_parallel_states_schema.py, tests/INDEX.md, tests/dag_goals/INDEX.md

Brief item 7. Add the isolation that decides per task, every time a task is acquired, whether it
builds in the project tree or in its own worktree, and caps the workers.

1. New `supervisor/lane_registry.py`: a process-wide, thread-safe record of running placements,
   keyed by the task's run id: `{run_id (the FSM run), project_root, goal_id, task_id, text, files,
   place: "shared"|"worktree", path, branch}`, with `add`, `remove`, `shared_running(project_root)`
   (the footprints in the shared tree of every run in that project) and `running(run_id)`. Ticket 10
   adds the merge queue, ticket 14 reads it.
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
     task wait by giving `assign_lanes` the overlap groups of ticket 03 for the rest of the drain.
     Log the reason once.
   - When `WorktreeIsolation` raises `LaneMergeConflict` (the integration refresh conflicted),
     `acquire` must not raise into `scheduler_loop`: it returns the project-root workspace and
     marks the lease refused in `lane_registry` (`refused(run lease) -> reason`); ticket 10's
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

## Not in this ticket

- Proving a worktree task in its worktree: ticket 09. Merging and the merge queue: ticket 10.
- Other goals' claims as running footprints: ticket 12.

## Done when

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
$ python -m pytest tests/dag_goals/test_mixed_isolation.py -q -p no:cacheprovider
exit 0
prints passed
$ python -m pytest tests/fsm_flows/test_parallel_states_schema.py tests/runner_supervisor/test_fan_out.py -q -p no:cacheprovider
exit 0
$ python scripts/check_file_size.py
exit 0
```

## Reference

- spec.md § Story 2, § Decisions ("Which tasks get a worktree in `mixed`"), § Edge cases
- `src/sky_tower_orchestrator/supervisor/fan_out.py` (`_resolve_isolation`)
- `lane_groups.py` (ticket 03), `worktree_isolation.py` (ticket 07),
  `lane_workspace.py` (ticket 05)

## Answer
