# Land the goal in the project tree before the join, and make `goal-loop` use mixed lanes

Type: task
Status: resolved
Blocked by: 03, 09
Test first: yes
Level: 3
Builder: backend
Acceptance: python -m pytest -p tests.conftest tower/features/parallel-lanes/acceptance/test_story_2_disjoint_tasks_share_the_tree_overlapping_tasks_get_their_own_worktree.py tower/features/parallel-lanes/acceptance/test_story_3_worktree_tasks_merge_one_at_a_time_behind_the_build_gate.py tower/features/parallel-lanes/acceptance/test_story_4_the_goal_lands_in_the_person_s_tree.py -q -p no:cacheprovider
Touches: src/sky_tower_orchestrator/supervisor/lane_land.py (new), src/sky_tower_orchestrator/supervisor/lane_git.py, src/sky_tower_orchestrator/supervisor/lane_registry.py, src/sky_tower_orchestrator/supervisor/orchestrator_stage.py, src/sky_tower_orchestrator/supervisor/fan_out.py, src/sky_tower_orchestrator/supervisor/lane_merge.py, tests/comms_board/autopilot_acceptance_support.py, src/sky_tower_data/core/flows/goal-loop.flow.yaml, tests/dag_goals/test_lane_land.py (new), tests/dag_goals/test_drain_shared.py, tests/dag_goals/test_loop_is_an_fsm_flow.py, tests/INDEX.md, tests/dag_goals/INDEX.md

Brief item 10, and the default of item 7. The worktree tasks' work is on the goal's integration
branch; the join gates read the project tree. Land it there when the drain ends, then switch
`goal-loop` to `mixed`.

1. New `supervisor/lane_land.py`, `land(state, goal_id) -> dict`: when the goal has an integration
   branch with changes since `refs/tower/<goal>/base` (ticket 03 Part D): `git diff --binary <base>
   tower/<goal>/integration` → `git apply --check` in the project root → `git apply`. Plain apply
   only: `HEAD`, the index and the person's branch are untouched (spec Decisions, "How the goal
   lands"). Returns `{"landed": bool, "paths": [...], "reason": str}`. Nothing to land → landed with
   no paths.
2. Call it in `fan_out._drain` after the last drain and before returning, only when no park is
   recorded (ticket 09 Part B). When `--check` fails, nothing is applied, the branch is kept, and the run
   is parked through ticket 09 Part B's park record with `error_kind` `lane_landing` and an escalation that
   names `tower/<goal>/integration` and the paths that did not apply. Ticket 09 Part B's park path lives
   in `lane_registry.py` (the record) and `orchestrator_stage.py` (`_park` with `error_kind`
   `lane_merge`): if either fixes the kind to `lane_merge`, make it take the kind there. The join
   gates then run as today, on the project tree. Every git command goes through `lane_git`
   (ticket 03 Part D: `diff --binary`, `apply --check`, `apply`); add one there if it is missing.
3. `goal-loop.flow.yaml`: `DRAINING: {isolation: mixed}` (keep the comment block honest: what
   mixed does, that `max_workers` defaults to 4). Update the two tests that pin `lane`
   (`test_drain_shared.py::test_loop_executor_uses_the_audited_isolation_not_a_bare_serial_pin` and
   `test_loop_is_an_fsm_flow.py::test_the_goal_loop_flow_validates_and_declares_its_fan_out`) to the
   new isolation; do not loosen any other assertion.
4. Every existing goal-loop test (round one and two acceptance, `test_build_proof_acceptance.py`)
   must still pass: their tasks declare no `files`, so on a git project they now run in worktrees
   and land at the drain's end. One test helper must change, because it posts the wrong root once
   a task runs in a worktree: `completion_report` in `tests/comms_board/autopilot_acceptance_support.py`
   posts `"project_root": payload["cwd"]` to `/runner/event`, which files the AGENT_DONE under
   `(project_root, feature)`; a worktree `cwd` files it where the supervisor never looks. Switch it
   to `payload["project_root"]` (the key ticket 03 Part B adds to every `TERMINAL_SPAWN`), which is what
   the real completion-report fragment posts. Change no assertion in the tests themselves; any other
   failure there is this ticket's bug, not the test's. (Round two's consult helper,
   `autopilot_round_two_support.consult_says`, also posts `payload["cwd"]`, but a consult is a board
   run spawned in the project root, so it stays.)

