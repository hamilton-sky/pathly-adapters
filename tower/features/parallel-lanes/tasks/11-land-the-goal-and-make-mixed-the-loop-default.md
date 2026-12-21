# Land the goal in the project tree before the join, and make `goal-loop` use mixed lanes

Type: task
Status: open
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
