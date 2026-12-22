# Story 3: Worktree tasks are proven in their worktree and merge one at a time behind the build gate

Type: task
Status: resolved
Blocked by: 01, 03
Test first: yes
Level: 3
Builder: backend
Touches: src/sky_tower_orchestrator/supervisor/task_proof.py, src/sky_tower_orchestrator/supervisor/task_footprint.py, tests/dag_goals/test_task_proof_worktree.py (new), tests/INDEX.md, tests/dag_goals/INDEX.md, src/sky_tower_orchestrator/supervisor/lane_merge.py (new), src/sky_tower_orchestrator/supervisor/lane_git.py, src/sky_tower_orchestrator/supervisor/lane_registry.py, src/sky_tower_orchestrator/supervisor/drain.py, src/sky_tower_orchestrator/supervisor/fan_out.py, src/sky_tower_orchestrator/supervisor/orchestrator_stage.py, tests/dag_goals/test_lane_merge.py (new)

spec.md Story 3. Re-plan (2026-12-21, the person's decision: one ticket per story): this ticket folds the old tickets (numbers 09 and 10) as Part A and Part B, kept whole and in their old order. Build the parts in order. A failing check or a review finding names its part (the `### Part` heading under Done when, the `# Part` line of its check block): fix only that part. The story's acceptance tests run on ticket 11, once worktree work lands and `goal-loop` uses mixed lanes.

## Part A: Prove a worktree task in its worktree (was 09)

Brief item 8. `task_proof._begin` and `wrap` snapshot `state.project_root`, and `_judge` scans and
runs the check blocks there. A worktree task changes its worktree, not the project tree, so its
proof would see nothing (or another task's work).

1. `task_proof`: the folder a task is proven in is `lane_workspace.folder(run_id,
   state.project_root)` (ticket 03 Part B): `_begin` snapshots it and opens the window with it as `root`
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

### Reference (Part A)

- spec.md § Story 3 (first criterion)
- `src/sky_tower_orchestrator/supervisor/task_proof.py` (`_begin`, `wrap`, `_judge`, `_scan`)
- `src/sky_tower_orchestrator/fsm/gates/_proof.py` (`board_home`, `stage_writes`, `storage_rel`)

## Part B: Merge proven worktree tasks into the integration branch, one at a time, behind `verify.build` (was 10)

Brief item 9. A proven worktree task's work sits on its branch. The supervisor, not an agent,
merges it into the goal's integration branch, one task at a time, and only a merge that builds
advances the integration head.

1. New `supervisor/lane_merge.py`, `wrap(spawn_fn)` with the scheduler's spawn signature, put
   around the proof in `drain.drain_frontier` (`tracker.wrap(lane_merge.wrap(task_proof.wrap(...)))`,
   search `spawn_fn=tracker.wrap(`). For a run id whose bound workspace (`lane_workspace`) is a
   worktree:
   - a lease `lane_registry` marks refused (ticket 03 Part E) fails at once without spawning, and parks
     (below);
   - after the inner spawn returns success: commit everything in the worktree on its branch
     (nothing changed → nothing to merge, the task succeeds); join the goal's merge queue in
     `lane_registry` (`waiting`), take the goal's merge lock (`merging`), and in the integration
     worktree run `git merge --no-ff --no-commit tower/<goal>/<task>`; if it is clean and
     `verify.build` is set, run it there (`fsm.gates.command._get_setting("verify.build")`,
     `proof.command.run_command`, `_resolve_timeout`); green (or unset) → commit
     `tower: merge task <task id>`; leave the queue.
   - a conflict or a red build: `git merge --abort` (the integration worktree is left exactly as
     before), and the attempt fails with an `error` holding a `## Merge` section (the conflicting
     paths, or the clipped build output). The first time for a task, `WorktreeIsolation.recut(task)`
     (built and tested in ticket 03 Part D; this part only calls it)
     so its next attempt starts in a worktree cut from the new integration head. The second time,
     park.
2. Park: record on the run (`lane_registry`, by the FSM run id) the task, its branch and the reason;
   `fan_out._drain`'s abort predicate (search `def _abort_check`) also stops on a recorded park, so
   no new task is claimed and the running ones finish; `orchestrator_stage` (next to
   `take_run_waits`) takes the park, posts a human escalation (`human_escalation.post_human_escalation`)
   naming the task, the branch `tower/<goal>/<task>` and the reason, and parks the run with
   `error_kind` `lane_merge` (its `_park`). The worktree is kept.
3. Every git command goes through `lane_git` (ticket 03 Part D: commit, `merge --no-ff --no-commit`,
   `merge --abort`, the conflicting paths). If one this part needs is missing there, add it to
   `lane_git.py` with a test in this part's test file; never run git from `lane_merge.py`.
4. `fan_out.py` must stay at or under 400 lines (ticket 03 Part E moved `_resolve_isolation` out).

### Reference (Part B)

- spec.md § Story 3, § Happy path (main failure path), § Edge cases
- map.md § Decisions so far (`git merge --no-ff --no-commit`, `--abort`)
- `src/sky_tower_orchestrator/supervisor/base_smoke.py` (a park with a human escalation)
- `src/sky_tower_orchestrator/supervisor/orchestrator_stage.py` (`_park`, `take_run_waits`)
- `src/sky_tower_orchestrator/fsm/gates/command.py` (`_get_setting`, `_resolve_timeout`)

## Not in this ticket

Each part's own list. An item that names another part of this ticket is built there, not in this part.

### Part A (was 09)

- Committing and merging the proven worktree: Part B.

### Part B (was 10)

- Applying the integration branch to the project tree: ticket 11.
- Removing branches and worktrees: ticket 13. Showing the queue: ticket 14 Part A.

## Done when

Each part keeps its own items and its own check block (its first line names the part). A check that two parts share runs once, in the first part's block, and the later part's block says so.

### Part A: Prove a worktree task in its worktree (was 09)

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
# Part A (was 09)
$ python -m pytest tests/dag_goals/test_task_proof_worktree.py -q -p no:cacheprovider
exit 0
prints passed
$ python scripts/check_file_size.py
exit 0
# also Part A's check, covered by Part B's block, whose run of tests/dag_goals tests/runner_supervisor tests/fsm_flows holds it: python -m pytest tests/dag_goals -q -p no:cacheprovider
```

### Part B: Merge proven worktree tasks into the integration branch, one at a time, behind `verify.build` (was 10)

- `python -m pytest tests/dag_goals/test_lane_merge.py -q -p no:cacheprovider` passes and covers,
  on a real temporary git repo with `MixedIsolation` and fake spawns writing into their folders:
  two worktree tasks are merged one at a time (the second merge starts after the first committed:
  recorded order of `merging`), and the integration branch holds both; `verify.build` set to a
  command that fails leaves the integration head where it was and fails the attempt with
  `## Merge`; a planted conflict (both tasks edit one line) fails the second task's first attempt,
  its retry runs in a worktree cut from the new head and succeeds; a second conflict of the same
  task ends the run `parked` with `error_kind == "lane_merge"` and one human escalation naming the
  branch; a worktree task that changed nothing completes without a merge commit.
- `python scripts/check_file_size.py` passes.
- All existing tests under `tests/dag_goals`, `tests/runner_supervisor` and `tests/fsm_flows` still
  pass.

```check
# Part B (was 10)
$ python -m pytest tests/dag_goals/test_lane_merge.py -q -p no:cacheprovider
exit 0
prints passed
# also Part B's check, run once in Part A's block: python scripts/check_file_size.py
$ python -m pytest tests/dag_goals tests/runner_supervisor tests/fsm_flows -q -p no:cacheprovider
exit 0
```

## Answer

Work started at `40e10bbfa80e7762ce0781aedd7b0860c44a12f4`; test-only commit `5082667` (both
parts' test files; at it `test_task_proof_worktree.py` had 5 failed / 2 passed, the check ran in
the project root, and `test_lane_merge.py` failed on the missing `lane_registry` API).

**Built**

- Part A: `supervisor/task_proof.py` (`_begin` takes `lane_workspace.folder(run_id, root)` and
  returns it; the window, `opened`, both snapshots, the floor scan, `charge` and
  `run_task_checks` use it; windows overlap only when their folders' real paths match; 397
  lines), `supervisor/task_footprint.py` (`remember` uses the window's folder),
  `tests/dag_goals/test_task_proof_worktree.py` (7 tests).
- Part B: `supervisor/lane_merge.py` (new: `wrap(spawn_fn, isolation=None)`, `park_text`),
  `supervisor/lane_registry.py` (`placement`, the merge queue `join_merge_queue`/`merging`/
  `leave_merge_queue`/`merge_queue`/`merge_history`, `merge_failed`/`merge_passed`, the run park
  `park`/`parked`/`take_park`), `supervisor/lane_git.py` (`commit_merge`), `supervisor/drain.py`
  (`tracker.wrap(lane_merge.wrap(task_proof.wrap(spawn_fn), isolation))`), `supervisor/fan_out.py`
  (`_abort_check` also stops on `lane_registry.parked(state.run_id)`; 365 lines),
  `supervisor/orchestrator_stage.py` (after `take_run_waits`: takes the park, posts the human
  escalation, `_park("lane_merge", ...)`), `tests/dag_goals/test_lane_merge.py` (7 tests).
- `tests/INDEX.md`, `tests/dag_goals/INDEX.md` regenerated.

**Proof** (run fresh after the last edit)

- Part A `python -m pytest tests/dag_goals/test_task_proof_worktree.py -q -p no:cacheprovider`:
  7 passed, exit 0 (check runs with cwd in the worktree; a check needing the file the agent wrote
  there passes; `## Footprint` names `src/stray.py`; a deleted test is `## Floor guard`, floor
  `failed`, the project tree keeps the test; a builder feedback file under the run's storage in the
  worktree is not charged (item 2: `board_home`/`stage_writes` are repo-relative to the main root,
  which names the same paths in a worktree, so no change was needed); a shared task and a
  worktree task at once are both clean, and a worktree task that writes the shared task's
  declared path in its worktree is charged with it).
- `python scripts/check_file_size.py`: "1094 source files checked; 16 known over 400 lines, none
  new, none grown", exit 0.
- Part B `python -m pytest tests/dag_goals/test_lane_merge.py -q -p no:cacheprovider`: 7 passed
  (4 runs): history `[(a, merging), (a, merged), (b, merging), (b, merged)]` and both files on
  `tower/<g>/integration`; red `verify.build` leaves no merge commit, `fail_reason` has `## Merge`
  and the build output, integration worktree clean; planted conflict fails the second task's
  first attempt (its retry prompt has `## Merge` naming `src/shared.py`), the retry's worktree
  reads the first task's line and merges; a second conflict ends `parked`/`lane_merge` with one
  escalation naming `tower/<g8>/<t8>` and the task id, no third attempt, worktree kept; a no-change
  task completes with no merge commit and no `merging` step; a refused lease fails without
  spawning and parks; `lane_git.commit_merge` makes a two-parent commit.
- `python -m pytest tests/dag_goals tests/runner_supervisor tests/fsm_flows -q -p no:cacheprovider`:
  1611 passed, 9 skipped, exit 0. `tests/consistency`: 95 passed. `black --check src/ tests/`,
  mypy on the changed modules, `lint-imports`, bandit on the new code, `gen_test_index.py --check`:
  clean.

**Decisions**

- `lane_merge.wrap` takes the drain's isolation as a second argument (the ticket's form plus one
  keyword) and reaches the `WorktreeIsolation` through `MixedIsolation._worktree` (ticket 03's
  handoff names it), for `recut` and `integrate_dir`. A worktree task is recognised by its
  `lane_registry` placement (`place == worktree`, with path and branch), keyed by the run id.
- The merge holds the goal's merge lock and, inside it, the drain's `WorktreeIsolation._lock`, so
  an acquire's integration refresh (a `git merge` in the same integration worktree) never runs
  during a stopped merge or `verify.build`. Order is always merge lock -> worktree lock.
- A worktree commit that fails (a person's commit hook) counts as a failed merge with its output.
- The failure count is per goal and task; it is cleared on a clean merge and when the run parks,
  so a resumed run gives the task one recut again.
- Parks have their own lock in `lane_registry`: `wait_turn` calls the abort predicate while holding
  `_lock`, and `parked` under `_lock` deadlocked `test_when_worktrees_fail_at_runtime_an_overlapping_pair_still_waits`.
- A refused lease parks naming the task's would-be branch `tower/<goal>/<task>`.

**Shortcuts taken**

- `lane_merge` reads two private attributes (`MixedIsolation._worktree`, `WorktreeIsolation._lock`)
  because `mixed_isolation.py`/`worktree_isolation.py` are outside `Touches:`; a public accessor
  there would be cleaner.
- Holding the worktree lock during `verify.build` blocks the scheduler thread if it needs a new
  worktree meanwhile (it waits for the build). Fine for short builds; a long build delays new
  claims.
- `git merge --abort` restores tracked files only; untracked files a red `verify.build` left in the
  integration worktree stay there.
- The merge queue, history (1000 steps per goal), failure counts and parks are in memory, like the
  rest of `lane_registry`.

**For later tickets**

- Ticket 11: integration commits are `tower: merge task <id>`; `lane_registry.merge_queue(goal)`
  should be empty before landing.
- Ticket 14 Part A: show `lane_registry.merge_queue(goal_id)` (`[{task_id, step}]`, steps
  `waiting`/`merging`) and `merge_history`.
- Ticket 17 (docs): `src/sky_tower_orchestrator/CLAUDE.md` does not describe `lane_merge`, the
  per-worktree proof or `error_kind: lane_merge` (not in this ticket's `Touches:`).

### Round 1 rework (review findings, round 1)

Work started at `dfff764`; test-only commit `066b69a` (at it: 10 of 26 failed in the two test
files: the probe's decoy branch merged `src/evil.py`, both integration tampers were not parked,
exempt files were merged, a stale park stopped the next drain and survived an abort, the
project-tree writes passed, and a check block's file was merged).

**Built**

- `supervisor/lane_merge.py` (360 lines): builds the task commit itself (`_task_commit`, `_cut`),
  checks the integration head before each merge (`_moved`, `_refreshed`), watches the project
  tree around a worktree attempt (`_Watch`, `_footprint`).
- `supervisor/lane_git.py`: `tree_of`, `parents`, `is_ancestor`, `merge_base`, `merge_tree`,
  `tree_without` (a private index), `point_branch`.
- `supervisor/lane_registry.py`: `prove`/`take_proven` (the proven tree), `vouch`/`vouched` (per
  integration worktree), `shared_mark`/`shared_since` (a bounded log of shared placements).
- `supervisor/task_proof.py` (398 lines): records the proven after snapshot (`lane_registry.prove`)
  when the proof passes; nothing else.
- `supervisor/task_footprint.py` (391 lines): `outside` split into `outside` + `unexplained`
  (same filter, any covering set).
- `supervisor/orchestrator_stage.py`, `supervisor/fan_out.py` (368 lines): park lifecycle.
- Tests: `tests/dag_goals/test_lane_merge.py` (16), `tests/dag_goals/test_task_proof_worktree.py`
  (10), `tests/dag_goals/INDEX.md` regenerated.

**Review fixes**

1. blocker (merged commit not the proven work): the supervisor never merges the agent's refs. It
   takes the tree `task_proof` proved (`lane_registry.take_proven`; a fresh snapshot only when the
   proof failed open), builds a commit with `commit-tree` whose parent is the integration commit
   the worktree builds on (its `HEAD` when that is on the integration branch, else the merge base),
   points `tower/<goal>/<task>` at it and makes it the worktree's checkout (`point_branch`), and
   merges that commit id. Tests: `test_the_merge_takes_the_proven_tree_not_the_branch_the_agent_left`
   (the reviewer's probe: decoy branch), `test_the_merge_ignores_a_branch_ref_the_agent_moved`,
   `test_the_merge_takes_the_tree_the_task_was_proven_on` (a check block's file written after the
   after snapshot is not merged).
2. major (integration head moved outside the supervisor): `lane_registry` keeps the head the
   supervisor vouched for, per integration worktree (the first look before the first agent
   spawns, then after every merge). Before each merge, under both locks, `_moved` accepts the head
   only when it equals that one or is ahead of it by refresh commits alone (two parents, the second
   on the goal's base chain, the tree equal to `git merge-tree --write-tree` of the parents); it
   also refuses a worktree not on the integration branch or with staged changes. Anything else
   fails the attempt with `## Merge` and parks the run at once (`lane_merge`, no recut).
   Tests: `test_an_integration_branch_moved_outside_the_supervisor_parks_the_run[commit|update-ref]`,
   `test_a_refresh_of_the_integration_branch_between_merges_does_not_park`.
3. major (worktree agent writing into the project root): `lane_merge.wrap` snapshots the project
   tree before a worktree attempt and after it reports success, and fails it with `## Footprint`
   on each changed path no shared task running during the attempt declared (`lane_registry`'s
   shared log + the ones running at the start; board home and builder writes left out as in the
   footprint; fails open when a shared task claims everything or the log no longer reaches back).
   It lives in `lane_merge`, not `task_proof._judge`: `task_proof.py` has no room (398 of 400),
   and a new helper module would be a second file outside `Touches:`. Tests:
   `test_a_worktree_task_that_writes_into_the_project_tree_fails_its_footprint`,
   `test_a_project_tree_path_a_running_shared_task_declared_is_not_charged`. The second half of
   the finding (a shared task running at the same time is still charged with those paths by its
   own proof) is not changed: a shared tree cannot tell which agent wrote a path; both fail once.
4. minor (worktree lock held through `verify.build`): **not fixed.** Releasing the lock during the
   build leaves the integration worktree in a stopped `--no-commit` merge while an `acquire` may
   refresh it (`git merge` there), which fails, refuses that lease and parks the run. A fix needs
   `worktree_isolation.py` to wait for a merge in progress, or the build to run in a scratch
   checkout; both are outside `Touches:`.
5. minor (parks outliving the run): `orchestrator_stage` takes the park before any way out of the
   loop (also on abort and on waiting tasks), and `fan_out._drain` drops a park an earlier drain
   of the same run left. Tests: `test_a_park_is_cleared_when_the_run_is_aborted`,
   `test_a_stale_park_does_not_stop_the_next_drain_of_the_run`.
6. minor (`git add -A` merging exports/feedback/tsbuildinfo): `commit_all` is no longer used by
   the merge; the task tree drops each changed path that is under the board home or a builder
   write and that the task does not declare (`lane_git.tree_without`, a private index), so they
   stay in the worktree only. Tests: `test_files_the_footprint_lets_through_are_not_merged`,
   `test_a_task_that_only_wrote_exempt_files_merges_nothing`. Ignored files (htmlcov when the
   project ignores it) were never in a snapshot.

The second-conflict test planted its conflict by committing in the integration worktree, which is
now a tamper (fix 2); it now gets a real second conflict from a third task that merges the same
line while the retry runs.

**Proof** (fresh, after the last edit)

- `python -m pytest tests/dag_goals/test_task_proof_worktree.py -q -p no:cacheprovider`: 10 passed.
- `python scripts/check_file_size.py`: "1094 source files checked; 16 known over 400 lines, none
  new, none grown", exit 0.
- `python -m pytest tests/dag_goals/test_lane_merge.py -q -p no:cacheprovider`: 16 passed (4 runs).
- `python -m pytest tests/dag_goals tests/runner_supervisor tests/fsm_flows tests/consistency -q -p
  no:cacheprovider`: 1718 passed, 9 skipped, exit 0.
- `black --check src/ tests/`, mypy on the 7 changed modules, `lint-imports`, bandit on
  `lane_merge`/`lane_git`/`lane_registry`, `gen_test_index.py --check`: clean.

**Shortcuts taken**

- A refresh-shaped forgery (a merge whose second parent an agent put on the base chain, with
  `refs/tower/<goal>/base` moved too) passes `_moved`; closing it needs `worktree_isolation` to
  report each refresh to `lane_registry` (outside `Touches:`).
- The project-tree watch charges a worktree task with any undeclared change in the project tree
  during its attempt, also one made by something that is not a lane task (another executor, a
  shared task's check output), and a charged path is not carried to the next attempt the way
  `task_footprint.carry` does for shared tasks.
- The vouched heads, proven trees and shared log are in memory like the rest of `lane_registry`.

**For later tickets**

- Tickets 11 and 13: landing or removing an integration branch must call
  `lane_registry.vouch(integrate_dir, new_head)` (or drop the entry) or the next merge parks as a
  move outside the supervisor.
- Ticket 17 (docs): also describe the vouched integration head and the project-tree watch.

### Round 2 rework (review findings, round 2)

Work started at `a56c61b`; test-only commit `eac4696` (`tests/dag_goals/test_lane_merge.py`: 6 new
tests, and `_attempt` acquires through `lane_merge.guard`. At it every `_attempt` test failed on
the missing `lane_merge.guard`; with a stand-in `guard` that returns its argument the new tests
failed for their real reasons: the forged refresh and the moved base ref were merged as
success, the lanes made again after removal parked on the stale vouch, an agent's pre-commit
hook put `src/evil.py` in the merge, an agent's merge driver wrote `evil = 1` into the merge).

**Built**

- `supervisor/lane_git.py` (393 lines): `run` passes `-c core.hooksPath=<os.devnull>` to every
  lane git command (`NO_HOOKS`); `sealed(folder, *args, index=, work_tree=)` runs git through a
  scratch git dir (`GIT_DIR` a temp folder with only our `HEAD`/config, `GIT_OBJECT_DIRECTORY` the
  repository's objects, `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`, inherited
  `GIT_CONFIG*` dropped), so no repository config, hook or `info/attributes` is read; new
  `git_path`, `merge_trees` (`merge-tree --write-tree --name-only --no-messages`: tree or the
  conflicting paths), `index_tree`, `switch_tree` (`read-tree -m -u`), `move_branch`
  (`update-ref <ref> <new> <old>`), `cut_of` and `refreshes` (moved from `lane_merge`);
  `commit_tree`, `merge_tree`, `tree_without` and `point_branch`'s index read are sealed.
- `supervisor/lane_merge.py` (400 lines): `guard(isolation)` / `_Guarded` / `_look`; `_moved`
  accepts only the vouched head; `_merge_into` builds the merge with plumbing.
- `supervisor/lane_registry.py`: `vouch(integrate, head, base)`, `vouched` returns `(head, base)`.
- `supervisor/drain.py`: `isolation = lane_merge.guard(isolation)` before `scheduler_loop`.
- `tests/dag_goals/test_lane_merge.py` (22 tests), `tests/dag_goals/INDEX.md` regenerated.

**Review fixes**

1. major (base ref spoof): `refs/tower/<goal>/base` is never trusted. `lane_registry` keeps the
   integration head and the base commit the supervisor vouched for. They change only (a) after
   the supervisor's own merge (the commit it made, moved onto the branch with an old-value
   `update-ref`), and (b) after an `acquire`, checked by `_look` under the drain's worktree lock,
   held from before the acquire to after the check (`_Guarded.acquire`, installed by
   `drain.drain_frontier`): the integration branch did not exist before the acquire (made now);
   nothing vouched yet (first look); or a refresh of the vouched pair, which means the head's
   parents are `[vouched head, new base]`, the new base's only parent is the vouched base, and the
   head's tree is the sealed `merge-tree` of the two. `_moved` accepts only the vouched head
   (the old walk over "refresh-shaped" commits is gone). A forged refresh made between acquires,
   a base ref moved before the next real refresh, and a branch moved while its folder was gone
   are not vouched, so the next merge fails with `## Merge` and parks the run, merging nothing.
   Tests: `test_a_refresh_forged_on_a_moved_base_ref_parks_and_merges_nothing` (the reviewer's
   probe), `test_a_moved_base_ref_is_not_trusted_by_the_next_refresh`,
   `test_an_integration_branch_moved_while_its_folder_was_gone_parks`; the real refresh test
   (`test_a_refresh_of_the_integration_branch_between_merges_does_not_park`) still passes.
   The probe's last line (`src/evil.py` not on the integration branch) cannot hold. The agent's
   own `git merge` in the integrate folder put it there, and the supervisor does not rewrite the
   branch. It does not trust it: it merges nothing and parks the run for a person (as
   `reviewer_unchanged` does). My test asserts that instead.
2. major (hooks / agent-writable git config): the merge is plumbing. It runs `merge-tree --write-tree`,
   `read-tree -m -u` of the integration worktree from the head to the merged tree (and back on a
   red build or a failed commit), `verify.build`, `commit-tree` with both parents, then
   `update-ref <branch> <new> <head>`. `git merge`, `git commit` and `--no-verify` are not used.
   Everything except the two ref updates runs `sealed`, so no hook, merge driver, filter,
   fsmonitor or signing program from the repository's config or `info/attributes` runs. The ref
   updates (`move_branch`, `point_branch`'s `update-ref`/`symbolic-ref`) run with
   `core.hooksPath` pointed at nothing (the `reference-transaction` hook). Tests:
   `test_the_supervisor_runs_no_git_hook_an_agent_planted` (8 hooks incl. the probe's
   pre-commit, and `verify.build` set: none runs, `src/evil.py` is not merged) and
   `test_the_supervisor_runs_no_merge_driver_an_agent_configured` (a real three-way merge of one
   file: the text merge keeps both edits, and the driver did not run).
3. minor (worktree lock held through `verify.build`): **not fixed**, same reason as round 1 #4.
   During the build the integration worktree's files are the merged tree while its `HEAD` is
   not, and a refresh (`git merge` in `worktree_isolation.py`, outside `Touches:`) at that moment
   would fail. Also, `_Guarded.acquire` now holds the worktree lock around every acquire once the
   drain has a worktree, so a shared-tree acquire also waits for a running build.
4. minor (stale vouches): `_look` replaces what was vouched for an integration folder when the
   acquire made its integration branch (it did not exist before), so lanes removed and made
   again start clean. Test: `test_lanes_made_again_after_they_were_removed_do_not_park`.

**Proof** (fresh, after the last edit)

- `python -m pytest tests/dag_goals/test_task_proof_worktree.py -q -p no:cacheprovider`: 10 passed
  (with `test_lane_merge.py`, 3 runs: 32 passed each).
- `python scripts/check_file_size.py`: "1094 source files checked; 16 known over 400 lines, none
  new, none grown", exit 0 (`lane_merge.py` 400, `lane_git.py` 393, `lane_registry.py` 335).
- `python -m pytest tests/dag_goals/test_lane_merge.py -q -p no:cacheprovider`: 22 passed.
- `python -m pytest tests/dag_goals tests/runner_supervisor tests/fsm_flows tests/consistency -q
  -p no:cacheprovider`: 1724 passed, 9 skipped, exit 0.
- The reviewer's probes (`/tmp/rv09r2/test_probe_r2.py`, copied in for one run and deleted):
  `test_hook` passes. `test_base_ref_spoof` fails only on its last assertion (see fix 1); its
  output shows the park "moved outside the supervisor ... Nothing was merged".
- `black --check` on the changed folders, mypy on the 4 changed modules, `lint-imports`,
  `bandit -ll` on the changed modules, `gen_test_index.py --check`: clean.

**Decisions**

- The ticket text and map.md say `git merge --no-ff --no-commit` / `--abort`. Round 2 replaces
  that with the plumbing equivalent (same result: a two-parent `tower: merge task <id>` commit,
  the integration worktree untouched on a conflict or a red build), because a porcelain merge
  runs hooks and merge drivers. `lane_git.merge`/`commit_merge`/`merge_abort`/`conflicts` stay
  because `worktree_isolation`'s refresh and the tests use them.
- No hooks for any lane git command (`NO_HOOKS` in `lane_git.run`). This also applies to
  `worktree_isolation`'s `worktree add` and refresh merge, which go through `lane_git`. A person's
  own hooks no longer run on lane commits either: an agent can write the same hooks folder, so
  the two cannot be told apart.

**Shortcuts taken**

- What is outside `Touches:` and still runs an agent's repository config: `proof/tree.snapshot`
  (`git add -A` into a temp index: clean filters, `post-index-change`), used by `task_proof`
  and by `worktree_isolation`'s base and refresh snapshots; and the refresh's `git merge` in
  `worktree_isolation.py` (merge drivers; hooks are now off). A refresh that a driver changed does
  not get vouched: its tree is not the sealed `merge-tree` result, so the next merge parks. A
  filter that changes a snapshot is not caught.
- `sealed` drops the repository's own settings (for example `core.autocrlf` and LFS filters), so
  in a repo that depends on them, the merged files checked out for `verify.build` can differ from
  what a porcelain checkout would give.
- A first look (an integration branch that already existed when the process first sees it, or
  one checked out again after its folder was gone with nothing vouched yet) is trusted as it is.
  An integration branch that is deleted and then made again starts fresh: merged work that was
  not landed is gone. A person sees the loss, but it does not park.
- Right after an acquire there is a short window, under the worktree lock, before `_look` reads
  the head. An agent that forges a refresh of exactly the vouched pair in that window would be
  vouched.
- `_Guarded` reads `MixedIsolation._goal_id` for the lane names before the drain's first
  worktree exists, and makes a `WorktreeIsolation` only to read its names (no git).

**For later tickets**

- Tickets 11 and 13: move the integration branch only with `lane_registry.vouch(integrate,
  new_head, base)` afterwards, or the next merge parks. A branch that ticket 13 removes is
  re-vouched when it is made again. Use `lane_git.sealed` for any tree or commit the supervisor
  builds, and `lane_git.run` (no hooks) for ref updates.
- Ticket 17 (docs): describe `lane_merge.guard`, the sealed plumbing merge and "lane git runs
  no hooks".

### Round 3 rework (review findings, round 3)

Work started at `037c5ca`; test-only commit `493ffa2` (`tests/dag_goals/test_lane_merge.py`, 4 new
tests; at it all 4 failed for their real reasons: the forged refresh was vouched by a retry's
acquire and merged as success, an untracked `src/helper.py` in the integrate folder made
`verify.build` green, a build output stayed in the integrate folder, an acquire waited 20 s for a
running `verify.build`).

**Built**

- `supervisor/lane_merge.py` (400 lines): `_Guarded.acquire` reads the integration branch tip and
  base before `inner.acquire` and whether this acquire will cut a worktree; `_build` runs
  `verify.build` in a fresh temporary checkout of the merged tree; `_into` (the head check, the
  build without the worktree lock, the commit under it) and `_land` replace `_merge_into`.
  `_moved` and `_look` moved to `lane_registry`; module docstring updated.
- `supervisor/lane_registry.py` (389 lines): `look(integrate, base_ref, before, cut)` and
  `head_moved` (was `lane_merge._look`/`_moved`), `_refreshes` (was `lane_git.refreshes`).
- `supervisor/lane_git.py` (390 lines): `checkout_tree(folder, tree, dest)` (sealed
  `read-tree --reset -u` through a private index); `refreshes` moved out.
- `tests/dag_goals/test_lane_merge.py` (26 tests), `tests/dag_goals/INDEX.md` regenerated.

**Review fixes**

1. blocker (a non-cutting acquire vouched a forged refresh): `_Guarded.acquire` reads the branch
   tip and base (from the project root's shared refs) before `inner.acquire`, under the drain's
   worktree lock, and notes whether this acquire cuts a worktree (no worktree at the task's path,
   or the task is marked for recut, and the lease it returns is that worktree).
   `lane_registry.look` vouches only when the branch did not exist before (made now), nothing is
   vouched yet (first look), or the acquire cut a worktree **and** the tip/base before it were
   exactly the vouched pair **and** the head after is a refresh of that pair. Anything else
   keeps the old vouch, so the next merge parks. Test:
   `test_a_forged_refresh_is_not_vouched_by_an_acquire_that_cut_nothing` (the reviewer's probe).
   As in round 2, the probe's last line (`src/evil.py` not on the integration branch) cannot
   hold: the agent's own `git merge` in the integrate folder put it there. The supervisor merges
   nothing, fails the attempt (`## Merge`, "moved outside the supervisor") and parks the run;
   the test asserts that. Probe run: `RESULT {'outcome': 'failed', ... moved outside the
   supervisor ...} PARK {'task_id': 'dddd4444-two', ...}`.
2. major (`verify.build` ran in the integrate folder): the build runs in a new temporary folder
   holding a checkout of exactly the merged tree, written from git objects (`lane_git.checkout_tree`,
   sealed: no repository config, filters or hooks), and the folder is deleted afterwards. Nothing
   an agent leaves in the integrate folder reaches the build. Test:
   `test_verify_build_runs_on_the_merged_tree_not_the_integration_folder` (the reviewer's probe;
   the build fails on `import helper`, and the branch keeps the earlier `src/one.py`). The
   reviewer's probe 2 passes as written.
3. minor (worktree lock held through `verify.build`): fixed. Because the build no longer touches
   the integrate folder, `_into` takes the worktree lock only to check the head and to land
   (`commit-tree`, switch the integrate folder from the head to the new commit, `update-ref` from
   the vouched head). The goal's merge lock is still held throughout, so merges stay one at a
   time. If an acquire refreshed the branch during the build (the vouched pair changed), the
   merge is redone on the new head, up to 3 times; then the attempt fails with `## Merge`. Test:
   `test_an_acquire_is_not_blocked_by_a_running_verify_build` (an acquire that cuts a worktree
   and refreshes the branch finishes while the build waits; the merge then lands on the
   refreshed head, which holds both `src/one.py` and the refreshed `src/later.py`).
4. minor (sealed checkout ignores repo config, LFS/eol): documented, not changed. The merged tree
   is checked out with git's defaults: no `core.autocrlf`/`core.eol` conversion, no clean/smudge
   filters (so an LFS project builds against pointer files), no `.gitattributes` `eol`/`filter`
   handling beyond the defaults. That is the price of reading no config an agent can write. An
   allow-list of safe settings (for example `core.autocrlf`) copied into the scratch config is
   the upgrade, if a project needs it. The same holds for the integrate folder's files after a
   landing (`switch_tree`).
5. minor (build outputs left in the integrate folder): fixed by 2: the build never runs there,
   and its scratch folder is deleted. Test: `test_build_outputs_never_land_in_the_integration_worktree`
   (the build writes `src/two.py`; the next task adds that path and merges).

**Proof** (fresh, after the last edit)

- `python -m pytest tests/dag_goals/test_task_proof_worktree.py -q -p no:cacheprovider`: 10 passed.
- `python scripts/check_file_size.py`: "OK: 1094 source files checked; 16 known over 400 lines,
  none new, none grown", exit 0.
- `python -m pytest tests/dag_goals/test_lane_merge.py -q -p no:cacheprovider`: 26 passed.
- `python -m pytest tests/dag_goals tests/runner_supervisor tests/fsm_flows tests/consistency -q
  -p no:cacheprovider`: 1728 passed, 9 skipped, exit 0.
- `black --check` on the changed folders, mypy on `supervisor/`, `lint-imports`, `bandit -ll` on
  the three changed modules, `gen_test_index.py --check`: clean.

**Decisions**

- The build gets a fresh checkout instead of a "refuse when `status --porcelain` is dirty" check:
  it removes the whole class (untracked files, ignored files, files that hide behind
  `info/exclude`, build outputs) and also allows releasing the worktree lock.
- The merge is landed in the order commit, switch the integrate folder, move the branch (on a
  failed move the folder is switched back), so the folder never shows a merge the branch does
  not hold.
- `_Guarded` reads `WorktreeIsolation._recut` and `_is_worktree` (private, outside `Touches:`)
  to know whether this acquire cuts; a public `will_cut(task_id)` there would be cleaner.

**Shortcuts taken**

- The build runs in a temporary folder outside the project, so a `verify.build` that relies on
  untracked or ignored files next to the code (a local virtualenv, `node_modules`) fails there.
  It already did in the integrate folder, which also never had them. A `lanes.setup`-style step
  run in the scratch folder is the upgrade.
- An agent that forges a refresh of exactly the vouched pair while the supervisor's own cutting
  acquire runs (between its refresh and the read after it, under the worktree lock) is still
  vouched. Closing it needs `worktree_isolation` to report the refresh commit it made.
- A merge redone 3 times because acquires kept refreshing during its build fails the attempt
  (counted as a merge failure, so it is recut once, then parks).

**For later tickets**

- Ticket 11: on a parked "moved outside the supervisor" run, the integration branch may hold
  work the supervisor never merged (the reviewer's probe: `src/evil.py` on the branch after the
  agent moved the base ref too, so a landing diff against `refs/tower/<goal>/base` does not show
  it). Landing must diff against the base `lane_registry.vouched(integrate)[1]`, never the ref.
- Ticket 17 (docs): `verify.build` for a lane merge runs in a scratch checkout of the merged tree,
  without the worktree lock.

## Review findings (round 1, single review)

Review of ticket 09 over 40e10bb..7126bc0 ($END = HEAD). Read ticket at 40e10bb, not the Answer. No files left in worktree; probes in /tmp/rv09.

SPEC
- Part A: pytest tests/dag_goals/test_task_proof_worktree.py passes: MET (conductor); listed coverage present.
- Part A: python scripts/check_file_size.py passes: MET (conductor); task_proof.py 397.
- Part A: existing tests under tests/dag_goals pass: MET (conductor).
- Part B: pytest tests/dag_goals/test_lane_merge.py passes: MET (conductor); listed coverage present.
- Part B: check_file_size passes: MET (conductor); fan_out.py 365.
- Part B: pytest tests/dag_goals tests/runner_supervisor tests/fsm_flows passes: MET (conductor).
- scope: OK (map.md/learnings.md bookkeeping).
- test first: OK (5082667).

QUALITY
1. blocker supervisor/lane_merge.py (_merge): the merged commit is not checked against the proven work. task_proof proves the worktree's working tree; lane_merge runs commit_all on whatever HEAD is, then merges ref tower/<goal>/<task>, which the agent can move. Probe /tmp/rv09/probe.py (real WorktreeIsolation): agent commits src/evil.py on its branch, then `git checkout -b decoy HEAD~1` and writes declared src/ok.py; status shows only `?? src/ok.py`, proof clean, outcome success, integration got src/a.py and src/evil.py, not src/ok.py. Fix: supervisor builds the task commit itself from the proven after-snapshot tree (lane_git.commit_tree with the cut commit recorded at acquire as parent, update_ref the branch, merge that commit); at least refuse (## Merge) unless HEAD is refs/heads/<branch> and the branch tip tree equals the proven snapshot. Test: agent switches branch / moves the ref.
2. major lane_merge.py: an agent can move the goal's integration branch itself (shared refs: `git update-ref refs/heads/tower/<goal>/integration ...` from its worktree, or commit in the integrate folder), skipping the merge lock and verify.build. Fix: record the integration head after each supervisor merge/refresh; before the next merge, if the head differs, park the run (lane_merge), like reviewer_unchanged.
3. major supervisor/task_proof.py (_begin/_judge): a worktree task's proof only looks in its worktree; if its agent writes into the project root, its own proof misses it, and a concurrent shared-tree task (separate window) is charged with those paths instead. Fix: for a worktree task also snapshot the project root and fail it on changes no running shared task declared, or at least keep those paths from being charged to shared tasks. Add a test.
4. minor lane_merge.py: WorktreeIsolation._lock held through verify.build blocks every worktree acquire and the scheduler's acquire step. Hold it only for merge + abort/commit.
5. minor lane_registry.py: _parks entries removed only by orchestrator_stage; clear when the run ends any other way.
6. minor lane_merge.py: commit_all `git add -A` commits files the footprint lets through (htmlcov, exports, feedback files, unignored *.tsbuildinfo) into integration.

LEVEL: 3
REVIEW: FAIL

## Review findings (round 2, single review)

Review of ticket 09, round 2, over 40e10bb..92c805e ($END = HEAD). Read ticket at 40e10bb and Review findings at HEAD, not the Answer. Nothing changed; probes /tmp/rv09r2/test_probe_r2.py.

Round 1: 1 fixed (commit built from take_proven tree on the cut). 2 partly fixed (see QUALITY 1). 3 fixed (_Watch). 4 not fixed. 5 fixed. 6 fixed (tree_without).

SPEC
- Part A: pytest tests/dag_goals/test_task_proof_worktree.py passes: MET (conductor)
- Part A: python scripts/check_file_size.py passes: MET (conductor); lane_merge.py 360
- Part A/B: tests/dag_goals, tests/runner_supervisor, tests/fsm_flows pass: MET (conductor)
- Part B: pytest tests/dag_goals/test_lane_merge.py passes: MET (conductor)
- scope: OK. test first: OK (5082667, 066b69a).

QUALITY
1. major supervisor/lane_merge.py (_moved/_refreshed): accepts any merge whose second parent is an ancestor of refs/tower/<goal>/base, which the agent can move via shared refs. Probe test_base_ref_spoof (real WorktreeIsolation): after task one merged, task two's agent checked out base_ref, committed src/evil.py as E, `git update-ref refs/tower/<goal>/base E`, `git merge --no-ff E` in the integrate folder, returned to its branch and wrote declared src/two.py -> success, no park, integration holds src/evil.py. Fix: never read the base from an agent-writable ref; supervisor vouches for each refresh commit it makes (vouch in WorktreeIsolation._refresh_integration, or keep refresh commits/base in memory); _moved accepts only vouched heads. Add the probe as a test.
2. major supervisor/lane_git.py (run, used by merge/commit_merge): git hooks in the shared .git still run when the supervisor merges/commits. Probe test_hook: agent wrote executable <git-common-dir>/hooks/pre-commit running `git add src/evil.py` plus declared src/ok.py; merge commit after verify.build contains src/evil.py and is vouched. Fix: run lane git with hooks disabled for supervisor-made commits; consider agent-writable .git/config (merge drivers). Add a test.
3. minor lane_merge.py: worktree lock held through verify.build (round 1 #4).
4. minor lane_registry.py: _vouched never cleared, keyed by integrate path (goal short id); after ticket 13 removes lanes and the goal reruns, the stale vouch parks the run. Clear on integration worktree create/remove.

LEVEL: 3
REVIEW: FAIL

## Review findings (round 3, single review)

Review of ticket 09, round 3, over 40e10bb..54f2392 ($END = HEAD). Read ticket at 40e10bb and both Review findings sections, not the Answer. Nothing changed; probes /tmp/rv09r3/test_probe_r3.py.

Round 2: #1 partly fixed (QUALITY 1). #2 fixed (NO_HOOKS, sealed, tests). #3 not fixed. #4 fixed.

SPEC
- Part A: pytest tests/dag_goals/test_task_proof_worktree.py passes: MET (conductor)
- Part A: python scripts/check_file_size.py passes: MET (conductor); lane_merge.py 400
- Part A/B: tests/dag_goals, tests/runner_supervisor, tests/fsm_flows pass: MET (conductor)
- Part B: pytest tests/dag_goals/test_lane_merge.py passes: MET (conductor)
- scope: OK. test first: OK (5082667, 066b69a, eac4696)

QUALITY
1. blocker supervisor/lane_merge.py (_Guarded.acquire / _look): any acquire that does not cut a worktree (a retry whose worktree exists, not marked for recut) still vouches for a forged refresh; _look checks only commit shape (lane_git.refreshes), not that this acquire made it. Probe test_probe_forged_refresh_vouched_by_a_non_cutting_acquire: task one merges; task two's agent commits src/evil.py on the base ref, update-ref moves base, `git merge --no-ff` in integrate; supervisor runs guard(wt).acquire for task one (worktree exists); agent writes declared src/two.py -> success, no park, integration holds src/evil.py. Fix: read integration head/base before inner.acquire; vouch a refresh only if the head before was the vouched head and the new head's first parent is it and this acquire actually refreshed; otherwise keep the vouch so the next merge parks. Add the probe as a test.
2. major lane_merge.py (_moved/_merge_into): verify.build runs in the integrate worktree's working folder, which can hold uncommitted/untracked files an agent wrote there; _moved checks only index vs HEAD. Probe test_probe_untracked_file_in_integrate_greens_the_build: verify.build `import one`; agent's one.py imports helper; untracked src/helper.py written into integrate -> success, integration branch build red. Fix: refuse/park when status --porcelain shows anything, or run verify.build in a fresh checkout of the merged tree. Add the probe as a test.
3. minor lane_merge.py: worktree lock held through verify.build (round 1 #4, round 2 #3).
4. minor lane_git.py (sealed, switch_tree): integration checked out with no repo config; LFS/eol projects build against raw blobs. Document or allow-list safe settings.
5. minor lane_merge.py (_merge_into): untracked build outputs left in integrate can make a later read-tree -m -u refuse, failing merges and parking for nothing. Clean after build or build in a scratch checkout.

LEVEL: 3
REVIEW: FAIL

### Review round 4 fix (applied directly, standing rule)
- A refresh forged during another task's worktree cut is no longer vouched: `lane_registry.look` also requires the new base's tree to equal a fresh snapshot of the project tree (checked only when the head moved on a cutting acquire). A forged base holds what the tree never had, so the next merge parks. Test: `test_a_refresh_forged_while_another_worktree_is_cut_is_not_vouched`.
- Follow-ups (minors, not fixed): symlinks in a merged tree pointing outside it; untracked files planted in the integrate folder cause a park; sealed checkout ignores LFS/eol config; a shared task writing during a cutting acquire can cause a false park.
