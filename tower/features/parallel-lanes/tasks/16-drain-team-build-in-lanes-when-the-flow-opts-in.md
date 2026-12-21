# Drain team-build's `BUILDING` in lanes when the flow opts in

Type: task
Status: open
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
