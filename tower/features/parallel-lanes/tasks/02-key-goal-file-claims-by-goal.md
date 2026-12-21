# Key goal file claims by goal, not by feature scope

Type: task
Status: open
Blocked by: —
Test first: yes
Level: 3
Builder: backend
Touches: src/sky_tower_orchestrator/supervisor/goal_claims.py (new), src/sky_tower_orchestrator/supervisor/goal_executor.py, src/sky_tower_orchestrator/supervisor/file_claims.py, tests/runner_supervisor/test_goal_claims.py (new), tests/comms_board/test_comms_goals_run.py, tests/INDEX.md, tests/runner_supervisor/INDEX.md

Brief item 2. `goal_executor.start_goal_run` claims files under `scope or project_root`, and
`file_claims.try_claim` skips a claim with the same key and refreshes it. So two goals of one
feature never check each other, and the first to finish (`file_claims.release(scope)`) drops the
other's claim.

1. First write the test that shows it on master: two goals of one feature with overlapping
   `files`, both started with `executor: single` and a fake `spawn_fn`, `block=False`; the second is
   not refused today, and releasing the first drops the second's claim.
2. Move the "Cross-feature collision gate" block out of `start_goal_run` (search
   `_serialize = (`) into a new `supervisor/goal_claims.py`: `claim(conn, goal_id, scope,
   project_root) -> tuple[dict | None, Callable[[], None]]` returns the `project_busy` refusal (or
   None) and the release function. The key is the goal id. The refusal's `holder` is the other
   claim's key. `goal_executor.py` is a ratchet baseline at 492 lines: it must end shorter, not
   longer.
3. `file_claims`: rename the parameter `scope` to `key` in `try_claim`, `release` and `active`
   (docstrings: a key is a goal id), keeping the same-key refresh. Its module docstring stops
   calling worktree isolation future work only where this ticket makes it false.

`test_comms_goals_run.py` seeds claims with keys like `"feature-A"`; those tests should pass
unchanged. Change one only if its expectation was the bug (and say so in the Answer).

## Not in this ticket

- `loop` goals skipping the refusal and using worktrees instead: ticket 12.

## Done when

- `python -m pytest tests/runner_supervisor/test_goal_claims.py -q -p no:cacheprovider` passes
  and covers: two goals of one feature with overlapping files, the second `single` goal is refused
  `project_busy` with `holder` = the first goal's id; ending the first (its `on_done`) does not drop
  the second goal's claim when the second is running; disjoint goals of one feature both run;
  `serialize_feature_builds=false` still turns the gate off.
- `python scripts/check_file_size.py` passes (`goal_executor.py` below its baseline).
- All existing tests under `tests/runner_supervisor` and `tests/comms_board` still pass.

```check
$ python -m pytest tests/runner_supervisor/test_goal_claims.py -q -p no:cacheprovider
exit 0
prints passed
$ python scripts/check_file_size.py
exit 0
$ python -m pytest tests/runner_supervisor tests/comms_board -q -p no:cacheprovider
exit 0
```

## Reference

- spec.md § Story 6
- `src/sky_tower_orchestrator/supervisor/goal_executor.py` (`start_goal_run`, `_release_project`,
  `_on_done_release`)
- `tests/runner_supervisor/test_file_claims.py`, `tests/comms_board/test_comms_goals_run.py`
  (`test_dispatch_gate_*`)

## Answer
