# Run the project's `lanes.setup` command once in each new lane worktree before anything runs there

Type: task
Status: resolved
Blocked by: 02, 03, 09, 11, 14
Test first: yes
Level: 3
Builder: backend
Acceptance: python -m pytest -p tests.conftest tower/features/parallel-lanes/acceptance/test_story_10_each_new_worktree_is_set_up_before_anything_runs_in_it.py -q -p no:cacheprovider
Touches: src/sky_tower_orchestrator/supervisor/lane_setup.py (new), src/sky_tower_orchestrator/supervisor/worktree_isolation.py, src/sky_tower_orchestrator/supervisor/mixed_isolation.py, src/sky_tower_orchestrator/supervisor/lane_registry.py, src/sky_tower_orchestrator/supervisor/lane_merge.py, src/sky_tower_orchestrator/supervisor/orchestrator_stage.py, tests/dag_goals/test_lane_setup.py (new), tests/INDEX.md, tests/dag_goals/INDEX.md

The brief's last `Decided:` line (the person, 2026-12-21: "yes and add a worktree setup"). A fresh
worktree has no installed dependencies (`node_modules`, a virtualenv), so an agent's checks or
`verify.build` in it can go red for reasons that are not the task's. Add a project setting,
`lanes.setup`: a command the supervisor runs once in each new lane worktree and in the integration
worktree, before any agent or `verify.build` runs there. Unset (or blank) means skip: everything
behaves as before this ticket.

