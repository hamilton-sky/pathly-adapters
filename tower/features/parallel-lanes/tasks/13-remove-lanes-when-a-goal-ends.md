# Remove a goal's lane worktrees and branches when it ends, and sweep orphans at server start

Type: task
Status: resolved
Blocked by: 02, 11
Test first: yes
Level: 3
Builder: backend
Acceptance: python -m pytest -p tests.conftest tower/features/parallel-lanes/acceptance/test_story_5_lanes_leave_nothing_behind.py -q -p no:cacheprovider
Touches: src/sky_tower_orchestrator/supervisor/lane_cleanup.py (new), src/sky_tower_orchestrator/supervisor/lane_git.py, src/sky_tower_orchestrator/supervisor/fan_out.py, src/sky_tower_orchestrator/supervisor/goal_claims.py, src/sky_tower_orchestrator/http_server/app.py, tests/dag_goals/test_lane_cleanup.py (new), tests/INDEX.md, tests/dag_goals/INDEX.md

Brief item 12. Nothing removes `.sky-tower/lanes/<goal>/...` or the `tower/<goal>/...` branches today.

1. New `supervisor/lane_cleanup.py`:
   - `end_goal(project_root, goal_id, keep_integration=False)`: for every worktree under
     `.sky-tower/lanes/<goal>/` (from `git worktree list --porcelain`): unlock, `git worktree remove
     --force`; delete the branches `tower/<goal>/*` and the ref `refs/tower/<goal>/base`, except
     `tower/<goal>/integration` when `keep_integration`; remove the empty `.sky-tower/lanes/<goal>`
     folder; `git worktree prune`. Only paths under `<root>/.sky-tower/lanes/` and refs under
     `tower/<goal>/` are ever touched: never the main worktree, never another goal's.
   - `sweep_lanes()`: for every project root that has an `fsm_state` row in the DB and a
     `.sky-tower/lanes/` folder, `end_goal` each goal folder whose goal has no live run in this process
     (`supervisor.registry`), keeping every `tower/*/integration` branch (one may be left for the
     person). Never raises; logs what it removed.
2. Call `end_goal` when a goal's run ends: after a clean landing (`fan_out._drain`, ticket 11) and
   from the goal run's end hook for `done`, `aborted` and `error`
   (`goal_claims`' release function, ticket 02 Part A, already runs on the run's `on_done`), with
   `keep_integration=True` when the run parked on `lane_landing`. A parked `lane_merge` run keeps
   everything (the person inspects it, and resuming continues from it). A failed task's worktree
   therefore stays until its goal's run ends.
3. `src/sky_tower_orchestrator/http_server/app.py`: run `sweep_lanes()` at start, in its own `try`, next to `end_stale_routes`.
4. Every git command goes through `lane_git` (ticket 03 Part D: `worktree list --porcelain`, `unlock`,
   `remove --force`, `prune`, the branch list, `branch -D`, `update-ref -d`); add one there if it is
   missing, never run git from `lane_cleanup.py`.

## Not in this ticket

- Deleting a branch left for the person: the person does that (docs, ticket 17 Part A).

## Done when

- `python -m pytest tests/dag_goals/test_lane_cleanup.py -q -p no:cacheprovider` passes and covers,
  on a temporary git repo: after a goal-loop run with two worktree tasks reaches `DONE`,
  `git worktree list --porcelain` has only the main worktree, `git branch --list "tower/*"` is
  empty and `.sky-tower/lanes/` holds no folder of the goal; an aborted run is cleaned the same way; a
  `lane_landing` park keeps only `tower/<goal>/integration`; a failed task's worktree exists while
  its run is still draining; `sweep_lanes()` removes a leftover locked worktree of a goal with no
  live run and keeps its integration branch, and leaves another project's lanes alone when that
  project has a live run.
- `python -m pytest tests/dag_goals tests/http_api -q -p no:cacheprovider` passes.
- `python scripts/check_file_size.py` passes.

