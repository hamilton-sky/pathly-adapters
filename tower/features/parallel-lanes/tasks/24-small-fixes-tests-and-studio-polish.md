# Cleanup 24: Small fixes, tests and Studio polish

Type: task
Status: open
Test first: yes
Level: 2
Builder: backend
Touches: the modules each item names, their test files, tests/INDEX.md and domain INDEX.md files, and the matching living doc (Documentation sync). Name every file you change in the Answer.

Parallel-lanes cleanup round (person: "clean up", 2026-12-24). Items come from
`/mnt/project-files/parallel-lanes/followups.md`; read the matching entry there for detail.

- 04: public file_claims.claims_everything(files) instead of the private _norm import.
- 16a: test that goal-loop DRAINING with no ready task spawns nothing.
- 17b: the parallel-lanes acceptance folder runs in CI.
- 02c: tighten file_size_baseline (check_file_size.py --update).
- 14a/14b: run page tabs say which is selected (aria-selected) and focus moves sensibly when the Lanes tab goes away.
- 14d: merge-queue rows carry the task text.
- 17d: stale "SerialIsolation is always used" lines in the orchestrator CLAUDE.md.
- 21 review: a duplicate start of a running goal is refused `board_busy` instead of continuing unclaimed (`goal_claims.claim` returns `(None, noop)` today, so a duplicate that wins the board lock runs with no claim).
- 21 review: `/comms/goals/stop` stops the goal's own run, not `board_lock.holder` (stopping a loop goal waiting beside a single goal stopped the single goal).
- 21 review: a task waiting on an earlier goal's claim (`mixed_isolation._wait_claims`) logs the wait once.
- 21 review: the `team-build.flow.yaml` opt-in comment says a stage with blocked or pending tasks starts no builder.
- 22: drop `lane_git.merge`, `conflicts`, `merge_abort`, `commit_merge` if nothing calls them.

## Done when

- Each item above has a test that fails before the fix and passes after it (a docs-only item
  has none), in the domain folder of the module it changes.
- The test files of every module changed pass, and so does the parallel-lanes acceptance folder:
  `python -m pytest -p tests.conftest tower/features/parallel-lanes/acceptance -q -p no:cacheprovider`.
- `python scripts/check_file_size.py` and `python scripts/gen_test_index.py --check` pass.

## Answer
