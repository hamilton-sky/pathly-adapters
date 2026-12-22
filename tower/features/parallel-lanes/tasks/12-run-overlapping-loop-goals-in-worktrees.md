# Run overlapping loop goals at once, in worktrees, instead of refusing them

Type: task
Status: parked (folded into 02)
Blocked by: 02, 11
Test first: yes
Level: 3
Builder: backend
Acceptance: python -m pytest -p tests.conftest tower/features/parallel-lanes/acceptance/test_story_6_goals_of_one_feature_never_share_files_in_the_shared_tree.py -q -p no:cacheprovider
Touches: src/sky_tower_orchestrator/supervisor/goal_claims.py, src/sky_tower_orchestrator/supervisor/file_claims.py, src/sky_tower_orchestrator/supervisor/mixed_isolation.py, tests/runner_supervisor/test_file_claims.py, tests/dag_goals/test_goals_share_no_tree.py (new), tests/INDEX.md, tests/dag_goals/INDEX.md

Brief item 11. After ticket 02 the claim gate refuses any goal whose files overlap another running
goal's, keyed per goal. A `loop` goal no longer needs that refusal: its tasks that overlap anything
running build in worktrees (ticket 08).

1. `file_claims.py`: add `register(key, files) -> None`, which records `key`'s claim under the
   module lock without the overlap check (same normalisation as `try_claim`, same-key refresh),
   so callers never touch the private `_claims` or `_lock`. `try_claim` keeps refusing an overlap
   and registering nothing. Test it in `tests/runner_supervisor/test_file_claims.py` (new tests
   only: an overlapping `register` is stored and shows in `active()`, and `try_claim` of a third
   key that overlaps it is refused with that key).
2. `goal_claims.claim` (ticket 02): for `executor: loop` (the `goal-loop` flow, whose `DRAINING` is
   `mixed` since ticket 11), never refuse for overlap; register the goal's claim with
   `file_claims.register`, so a later `single` or `team` goal that overlaps it is refused
   `project_busy`. `single` and `team` goals keep the refusal through `try_claim` (they have no
   lanes).
3. `MixedIsolation.acquire`: count every other goal's active claim (`file_claims.active`,
   excluding this goal) as a running footprint in the shared tree, so a loop task that overlaps a
   running `single` or `team` goal's files, or another loop goal's, goes to a worktree.
4. Two loop goals whose files are disjoint both run in the shared tree at once.

## Not in this ticket

- Landing conflicts between two goals that changed one file: ticket 11's park covers it (the
  later goal's branch is left for the person).

## Done when

- `python -m pytest tests/dag_goals/test_goals_share_no_tree.py -q -p no:cacheprovider` passes and
  covers, on a temporary git repo with fake spawns that hold until released: two `loop` goals of one
  feature with overlapping files both start, and the second goal's overlapping task spawns with a
  worktree `cwd` while the first's runs in the project root; two loop goals with disjoint files
  both run in the project root; a `single` goal overlapping a running loop goal is refused
  `project_busy` with `holder` = the loop goal's id; a loop goal started while an overlapping
  `single` goal runs places its overlapping task in a worktree.
- `python -m pytest tests/runner_supervisor/test_file_claims.py -q -p no:cacheprovider` passes,
  with the new `register` tests.
- All existing tests under `tests/runner_supervisor`, `tests/comms_board` and `tests/dag_goals`
  still pass.

```check
$ python -m pytest tests/dag_goals/test_goals_share_no_tree.py -q -p no:cacheprovider
exit 0
prints passed
$ python -m pytest tests/runner_supervisor/test_file_claims.py -q -p no:cacheprovider
exit 0
prints passed
$ python -m pytest tests/runner_supervisor tests/comms_board tests/dag_goals -q -p no:cacheprovider
exit 0
```

## Reference

- spec.md § Story 6, § Edge cases
- `goal_claims.py` (ticket 02), `mixed_isolation.py` (ticket 08), both in the supervisor package

## Answer
