# Cleanup 21: Placement is right without worktrees and between goals

Type: task
Status: resolved
Test first: yes
Level: 2
Builder: backend
Touches: the modules each item names, their test files, tests/INDEX.md and domain INDEX.md files, and the matching living doc (Documentation sync). Name every file you change in the Answer.

Parallel-lanes cleanup round (person: "clean up", 2026-12-24). Items come from
`/mnt/project-files/parallel-lanes/followups.md`; read the matching entry there for detail.

- 17a + 02b: mixed isolation without worktrees uses derive_exclusive, and a loop task that overlaps another goal's claim waits instead of sharing the tree.
- 02a: atomic claim-if-absent in file_claims, so two simultaneous starts of one goal can't drop the winner's claim.
- 14e: goal-less runs get their own merge lock and queue (keyed by run, not "").
- 16c: an empty ready list while tasks wait on a question or are blocked does not start a builder.

## Done when

- Each item above has a test that fails before the fix and passes after it (a docs-only item
  has none), in the domain folder of the module it changes.
- The test files of every module changed pass, and so does the parallel-lanes acceptance folder:
  `python -m pytest -p tests.conftest tower/features/parallel-lanes/acceptance -q -p no:cacheprovider`.
- `python scripts/check_file_size.py` and `python scripts/gen_test_index.py --check` pass.

## Answer

17a. `MixedIsolation.assign_lanes` uses `lane_groups.derive_exclusive` without worktrees.

02b. Without worktrees, a task that overlaps a claim registered before its goal's
(`file_claims.ahead_of`; a drain holding no claim counts all of them) is not placed in
`lane_registry` at all until that claim is released; `wait_turn` waits, then records it. Only
earlier claims, and nothing recorded while waiting, so two goals cannot wait on each other.

02a. `file_claims.claim_if_absent` does the already-claimed check and the claim under one lock.

14e. `lane_merge.queue_key` queues a goal-less task under `run:<run_id>`; `lane_view` reads the
same key. Goal-less runs of one project still share the `nogoal` integration worktree, so a
second lock keyed by that folder (`lane_merge._folder_lock`) keeps their merges one at a time.

16c. `nothing_to_drain` is False while the stage has a `blocked` or `pending` task.
`parked_waits` also adds tasks parked earlier to the drain's `waiting` (goal-loop too), so the
run ends `waiting_for_answer` instead of the join sending `INCOMPLETE_TASKS` to a builder.

Decisions for the reviewer:
- 16c: for blocked-behind-a-failure tasks (not waiting on a question) only the stage's own
  builder is stopped; the `require_tasks_done` join still fails and routes `INCOMPLETE_TASKS`
  to a builder, as before.
- 02b: a waiting task holds a worker slot, so enough of them delay a disjoint task of the same
  goal until the earlier goal ends.
- Changed test: `tests/http_api/test_run_lanes_view.py` queues goal-less tasks under the new key.

Changed: supervisor `file_claims.py`, `goal_claims.py`, `mixed_isolation.py`, `lane_merge.py`,
`lane_view.py`, `fan_out.py`, `fan_out_frontier.py`; `src/sky_tower_orchestrator/CLAUDE.md`;
tests `dag_goals/test_mixed_without_worktrees.py`, `dag_goals/test_goalless_merge_queue.py`,
`runner_supervisor/test_fan_out_blocked.py`, `runner_supervisor/test_goal_claims.py`,
`http_api/test_run_lanes_view.py`, INDEX.md files; `map.md`.

Follow-up: a goal-less mixed or worktree drain merges into `tower/nogoal/integration`, but
`lane_land.land` returns early with no goal, so that work never lands in the project tree.
