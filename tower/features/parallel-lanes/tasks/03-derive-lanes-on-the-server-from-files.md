# Derive lanes on the server from the tasks' files

Type: task
Status: open
Blocked by: —
Test first: yes
Level: 3
Builder: backend
Touches: src/sky_tower_orchestrator/supervisor/lane_groups.py (new), src/sky_tower_orchestrator/supervisor/scheduler_status.py (new), src/sky_tower_orchestrator/supervisor/scheduler.py, src/sky_tower_orchestrator/supervisor/lane_partition.py, tests/dag_goals/test_lane_groups.py (new), tests/runner_supervisor/test_fan_out.py, tests/INDEX.md, tests/dag_goals/INDEX.md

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

## Not in this ticket

- Placing overlapping tasks in worktrees (`mixed`): ticket 08. With `lane` isolation overlapping
  tasks still wait for each other in the one tree.
- Refusing a decompose task without `files`: ticket 04.

## Done when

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
$ python -m pytest tests/dag_goals/test_lane_groups.py -q -p no:cacheprovider
exit 0
prints passed
$ python scripts/check_file_size.py
exit 0
$ python -m pytest tests/runner_supervisor tests/dag_goals -q -p no:cacheprovider
exit 0
```

## Reference

- spec.md § Decisions ("Server lanes"), § Edge cases
- `src/sky_tower_orchestrator/supervisor/scheduler.py` (`scheduler_loop`: search `ready_lanes =`)
- `src/sky_tower_orchestrator/supervisor/file_claims.py` (`overlaps`)
- `tests/runner_supervisor/test_fan_out.py` (`_drain_parallel`, `_max_concurrent`)

## Answer
