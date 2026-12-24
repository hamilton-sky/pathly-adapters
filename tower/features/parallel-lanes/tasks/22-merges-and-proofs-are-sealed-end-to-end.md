# Cleanup 22: Merges and proofs are sealed end to end

Type: task
Status: resolved
Test first: yes
Level: 2
Builder: backend
Touches: the modules each item names, their test files, tests/INDEX.md and domain INDEX.md files, and the matching living doc (Documentation sync). Name every file you change in the Answer.

Parallel-lanes cleanup round (person: "clean up", 2026-12-24). Items come from
`/mnt/project-files/parallel-lanes/followups.md`; read the matching entry there for detail.

- 09: the integration refresh merge runs sealed (no repo merge drivers/config), and the docs claim is made true.
- 09: verify.build's scratch checkout refuses symlinks that point outside it; untracked files in the integrate folder do not fail read-tree (noise park).
- 09: _Guarded uses public WorktreeIsolation/MixedIsolation methods, not private attrs.
- 09: a shared task writing during a cutting acquire never causes a false "moved outside the supervisor" park.
- 11: a restart does not silently lose an unlanded vouch (persist or park with a clear reason); _landed shrinks when a goal ends.

## Done when

- Each item above has a test that fails before the fix and passes after it (a docs-only item
  has none), in the domain folder of the module it changes.
- The test files of every module changed pass, and so does the parallel-lanes acceptance folder:
  `python -m pytest -p tests.conftest tower/features/parallel-lanes/acceptance -q -p no:cacheprovider`.
- `python scripts/check_file_size.py` and `python scripts/gen_test_index.py --check` pass.

## Answer

**Per item** (tests in `tests/dag_goals/test_lane_seal.py`):

- Refresh merge: new `supervisor/lane_refresh.py`. `WorktreeIsolation` computes the merge with the
  sealed `merge_trees` + `commit_tree`, switches the files and moves the integration branch from
  the old head. No merge driver, filter or repo config runs.
- verify.build links: `lane_build.build` fails the merge, without running the command, when the
  checkout holds a symlink resolving outside it. It runs before `lanes.setup`, so links that setup
  itself makes (pnpm, venv) are not judged.
- Untracked noise: `lane_refresh.switch` (used by the refresh and by `lane_merge._land`) moves an
  untracked file standing where the new tree puts one to `integrate.stale-<n>/`, never deletes it.
- Public methods: `WorktreeIsolation.lock`, `has_worktree`, `cuts_on_acquire`;
  `MixedIsolation.goal_id`, `worktree`.
- Shared write during a cutting acquire: **already fixed** before this ticket (`look` uses the
  supervisor's own `made` record). Its test is a regression test: it passes at f207886 and fails
  against the earlier project-tree check.
- Unlanded vouch after a restart: parks rather than persists (smallest, and nothing read from refs
  is ever applied). `lane_land` parks `lane_landing` with `lost: true` when the branch holds changes
  the tree lacks (`git apply --reverse --check` fails). The escalation says to apply by hand and
  resume, or delete the branch. `_landed` is dropped by `lane_cleanup.finish_run` when the branch
  is deleted (a park that keeps the branch keeps the entry).

**For the reviewer:**
- A repository whose committed tree already holds an outside symlink now fails every worktree merge
  under `verify.build` (the ticket says refuse; the report names the links).
- A branch left by an earlier server with unlanded changes now parks a later run of the same goal at
  landing, unless that run cuts a worktree first (which vouches and lands it, as before).

**Files:** `supervisor/{lane_refresh,lane_build,lane_land,lane_cleanup,lane_merge,mixed_isolation,worktree_isolation}.py`,
`src/sky_tower_orchestrator/CLAUDE.md`, `tests/dag_goals/test_lane_seal.py`, `tests/INDEX.md`,
`tests/dag_goals/INDEX.md`, `map.md`.

**Follow-ups:**
- A refresh whose worktree cut then fails is not vouched (`look` needs `cut`), so the next merge
  parks "moved outside the supervisor".
- `lane_git.merge`, `conflicts`, `merge_abort`, `commit_merge` now have no caller in `src/`
  (`merge` and `commit_merge` are still tested).

Review round 1 fixes (direct, by the lead): `lane_git.switch_tree` refreshes the index
(`update-index -q --refresh`, sealed) before `read-tree -m -u`, as `git merge` did, so a tracked
file re-written with the same bytes (setup, generators, `touch`) no longer fails the sealed refresh
as a false conflict (test `test_a_tracked_file_rewritten_unchanged_does_not_stop_the_refresh`).
The lost-landing park text now says a resume parks again after a 3-way merge or later edit (then
abort and delete the branch), the outside-symlink report tells the agent not to delete a link the
project already had, and the orchestrator CLAUDE.md names the resume-cuts-first exception.