```check
$ python -m pytest tests/dag_goals/test_lane_cleanup.py -q -p no:cacheprovider
exit 0
prints passed
$ python -m pytest tests/dag_goals tests/http_api -q -p no:cacheprovider
exit 0
$ python scripts/check_file_size.py
exit 0
```

## Reference

- spec.md § Story 5, § Edge cases, § Risks (abort removes unlanded work)
- map.md § Decisions so far (`git worktree remove --force` twice for a locked worktree, `prune`)
- `src/sky_tower_orchestrator/http_server/app.py` (search `end_stale_routes`)

## Answer

Built.

- Part 1: `supervisor/lane_cleanup.py`: `end_goal`, `sweep_lanes`, and `finish_run` (what the two
  end-of-run callers use). Only worktrees under `<root>/.sky-tower/lanes/<goal>/`, branches
  `tower/<goal>/*` and `refs/tower/<goal>/base` are touched; none of them raises.
- Part 2: `fan_out._drain` calls `finish_run` after a clean landing with no failed, deadlocked or
  waiting task. The release from `goal_claims.claim` takes `on_done`'s `(run_id, result)`:
  `done`/`error`/`aborted` remove everything, a `lane_landing` park keeps the integration branch,
  every other park keeps everything, a `single` goal does nothing. It also works with
  `serialize_feature_builds` off.
- Part 3: `http_server/app.py` runs `sweep_lanes()` at start in its own `try`, only when nothing
  else already answers on the host and port (a running server's lanes are not swept). The wiring
  has no test of its own.
- Part 4: no new git command. `lane_git.delete_ref` got `--no-deref` (a base ref turned into a
  symref must not delete its target) and `goal_branches` prints `lstrip=2` names. `lane_git.py` is
  still 400 lines or fewer, so no new `lane_git_*` module.

Decisions to check.

- `finish_run` keeps an integration branch this process never vouched (`lane_registry.vouched`):
  it may be one an earlier server left for the person. `end_goal` itself does what the ticket says.
- `lane_land.land` now lands when the integration worktree is gone but its branch is there. Without
  this, the resume of a `lane_landing` park (worktree removed by this ticket) landed nothing and
  then deleted the branch.
- A failed task in a drain keeps every lane until the run's end hook.

Outside Touches: `supervisor/goal_executor.py` (passes `on_done`'s arguments to the release),
`supervisor/lane_land.py` (above), `tests/dag_goals/test_lane_merge.py` and
`test_mixed_isolation.py` (four tests read lane branches after a drain: they now use a
`keep_lanes` fixture that turns the cleanup off; no assertion changed).

Tests: the Done when's whole-folder command was not run (coordinator's instruction). Ran the
`tests/dag_goals` and `tests/http_api` files that use the changed modules, plus
`test_worktree_isolation.py`, `test_goal_claims.py` and `test_fan_out.py`: 1281 passed, 4 failed
(the four above); after the fixture, those two files and `test_lane_cleanup.py`: 57 passed.

Follow-ups.

- `resume_parked_run` and the run retry pass no `on_done`: a resumed run that ends `aborted` or
  `error` keeps its lanes until the next server start.
- After a `lane_landing` park the base ref is gone (as the ticket says). If the resumed run then
  cuts a new worktree task, the refresh is not vouched and the next merge may park
  `lane_merge` (read from `lane_registry.look`, not reproduced).
- After an abort, a worker thread still cutting its worktree could recreate a lane after the
  cleanup; the sweep removes it at the next start.
- `git worktree prune` (asked by the ticket) also drops the records of the person's own unlocked
  worktrees whose folder is missing.

Review round 1 fix (direct, by the lead): when `keep_integration` keeps `tower/<goal>/integration`
it now keeps `refs/tower/<goal>/base` too. Deleting it left the resume's refresh unvouched, so a
resumed `lane_landing` run that cut new worktree tasks parked `lane_merge` on every resume (test
`test_a_resume_after_a_lane_landing_park_runs_new_worktree_tasks_and_lands_them`). The start sweep
keeps integration branches, so it keeps their base refs too.
