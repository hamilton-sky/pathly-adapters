# Spawn a task in its workspace's folder, with the main project root beside it

Type: task
Status: parked (folded into 03)
Blocked by: 03
Test first: yes
Level: 2
Builder: backend
Touches: src/sky_tower_orchestrator/supervisor/lane_workspace.py (new), src/sky_tower_orchestrator/supervisor/scheduler.py, src/sky_tower_orchestrator/supervisor/terminal.py, tests/runner_supervisor/test_spawn_workspace.py (new), tests/INDEX.md, tests/runner_supervisor/INDEX.md

Brief item 5 (the server half). `scheduler._worker` receives the `TaskWorkspace` that
`isolation.acquire` returned but never uses it, and `terminal._run_stage_via_terminal` always sends
`"cwd": state.project_root`. A worktree task must run in its worktree while its board, DB and
server calls stay with the main project.

1. New `supervisor/lane_workspace.py`: a thread-safe `run_id` → `TaskWorkspace` binding with
   `bind(run_id, ws)`, `unbind(run_id)` and `folder(run_id, project_root) -> str` (the bound
   `ws.cwd`, else `project_root`), and `place(state, run_id, instructions) -> tuple[str, str]`
   returning the folder and the instructions: when the folder differs from `state.project_root`,
   the instructions end with a `## Your working folder` section that names the folder, tells the
   agent to read and change files only there, and says that the board, the server and every
   `<project_root>` value in the prompt stay with the main project root.
2. `scheduler._worker`: `bind` the task's run id to `ws` before calling `spawn_fn` and `unbind` it
   in a `finally`. (Ticket 03 freed lines; the file must stay at or under 400.)
3. `terminal._run_stage_via_terminal`: take `cwd, instructions = lane_workspace.place(...)` after
   the `<run_id>` substitution, put `cwd` in the payload's `cwd` and add `"project_root":
   state.project_root`. The file is at 398 lines and must stay at or under 400.
4. The binding is by run id, not a new `spawn_fn` argument, so every existing fake spawn keeps
   working (spec Decisions).

`LaneIsolation` gives `cwd = state.project_root`, so nothing changes for today's drains: the
payload gains `project_root` and the prompt gains nothing.

## Not in this ticket

- The spawn hosts setting `SKY_TOWER_PROJECT_ROOT` from `project_root`: ticket 06.
- Proving a task in its workspace's folder: ticket 09. Creating worktrees: ticket 07.

## Done when

- `python -m pytest tests/runner_supervisor/test_spawn_workspace.py -q -p no:cacheprovider` passes
  and covers: a drain through `scheduler_loop` with a stub isolation whose workspace has `cwd` =
  another folder broadcasts a `TERMINAL_SPAWN` whose `cwd` is that folder, whose `project_root` is
  the state's, and whose `prompt` ends with `## Your working folder` naming the folder; with
  `LaneIsolation` the payload's `cwd` and `project_root` are both the project root and the prompt
  has no such section; the binding is gone after the spawn returns or raises.
- `python scripts/check_file_size.py` passes.
- All existing tests under `tests/runner_supervisor` and `tests/dag_goals` still pass.

```check
$ python -m pytest tests/runner_supervisor/test_spawn_workspace.py -q -p no:cacheprovider
exit 0
prints passed
$ python scripts/check_file_size.py
exit 0
$ python -m pytest tests/runner_supervisor tests/dag_goals -q -p no:cacheprovider
exit 0
```

## Reference

- spec.md § Story 2, § Decisions ("Where a worktree task's folder reaches the spawn"), § Interfaces
- `src/sky_tower_orchestrator/supervisor/terminal.py` (search `"cwd": state.project_root`)
- `src/sky_tower_orchestrator/supervisor/isolation.py` (`TaskWorkspace`, `LaneIsolation`)
- `tests/runner_supervisor/test_spawn_run_token.py` (how a test reads a `TERMINAL_SPAWN` payload)

## Answer
