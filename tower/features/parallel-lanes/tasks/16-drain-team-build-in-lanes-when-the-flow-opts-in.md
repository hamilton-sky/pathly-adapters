# Drain team-build's `BUILDING` in lanes when the flow opts in

Type: task
Status: resolved
Blocked by: 13
Test first: yes
Level: 2
Builder: backend
Acceptance: python -m pytest -p tests.conftest tower/features/parallel-lanes/acceptance/test_story_9_several_builders_in_team_build.py -q -p no:cacheprovider
Touches: src/sky_tower_orchestrator/supervisor/fan_out.py, src/sky_tower_data/core/flows/team-build.flow.yaml, tests/fsm_flows/test_team_build_lanes.py (new), tests/INDEX.md, tests/fsm_flows/INDEX.md

Brief item 14. team-build's `BUILDING` is one builder. A flow that declares
`parallel_states: {BUILDING: {isolation: mixed}}` already reaches `fan_out.run_stage`'s drain (it
reads the flow's own `parallel_states`), and ticket 09 Part B, ticket 11 and ticket 13 merge, land and clean up there.
What is missing:

1. **An empty frontier must not swallow a fix round.** After a failed review the FSM goes back to
   `BUILDING`; there is then no ready task, and a drain of nothing would hand an unchanged tree to
   the reviewer again. In `fan_out.run_stage`: for a parallel state whose frontier has no ready task
   for the run's goal (`get_ready_tasks`, the same board and scope `_drain` uses) when the stage
   starts, run the single spawn exactly as the non-parallel branch does. `goal-loop` keeps its
   behaviour (its `DRAINING` with no ready task reaches the join, as today).
2. The opt-in is the flow's own entry (spec Decisions, "team-build opt-in"; spec Interfaces,
   "team-build opt-in"): no new setting. In the packaged `team-build.flow.yaml`, add a comment above
   `gates:` saying how to opt in (a project-scoped `team-build` flow definition with the entry,
   written by `upsert_flow_definition` or Studio's flow editor), and that the reviewer then reviews
   the landed result. Do not add the entry to the packaged flow.
3. `fan_out.py` must stay at or under 400 lines.

## Not in this ticket

- A per-goal switch in Studio's goal panel: not planned (the flow is the switch).

## Done when

- `python -m pytest tests/fsm_flows/test_team_build_lanes.py -q -p no:cacheprovider` passes and
  covers, on a temporary git repo with fake agents, a team goal whose project has a project-scoped
  `team-build` flow definition with the opt-in, stored through `upsert_flow_definition` exactly as
  spec Interfaces says (not a flow dict handed to `run_stage`):
  `BUILDING` spawns the goal's three ready tasks at once (two shared, one worktree), the worktree
  task lands before the `BUILDING->REVIEWING` gates, and the reviewer is spawned once, after all
  three, with every change in the project tree; a review that writes `REVIEW_FAILURES.md` sends the
  run back to `BUILDING`, which runs one builder spawn (no ready task) and the reviewer again; the
  packaged team-build (no opt-in) still runs one builder for `BUILDING`.
- `python scripts/check_file_size.py` passes.
- All existing tests under `tests/fsm_flows` and `tests/runner_supervisor` still pass.

```check
$ python -m pytest tests/fsm_flows/test_team_build_lanes.py -q -p no:cacheprovider
exit 0
prints passed
$ python scripts/check_file_size.py
exit 0
$ python -m pytest tests/fsm_flows tests/runner_supervisor -q -p no:cacheprovider
exit 0
```

## Reference

- spec.md § Story 9, § Decisions ("team-build opt-in"), § Edge cases
- `src/sky_tower_orchestrator/supervisor/fan_out.py` (`run_stage`, `_drain`)
- `src/sky_tower_data/core/flows/team-build.flow.yaml`
- `tests/runner_supervisor/test_fan_out.py`
  (`test_goal_loop_is_the_one_packaged_state_that_takes_the_fan_out_branch`: it must keep passing,
  which is why the packaged team-build gets a comment, not the entry)

## Answer

Built on base 0dbcbf2.

1. **Empty frontier.** `fan_out.run_stage` takes the single-spawn branch when the state is not
   parallel or `fan_out_frontier.nothing_to_drain(state)` is true: no ready task on the board,
   scope and goal `_drain` uses (stale claims reclaimed first, as `scheduler_loop` does) and no
   merged work waiting to land.
2. **Opt-in.** A comment above `gates:` in the packaged `team-build.flow.yaml`; no entry added.
3. **Size.** `fan_out.py` is 330 lines: `_frontier_scope` and `_goal_board` moved to the new
   `supervisor/fan_out_frontier.py` with `nothing_to_drain` (`fan_out` imports both names back).

Decisions to check:
- `goal-loop` is excluded by flow name (`state.flow`). Any other parallel flow, a custom one
  included, gets the single spawn on an empty frontier.
- Added beyond the ticket: merged, unlanded work still goes through the drain
  (`lane_land.pending`). Without it a resumed `lane_landing` park, which has no ready task, would
  run a builder and never land. Covered by the resume test.
- A frontier lookup that raises keeps the drain (today's behaviour) and logs a warning.

Outside Touches: `supervisor/fan_out_frontier.py` (new), `supervisor/lane_land.py` (`pending`,
and `_merged` shared with `land`).

What the tests found about the real flow: a reviewer's `feedback/REVIEW_FAILURES.md` does not send
the FSM to `BUILDING`. The feedback loop spawns a builder while the state stays `REVIEWING`, which
never reaches the drain. A root `REVIEW_FAILURES.md` (the flow's `on_artifact` rule) is parked by
`reviewer_unchanged`. So the new branch is reached on a `BUILDING` entered with its tasks already
done (a resume) or a goal with no tasks. The test covers that with done tasks, and covers the failed
review through the feedback loop.

Tests run (not the whole folders): `tests/fsm_flows/test_team_build_lanes.py` (4),
`test_golden_path.py`, `test_team_build_per_task.py`, `test_two_flows.py`,
`test_parallel_states_schema.py`; `tests/runner_supervisor/test_fan_out.py`,
`test_spawn_window.py`, `test_spawn_workspace.py`; `tests/dag_goals/test_drain_shared.py`,
`test_loop_*.py`, `test_lane_land.py`, `test_lane_cleanup.py`, `test_lane_merge.py`,
`test_mixed_isolation.py`, `test_task_proof.py`, `test_goals_share_no_tree.py`;
`tests/http_api/test_run_lanes_view.py`; `tests/consistency`: 345 passed. Story 9 acceptance: 2
passed. `check_file_size`, `gen_test_index --check`, black, mypy, lint-imports, bandit: clean.

Follow-ups:
- 17: `src/sky_tower_orchestrator/CLAUDE.md` should name `fan_out_frontier.py` (it cites
  `fan_out._frontier_scope` and `_goal_board`) and describe the team-build opt-in and the
  empty-frontier spawn.
