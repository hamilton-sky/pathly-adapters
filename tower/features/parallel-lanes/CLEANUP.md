# Parallel lanes cleanup round (2026-12-24)

Source: followups.md. Items already fixed in PR #150 (03 concurrency count, 13e sweep, docs 17) are dropped.
Each ticket: Sonnet builder, story tests only, review max 2 rounds then direct fix, own PR, merge when green.

## 20. Run ends and aborts leave nothing running or behind
- 13a: resume_parked_run and the run retry pass an on_done, so a resumed run that ends error/aborted removes its lanes.
- 03/13b: a worker that passed abort_check just before the abort release never spawns or cuts a worktree after it (spawn refuses once the run is aborted); this is the likely cause of the 17c flake.
- 13c: `git worktree prune` only when a lane folder is actually gone (never drops the person's own worktree records otherwise).
- 14c: lane_registry.workers entry dropped when the run ends.

## 21. Placement is right without worktrees and between goals
- 17a + 02b: mixed isolation without worktrees uses derive_exclusive, and a loop task that overlaps another goal's claim waits instead of sharing the tree.
- 02a: atomic claim-if-absent in file_claims, so two simultaneous starts of one goal can't drop the winner's claim.
- 14e: goal-less runs get their own merge lock and queue (keyed by run, not "").
- 16c: an empty ready list while tasks wait on a question or are blocked does not start a builder.

## 22. Merges and proofs are sealed end to end
- 09: the integration refresh merge runs sealed (no repo merge drivers/config), and the docs claim is made true.
- 09: verify.build's scratch checkout refuses symlinks that point outside it; untracked files in the integrate folder do not fail read-tree (noise park).
- 09: _Guarded uses public WorktreeIsolation/MixedIsolation methods, not private attrs.
- 09: a shared task writing during a cutting acquire never causes a false "moved outside the supervisor" park.
- 11: a restart does not silently lose an unlanded vouch (persist or park with a clear reason); _landed shrinks when a goal ends.

## 23. Footprint and setup edge cases
- 01-1: files of only "/" or "./" mean "everything" on purpose (documented and tested), not "unchecked".
- 01-3: the Footprint text no longer tells the person to widen a task when nothing can; it says what can be done.
- 01-4/5: tests: a builder-writable path outside the board home; b writes inside a's window.
- 18b: git config written by setup (e.g. core.hooksPath) is not charged to another task's footprint.
- 18c: a drain after a resume does not re-run setup in worktrees already set up.
- 18a: setup runs outside the worktree lock, so a slow setup does not block claims, merges and abort.

## 24. Small fixes, tests and Studio polish
- 04: public file_claims.claims_everything(files) instead of the private _norm import.
- 16a: test that goal-loop DRAINING with no ready task spawns nothing.
- 17b: the parallel-lanes acceptance folder runs in CI.
- 02c: tighten file_size_baseline (check_file_size.py --update).
- 14a/14b: run page tabs say which is selected (aria-selected) and focus moves sensibly when the Lanes tab goes away.
- 14d: merge-queue rows carry the task text.
- 17d: stale "SerialIsolation is always used" lines in the orchestrator CLAUDE.md.

Not planned (limits, documented): writes to gitignored paths are invisible to the footprint (01-2); sealed checkout ignores repo LFS/eol config (09); second server on another port sharing one DB (13d); _refused_paths fallback text (11); stale landed head after a revert (11).
