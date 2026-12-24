# Cleanup 23: Footprint and setup edge cases

Type: task
Status: open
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
