# Cleanup 20: Run ends and aborts leave nothing running or behind

Type: task
Status: open
Test first: yes
Level: 2
Builder: backend
Touches: the modules each item names, their test files, tests/INDEX.md and domain INDEX.md files, and the matching living doc (Documentation sync). Name every file you change in the Answer.

Parallel-lanes cleanup round (person: "clean up", 2026-12-24). Items come from
`/mnt/project-files/parallel-lanes/followups.md`; read the matching entry there for detail.

- 13a: resume_parked_run and the run retry pass an on_done, so a resumed run that ends error/aborted removes its lanes.
- 03/13b: a worker that passed abort_check just before the abort release never spawns or cuts a worktree after it (spawn refuses once the run is aborted); this is the likely cause of the 17c flake.
- 13c: `git worktree prune` only when a lane folder is actually gone (never drops the person's own worktree records otherwise).
- 14c: lane_registry.workers entry dropped when the run ends.

## Done when

- Each item above has a test that fails before the fix and passes after it (a docs-only item
  has none), in the domain folder of the module it changes.
- The test files of every module changed pass, and so does the parallel-lanes acceptance folder:
  `python -m pytest -p tests.conftest tower/features/parallel-lanes/acceptance -q -p no:cacheprovider`.
- `python scripts/check_file_size.py` and `python scripts/gen_test_index.py --check` pass.

## Answer
