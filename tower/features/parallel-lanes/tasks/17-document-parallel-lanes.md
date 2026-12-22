# Docs and acceptance: document parallel lanes, then prove the whole bar

Type: task
Status: resolved
Blocked by: 01, 02, 03, 04, 09, 11, 13, 14, 16, 18
Test first: no
Level: 1
Builder: docs
Touches: CLAUDE.md, src/sky_tower_orchestrator/CLAUDE.md, studio/CLAUDE.md, docs/WHAT_IS_SKY_TOWER.md, CHANGELOG.md, tests/dag_goals/test_parallel_lanes_acceptance.py (new), tests/dag_goals/parallel_lanes_support.py (new), tests/INDEX.md, tests/dag_goals/INDEX.md

The last ticket. Re-plan (2026-12-21, the person's decision: one ticket per story, docs folded where sensible and acceptance last): this ticket folds the old tickets (numbers 17) (docs) and 19 (acceptance) as Part A and Part B, kept whole and in their old order. Both need every story built, so they share one place at the end. A failing check or a review finding names its part (the `### Part` heading under Done when, the `# Part` line of its check block): fix only that part.

## Part A: Document parallel lanes in the living docs (was 17)

Brief item 15 (docs). The living docs still say worktrees are a stub and parallelism is all or
nothing. Verify each claim against the code and change only what is stale (root `CLAUDE.md`,
"Documentation sync"):

1. Root `CLAUDE.md`, "Comms board": the sentence "Only **P3** (parallel: across-goal lanes →
   worktree fan-in) remains" becomes a short description of what shipped (mixed lanes in
   `goal-loop`, worktrees under `.sky-tower/lanes/`, fan-in behind `verify.build`, landing as
   uncommitted changes, the per-worktree `lanes.setup` command, team-build opt-in) and points at `src/sky_tower_orchestrator/CLAUDE.md`. The
   "Ground truth" paragraph names the per-task footprint check beside the floor scan.
2. `src/sky_tower_orchestrator/CLAUDE.md`: the fan-out diagram and module list (`lane -> 
   AuditedLaneIsolation`, `file_claims.py`, the `parallel_states` vocabulary and its `worktree`
   warning, the "WorktreeIsolation is still a stub" sentences); add the new modules (spec § Design),
   the `TERMINAL_SPAWN.project_root` key, the `lane_merge` / `lane_landing` / `lane_setup` park kinds, the
   `lanes` field of `GET /runs/<run_id>`, the decompose `files` refusal, the start-up sweep, and how
   the person deletes a branch left for them; the `lanes.setup` setting (ticket 18: a command run
   once in each new lane worktree and in the integration worktree, unset means skip, what it
   writes must be git-ignored, a failure parks the run) and how to set it
   (`PUT /db/settings/lanes.setup`), next to `verify.build`.
3. `studio/CLAUDE.md`: `registerRunner`'s `projectRoot` argument and `SKY_TOWER_PROJECT_ROOT` in
   `buildSpawnEnv`; the run page's Lanes tab.
4. `docs/WHAT_IS_SKY_TOWER.md`: lead with the headless-board framing; one short paragraph on several
   builders at once (shared tree vs own worktree, the supervisor merges, no agent resolves a
   conflict).
5. `CHANGELOG.md`: one entry for the round, in the file's existing style.

Re-read each file right before editing it: round two's cleanup tickets 26-29, in another thread,
may have changed the same docs (their docs ticket). Do not rewrite their lines.

### Reference (Part A)

- spec.md (all), map.md § Decisions so far
- root `CLAUDE.md` § "Documentation sync"

## Part B: Acceptance: several builders at once, in shared and own trees, merged and landed by the supervisor (was 19)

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

### Reference (Part B)

- spec.md § Goal and the bar, § Happy path
- `tests/comms_board/autopilot_acceptance_support.py` (`AgentHost`, `git_project`) and
  `tests/comms_board/chief_acceptance_support.py` (`SpawnHost`, `hold`, `finish`): read-only models
- `tower/features/chief-autopilot/learnings.md` (12)

## Not in this ticket

Each part's own list. An item that names another part of this ticket is built there, not in this part.

