# Learnings: parallel-lanes

Things a fresh worker would otherwise waste time rediscovering: a command that works, a
trap, a quirk of the environment. Append one or two lines, newest last, tagged with your
ticket number. Never edit or delete another line. Keep it short; a human prunes it.

- (01) `tests/dag_goals/task_proof_support.py` + `task_proof.wrap(fake_spawn)` with nested spawns is the quick way to test overlapping windows; the lanes acceptance tests are timing-dependent in a shared tree, so run one 3+ times before trusting a single pass or fail.
- (01) A stray path that no task declared, written while windows overlap, is charged to every overlapping task, because a shared tree cannot tell which agent wrote it; the `## Footprint` text tells the agent to undo only what it changed.
- (01) `git update-index --no-skip-worktree --no-assume-unchanged --stdin` applies only the assume-unchanged flag (git 2.43); run one `update-index` per flag.
- (01) `task_proof.wrap` returns early on a self-reported failure; anything that must see every attempt (like the footprint carry) has to run before that return. `task_proof.py` is at 399 of 400 lines: put new logic in `task_footprint.py`.
- (01) `task_proof.py` is at exactly 400 lines after round 3; `wrap` records the footprint in the spawn's `finally`, so any new exit path is covered without touching it.
- (01) A footprint built only from tree snapshots can be fooled from outside the tree (info/exclude, core.excludesFile, core.sparseCheckout + skip-worktree); `tree.guard` before/after is the check. `git config --list` covers every scope, so a test must not change git config inside a declaring task's window unless it expects a footprint failure.
- (01) A clean repo's snapshot equals the `HEAD` tree, so `git gc --prune=now` cannot remove it; a test of a pruned snapshot needs an untracked file first. `ls-files -o -i --exclude-standard` with a `.gitignore` pathspec is fast (0.4 s here) even with `studio/node_modules`.
- (01) `git ls-files -o -i --directory` collapses a folder ignored from outside to `dir/`, but still lists a folder's own self-ignoring `.gitignore` (mypy's `.mypy_cache/.gitignore` here, which the repo .gitignore does not list); it cannot tell a tool cache from a hiding folder.
- (01) `git ls-files -o -i --directory` collapses the folders below a self-ignoring `.venv/.gitignore` (`*`) to `.venv/lib/`, so a rule that looks only at a `.gitignore`'s own parent folder does not charge an honest virtualenv's nested files.
- (03) A drain test without network spends ~10 s in the first `build_task_prompt` of the process retrying the embedding model download (3 attempts, under a lock), which serialises the first spawns; stub `runner.embeddings.embed` (and `embed_async`) in a timing test.
- (03) `fsm.state.validate_flow_dict` warns "Missing agent contract" in the lane worktree, so assert on the warnings you mean, not `== []`.
- (03) Under the lane worktree, a plain `python -c 'import sky_tower_orchestrator...'` loads the editable install from the integrate folder; use `PYTHONPATH=src` (pytest already has `pythonpath = src`).
- (04) Any test posting a task with a planner run token through `/comms/post` must now send `files`, or it gets a 422; `task-dag-post` is in no golden snapshot (composed only with `goal_id`), so editing it needs no snapshot regeneration.
- (04) `file_claims._norm` turns absent/empty/blank file lists into the `*` WILDCARD, so `WILDCARD in _norm(files)` is the one test for "claims everything".
- (09) `lane_registry.wait_turn` calls the scheduler's abort predicate while holding `lane_registry._lock` (a plain Lock): anything an abort predicate reads from `lane_registry` must use another lock, or the drain deadlocks silently (`test_when_worktrees_fail_at_runtime_an_overlapping_pair_still_waits` hangs); run domain folders with `-o faulthandler_timeout=300` to get a stack dump instead of a silent hang.
- (09) To drive a mixed drain with a fake agent, patch `supervisor._run_stage_via_terminal` (fan_out's `_spawn` calls it with `session=`/`autonomy=` kwargs) and write into `lane_workspace.folder(run_id, state.project_root)`; `orchestrator_stage._resolve_stage_supervised(state, ..., fhc=None)` after `fan_out.run_stage` checks a park without a full goal-loop run.
- (09) `lane_registry` is process-wide: key anything per integration worktree path, not per goal id, or tests that reuse a goal constant leak state into each other (a vouched head from another test's repo).
