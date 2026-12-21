# Enforce each loop task's footprint in its own proof

Type: task
Status: open
Blocked by: —
Test first: yes
Level: 3
Builder: backend
Acceptance: python -m pytest -p tests.conftest tower/features/parallel-lanes/acceptance/test_story_1_a_task_stays_inside_its_files.py -q -p no:cacheprovider
Touches: src/sky_tower_orchestrator/supervisor/task_footprint.py (new), src/sky_tower_orchestrator/supervisor/task_proof.py, tests/dag_goals/test_task_footprint.py (new), tests/INDEX.md, tests/dag_goals/INDEX.md, src/sky_tower_orchestrator/proof/tree.py

Brief item 1. `src/sky_tower_orchestrator/supervisor/task_proof.py` proves a DAG task after it reports success (floor, frozen
text, check blocks) but never compares what the attempt changed with the task's declared `files`,
so a builder can edit anything. Add the footprint check.

1. New `supervisor/task_footprint.py` with `outside(root, before, after, declared, others,
   storage) -> list[str] | None`: the paths `proof.tree.changes(root, before, after)` reports that
   are not covered by `declared` (a directory covers its subtree, as `fsm/gates/scope.py::_covered`
   does: reuse it, do not copy it), not covered by `others` (the paths declared by every task whose
   window overlapped this one: `task_proof._close_window` already returns them), not under the board
   home and not something the builder stage may always write (`board_home` and
   `stage_writes(storage, "builder")` in `src/sky_tower_orchestrator/fsm/gates/_proof.py`, as `task_proof._scan` passes them to the floor scan). Return
   `[]` when `declared` is empty (an undeclared task is not footprint-checked) and `None` when git
   cannot diff (fail open, like the rest of the proof).
2. In `task_proof._judge`, call it with the snapshots `_prove` already has, and in `_error_text`
   add a `## Footprint` section (before `## Checks`) that names each path and says to undo the
   change or ask for the task to be widened. Record the footprint result on the `TASK_PROOF` event
   next to `floor` (`record_task_proof` takes the verdict fields; add one only if it fits in that
   call, otherwise put it in the warnings list).
3. `task_proof.py` is at 382 lines and must stay at or under 400: keep the logic in
   `task_footprint.py` and the `task_proof.py` change to the call and the section text.

The retry already carries the error into the next prompt (`task_retry.resolve_task_failure`), so the
paths reach the next attempt without further work.

## Not in this ticket

- Running the proof in a worktree instead of the project root: ticket 09 Part A.
- The stage-level `scope_gate` of team flows: unchanged.

## Done when

- `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider` passes and
  covers, on a real temporary git repo through `task_proof.wrap` with a fake spawn: an attempt that
  writes only its declared file passes; one that also writes an undeclared file fails with
  `outcome: "failed"` and an `error` holding `## Footprint` and that path; a declared directory
  covers a new file below it; two overlapping windows do not charge each other's declared paths;
  a task with no `files` is not checked; a builder feedback file under the run's storage is not
  charged.
- `python scripts/check_file_size.py` passes.
- All existing tests under `tests/dag_goals` still pass (`test_task_proof.py`,
  `test_task_proof_window.py`).

```check
$ python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider
exit 0
prints passed
$ python scripts/check_file_size.py
exit 0
$ python -m pytest tests/dag_goals -q -p no:cacheprovider
exit 0
```

## Reference

- spec.md § Story 1, § Edge cases
- `src/sky_tower_orchestrator/supervisor/task_proof.py` (`_Window`, `_left_out`, `_scan`, `_judge`)
- `src/sky_tower_orchestrator/fsm/gates/scope.py` (`_covered`) and `_proof.py` beside it
- `tests/dag_goals/task_proof_support.py` (how the existing proof tests drive `wrap`)

## Answer
