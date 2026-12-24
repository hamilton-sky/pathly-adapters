# Cleanup 22: Merges and proofs are sealed end to end

Type: task
Status: open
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
