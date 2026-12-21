# Prove a worktree task in its worktree

Type: task
Status: open
Blocked by: 01, 05, 07
Test first: yes
Level: 3
Builder: backend
Touches: src/sky_tower_orchestrator/supervisor/task_proof.py, src/sky_tower_orchestrator/supervisor/task_footprint.py, tests/dag_goals/test_task_proof_worktree.py (new), tests/INDEX.md, tests/dag_goals/INDEX.md

Brief item 8. `task_proof._begin` and `wrap` snapshot `state.project_root`, and `_judge` scans and
runs the check blocks there. A worktree task changes its worktree, not the project tree, so its
proof would see nothing (or another task's work).

1. `task_proof`: the folder a task is proven in is `lane_workspace.folder(run_id,
   state.project_root)` (ticket 05): `_begin` snapshots it and opens the window with it as `root`
   (so a worktree task's window never overlaps a shared-tree task's), `wrap` takes the after
   snapshot there, and `_judge` passes it to the floor scan, the footprint check (ticket 01) and
   `run_task_checks`.
2. The floor scan's `protected` and `may_change` and the footprint's exemptions are repo-relative
   paths computed from the run's storage folder under the main project root
   (`_proof.board_home(storage)`, `stage_writes(storage, "builder")`): check that they still name
   the right paths when the scanned root is the worktree, and make them relative to the main
   project root if they are not.
3. `task_proof.py` must stay at or under 400 lines (ticket 01 added its call).

The `TASK_PROOF` event and the `task_checks` join gate are unchanged: a proven worktree task is not
run again at the join.

## Not in this ticket

- Committing and merging the proven worktree: ticket 10.

## Done when

- `python -m pytest tests/dag_goals/test_task_proof_worktree.py -q -p no:cacheprovider` passes and
  covers, with a real `WorktreeIsolation` on a temporary git repo and a fake spawn that writes into
  its bound folder: a worktree task whose check block passes in the worktree is proven while the
  project tree is untouched; a check that only passes against a file the agent wrote in the
  worktree passes; a worktree task that writes outside its `files` fails with `## Footprint`; a
  worktree task that deletes a test fails the floor scan; a shared-tree task running at the same
  time is not charged with the worktree task's paths, nor the other way round.
- `python scripts/check_file_size.py` passes.
- All existing tests under `tests/dag_goals` still pass.

```check
$ python -m pytest tests/dag_goals/test_task_proof_worktree.py -q -p no:cacheprovider
exit 0
prints passed
$ python scripts/check_file_size.py
exit 0
$ python -m pytest tests/dag_goals -q -p no:cacheprovider
exit 0
```

## Reference

- spec.md § Story 3 (first criterion)
- `src/sky_tower_orchestrator/supervisor/task_proof.py` (`_begin`, `wrap`, `_judge`, `_scan`)
- `src/sky_tower_orchestrator/fsm/gates/_proof.py` (`board_home`, `stage_writes`, `storage_rel`)

## Answer
