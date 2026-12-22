# Story 6: Goals of one feature never share files in the shared tree

Type: task
Status: resolved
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

Base 17c1eb6. Commits: 17cc8c8 (test, Part A), a9a0613 (feat, Part A), ad48020 (test, Part B),
857bbfd (feat, Part B).

### Part A

- New `supervisor/goal_claims.py`: `claim(conn, goal_id, scope, project_root, executor="single")
  -> (refusal | None, release)`. It holds the old "Cross-feature collision gate" from
  `start_goal_run`: it reads `serialize_feature_builds` and gets the files from
  `feature_task_files(conn, scope, goal_id)`, as before. The claim key is now the goal id, the
  refusal's `holder` is the other claim's key, and `release` drops only this goal's claim. A
  refusal registers nothing, and its release does nothing. `project_root` only appears in the
  refusal's `error` text; it is no longer part of the key.
- `goal_executor.start_goal_run` calls `goal_claims.claim`. `_release_project`/`_on_done_release`
  are kept with the same release points. The file is 469 lines, down from the 492 baseline. I did
  not run `--update` on the baseline (it is still over 400, so the ratchet passes as it is).
- `file_claims`: the parameter `scope` is now `key` in `try_claim` and `release`, and
  `exclude_scope` is now `exclude_key` in `active`. No caller passed it by keyword. The same-key
  refresh is kept. The docstrings say a key is a goal id. The module docstring no longer calls
  worktree isolation future work (the `WorktreeIsolation` stub mention is gone).
- `tests/runner_supervisor/test_goal_claims.py`:
  - a second overlapping `single` goal is refused with `holder` = the first goal;
  - ending one held team goal keeps the other goal's claim;
  - a goal the board lock refuses does not drop the running goal's claim (on master this dropped
    the shared feature key);
  - disjoint goals both run;
  - `serialize_feature_builds=false` turns the gate off.

  The `test_dispatch_gate_*` tests in `test_comms_goals_run.py` pass unchanged.

### Part B

- `file_claims.register(key, files)` stores the claim under the lock without the overlap check.
  It normalises like `try_claim` and refreshes a same-key claim. There are three new tests in
  `test_file_claims.py`.
- `goal_claims.claim`: `executor == "loop"` uses `register`, so a loop goal is never refused for
  overlap. `single` and `team` goals still go through `try_claim`, so they are refused
  `project_busy` with the loop goal's id.
- `MixedIsolation._overlaps_running` now also counts `file_claims.active(exclude_key=goal_id)` as
  a running shared-tree footprint, and the module docstring says so.
- `tests/dag_goals/test_goals_share_no_tree.py` has five tests on a temporary git repo with a fake
  spawn that holds until released:
  - two overlapping loop goals both start; the second goal's task gets a worktree cwd, the first's
    the project root;
  - a loop task that overlaps only another loop goal's claim (that goal's overlapping task is not
    running yet) goes to a worktree;
  - two disjoint loop goals run in the project root at the same time;
  - a `single` goal that overlaps a running loop goal is refused with `holder` = the loop goal,
    and the loop goal's claim is released when it ends;
  - a loop goal started beside an overlapping running `single` goal puts its task in a worktree.

### Decisions the reviewer should check

- **The board lock is skipped for loop goals** (`goal_executor._run_team`: the
  `board_lock.holder` refusal now applies only when `flow != _LOOP_FLOW`). A running `single`
  goal holds its feature's board lock (`start_board_run`), so without this a loop goal started
  beside it was refused `board_busy`. That broke the ticket's last Part B Done-when item and
  acceptance test 3. The ticket does not name this change, but it is in a file the ticket
  touches. `team` goals still check the board lock.
- Re-starting a goal that is already running refreshes its own claim (same key). If that second
  start is then refused (for example `board_busy`), its release drops the running goal's claim.
  I left this alone because the ticket keeps the same-key refresh. See follow-ups.