`fan_out.py` must stay at or under 400 lines.

## Not in this ticket

- Removing the lanes after landing: ticket 13. team-build landing: ticket 16 (it reuses this).

## Done when

- `python -m pytest tests/dag_goals/test_lane_land.py -q -p no:cacheprovider` passes and covers,
  driving a real `goal-loop` run in process on a temporary git repo (round one learnings 12): two
  disjoint shared-tree tasks and two overlapping worktree tasks all end in the project tree as
  uncommitted changes with `HEAD` and `git diff --cached` unchanged, and the run reaches `DONE`;
  `verify.test` set to a command that checks all four changes passes at the join; when the
  person's tree changed a landed file meanwhile so the patch does not apply, no file changes, the
  branch is kept and the run is `parked` with `error_kind == "lane_landing"`.
- `python -m pytest tests/dag_goals tests/fsm_flows tests/comms_board -q -p no:cacheprovider`
  passes.
- `python scripts/check_file_size.py` passes.

```check
$ python -m pytest tests/dag_goals/test_lane_land.py -q -p no:cacheprovider
exit 0
prints passed
$ python -m pytest tests/dag_goals tests/fsm_flows tests/comms_board -q -p no:cacheprovider
exit 0
$ python scripts/check_file_size.py
exit 0
```

## Reference

- spec.md § Story 4, § Decisions ("How the goal lands"), § Migration and compatibility
- map.md § Decisions so far (`git apply`, `git diff --binary`)
- `tower/features/chief-autopilot/learnings.md` (12), `tests/dag_goals/test_loop_task_waits.py`

## Answer

Built (base a189715, test d506914, code in the next commit):

1. `supervisor/lane_land.py` (new). `land(state, goal_id) -> {"landed", "paths", "reason"}` (+
   `branch`, `head`, `base` when there is a branch). It diffs the `(head, base)` pair
   `lane_registry.vouched(integrate)` holds, never `refs/tower/<goal>/base` or the branch tip read
   from disk: `lane_git.diff_binary` → `lane_git.apply_check` in the project root → `lane_git.apply`
   (plain apply: `HEAD`, index and branch untouched). No goal, no integration worktree or no vouch:
   landed with no paths. On success `lane_registry.landed(goal_id)` is called (handoff 03).
   `park(state, goal_id, landing)` records `lane_registry.park` with `kind: "lane_landing"`,
   the branch, the paths `git apply --check` refused (parsed from its `error:` lines, else every
   path of the patch), head/base and git's output; `park_text` is the escalation (names the
   branch, the paths, git's output, a `git diff --binary <base> <head> | git apply --3way` hint and
   the resume call).
2. `fan_out._drain` calls `lane_land.land` after the last drain when `_abort_check()` is false
   (no park recorded, not aborted), and `lane_land.park` when it did not land (375 lines).
   `orchestrator_stage` parks with the record's `kind` (default `lane_merge`) and picks
   `lane_land.park_text` or `lane_merge.park_text` by it. `lane_registry.park`'s docstring names
   `kind`.
3. `goal-loop.flow.yaml`: `DRAINING: {isolation: mixed}`, comment rewritten (what mixed does,
   landing, `max_workers` defaults to 4, non-git fallback). The two pinned tests now expect
   `mixed` / `MixedIsolation`.
4. `autopilot_acceptance_support.completion_report` posts `payload["project_root"]`.

Decisions for the reviewer:
- `lane_git.diff_binary` now runs `sealed` (commit ids only) with `--no-textconv`: porcelain
  `git diff` applies a textconv driver by default and reads `diff.noprefix`/`diff.relative` from
  the repo config, any of which would make the patch wrong or run an agent-planted program. It was
  not called anywhere before. `lane_git.py` is at 400 lines.
