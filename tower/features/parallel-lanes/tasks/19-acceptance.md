# Acceptance: several builders at once, in shared and own trees, merged and landed by the supervisor

Type: task
Status: parked (folded into 17)
Blocked by: 01, 02, 03, 04, 05, 06, 07, 08, 09, 10, 11, 12, 13, 14, 15, 16, 17, 18
Test first: no
Level: 1
Touches: tests/dag_goals/test_parallel_lanes_acceptance.py (new), tests/dag_goals/parallel_lanes_support.py (new), tests/INDEX.md, tests/dag_goals/INDEX.md

Write `tests/dag_goals/test_parallel_lanes_acceptance.py` (new), the brief's bar, with its helpers in
`tests/dag_goals/parallel_lanes_support.py` (new; `tests/comms_board`'s support modules are not on
`sys.path` for a test in `tests/dag_goals`, so copy what you need rather than import it). Fake spawn
host and fake agents, a real temporary git repo (`git init`, one commit, a `.gitignore` as round
one's `git_project` writes), the server in process (round one learnings 12, round two learnings 06).
The fake host handles each `TERMINAL_SPAWN` on its own thread and can hold agents until released, so
concurrency is observed, not inferred. `verify.build` is set to a quick command that fails when a
marker file says so (so the test can make one merge red).

Prove, through the real routes and supervisor:

1. A `loop` goal with four tasks (one writing a file under the repo's backend folder, one under its frontend
   folder, two writing one shared file)
   has four spawns held at once: two with `cwd` = the project root, two with `cwd` under
   `.sky-tower/lanes/<goal>/`, each on its own `tower/<goal>/<task>` branch, and every payload's
   `project_root` = the project root. While they are held, `GET /runs/<run_id>` shows four
   `running` entries with the matching `place`.
2. A task whose agent also edits a file outside its `files` is sent back: its first attempt fails
   with `## Footprint` naming the file, its second attempt (which stays inside) succeeds.
3. The two worktree tasks merge one at a time behind `verify.build` (the recorded merge order has
   no overlap), and the run reaches `DONE` with all four changes in the project tree as uncommitted
   changes, `HEAD` unchanged.
4. A planted conflict (the pair edit the same line) fails the second task's first merge, its retry
   runs in a worktree cut from the new head and lands; in a second goal, a task that conflicts twice
   parks the run with `error_kind == "lane_merge"` and one human escalation naming its branch.
5. After `DONE`, `git worktree list --porcelain` has only the main worktree and
   `git branch --list "tower/*"` is empty.
6. Two goals of one feature with overlapping files: never both in the shared tree (two `loop` goals
   → the second's overlapping task runs in a worktree; a `single` goal against a running loop goal
   → `project_busy`).
7. Lane setup: with `lanes.setup` set to a command that writes a git-ignored marker in its folder,
   the first goal's two worktree agents each find the marker in their `cwd` when spawned, the
   integration worktree has it before `verify.build` runs there, and the shared-tree tasks' folder
   (the project root) never ran it; in another goal, a `lanes.setup` that exits non-zero spawns no
   agent for the worktree task and parks the run with `error_kind == "lane_setup"` and one human
   escalation that carries the setup's output.

Then run the whole suite.

## Not in this ticket

- A live claude or codex: the person re-measures one real loop goal (map Open questions).
- The acceptance tests under `tower/features/parallel-lanes/acceptance/` (written before the
  build by the tester; the conductor runs them).

## Done when

- `python -m pytest tests/dag_goals/test_parallel_lanes_acceptance.py -q -p no:cacheprovider`
  passes.
- `python -m pytest tests/ -q -p no:cacheprovider` passes in full.
- `python scripts/gen_test_index.py --check` passes.

```check
$ python -m pytest tests/dag_goals/test_parallel_lanes_acceptance.py -q -p no:cacheprovider
exit 0
prints passed
$ python -m pytest tests/ -q -p no:cacheprovider
exit 0
$ python scripts/gen_test_index.py --check
exit 0
```

## Reference

- spec.md § Goal and the bar, § Happy path
- `tests/comms_board/autopilot_acceptance_support.py` (`AgentHost`, `git_project`) and
  `tests/comms_board/chief_acceptance_support.py` (`SpawnHost`, `hold`, `finish`): read-only models
- `tower/features/chief-autopilot/learnings.md` (12)

## Answer