- If worktrees are unavailable (not a git repo), `MixedIsolation` falls back to `lane_groups`
  and runs tasks in the shared tree. A loop task that overlaps a running `single`/`team` goal's
  claim then shares the tree with it. This is outside the ticket and listed as a follow-up.

### Files outside Touches

None. `tests/INDEX.md`, `tests/dag_goals/INDEX.md` and `tests/runner_supervisor/INDEX.md` were
regenerated and are all listed.

### Checks

- Done when, Part A: `test_goal_claims.py` 5 passed; `check_file_size.py` exit 0.
- Done when, Part B: `test_goals_share_no_tree.py` 5 passed (3 of 3 runs);
  `test_file_claims.py` 9 passed; `tests/runner_supervisor tests/comms_board tests/dag_goals`
  2534 passed.
- Lint: black, mypy, `lint-imports`, `bandit -ll` and `gen_test_index --check` are clean on the
  changed files.
- Acceptance, Story 6: 5 of 5 pass.
- Full acceptance folder: 43 passed, 17 failed.
  - 12 belong to later stories: Story 10 (6), Story 5 (3) and Story 8 (3).
  - Story 1 test 2 (`attempts == 1`) is the known TEST WRONG. It also fails 3 of 3 runs at the
    base commit.
  - The other 4 also fail at 17c1eb6, run in a base worktree: the edge cases
    `test_in_lane_isolation_a_task_without_files_...`,
    `test_a_new_ready_task_overlapping_two_running_lanes_...` and
    `test_a_setup_failing_in_the_integration_worktree_...`, and Story 3's
    `test_a_red_build_in_the_integration_worktree_...`.

### Follow-ups

- A duplicate start of a running goal can drop that goal's claim (see the decision above). A fix
  would make `claim` return a no-op release when the key was already held.
- A loop task that overlaps another goal's claim on a project without worktrees runs in the
  shared tree next to it. A fix would make it wait, or refuse the loop goal there.
- `scripts/file_size_baseline.txt` still lists `goal_executor.py` at 492. It could be tightened
  to 469 with `--update`.

### Review round 1 fixes

Commits: ed23db8 (test), 30c3fbc (fix).

- MAJOR (Part B, `_run_team` board-lock bypass): a loop goal now skips the board lock only when
  the holder is a goal run whose file claim is registered. `_run_single` records its board run
  id against its goal id (`goal_claims.record_board_run`, after a non-blocking start). `_run_team`
  refuses `board_busy` unless the flow is `goal-loop` and `goal_claims.is_claimed_goal_run(holder)`.
  A goal's release also drops its record. Any other holder (a task-claim build, `POST /comms/runs`,
  a features/project board run, the decomposer) still gets `board_busy`, as it did at base. New
  test: `test_a_loop_goal_beside_a_board_run_that_is_no_goal_is_refused_board_busy`.
- MINOR (Part A): `goal_claims.claim` returns `(None, no-op release)` when the goal already
  holds a claim, so a refused duplicate start no longer drops the running goal's claim. New test:
  `test_a_refused_duplicate_start_of_a_running_goal_keeps_its_claim`.
- MINOR: the long line in the `mixed_isolation.py` docstring is rewrapped.
- Decision: with `serialize_feature_builds=false` no claims exist, so a loop goal beside a running
  single goal is refused `board_busy` again (the safe side). In the short window between
  `start_board_run` taking the lock and the run id being recorded, a loop goal is also refused.
- `goal_executor.py` is now 475 lines, still below its 492 baseline.

Review round 2 fix (direct, by the lead): `goal_claims.is_claimed_goal_run(holder, other_than=goal_id)`
ignores the asking goal's own board run, so a goal running as `single` started again as `loop` is
refused `board_busy` and keeps its claim (test
`test_a_goal_running_as_single_is_refused_a_second_start_as_loop`). Left as a follow-up: two starts
of one goal at the same instant can both pass the "already claimed" check; an atomic
claim-if-absent in `file_claims` would close it.
