# Cleanup 23: Footprint and setup edge cases

Type: task
Status: resolved
Test first: yes
Level: 2
Builder: backend
Touches: the modules each item names, their test files, tests/INDEX.md and domain INDEX.md files, and the matching living doc (Documentation sync). Name every file you change in the Answer.

Parallel-lanes cleanup round (person: "clean up", 2026-12-24). Items come from
`/mnt/project-files/parallel-lanes/followups.md`; read the matching entry there for detail.

- 01-1: files of only "/" or "./" mean "everything" on purpose (documented and tested), not "unchecked".
- 01-3: the Footprint text no longer tells the person to widen a task when nothing can; it says what can be done.
- 01-4/5: tests: a builder-writable path outside the board home; b writes inside a's window.
- 18b: git config written by setup (e.g. core.hooksPath) is not charged to another task's footprint.
- 18c: a drain after a resume does not re-run setup in worktrees already set up.
- 18a: setup runs outside the worktree lock, so a slow setup does not block claims, merges and abort.

## Done when

- Each item above has a test that fails before the fix and passes after it (a docs-only item
  has none), in the domain folder of the module it changes.
- The test files of every module changed pass, and so does the parallel-lanes acceptance folder:
  `python -m pytest -p tests.conftest tower/features/parallel-lanes/acceptance -q -p no:cacheprovider`.
- `python scripts/check_file_size.py` and `python scripts/gen_test_index.py --check` pass.

## Answer

**What was built**

- 01-1: `task_footprint._declared` gives `EVERYTHING` for `/`, `./`, `.`; such a task is checked
  (`footprint: clean`, git state still compared) and no path is stray. `file_claims._norm` maps the
  same entries to the wildcard, so it overlaps every claim and lane.
- 01-3: the `## Footprint` text says files cannot be changed after posting, so report it and a
  person can post a new task. The old test assertion `"widen" in error` was replaced to match.
- 01-4/5: a `*.tsbuildinfo` outside `tower/` is not charged; in the overlap test `a` now also writes
  inside `b`'s window. Mutations (builder writes only under the board home; drop
  `window.others |= other.files`) each fail the matching test.
- 18b: `tree.guard` digests each config setting (`proof/git_config.py`); `supervisor/setup_config.py`
  records what each setup run changed; `_drift` leaves those out, also while the setup still runs.
- 18c: a set-up worktree keeps a marker (the command) in its own git dir; a later drain, also after
  a restart, skips it. A changed command or a recut worktree runs again.
- 18a: setup left `acquire`. `WorktreeIsolation.wait_turn` runs it on the task's worker thread; the
  worktree lock is held only to read the folder. An abort kills the command
  (`proof/command.run_command(stop=...)`, process group on POSIX).

**For the reviewer**

- A change an agent makes to config while a setup is running reads as setup's and is not charged.
  `core.excludesFile`, `core.sparseCheckout(Cone)` and `core.worktree` are charged whoever wrote them.
- The integration worktree's setup can now run beside a refresh or merge there; when `HEAD` moved
  during the run, only paths that differ from the new `HEAD` count as setup's leftovers.
- A failed integration setup now happens after the task's worktree was cut (before: nothing was cut).
  The run parks the same way.
- A planner task posted with `files: ["/"]` is now refused 422 (it normalises to the wildcard).

**Files**: `supervisor/{task_footprint,footprint_text (new),setup_config (new),lane_setup,
worktree_isolation,mixed_isolation,lane_merge,file_claims}.py`, `proof/{tree,git_config (new),
command}.py`, `src/sky_tower_orchestrator/CLAUDE.md`, `tests/dag_goals/{test_footprint_edge_cases
(new),test_lane_setup_edge_cases (new),test_task_footprint}.py`,
`tests/runner_supervisor/test_file_claims.py`, the INDEX.md files, `map.md`.

**Checks**: the 53 test files in `tests/` that import or exercise the changed modules: 840 passed.
Acceptance folder: 60 passed. black, check_file_size, gen_test_index --check, check_no_mirror_reads,
mypy (changed modules), lint-imports, bandit -ll: pass.

**Follow-ups**

- `lanes.setup` in the `verify.build` checkout is not killed by an abort (it runs to its timeout).
- A setup that edits a tracked file in the integration worktree can make a concurrent refresh park
  `lane_merge` instead of `lane_setup`.
- `scheduler_loop` still notices an abort only when a worker returns (or after 300 s).

**Review round 1 fixes**

- 18b: `setup_config.wrote` is an allow-list: only `core.hooksPath` naming a relative folder inside
  the repository is excused (also while a setup runs); every other setting is charged whoever wrote
  it. This replaces "a change an agent makes to config while a setup is running ... is not charged"
  above, which now holds for such a hooks path only.
- 18a: a stopped setup (abort or a sibling's park) still records what it left, so the next
  `run_setup` there fails on it instead of marking the folder set up.
- `proof/command._run_stoppable`: after the kill the output is waited for 1 s, then the pipes are
  closed, so a child that left the process group delays neither the timeout nor an abort.
- Minor: `file_claims._norm` strips repeated `./`, as the footprint does (`././`, `./.`).
- Tests: added to `test_footprint_edge_cases.py`, `test_lane_setup_edge_cases.py`,
  `test_file_claims.py`; new `tests/fsm_flows/test_proof_command_stop.py`. The 34 test files that
  import or exercise the changed modules: 585 passed. Acceptance folder: 60 passed.

**Follow-ups from review round 1**

- A setup that writes other git config (`git lfs install` writes `filter.lfs.*`) now fails the
  footprint of a task whose window it overlaps.
- The build-checkout setup still gets no `stop` (minor, left: `verify.build` itself is not
  stoppable, and a stopped build needs its own outcome in `lane_merge`).
- A stopped setup's leftovers are remembered in this process only (as a failed setup's are).
