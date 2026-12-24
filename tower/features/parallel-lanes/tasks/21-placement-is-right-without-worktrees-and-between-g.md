# Cleanup 21: Placement is right without worktrees and between goals

Type: task
Status: open
Test first: yes
Level: 2
Builder: backend
Touches: the modules each item names, their test files, tests/INDEX.md and domain INDEX.md files, and the matching living doc (Documentation sync). Name every file you change in the Answer.

Parallel-lanes cleanup round (person: "clean up", 2026-12-24). Items come from
`/mnt/project-files/parallel-lanes/followups.md`; read the matching entry there for detail.

- 17a + 02b: mixed isolation without worktrees uses derive_exclusive, and a loop task that overlaps another goal's claim waits instead of sharing the tree.
- 02a: atomic claim-if-absent in file_claims, so two simultaneous starts of one goal can't drop the winner's claim.
- 14e: goal-less runs get their own merge lock and queue (keyed by run, not "").
- 16c: an empty ready list while tasks wait on a question or are blocked does not start a builder.

## Done when

- Each item above has a test that fails before the fix and passes after it (a docs-only item
  has none), in the domain folder of the module it changes.
- The test files of every module changed pass, and so does the parallel-lanes acceptance folder:
  `python -m pytest -p tests.conftest tower/features/parallel-lanes/acceptance -q -p no:cacheprovider`.
- `python scripts/check_file_size.py` and `python scripts/gen_test_index.py --check` pass.

## Answer
