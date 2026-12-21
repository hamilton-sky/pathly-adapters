# Story 6: Goals of one feature never share files in the shared tree

Type: task
Status: open
Blocked by: 11
Test first: yes
Level: 3
Builder: backend
Acceptance: python -m pytest -p tests.conftest tower/features/parallel-lanes/acceptance/test_story_6_goals_of_one_feature_never_share_files_in_the_shared_tree.py -q -p no:cacheprovider
Touches: src/sky_tower_orchestrator/supervisor/goal_claims.py (new), src/sky_tower_orchestrator/supervisor/goal_executor.py, src/sky_tower_orchestrator/supervisor/file_claims.py, tests/runner_supervisor/test_goal_claims.py (new), tests/comms_board/test_comms_goals_run.py, tests/INDEX.md, tests/runner_supervisor/INDEX.md, src/sky_tower_orchestrator/supervisor/mixed_isolation.py, tests/runner_supervisor/test_file_claims.py, tests/dag_goals/test_goals_share_no_tree.py (new), tests/dag_goals/INDEX.md

spec.md Story 6. Re-plan (2026-12-21, the person's decision: one ticket per story): this ticket folds the old tickets (numbers 02 and 12) as Part A and Part B, kept whole and in their old order. Build the parts in order. A failing check or a review finding names its part (the `### Part` heading under Done when, the `# Part` line of its check block): fix only that part.

## Part A: Key goal file claims by goal, not by feature scope (was 02)

Brief item 2. `goal_executor.start_goal_run` claims files under `scope or project_root`, and
`file_claims.try_claim` skips a claim with the same key and refreshes it. So two goals of one
feature never check each other, and the first to finish (`file_claims.release(scope)`) drops the
other's claim.

1. First write the test that shows it on master: two goals of one feature with overlapping
   `files`, both started with `executor: single` and a fake `spawn_fn`, `block=False`; the second is
   not refused today, and releasing the first drops the second's claim.
2. Move the "Cross-feature collision gate" block out of `start_goal_run` (search
   `_serialize = (`) into a new `supervisor/goal_claims.py`: `claim(conn, goal_id, scope,
   project_root) -> tuple[dict | None, Callable[[], None]]` returns the `project_busy` refusal (or
   None) and the release function. The key is the goal id. The refusal's `holder` is the other
   claim's key. `goal_executor.py` is a ratchet baseline at 492 lines: it must end shorter, not
   longer.
3. `file_claims`: rename the parameter `scope` to `key` in `try_claim`, `release` and `active`
   (docstrings: a key is a goal id), keeping the same-key refresh. Its module docstring stops
   calling worktree isolation future work only where this part makes it false.

`test_comms_goals_run.py` seeds claims with keys like `"feature-A"`; those tests should pass
unchanged. Change one only if its expectation was the bug (and say so in the Answer).

### Reference (Part A)

- spec.md § Story 6
- `src/sky_tower_orchestrator/supervisor/goal_executor.py` (`start_goal_run`, `_release_project`,
  `_on_done_release`)
- `tests/runner_supervisor/test_file_claims.py`, `tests/comms_board/test_comms_goals_run.py`
  (`test_dispatch_gate_*`)

## Part B: Run overlapping loop goals at once, in worktrees, instead of refusing them (was 12)

Brief item 11. After Part A the claim gate refuses any goal whose files overlap another running
goal's, keyed per goal. A `loop` goal no longer needs that refusal: its tasks that overlap anything
running build in worktrees (ticket 03 Part E).

1. `file_claims.py`: add `register(key, files) -> None`, which records `key`'s claim under the
   module lock without the overlap check (same normalisation as `try_claim`, same-key refresh),
   so callers never touch the private `_claims` or `_lock`. `try_claim` keeps refusing an overlap
   and registering nothing. Test it in `tests/runner_supervisor/test_file_claims.py` (new tests
   only: an overlapping `register` is stored and shows in `active()`, and `try_claim` of a third
   key that overlaps it is refused with that key).
2. `goal_claims.claim` (Part A): for `executor: loop` (the `goal-loop` flow, whose `DRAINING` is
   `mixed` since ticket 11), never refuse for overlap; register the goal's claim with
   `file_claims.register`, so a later `single` or `team` goal that overlaps it is refused
   `project_busy`. `single` and `team` goals keep the refusal through `try_claim` (they have no
   lanes).
3. `MixedIsolation.acquire`: count every other goal's active claim (`file_claims.active`,
   excluding this goal) as a running footprint in the shared tree, so a loop task that overlaps a
   running `single` or `team` goal's files, or another loop goal's, goes to a worktree.
4. Two loop goals whose files are disjoint both run in the shared tree at once.

### Reference (Part B)

- spec.md § Story 6, § Edge cases
- `goal_claims.py` (Part A), `mixed_isolation.py` (ticket 03 Part E), both in the supervisor package

## Not in this ticket

Each part's own list. An item that names another part of this ticket is built there, not in this part.

### Part A (was 02)

- `loop` goals skipping the refusal and using worktrees instead: Part B.

### Part B (was 12)

- Landing conflicts between two goals that changed one file: ticket 11's park covers it (the
  later goal's branch is left for the person).

## Done when

Each part keeps its own items and its own check block (its first line names the part). A check that two parts share runs once, in the first part's block, and the later part's block says so.

### Part A: Key goal file claims by goal, not by feature scope (was 02)

- `python -m pytest tests/runner_supervisor/test_goal_claims.py -q -p no:cacheprovider` passes
  and covers: two goals of one feature with overlapping files, the second `single` goal is refused
  `project_busy` with `holder` = the first goal's id; ending the first (its `on_done`) does not drop
  the second goal's claim when the second is running; disjoint goals of one feature both run;
  `serialize_feature_builds=false` still turns the gate off.
- `python scripts/check_file_size.py` passes (`goal_executor.py` below its baseline).
- All existing tests under `tests/runner_supervisor` and `tests/comms_board` still pass.

```check
# Part A (was 02)
$ python -m pytest tests/runner_supervisor/test_goal_claims.py -q -p no:cacheprovider
exit 0
prints passed
$ python scripts/check_file_size.py
exit 0
# also Part A's check, covered by Part B's block, whose run of tests/runner_supervisor tests/comms_board tests/dag_goals holds it: python -m pytest tests/runner_supervisor tests/comms_board -q -p no:cacheprovider
```

### Part B: Run overlapping loop goals at once, in worktrees, instead of refusing them (was 12)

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
# Part B (was 12)
$ python -m pytest tests/dag_goals/test_goals_share_no_tree.py -q -p no:cacheprovider
exit 0
prints passed
$ python -m pytest tests/runner_supervisor/test_file_claims.py -q -p no:cacheprovider
exit 0
prints passed
$ python -m pytest tests/runner_supervisor tests/comms_board tests/dag_goals -q -p no:cacheprovider
exit 0
```

## Answer
