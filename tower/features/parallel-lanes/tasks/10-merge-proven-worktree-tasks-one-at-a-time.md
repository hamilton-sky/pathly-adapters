# Merge proven worktree tasks into the integration branch, one at a time, behind `verify.build`

Type: task
Status: parked (folded into 09)
Blocked by: 08, 09
Test first: yes
Level: 3
Builder: backend
Touches: src/sky_tower_orchestrator/supervisor/lane_merge.py (new), src/sky_tower_orchestrator/supervisor/lane_git.py, src/sky_tower_orchestrator/supervisor/lane_registry.py, src/sky_tower_orchestrator/supervisor/drain.py, src/sky_tower_orchestrator/supervisor/fan_out.py, src/sky_tower_orchestrator/supervisor/orchestrator_stage.py, tests/dag_goals/test_lane_merge.py (new), tests/INDEX.md, tests/dag_goals/INDEX.md

Brief item 9. A proven worktree task's work sits on its branch. The supervisor, not an agent,
merges it into the goal's integration branch, one task at a time, and only a merge that builds
advances the integration head.

1. New `supervisor/lane_merge.py`, `wrap(spawn_fn)` with the scheduler's spawn signature, put
   around the proof in `drain.drain_frontier` (`tracker.wrap(lane_merge.wrap(task_proof.wrap(...)))`,
   search `spawn_fn=tracker.wrap(`). For a run id whose bound workspace (`lane_workspace`) is a
   worktree:
   - a lease `lane_registry` marks refused (ticket 08) fails at once without spawning, and parks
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
     (built and tested in ticket 07; this ticket only calls it)
     so its next attempt starts in a worktree cut from the new integration head. The second time,
     park.
2. Park: record on the run (`lane_registry`, by the FSM run id) the task, its branch and the reason;
   `fan_out._drain`'s abort predicate (search `def _abort_check`) also stops on a recorded park, so
   no new task is claimed and the running ones finish; `orchestrator_stage` (next to
   `take_run_waits`) takes the park, posts a human escalation (`human_escalation.post_human_escalation`)
   naming the task, the branch `tower/<goal>/<task>` and the reason, and parks the run with
   `error_kind` `lane_merge` (its `_park`). The worktree is kept.
3. Every git command goes through `lane_git` (ticket 07: commit, `merge --no-ff --no-commit`,
   `merge --abort`, the conflicting paths). If one this ticket needs is missing there, add it to
   `lane_git.py` with a test in this ticket's test file; never run git from `lane_merge.py`.
4. `fan_out.py` must stay at or under 400 lines (ticket 08 moved `_resolve_isolation` out).

## Not in this ticket

- Applying the integration branch to the project tree: ticket 11.
- Removing branches and worktrees: ticket 13. Showing the queue: ticket 14.

## Done when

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
$ python -m pytest tests/dag_goals/test_lane_merge.py -q -p no:cacheprovider
exit 0
prints passed
$ python scripts/check_file_size.py
exit 0
$ python -m pytest tests/dag_goals tests/runner_supervisor tests/fsm_flows -q -p no:cacheprovider
exit 0
```

## Reference

- spec.md § Story 3, § Happy path (main failure path), § Edge cases
- map.md § Decisions so far (`git merge --no-ff --no-commit`, `--abort`)
- `src/sky_tower_orchestrator/supervisor/base_smoke.py` (a park with a human escalation)
- `src/sky_tower_orchestrator/supervisor/orchestrator_stage.py` (`_park`, `take_run_waits`)
- `src/sky_tower_orchestrator/fsm/gates/command.py` (`_get_setting`, `_resolve_timeout`)

## Answer