- The head landed is the vouched head, not the branch tip (an agent can move the branch; the
  vouched commit id is the supervisor's own). Landing does not move the integration branch, so it
  does not call `vouch` (handoff 09 asks for that after a move only).
- A landing is remembered per integration worktree (`lane_land._landed`, in memory): a later
  landing whose vouched base is the same starts from the head that landed last, so a resumed drain
  of the same run never re-applies a patch (which would fail `--check` and park). A refresh after a
  landing changes the base, and the diff starts there.
- Landing is skipped on abort (spec Risks: abort drops unlanded work) and on a merge park.

Files outside Touches (each needed for "every existing goal-loop test still passes"):
- `tests/fsm_flows/build_proof_acceptance_support.py`: the fake agent's `write`/`read` wrote into
  the project root whatever folder its spawn was started in; under `mixed` its tasks (no `files`)
  run in worktrees, so `lane_merge` failed them `## Footprint`. The harness now works in
  `lane_workspace.folder(run_id, root)` during a spawn (a helper, like `completion_report`; no
  assertion changed). All 11 tests of `test_build_proof_acceptance.py` pass.
- `tests/dag_goals/test_lane_merge.py::test_two_worktree_tasks_merge_one_at_a_time_and_both_reach_the_integration_branch`
  asserted `src/one.py` is absent from the project tree after `fan_out.run_stage`; Story 4 now
  lands it there. The assertion is replaced by: the file is in the tree with the task's text, the
  person's branch still has only its first commit, and nothing is staged.

Done when:
- `python -m pytest tests/dag_goals/test_lane_land.py -q -p no:cacheprovider`: 3 passed (3 runs).
- `python -m pytest tests/dag_goals tests/fsm_flows tests/comms_board -q -p no:cacheprovider`:
  1 failed, 2741 passed, 9 skipped. NOT met because of one test that already fails at the base
  commit a189715 (checked in a worktree of a189715, 2 of 2 runs):
  `test_lane_merge.py::test_a_second_conflict_of_the_same_task_parks_the_run_for_a_human`.
  Cause (ticket 09's `lane_registry.look`): its repo has no `.gitignore`, so the run's board home
  (`tower/features/feat-merge/`: BOARD.json, EVENTS.jsonl mirrors) changes the project tree
  between the refresh's snapshot and `look`'s second `tree.snapshot(root)`; the refresh is not
  vouched and the next merge parks "moved outside the supervisor" instead of conflicting. With
  `tower/` ignored in that test's repo it passes 3 of 3 at a189715. Any shared-tree write during a
  worktree cut races the same way, so real runs can park on it: a follow-up for ticket 09's code
  (compare the base with a snapshot that ignores the run's board home and paths shared-tree tasks
  declare, or with the snapshot the refresh itself took), not changed here.
- `python scripts/check_file_size.py`: OK.

Acceptance (stories 2, 3, 4): 16 passed, 1 failed:
`test_story_3...::test_a_red_build_in_the_integration_worktree_fails_the_attempt_and_reruns_it`
(asserts `verify.build` ran with cwd = the integration worktree; ticket 09 runs it in a scratch
checkout. Fails the same at the test commit without this code). All three Story 4 tests pass.

Also run: tests/consistency (95 passed), tests/runner_supervisor + the other goal-loop tests in
http_api/storage_paths/db (588 passed), black, mypy, lint-imports, bandit -ll, gen_test_index
--check, check_no_mirror_reads: clean.

Follow-ups: ticket 13 removes the lanes after a landing (`lane_land.land` keeps the branch and
worktrees); ticket 16 can reuse `lane_land.land`/`park` for team-build; ticket 17 documents
`lane_landing` and the `mixed` default (root and orchestrator CLAUDE.md still say goal-loop uses
`lane`).

### Review round 1 fix (applied directly)
- The landing escalation no longer tells the person to resume after applying the work by hand (a resume lands the same work again and parks again): put the paths back and resume, or apply by hand and abort. Test: `test_the_landing_escalation_never_offers_a_resume_after_a_hand_apply`.
- Follow-ups (minors): `_landed`/`_vouched` are in memory only (a restart loses an unlanded vouch, and `_landed` never shrinks); `_start` can diff from a stale landed head if the person reverts landed work back to the base tree; `_refused_paths` fallback text may over-blame paths.
- The domain-suite failure the build saw (`test_a_second_conflict_of_the_same_task_parks_the_run_for_a_human`) was story 09's refresh vouching; fixed in 1b26781.
