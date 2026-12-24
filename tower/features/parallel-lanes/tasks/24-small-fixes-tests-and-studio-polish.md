# Cleanup 24: Small fixes, tests and Studio polish

Type: task
Status: resolved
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

Built by item (base b13880c; test commits 82a88d8 and the one after it, then the feat commit).

- 04: `file_claims.claims_everything(files)`; used by `_task_post_lint` and `lane_merge` (both imported the private `_norm`).
- 16a: `test_fan_out_blocked.py`, an empty frontier spawns nothing in `goal-loop` and one agent in `team-build`. The behaviour already existed, so the test could not fail first; checked by disabling the exclusion (the goal-loop case then fails).
- 17b: a `pytest -p tests.conftest tower/features/parallel-lanes/acceptance` step in `.github/workflows/test.yml` (every Python in the matrix, run separately from the main run), pinned by `tests/consistency/test_acceptance_in_ci.py`.
- 02c: `check_file_size.py --update`; every changed number went down. No test (a baseline tighten).
- 14a/14b: the run page's tab bar is a `tablist` of `tab`s with `aria-selected` (the old test's `button` queries are now `tab`); focus on the Lanes tab moves to the selected tab when the tab goes away.
- 14d: `merge_queue` entries carry `text` (first line, 80 chars) from the placement; shown in the Lanes tab. Two exact-dict assertions in `test_run_lanes_view.py` gained the field.
- 17d: the old Phase C / design sections of the orchestrator CLAUDE.md are now past tense.
- 21 duplicate start: `goal_claims.claim` refuses `board_busy`. A run shows `parked`/`done` before its `on_done` releases the claim (the autopilot park-then-restart acceptance test caught it), so when the goal's registered FSM run has ended (`registry.goal_run_ended`) `claim` waits up to 30 s for the release. `test_two_simultaneous_starts...` now expects the loser's refusal.
- 21 stop: new `supervisor/goal_stop.own_run` picks the goal's `single` run, its FSM run, a board run that is no recorded goal's, or a goal-less run under the scope; `goals.py` calls it.
- 21 wait log: one info line per task that waits on an earlier claim.
- 21 yaml: the `team-build.flow.yaml` comment says blocked or pending tasks start no builder.
- 22: removed `lane_git.merge`, `conflicts`, `merge_abort`, `commit_merge` (no caller in `src/`). The two tests that only exercised them are gone, replaced by one asserting they stay gone.

Files changed: `.github/workflows/test.yml`, `scripts/file_size_baseline.txt`, `src/sky_tower_data/core/flows/team-build.flow.yaml`, `src/sky_tower_orchestrator/CLAUDE.md`, `http_server/blueprints/comms/{_task_post_lint,goals}.py`, `supervisor/{file_claims,goal_claims,goal_stop (new),lane_git,lane_merge,lane_view,mixed_isolation,registry}.py`, `studio/CLAUDE.md`, `RunDetailPage/{RunDetailPage.tsx,RunDetailPage.test.tsx,types.ts,LanesTab/LanesTab.tsx,LanesTab/LanesTab.test.tsx}`, `tests/{comms_board/test_comms_goals_stop,consistency/test_acceptance_in_ci,dag_goals/test_lane_merge,dag_goals/test_mixed_without_worktrees,http_api/test_run_lanes_view,runner_supervisor/test_fan_out_blocked,runner_supervisor/test_goal_claims,runner_supervisor/test_worktree_isolation}.py`, `tests/INDEX.md` and domain INDEX.md files.

Checks: the 64 test files that name a changed module, 1498 passed; acceptance folder 60 passed; RunDetailPage vitest 19 passed; typecheck, black, mypy (changed modules), lint-imports, bandit -ll, check_file_size, check_no_mirror_reads, gen_test_index --check pass. The new CI step has not run on GitHub yet.

Left over:
- A planner decompose run records no goal, so stopping an idle goal still stops another goal's decompose on the same board (as before).
- The tabs have no arrow-key navigation or `tabpanel` wiring.


Review round 1 fixes (direct, by the lead, minors): a duplicate start beside a running single goal
(one with a recorded board run) is refused at once instead of waiting 30 s for an earlier ended
run's release; the goal's release drops the claim in a `finally`, so a failing lane cleanup never
leaves it claimed until a restart; the CI acceptance step runs with `-n 4 --dist=loadfile`.