### Part A (was 17)

- Records (`tower/features/*/SPEC.md`, archived features, walkthroughs): never synced.

### Part B (was 19)

- A live claude or codex: the person re-measures one real loop goal (map Open questions).
- The acceptance tests under `tower/features/parallel-lanes/acceptance/` (written before the
  build by the tester; the conductor runs them).

## Done when

Each part keeps its own items and its own check block (its first line names the part). A check that two parts share runs once, in the first part's block, and the later part's block says so.

### Part A: Document parallel lanes in the living docs (was 17)

- The docs check below prints `docs ok`: the root `CLAUDE.md` no longer says "Only **P3**" and
  names `.sky-tower/lanes/` and `lanes.setup`; `src/sky_tower_orchestrator/CLAUDE.md` no longer says "still a stub" and
  names every new module of spec § Design, `sweep_lanes`, the `lane_merge`, `lane_landing` and
  `lane_setup` park kinds, the `lanes.setup` setting, `TERMINAL_SPAWN` and `SKY_TOWER_PROJECT_ROOT`; `studio/CLAUDE.md` names
  `SKY_TOWER_PROJECT_ROOT` and the Lanes tab; `docs/WHAT_IS_SKY_TOWER.md` mentions worktrees; and
  `CHANGELOG.md` has a `parallel-lanes` entry. When it fails it prints `stale:` and the items.
- `python scripts/check_adapters.py` passes (no adapter doc drift).
- The reviewer checks that each new sentence matches the function it names (prose, no command).

```check
# Part A (was 17)
$ python -c "from pathlib import Path as P; r=P('CLAUDE.md').read_text(encoding='utf-8'); o=P('src/sky_tower_orchestrator/CLAUDE.md').read_text(encoding='utf-8'); s=P('studio/CLAUDE.md').read_text(encoding='utf-8'); w=P('docs/WHAT_IS_SKY_TOWER.md').read_text(encoding='utf-8'); c=P('CHANGELOG.md').read_text(encoding='utf-8'); bad=[n for n, ok in [('root P3 line', 'Only **P3**' not in r), ('root lanes', '.sky-tower/lanes/' in r), ('orchestrator stub', 'still a stub' not in o), ('park kinds', 'lane_merge' in o and 'lane_landing' in o and 'lane_setup' in o), ('setup setting', 'lanes.setup' in o and 'lanes.setup' in r), ('modules', all(m in o for m in ['task_footprint', 'lane_groups', 'lane_workspace', 'lane_git', 'worktree_isolation', 'mixed_isolation', 'lane_registry', 'lane_land', 'lane_cleanup', 'lane_setup.py', 'sweep_lanes'])), ('spawn key', 'TERMINAL_SPAWN' in o and 'SKY_TOWER_PROJECT_ROOT' in o), ('studio env', 'SKY_TOWER_PROJECT_ROOT' in s and 'Lanes' in s), ('what is sky tower', 'worktree' in w), ('changelog', 'parallel-lanes' in c)] if not ok]; print('docs ok' if not bad else 'stale: ' + ', '.join(bad)); raise SystemExit(1 if bad else 0)"
exit 0
prints docs ok
$ python scripts/check_adapters.py
exit 0
```

### Part B: Acceptance: several builders at once, in shared and own trees, merged and landed by the supervisor (was 19)

- `python -m pytest tests/dag_goals/test_parallel_lanes_acceptance.py -q -p no:cacheprovider`
  passes.
- `python -m pytest tests/ -q -p no:cacheprovider` passes in full.
- `python scripts/gen_test_index.py --check` passes.

```check
# Part B (was 19)
$ python -m pytest tests/dag_goals/test_parallel_lanes_acceptance.py -q -p no:cacheprovider
exit 0
prints passed
$ python -m pytest tests/ -q -p no:cacheprovider
exit 0
$ python scripts/gen_test_index.py --check
exit 0
```

## Answer

### Attempt 1 (2026-12-22): Part A done, Part B stopped on three product bugs

Commits: base `7670be0`, tests `a5acf5e`, docs `f748f10`.

