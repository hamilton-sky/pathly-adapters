# Cleanup 20: Run ends and aborts leave nothing running or behind

Type: task
Status: resolved
Test first: yes
Level: 2
Builder: backend
Touches: the modules each item names, their test files, tests/INDEX.md and domain INDEX.md files, and the matching living doc (Documentation sync). Name every file you change in the Answer.

Parallel-lanes cleanup round (person: "clean up", 2026-12-24). Items come from
`/mnt/project-files/parallel-lanes/followups.md`; read the matching entry there for detail.

- 13a: resume_parked_run and the run retry pass an on_done, so a resumed run that ends error/aborted removes its lanes.
- 03/13b: a worker that passed abort_check just before the abort release never spawns or cuts a worktree after it (spawn refuses once the run is aborted); this is the likely cause of the 17c flake.
- 13c: `git worktree prune` only when a lane folder is actually gone (never drops the person's own worktree records otherwise).
- 14c: lane_registry.workers entry dropped when the run ends.

## Done when

- Each item above has a test that fails before the fix and passes after it (a docs-only item
  has none), in the domain folder of the module it changes.
- The test files of every module changed pass, and so does the parallel-lanes acceptance folder:
  `python -m pytest -p tests.conftest tower/features/parallel-lanes/acceptance -q -p no:cacheprovider`.
- `python scripts/check_file_size.py` and `python scripts/gen_test_index.py --check` pass.

## Answer

Built (tests b73dfbf and the commit after it, code 5f158c2).

- 13a: `goal_claims.lanes_on_done(goal_id, project_root, then)` is the end hook of a resumed run
  (`resume_parked_run`) and of both retry routes (`POST /runner/retry`, `POST /runs/<id>/retry`).
  It removes the lanes by the same rule as a goal run's release (`_end_lanes`).
- 03/13b: new `supervisor/abort_gate.py`. `terminal` claims the tab through `claim_tab`, under
  the lock `abort_run` sets the flag under, so an aborted run spawns nothing. `scheduler_loop`
  re-reads `abort_check` before each claim, so no worktree is cut after it. A worktree task that
  returns after the abort fails before `task_proof` (`abort_gate.wrap` in `drain`), and one
  aborted during its proof is not merged (`lane_merge.wrap`). A run whose spawn was refused ends
  `aborted`, not `error` (`api._run_and_finalize`).
- 13c: stricter than the item: lanes no longer run `git worktree prune` at all.
  `git worktree remove --force` drops the one lane record whose folder is gone, so the person's
  records stay even then. `lane_git.worktree_prune` is deleted.
- 14c: `api._run_and_finalize` pops `lane_registry.workers[run_id]`.

For the reviewer:

- `tests/runner_supervisor/test_worktree_isolation.py::test_worktree_commands` called the deleted
  `lane_git.worktree_prune`; it now runs the same git command through `lane_git.run`, with the
  same assertions.
- A shared-tree task that succeeds after the abort is still marked done, as before: its work is in
  the project tree.
- `abort_gate` imports `registry._lock` and `terminal_identity._settle_spawn_identity`
  (`terminal.py` is at 400 lines).

Files: supervisor/abort_gate.py (new), api.py, drain.py, goal_claims.py, lane_cleanup.py,
lane_git.py, lane_merge.py, scheduler.py, terminal.py, worktree_isolation.py;
http_server/blueprints/control/_helpers.py, runner/api_control.py;
src/sky_tower_orchestrator/CLAUDE.md; tests/runner_supervisor/test_run_end_cleanup.py (new),
test_worktree_isolation.py, tests/dag_goals/test_lane_cleanup.py,
tests/http_api/test_retry_keeps_goal_and_board.py, the INDEX.md files.

Follow-ups:

- A proof or a merge (`verify.build`) already running when the abort lands is not interrupted and
  can still write in a folder the cleanup is removing.
- `abort_run` signals only `active_tab_id`, the latest spawn: other fan-out terminals of the run
  keep running until they end.
- A resumed or retried goal run holds no file claim (the park released it).

Review round 1 fixes (direct, by the lead): an abort seen at the per-task claim check now sets
`aborted` and leaves the loop, so it never reaches deadlock detection (which blocked the goal's
pending tasks); `abort_gate.claim_tab` settles the refused spawn while raising, so its row reads
`error` and its tasks are freed. Tests `test_an_abort_before_the_first_claim_deadlocks_nothing`,
`test_a_spawn_refused_by_the_abort_settles_its_row_as_error`. The docs name the remaining gap (an
abort between the claim and `TERMINAL_SPAWN`). Carried: a moved project folder with lanes left
needs `git worktree prune` by hand; RUNNER_ERROR is broadcast before a refused stage reads aborted;
`drain`'s default spawn is not wrapped (production always passes one).
