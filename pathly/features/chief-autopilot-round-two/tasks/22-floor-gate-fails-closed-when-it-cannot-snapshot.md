# The floor gate fails closed when it cannot snapshot the tree

Type: task
Status: open
Blocked by: 21
Test first: yes
Level: 3
Touches: src/pathly_orchestrator/fsm/gates/floor.py, src/pathly_orchestrator/proof/tree.py, tests/fsm_flows/test_floor_gate_fails_closed.py (new), src/pathly_orchestrator/CLAUDE.md, tests/INDEX.md, tests/fsm_flows/INDEX.md

Carried from the round two cleanup plan (the person said go on 2026-12-21). Today
`check_floor_gate` (`src/pathly_orchestrator/fsm/gates/floor.py`) fails OPEN in one case that
matters: the run recorded a `proof_base` with a tree (so the project was a git repo top when the
run began), but `tree.snapshot(root)` now returns None. `_scan` then writes `GATE_SKIPPED
snapshot_failed` and the transition passes, so a builder whose tree git cannot snapshot (or one
that breaks the snapshot) skips the guard entirely.

Change:

- With a base tree present, a snapshot that now fails BLOCKS the transition: `gate_failed` with a
  feedback text that says the floor guard could not snapshot the working tree, so nothing was
  scanned, and that a human can turn the guard off with `floor.enabled` (the same way out the
  findings text names). The `GATE_FAILED` event carries `reason: "snapshot_failed"` in its extra
  fields. The other skips stay as they are (`floor_disabled`, `no_proof_base`, `no_snapshot` (a
  project that is not a git repo top), `tasks_unreadable`, `scan_failed`, `scan_incomplete`).
- `proof/tree.py` runs every git command with `LC_ALL=C` in its environment, so `_vanished` (which
  matches git's English `unable to stat` / `No such file or directory`) also works on a git whose
  messages are localized.
- `_add_all` waits briefly between attempts (0.2 s, a module constant) instead of retrying at once,
  so a mirror's temp file has time to be renamed away. Do not patch the global `time.sleep` in
  the tests (a database thread sleeps too): patch the module's own reference or the constant.

Update the floor gate paragraph in `src/pathly_orchestrator/CLAUDE.md` that lists
`snapshot_failed` among the fail-open skips.

## Not in this ticket

- `scope_gate`'s own `snapshot_failed` handling and the other `tree.snapshot` callers.
- Making `scan_failed` (an unexpected exception) fail closed.

## Done when

- `python -m pytest tests/fsm_flows/test_floor_gate_fails_closed.py -q -p no:cacheprovider` passes
  and covers: a run with a recorded base tree whose snapshot now returns None (patch
  `tree.snapshot` in the gate module) gets a blocking result, a feedback file naming the snapshot
  failure, and a `GATE_FAILED` event, and no `GATE_SKIPPED snapshot_failed`; a run whose base has no
  tree still skips with `no_snapshot`; every git command `proof/tree.py` runs gets `LC_ALL=C` in
  its environment; `_add_all` waits between attempts when only a path vanished and not after a
  success.
- The existing floor and tree tests (`tests/fsm_flows/test_floor_gate.py`,
  `test_floor_gate_no_windows.py`, `test_proof_tree.py`, `test_proof_tree_vanishing_file.py`) still
  pass, and `python scripts/gen_test_index.py --check` passes.

```check
$ python -m pytest tests/fsm_flows/test_floor_gate_fails_closed.py -q -p no:cacheprovider
exit 0
prints passed
$ python -m pytest tests/fsm_flows -q -p no:cacheprovider
exit 0
$ python scripts/gen_test_index.py --check
exit 0
```

## Reference

- `src/pathly_orchestrator/fsm/gates/floor.py` (`_scan`, `check_floor_gate`, `_failure_text`) and
  `fsm/gates/_helpers.py` (`gate_failed`, `gate_skipped`).
- `src/pathly_orchestrator/proof/tree.py` (`_git_run`, `_vanished`, `_add_all`, `snapshot`).
- `/mnt/project-files/chief-autopilot-round-two/cleanup-plan.md` (ticket 22).

## Answer