**Part A (done).** Root and orchestrator `CLAUDE.md`, `studio/CLAUDE.md`,
`docs/WHAT_IS_SKY_TOWER.md`, `CHANGELOG.md`. The docs check prints `docs ok`;
`check_adapters.py` exits 0. The "docs (17)" follow-ups are covered. Where the spec and the code
differ, the docs follow the code (a failed review is fixed while the state stays `REVIEWING`;
`max_concurrency` can hold a newly ready disjoint task).

**Part B (not done in attempt 1; see "Bug fixes").** `tests/dag_goals/test_parallel_lanes_acceptance.py` and
`parallel_lanes_support.py`: 6 pass, 1 fails. Acceptance folder: 58 pass, 2 fail. The full suite
was not run (the build's caller limited the runs).

Three acceptance tests changed, as the caller allowed:
1. Story 1 test 2: `attempts == 1` for the second task became "it is never charged `src/api.py`".
   The spec only says a path the other task declared is not charged; an undeclared stray in a shared
   tree is charged to both.
2. Story 3 red build: `verify.build` is expected in a `tower-build-*` scratch checkout and never in
   the integration worktree (ticket 09's design).
3. Story 10 test 1: the same, and each build checkout is set up before its build.

Bugs for a fix ticket (no test was weakened for them):
1. **The supervisor's own `info/exclude` write is charged to a shared-tree task.** The first lane
   worktree of a repository appends `.sky-tower/lanes/` (`lane_git.ensure_excluded`); a shared task
   whose window is open then fails `## Footprint` with `git info/exclude`. A lone attempt keeps that
   base, so every retry fails too and the task fails for good. Fails
   `test_two_goals_never_share_a_file_in_the_shared_tree` every time (5 of 5); it passes with the
   line already in `info/exclude`. Probable fix: write the line before the drain takes any guard.
2. **`lane` isolation: one task with no `files` makes every task serial.** `lane_groups.derive`
   takes connected components, and the wildcard task joins them all. Fails
   `test_edge_cases.py::test_in_lane_isolation_a_task_without_files_runs_alone_and_the_rest_in_parallel`
   (`assert a.overlaps(b)`).
3. **`lane` isolation: a newly ready disjoint task waits.** `max_concurrency` counts the ready
   tasks' lanes only, and the running ones are taken from that number (follow-up 03). Fails
   `test_edge_cases.py::test_a_new_ready_task_overlapping_two_running_lanes_waits_for_both`
   (`assert s_two.overlaps(sp) and s_two.overlaps(sq)`).

### Bug fixes (2026-12-22): the three bugs above, Part B passes

The tests named under each bug failed before the fix and pass after it. No test was changed.

1. `drain.drain_frontier` writes the `info/exclude` line (`lane_git.ensure_excluded`) before any
   task's window opens, in every drain whose root can have worktrees (`worktree_isolation.usable`).
   The footprint guard is unchanged.
2. New `lane_groups.derive_exclusive`, used by `AuditedLaneIsolation`: a task with no `files` joins
   no group and runs alone. `derive` is unchanged.
3. `AuditedLaneIsolation.max_concurrency` counts the lanes of the running tasks too.

Files outside Touches: `src/sky_tower_orchestrator/supervisor/drain.py`,
`supervisor/lane_groups.py`, `supervisor/lane_partition.py`.

Results: the acceptance folder, 60 passed; `test_parallel_lanes_acceptance.py` and the test files
that import the changed modules, 746 passed. The full suite (`pytest tests/`, the third command of
Part B's check block) was not run: the build's caller limited the runs. CI runs it on the PR.

Follow-up: `mixed`, when the project cannot have worktrees, still groups with `derive`, so there a
task with no `files` makes the ready tasks wait in one group.

Review round 1 fixes (direct, by the lead, minors): Part A, the orchestrator CLAUDE.md now names the
unsealed integration refresh merge, says a resumed run ending `error`/`aborted` keeps its lanes
until the next server start, says a no-files task in `lane` isolation can be overtaken by later
disjoint tasks, and drops the stale "`safe` gates Phase D" sentence. Part B, the acceptance folder
is not on CI's `testpaths`, so `tests/dag_goals/test_lane_groups.py` gained CI cases for
`derive_exclusive` and running-lane concurrency.
