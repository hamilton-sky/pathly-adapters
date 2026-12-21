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

Work started at `f0ef66cf19b1953b3e55ee2fa5951303d2525c61`; test-only commit `ef8cbd0`.

- **Built**: `src/pathly_orchestrator/fsm/gates/floor.py` (`_snapshot_failure_text`, `_scan` no
  longer writes `GATE_SKIPPED snapshot_failed`, `check_floor_gate` returns `gate_failed(...,
  extra={"reason": "snapshot_failed"})` when `_scan` gives None, module docstring),
  `src/pathly_orchestrator/proof/tree.py` (`env["LC_ALL"] = "C"` in `_git_run`;
  `ADD_RETRY_SECONDS = 0.2`, a module `_sleep = time.sleep` reference, `_add_all` sleeps before
  each retry), new `tests/fsm_flows/test_floor_gate_fails_closed.py` (7 tests),
  `src/pathly_orchestrator/CLAUDE.md` (tree paragraph: wait + `LC_ALL=C`; floor gate paragraph:
  `snapshot_failed` moved from the skips to a fail-closed sentence), `tests/INDEX.md`,
  `tests/fsm_flows/INDEX.md` (regenerated).
- **Proof**:
  - `python -m pytest tests/fsm_flows/test_floor_gate_fails_closed.py -q -p no:cacheprovider`:
    `7 passed`, exit 0. At the test-only commit: 6 failed, 1 passed (the transition went on to
    REVIEWING, `LC_ALL` was the inherited `de_DE.UTF-8`, `tree` had no `_sleep`); the one passing
    is the `no_snapshot` case, which already held. Covers: base tree present + `floor.tree`
    replaced by a stub whose `snapshot` returns None -> blocked, target builder,
    `FLOOR_FAILURES.md` says "could not snapshot the working tree", "nothing was scanned" and
    `floor.enabled`, `GATE_FAILED` with `reason: snapshot_failed` and transition
    `BUILDING->REVIEWING`, no `GATE_SKIPPED snapshot_failed`, no `FLOOR_CHECKED`; base without a
    tree -> `GATE_SKIPPED no_snapshot`, moves to REVIEWING; every git argv run by `snapshot`,
    `head`, `changes`, `diff_text`, `blob`, `read` had `LC_ALL=C` (with `LC_ALL=de_DE.UTF-8` in
    the environment); `_add_all` logs `add, sleep 0.2, add` for one vanish, two sleeps for three
    vanishes (none after the last), none after a success, none after another failure.
  - `python -m pytest tests/fsm_flows -q -p no:cacheprovider`: `726 passed, 9 skipped`, exit 0
    (includes `test_floor_gate.py`, `test_floor_gate_no_windows.py`, `test_proof_tree.py`,
    `test_proof_tree_vanishing_file.py`, `test_build_proof_acceptance.py`).
    Also `tests/comms_board/test_comms_goals_run.py` + `tests/runner_supervisor/test_spawn_window.py`
    (the other tests naming `floor_gate`/`snapshot_failed`): `75 passed`.
  - `python scripts/gen_test_index.py --check`: "All test INDEX.md files up to date.", exit 0.
    `check_file_size.py` OK; black and mypy clean on the changed files.
- **Decisions**: the gate patch in the test replaces `floor.tree` with a stub namespace rather
  than patching `tree.snapshot` on the shared module, so the other gates on the same transition
  (`scope_gate`, `reviewer_unchanged`) and the spawn windows still snapshot for real and only the
  floor gate sees the failure. The blocking result is built in `check_floor_gate` (it has `gate`
  and the states); `_scan` still returns None for "no snapshot". A separate failure text, not a
  variant of `_failure_text`, since there are no findings and no `floor-allow` way out (the allow
  list cannot help an unscanned run); it names only `floor.enabled`. The wait is a module-level
  `_sleep` reference so tests never touch `time.sleep`.
- **Shortcuts taken**: none.
- **For later tickets**: `test_proof_tree_vanishing_file.py`'s 3-failure and 4-failure cases now
  really sleep 0.4 s each (they do not patch `tree._sleep`; not in this ticket's Touches).
  A snapshot failure is no longer silent: the event-mirror `EVENTS.tmp` race that learnings (04),
  (06) describe now blocks a transition instead of skipping, if all 3 attempts lose.

## Review findings (round 1, floor guard)

floor guard: the diff weakens the bar instead of meeting it
skip: tests/fsm_flows/test_floor_gate_fails_closed.py: SKIPPED = "import pytest\n\n\n@pytest.mark.skip\n" + CLEAN
if a finding is intended, the ticket needs a line like: Floor: allow <category>