1. New `supervisor/lane_setup.py`:
   - `LaneSetupFailed(Exception)` carrying `folder`, `exit_code` and `output` (clipped with
     `proof.command.clip`, as `command_gate` clips).
   - `run_setup(folder) -> None`: reads `lanes.setup` with `fsm.gates.command._get_setting`
     (the same app setting store as `verify.build`, written with `PUT /db/settings/lanes.setup`;
     no new route, no new write path), and when it is set runs it in `folder` with
     `proof.command.run_command(cmd, folder, _resolve_timeout({}))` (the same runner and timeout
     as `command_gate`; an argv list, never a shell string). A non-zero exit, a timeout or a
     command that cannot start raises `LaneSetupFailed`.
   - A setup that leaves changes git would commit fails too: take `proof.tree.snapshot(folder)`
     before and after, and when `proof.tree.changes` between them is not empty raise
     `LaneSetupFailed` whose output names those paths and says setup output must be git-ignored.
     Why: lane_merge commits everything in a worktree and the landing applies it to the person's
     tree, so anything setup made that git sees would ride into the goal (spec Decisions, "Lane
     setup").
2. `WorktreeIsolation` (ticket 03 Part D): call `run_setup` after `git worktree add` of the integration
   worktree (so `verify.build` in ticket 09 Part B never runs in an unset-up tree), and after each new or
   recut task worktree is added and before `acquire` returns it. Remember per isolation which
   folders were set up: an idempotent re-`acquire` of an existing worktree (a retry) does not run
   setup again; a recut worktree (removed and re-added) does; a folder whose setup failed runs it
   again on its next `acquire`. Shared-tree tasks never run setup.
3. `MixedIsolation.acquire` (ticket 03 Part E): catch `LaneSetupFailed` exactly as it catches
   `LaneMergeConflict` (never raise into `scheduler_loop`): return the project-root workspace and
   mark the lease refused in `lane_registry` with kind `lane_setup`, the folder and the output.
   `lane_registry.refused` returns the kind with the reason (a refresh conflict keeps `lane_merge`).
4. `lane_merge.wrap` (ticket 09 Part B): a lease refused with kind `lane_setup` fails at once without
   spawning and parks the run through the park record of ticket 09 Part B and ticket 11 with `error_kind`
   `lane_setup`; the human escalation names the task, the worktree folder, the setup command and
   its clipped output. The worktree is kept for inspection (the goal's cleanup removes it when the goal
   ends). If `orchestrator_stage` still fixes the park kind, make it take the kind from the record.

## Not in this ticket

- A setup for the person's own project tree or for shared-tree tasks: they run where the person
  already installed everything.
- Caching or copying dependencies between worktrees: out of this round.
- Documenting the setting: ticket 17 Part A.

## Done when

- `python -m pytest tests/dag_goals/test_lane_setup.py -q -p no:cacheprovider` passes and covers,
  on a real temporary git repo with `MixedIsolation` and fake spawns that record what they see in
  their folder: with `lanes.setup` set to a command that writes a git-ignored marker file and
  appends its folder to a log, every worktree task's agent finds the marker in its `cwd` when it
  is spawned, the integration worktree has the marker before `verify.build` runs (a `verify.build`
  that fails without it stays green), and no shared-tree task's folder is in the log; a retried
  task's worktree is set up once, and a recut one twice; with `lanes.setup` unset nothing is run
  and the drain behaves as before; a setup that exits 1 printing `setup broke` spawns no agent for
  that task, and the run ends `parked` with `error_kind == "lane_setup"` and one human escalation
  that contains `setup broke` and the worktree folder; a setup that writes a file git does not
  ignore parks the same way, naming that file.
- `python scripts/check_file_size.py` passes.
- All existing tests under `tests/dag_goals` and `tests/runner_supervisor` still pass.

```check
$ python -m pytest tests/dag_goals/test_lane_setup.py -q -p no:cacheprovider
exit 0
prints passed
$ python scripts/check_file_size.py
exit 0
$ python -m pytest tests/dag_goals tests/runner_supervisor -q -p no:cacheprovider
exit 0
```

## Reference

- spec.md § Story 10, § Decisions ("Lane setup"), § Interfaces
- `src/sky_tower_orchestrator/fsm/gates/command.py` (`_get_setting`, `_resolve_timeout`)
- `src/sky_tower_orchestrator/proof/command.py` (`run_command`, `clip`)
- `src/sky_tower_orchestrator/proof/tree.py` (`snapshot`, `changes`)
- `worktree_isolation.py` (ticket 03 Part D), `mixed_isolation.py` (ticket 03 Part E), `lane_merge.py`
  (ticket 09 Part B), the park record (ticket 09 Part B and ticket 11)

## Answer

Built (test 1d8a814, then the feat commit).

1. `supervisor/lane_setup.py`: `LaneSetupFailed` (`folder`, `exit_code`, `output`, plus `command`
   for the escalation), `run_setup(folder)` with the git-visible-change check, and the park record
   and escalation text. It fails closed when the worktree cannot be snapshotted.
2. `WorktreeIsolation`: setup runs in the integration worktree after it is added (and, in a new
   isolation, before it is refreshed) and in each task worktree before `acquire` returns; success is
   remembered per isolation and forgotten when a worktree is added again. A failed task worktree is
   unlocked and kept.
3. `MixedIsolation` catches `LaneSetupFailed`; `lane_registry.refused` now returns
   `{kind, reason, ...}` (`folder`, `command` for `lane_setup`).
4. `lane_merge.wrap` parks `lane_setup` without spawning; `orchestrator_stage` picks
   `lane_setup.park_text` by the record's kind.

For the reviewer to check:

- `verify.build` has run in a temporary checkout of the merged tree since ticket 09's review, not in
  the integration worktree, so setting up the integration worktree alone would not help it.
  `lane_build.build` therefore also runs `lanes.setup` in that checkout, once per merge attempt.
  There is no git-visible-change check there (the folder is not a repo and is thrown away). A setup
  that needs `.git` fails there and parks the run; the escalation then names the task's worktree.
- Acceptance: 7 of 8 pass. TEST WRONG:
  `test_setup_runs_once_in_each_new_worktree_and_the_integration_worktree` expects `verify.build`'s
  folder to be the integration worktree, which ticket 09's final design rules out. A copy outside
  the repo with that one expectation changed to "each build checkout is set up before its build"
  passed.
- A file a failed setup left behind is remembered (in this process), so the next run in that folder
  cannot pass just because the file was already there.
- `lane_merge.guard` now counts an acquire that cut a worktree and was then refused as a cut, so a
  refresh it made is still vouched for.
- Outside Touches: `supervisor/lane_build.py` (new: `verify.build`'s runner moved out of
  `lane_merge.py`, which was at 400 lines).
- Per the run's instructions, only the story's test files and those importing the changed modules
  were run (173 passed), not all of `tests/dag_goals` and `tests/runner_supervisor`.

Follow-ups:

- Setup runs inside `acquire`, on the scheduler thread and under the worktree lock: a slow one
  delays other claims, merges and an abort until it ends or times out (`verify.timeout_seconds`).
- A setup that writes the repo's shared git config (husky sets `core.hooksPath`) while another
  worktree task's window is open would likely be charged to that task by `tree.guard`; not tested.
- A new drain (after resume) sets up an existing worktree again.
- Ticket 17: document `lanes.setup`, that it also runs in the build checkout, and `error_kind`
  `lane_setup`.

Review round 1 fixes (direct, by the lead, minors): the setup park text now says when setup failed
in the temporary checkout of the merged tree (where `verify.build` runs) rather than in the named
worktree, and for a setup that left committable files it tells the person to make the output
git-ignored and restore or delete the listed files (fixing the command alone parks again). Test
`test_the_park_text_says_where_setup_failed_and_how_to_clear_leftovers`. `lane_build.py` (new,
outside Touches) holds the `verify.build` runner moved out of `lane_merge.py`, which was at 400 lines.
