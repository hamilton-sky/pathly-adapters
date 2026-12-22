# Enforce each loop task's footprint in its own proof

Type: task
Status: resolved
Blocked by: —
Test first: yes
Level: 3
Builder: backend
Acceptance: python -m pytest -p tests.conftest tower/features/parallel-lanes/acceptance/test_story_1_a_task_stays_inside_its_files.py -q -p no:cacheprovider
Touches: src/sky_tower_orchestrator/supervisor/task_footprint.py (new), src/sky_tower_orchestrator/supervisor/task_proof.py, tests/dag_goals/test_task_footprint.py (new), tests/INDEX.md, tests/dag_goals/INDEX.md, src/sky_tower_orchestrator/proof/tree.py

Brief item 1. `src/sky_tower_orchestrator/supervisor/task_proof.py` proves a DAG task after it reports success (floor, frozen
text, check blocks) but never compares what the attempt changed with the task's declared `files`,
so a builder can edit anything. Add the footprint check.

1. New `supervisor/task_footprint.py` with `outside(root, before, after, declared, others,
   storage) -> list[str] | None`: the paths `proof.tree.changes(root, before, after)` reports that
   are not covered by `declared` (a directory covers its subtree, as `fsm/gates/scope.py::_covered`
   does: reuse it, do not copy it), not covered by `others` (the paths declared by every task whose
   window overlapped this one: `task_proof._close_window` already returns them), not under the board
   home and not something the builder stage may always write (`board_home` and
   `stage_writes(storage, "builder")` in `src/sky_tower_orchestrator/fsm/gates/_proof.py`, as `task_proof._scan` passes them to the floor scan). Return
   `[]` when `declared` is empty (an undeclared task is not footprint-checked) and `None` when git
   cannot diff (fail open, like the rest of the proof).
2. In `task_proof._judge`, call it with the snapshots `_prove` already has, and in `_error_text`
   add a `## Footprint` section (before `## Checks`) that names each path and says to undo the
   change or ask for the task to be widened. Record the footprint result on the `TASK_PROOF` event
   next to `floor` (`record_task_proof` takes the verdict fields; add one only if it fits in that
   call, otherwise put it in the warnings list).
3. `task_proof.py` is at 382 lines and must stay at or under 400: keep the logic in
   `task_footprint.py` and the `task_proof.py` change to the call and the section text.

The retry already carries the error into the next prompt (`task_retry.resolve_task_failure`), so the
paths reach the next attempt without further work.

## Not in this ticket

- Running the proof in a worktree instead of the project root: ticket 09 Part A.
- The stage-level `scope_gate` of team flows: unchanged.

## Done when

- `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider` passes and
  covers, on a real temporary git repo through `task_proof.wrap` with a fake spawn: an attempt that
  writes only its declared file passes; one that also writes an undeclared file fails with
  `outcome: "failed"` and an `error` holding `## Footprint` and that path; a declared directory
  covers a new file below it; two overlapping windows do not charge each other's declared paths;
  a task with no `files` is not checked; a builder feedback file under the run's storage is not
  charged.
- `python scripts/check_file_size.py` passes.
- All existing tests under `tests/dag_goals` still pass (`test_task_proof.py`,
  `test_task_proof_window.py`).

```check
$ python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider
exit 0
prints passed
$ python scripts/check_file_size.py
exit 0
$ python -m pytest tests/dag_goals -q -p no:cacheprovider
exit 0
```

## Reference

- spec.md § Story 1, § Edge cases
- `src/sky_tower_orchestrator/supervisor/task_proof.py` (`_Window`, `_left_out`, `_scan`, `_judge`)
- `src/sky_tower_orchestrator/fsm/gates/scope.py` (`_covered`) and `_proof.py` beside it
- `tests/dag_goals/task_proof_support.py` (how the existing proof tests drive `wrap`)

## Answer

Work started at `d1e41bf4da7a4415a0081e30696535e78bf9ad07`; test-only commit `a4f6a3e`.

**Built**
- `src/sky_tower_orchestrator/supervisor/task_footprint.py` (new, 73 lines): `outside(root, before, after, declared, others, storage) -> list[str] | None` (sorted stray paths; `[]` for an empty `declared`; `None` when `tree.changes_or_none` cannot diff), plus `footprint_note(stray)` (the `TASK_PROOF` warning line) and `footprint_body(stray)` (the section text, at most 20 paths then "... and N more").
- `src/sky_tower_orchestrator/supervisor/task_proof.py` (382 -> 393 lines): `_judge` calls `outside` with the snapshots and `others` `_prove` already has; a task with `files` gets `footprint: clean` / `footprint: off` / `footprint: failed: <a>, <b>` appended to the `TASK_PROOF` `warnings`; any stray path makes the attempt fail. `_error_text` takes the stray list and adds `## Footprint` after `## Task text` and before `## Checks` (budget `_FLOOR_LIMIT`).
- `tests/dag_goals/test_task_footprint.py` (new, 8 tests); `tests/INDEX.md`, `tests/dag_goals/INDEX.md` regenerated.

**Proof**
- `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider`: `8 passed`, exit 0. Covers through `task_proof.wrap` with a fake spawn on a real git repo: declared file only passes (`footprint: clean` recorded); an extra undeclared file fails with `outcome: "failed"`, `error` starting `## Footprint` naming `src/stray.py` and not `src/app.py`; a deleted undeclared file is charged; declared `src/` covers `src/new/deep.py`; two overlapping windows (`src/a.py`, `src/b.py`) both pass; a task with no `files` passes with no footprint warning; `tower/features/proof-feat/goals/g1/feedback/BUILD_NOTES.md` is not charged; `outside` returns `None` with no git and `[]` with nothing declared. Before the code it failed 4 of 8 for the right reasons (`'footprint: clean' in []`, `'success' == 'failed'`, no `## Footprint`, `ModuleNotFoundError`).
- `python scripts/check_file_size.py`: `OK: 1085 source files checked; 16 known over 400 lines, none new, none grown.`, exit 0.
- `python -m pytest tests/dag_goals -q -p no:cacheprovider`: `290 passed`, exit 0 (includes `test_task_proof.py`, `test_task_proof_window.py`).
- Also run: `black --check` on the changed folders, `mypy` on the two modules (no issues), `gen_test_index.py --check` (up to date), `lint-imports` (1 kept, 0 broken), `bandit -ll` on the new module (clean).

**Decisions**
- The footprint result goes in `warnings` (`record_task_proof` has no field for it and `_proof_record.py` is not in Touches); it is not mixed into `floor`, which keeps its own meaning.
- `tree.changes_or_none`, not `changes`: only it tells "git could not diff" (fail open, `None`) from "nothing changed".
- Deletions count as changes (status `D` paths are charged like any other).
- The helpers that build the text live in `task_footprint.py` so `task_proof.py` stays under 400.

**Shortcuts taken**: none.

**For later tickets**
- Acceptance `test_a_path_the_other_running_task_declared_is_not_charged` fails about 2 runs in 3 (see Ask below): a path nobody declared, written by one shared-tree task while another's window is open, is charged to both, by the rule this ticket specifies.
- Ticket 09 (proof in the worktree) calls `outside` with the worktree as `root`; it takes any root.
- Ticket 17 (docs): `src/sky_tower_orchestrator/CLAUDE.md` "Task proof in the goal-loop drain" and the root `CLAUDE.md` comms-board paragraph should name the footprint check and the `## Footprint` section (not in this ticket's Touches).

**Second build, after the architect's answer (Consulted below), from `4ae7c84`; test-only commit `8fef875`.**
- Built: `task_footprint.footprint_body` now says: "This attempt's window saw paths change outside the task's files. Undo each of those changes that you made, or ask for the task to be widened to cover it. Another task may have been running in the same tree: leave alone any path you did not change, and say so in your report." The text is the same every time, so `_Window` gets no new field. `outside` is unchanged (option 1: a path no overlapping task declared is charged to every overlapping task). New test `test_the_footprint_text_never_asks_to_undo_another_agents_change`; `tests/dag_goals/INDEX.md` regenerated.
- Proof: `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider`: `9 passed`, exit 0 (the new test failed at `8fef875` on the old wording). `python scripts/check_file_size.py`: `OK: 1085 source files checked; 16 known over 400 lines, none new, none grown.`, exit 0. `python -m pytest tests/dag_goals -q -p no:cacheprovider`: `291 passed`, exit 0. Also `black --check` on both changed files (clean) and `gen_test_index.py --check` (up to date).
- For the tester: acceptance `test_a_path_the_other_running_task_declared_is_not_charged` still fails (3 of 3 runs here, `assert 2 == 1` on `second`'s attempts). It depends on timing, and per the architect its `attempts == 1` check asks for more than spec Story 1 bullet 3 promises. The architect's fix: check that `second` ends `done` and that no `## Footprint` in any of `second`'s prompts names `src/api.py` or `src/other.py`, and allow a retry caused by `src/stray_first.py`. I did not edit the acceptance test. Tests 1 and 3 of Story 1 pass.
- Shortcuts taken: none.

**Third round, after the product owner's ruling (Consulted (po) below), from `5d9f9db`. No code changed.**
- Built: nothing new; the code at `9a0a0d7` stands.
- Proof (all run fresh this round): `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider`: `9 passed`, exit 0. `python scripts/check_file_size.py`: `OK: 1085 source files checked; 16 known over 400 lines, none new, none grown.`, exit 0. `python -m pytest tests/dag_goals -q -p no:cacheprovider`: `291 passed`, exit 0.
- Acceptance (Story 1): `2 passed, 1 failed`; the only failure is `test_a_path_the_other_running_task_declared_is_not_charged` at line 89, `assert task_row(second)["attempts"] == 1` (`assert 2 == 1`). Every check before it passes, including `second` ending `done` and `first`'s `## Footprint` naming `src/stray_first.py` and not `src/other.py`.
- Review fixes: Round 1 (acceptance test 2, `attempts == 1`): not fixed in code, by ruling. The product owner ruled that check asks for more than spec Story 1 bullet 3 promises, and that a retry of `second` caused only by `src/stray_first.py` is required by Story 1 bullet 1. The tester replaces it (option 1: `second` ends `done`; `src/api.py` appears in no `## Footprint` and no `fail_reason` of `second`). I left the acceptance test unchanged and failing.
- For the tester: apply the po's option 1 to line 89 of `tower/features/parallel-lanes/acceptance/test_story_1_a_task_stays_inside_its_files.py`.

**Fourth round, after the quality review (round 2), from `c89eca6`; test-only commit `fd49c90`.**
- Built: `supervisor/task_footprint.py` gains `carry(root, task_id, before, after, stray, others, alone)`. It keeps an in-process record, keyed by `(project root, task id)`, of the paths a lone attempt was charged with, each against the tree from before that attempt. The next attempt is charged with each such path until the path is back as it was, and undoing a carried path is not itself charged. `supervisor/task_proof.py` (393 -> 397 lines): `_Window.alone` is cleared when another window opens in the same root, `_close_window` returns the window, and `_judge` passes `outside`'s result through `carry`. `proof/tree.py`: `snapshot` clears skip-worktree and assume-unchanged on its private index copy for each entry whose file is on disk before `git add -A` (`_unhide`; `_git_run` takes `stdin`). 6 new tests in `tests/dag_goals/test_task_footprint.py`; `tests/dag_goals/INDEX.md` regenerated.
Extra file: src/sky_tower_orchestrator/proof/tree.py - review finding 2: the hidden edit has to be visible in the snapshot that `outside` diffs, and `snapshot` builds the index copy that hides it.
- Proof: `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider`: `15 passed`, exit 0. At `fd49c90` it failed 4 for the right reasons: the retry that leaves the stray passed (`'success' == 'failed'`); the retry that deletes the stray was charged for the deletion; and both index-flag edits passed. `python scripts/check_file_size.py`: `OK: 1085 source files checked; 16 known over 400 lines, none new, none grown.`, exit 0. `python -m pytest tests/dag_goals -q -p no:cacheprovider`: `297 passed`, exit 0. Also run: every test file that imports `proof.tree` (13 files under `tests/fsm_flows`, `tests/runner_supervisor`, plus `test_consult_read_only.py`): `294 passed`. Quick: `110 passed`. `black --check src/ tests/`: clean. `mypy` on the 3 modules: no issues. `gen_test_index.py --check`: up to date. `lint-imports`: 1 kept, 0 broken. `bandit -ll` on `tree.py` and `task_footprint.py`: clean. Story 1 acceptance, 3 runs: `2 passed, 1 failed` each time. The failure is still only `assert task_row(second)["attempts"] == 1` (`2 == 1`), which the product owner ruled the tester replaces.
- Review fixes:
  - Finding 1 (major, a retry starts from a fresh snapshot): fixed with `carry`, for lone attempts only. A stray charged while another window overlapped is not carried, because a shared tree cannot tell which agent wrote it. Carrying it would fail both tasks on every retry until escalation. That breaks the architect's ruling ("a wrongly charged task costs only one retry") and the po's ruling that `second` ends `done` in acceptance test 2. `test_a_stray_seen_while_another_window_was_open_is_not_carried` pins this.
  - Finding 2 (major, index flags hide edits): fixed in `tree.snapshot` (the reviewer's first option). Both `--skip-worktree` and `--assume-unchanged` edits of an undeclared tracked file are now charged. An entry whose file is absent from disk keeps its bit, so a sparse checkout is not read as mass deletions. The test checks that such a snapshot equals `HEAD^{tree}`; removing the guard makes it fail. git applies only one of `--no-skip-worktree` / `--no-assume-unchanged` per `update-index --stdin` run, so the bits are cleared in two runs.
  - Finding 3 (minor, verdict field): not changed. `record_task_proof` is in `_proof_record.py`, which is outside Touches. The footprint result stays in `warnings`.
  - Finding 4 (minor, followups 1-5): not changed, left for a cleanup ticket.
- Shortcuts taken:
  - The carry record lives in process memory. A supervisor restart between attempts forgets it, and the retry is then judged on its own diff, as before.
  - A task that escalates leaves its entry behind (a few paths per task).
  - A stray from an overlapped window is not carried (see finding 1). Per-task worktrees (tickets 07-09) are what would make it worth carrying.
  - A file deleted while its skip-worktree bit is set still looks absent-by-sparse-checkout, so it is not charged.
- For later tickets: ticket 09 (proof in the worktree) can pass `alone=True` for a worktree task, since its tree is its own. Ticket 17 (docs): name the carry in `src/sky_tower_orchestrator/CLAUDE.md`'s task-proof paragraph.

**Fifth round, after the single review (round 1), from `71a1c3d`; test-only commit `f7a3eca`.**
- Built: `supervisor/task_footprint.py` (147 lines): `carry` now records each carried path as `(the tree before the charged attempt, the tree that attempt left)`. At the next attempt a carried path is dropped when it changed between the charged attempt's end and this attempt's start (another task took it over), or when `covering` covers it. Only this attempt's own change of such a path is charged, through `outside`. Its `others` parameter is now `covering`, and `task_proof._judge` passes `declared | others`. A new `_named` helper caps both `footprint_note` and `footprint_body` at 20 paths plus a count, and escapes control characters in each name as `\xNN`. `supervisor/task_proof.py` (397 -> 399 lines): only the `carry` call changed. `proof/tree.py` `_unhide`: it clears both bits on every flagged entry, and keeps the bit only on an absent skip-worktree entry when `core.sparseCheckout` is true. 6 new tests (7 with the parametrize) in `tests/dag_goals/test_task_footprint.py`. The existing sparse-checkout test now sets `core.sparseCheckout true`, which is what it describes. `tests/dag_goals/INDEX.md` regenerated.
- Proof (all run fresh): `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider`: `22 passed`. At `f7a3eca` it failed 6 for the right reasons: the retry after task b took over `src/b.py` failed with `## Footprint ... src/b.py`; the carried path the task now declares was still charged; both index-flag deletions passed (`'success' == 'failed'`); the note named all 25 paths; a name with `\n## Checks` started a `## ` line. `test_a_retry_that_changes_a_taken_over_path_again_is_still_charged` passed there and still passes; it guards the fix. `python scripts/check_file_size.py`: `OK: 1085 source files checked; 16 known over 400 lines, none new, none grown.`, exit 0. `python -m pytest tests/dag_goals -q -p no:cacheprovider`: `304 passed`, exit 0. Also run: every test file that uses `proof.tree` (`260 passed`); Quick (`117 passed`); `black --check src/ tests/` (clean); `mypy` on the 3 modules (no issues); `gen_test_index.py --check` (up to date); `lint-imports` (1 kept, 0 broken); `bandit -ll` on `tree.py` and `task_footprint.py` (clean). Story 1 acceptance, 3 runs: `2 passed, 1 failed` each time. The only failure is `assert task_row(second)["attempts"] == 1` (`2 == 1`), which the product owner ruled the tester replaces.
- Review fixes:
  - Finding 1 (blocker, a carried stray stays charged after another task takes the path over): fixed with the reviewer's second option. A carried path is charged only while nothing changed it between attempts. The test is `test_a_carried_stray_another_task_has_since_taken_over_is_not_charged`: a's retry passes and b's `src/b.py` is untouched.
  - Finding 2 (minor, the task's own declared paths not subtracted): fixed (`covering` = `declared | others`). Test: `test_a_carried_stray_the_task_now_declares_is_not_charged`.
  - Finding 3 (minor, uncapped warning): fixed (`_named`). Test: `test_the_footprint_warning_names_at_most_twenty_paths`.
  - Finding 4 (minor, a deleted skip-worktree file is hidden): fixed. The bit is kept only in a sparse checkout, and an assume-unchanged entry is always unhidden. Test: `test_an_index_flag_does_not_hide_an_undeclared_deletion_outside_a_sparse_checkout` (both flags).
  - Finding 5 (minor, a name injects lines): fixed (control characters are escaped in both the body and the note). Test: `test_a_path_name_cannot_inject_lines_into_the_footprint_text`.
  - Finding 6 (minor, `src/sky_tower_orchestrator/CLAUDE.md`): not changed here. The file is outside Touches, and ticket 17 owns the docs (see For later tickets).
- Shortcuts taken: a path another task took over but left byte-for-byte as the charged attempt wrote it still counts as not taken over, so it stays charged. The carry record is still kept in process memory only, as before.
- For later tickets: ticket 17 must add to `src/sky_tower_orchestrator/CLAUDE.md`'s "Task proof in the goal-loop drain" and to its supervisor file map:
  - `supervisor/task_footprint.py` and its `## Footprint` section, which comes before `## Checks` and names at most 20 paths, with control characters escaped.
  - The `footprint: clean|off|failed: ...` line in the `TASK_PROOF` warnings.
  - The carry across retries: lone attempts only. A path is dropped once covered, or once another task changed it between attempts.
  - `proof/tree.snapshot` clears skip-worktree and assume-unchanged on its private index copy. The only exception is absent skip-worktree entries in a sparse checkout.

**Sixth round, after the single review (round 2), from `400e16a`; test-only commit `9ca0aa2`.**
- Built: `supervisor/task_footprint.py` (233 lines) gains `charge` (`outside` then `carry`), `remember` (for an attempt that reports its own failure: records what it was charged with through `charge`, never raises, returns the outcome unchanged, records no `TASK_PROOF`) and `opened(root, task_id)` (an open mark per window, a counter per project root). `carry` records each path with the mark of the attempt that left it, and drops a carried path that changed between attempts only when another task's window opened in between (mark gap > 1). `_CARRIED` and the marks keep at most `_MAX_TASKS` (1000) tasks, oldest dropped. `supervisor/task_proof.py` (399 lines): `wrap` takes the after snapshot and closes the window before looking at the outcome, and a self-reported failure goes to `remember`; `_begin` calls `opened`; `_judge` calls `charge`. 4 new tests in `tests/dag_goals/test_task_footprint.py` (`_two_attempts` takes the first attempt's outcome and a step between attempts); `tests/dag_goals/INDEX.md` regenerated.
- Proof (all run fresh): `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider`: `26 passed`. At `9ca0aa2` the 4 new tests failed for the right reasons: the retry after a self-reported failure passed (`'success' == 'failed'`); the retry that undid that stray was charged for the deletion; the path rewritten between attempts with no other task running was dropped (`'success' == 'failed'`); `_MAX_TASKS` did not exist. Quick at `9ca0aa2`: `1 failed, 106 passed`. `python scripts/check_file_size.py`: `OK: 1085 source files checked; 16 known over 400 lines, none new, none grown.`, exit 0. `python -m pytest tests/dag_goals -q -p no:cacheprovider`: `308 passed`. Also run: Quick (`121 passed`); the 7 other test files that use `task_proof` (`tests/fsm_flows`, `tests/db`: `114 passed`); `black --check src/ tests/` (clean); `mypy` on both modules (no issues); `gen_test_index.py --check` (up to date); `lint-imports` (1 kept, 0 broken); `bandit -ll` on `task_footprint.py` (clean). Story 1 acceptance, 3 runs: `2 passed, 1 failed`, the failure still only `assert task_row(second)["attempts"] == 1` (`2 == 1`), ruled the tester's by the product owner.
- Review fixes:
  - Finding 1 (major, a stray laundered through a self-reported failure): fixed with the reviewer's first option. The attempt is not proven and its outcome is untouched, but its strays are carried (lone attempts only, as for any carry). Tests: `test_a_stray_left_by_an_attempt_that_reports_its_own_failure_is_still_charged`, `test_a_retry_after_a_self_reported_failure_that_undoes_the_stray_passes`.
  - Finding 2 (minor, a change between attempts counted as a takeover): fixed. Only a gap in which another task's window opened counts. Test: `test_a_carried_stray_rewritten_while_no_other_task_ran_is_still_charged`; the takeover tests from round 1 still pass.
  - Finding 3 (minor, records never removed): bounded at `_MAX_TASKS` tasks, oldest dropped (a passing attempt already clears its own). Test: `test_the_carry_record_is_bounded`.
  - Finding 4 (noted only, overlap strays not carried): unchanged, per the architect's ruling.
- Shortcuts taken: a failed attempt now costs one more snapshot (git add of the tree). An attempt parked on a question, or one whose spawn raises, notes its open mark but never reaches `carry`; a later attempt of the same task then reads that as another window, so a carried path it changed is dropped (fails open). Marks with no `opened` call (a direct `carry`) keep the old reading.
- For later tickets: ticket 17 (docs) should also name the self-reported-failure carry and the 1000-task bound.

**Seventh round, after the single review (round 3), from `c66c55c`; test-only commit `ade8ca4`.**
- Built: `supervisor/task_proof.py` (400 lines) `wrap`: the after snapshot, the window close and the footprint record now sit in the spawn's `finally`. Every exit that skips the proof (a self-reported failure, a park on a question, a spawn that raises) calls `remember` there. The attempt is not proven, its outcome is unchanged and a raise still propagates. `_begin` passes the task's declared files to `opened`. `supervisor/task_footprint.py`: `opened(root, task_id, files)` keeps a per-root history of the last `_MAX_TASKS` opens (mark, task id, declared files). The new `_taken` reads, from that history, the files declared by the other tasks whose windows opened between two attempts. `carry` drops a carried path that changed between attempts only when one of those tasks declared a covering path. When the gap is unknown (no mark, or the history no longer reaches back) any change still drops it, as before. Docstrings of the module, `carry` and `remember` updated. 4 new tests in `tests/dag_goals/test_task_footprint.py` (one parametrized twice); `tests/dag_goals/INDEX.md` regenerated.
- Proof (all run fresh): `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider`: `30 passed`. At `ade8ca4` the 4 new tests failed for the right reasons: in each, the retry passed (`'success' == 'failed'`). These were the park-then-retry test, the spawn-raises test, and the stray rewritten between attempts by a task with no files / with `src/other.py`. `python scripts/check_file_size.py`: `OK: 1085 source files checked; 16 known over 400 lines, none new, none grown.`, exit 0 (`task_proof.py` 400). `python -m pytest tests/dag_goals -q -p no:cacheprovider`: `312 passed`. Also run: Quick (`125 passed`); the 7 other test files that use `task_proof` (`114 passed`); `black --check src/ tests/` (clean); `mypy` on both modules (no issues); `gen_test_index.py --check` (up to date); `lint-imports` (1 kept, 0 broken); `bandit -ll` on both modules (clean). Story 1 acceptance, 3 runs: `2 passed, 1 failed` twice and `3 passed` once. The failure is still only `assert task_row(second)["attempts"] == 1` (`2 == 1`), which the product owner ruled the tester's to replace.
- Review fixes:
  - Finding 1 (major, a stray laundered through a park on a question): fixed by recording on every exit path that skips the proof, which closes the self-reported failure, park and spawn-raise routes in one place. Test: `test_a_stray_left_by_an_attempt_parked_on_a_question_is_still_charged` (park on attempt 1, nothing on attempt 2, which fails naming `src/stray.py`).
  - Finding 2 (minor, any window in the gap counted as a takeover): fixed. Only a task that opened in the gap and declared a covering path takes a carried path over. Test: `test_a_carried_stray_rewritten_by_a_task_that_does_not_declare_it_is_still_charged` (no files, and unrelated files). The takeover tests from earlier rounds still pass.
  - Finding 3 (minor, a raised spawn records nothing): fixed by the same `finally`. Test: `test_a_stray_left_by_an_attempt_whose_spawn_raises_is_still_charged`.
- Decisions: I chose recording on every unproven exit over a per-task base snapshot. It reuses `carry`, which keeps the takeover, overlap and undo rules, while a base snapshot would need its own copy of each. The parking check now runs before the after snapshot, so the snapshot and `remember` can share the `finally`. Parking only touches the DB, so the snapshot does not change.
- Shortcuts taken: a spawn that raises now costs one more snapshot (git add of the tree) before the exception propagates. The open history is kept in process memory, like the carry record. Past `_MAX_TASKS` opens in one root, the gap is unknown and any change drops a carried path, which fails open. `task_proof.py` is at exactly 400 lines: any further change there must move code out first.
- For later tickets: ticket 17 (docs) should name the recording on every unproven exit and the takeover rule (only a task that declares the path).

**Eighth round, after the single review (round 4), from `c1cf4ed`; test-only commit `80d3b0e`.**
- Built: `proof/tree.py` (369 lines) gains `guard(root)`. It reads the git state outside the tree that decides what a snapshot sees, as name -> digest: the whole effective config (`git config --list -z`, every scope), `info/exclude`, `info/attributes`, the excludes file git reads (`core.excludesFile`, else the XDG default), and one entry per index entry a snapshot keeps hidden (skip-worktree, absent, in a sparse checkout; name ends with `tree.HIDDEN`). `_unhide` now uses a shared `_flagged`, which says which entries are unhidden and which are kept. `supervisor/task_footprint.py` (337 lines): `opened` takes `tree.guard` as the task's base when a task that declares files opens its window, unless a base is already kept. `charge` adds each guard part that differs at the end (`_drift`; an entry that is no longer hidden is not counted) to the charged paths by name, for example `git info/exclude`, `git config`, `git excludes file <path>` or `tests/test_sample.py (skip-worktree, absent from disk)`. A lone attempt with drift keeps the base for the task's next attempt, so a retry is compared with the state before the attempt that changed it, until the state is put back. Because `remember` goes through `charge`, this also holds on every unproven exit. `carry` now runs its body in `_carry` and puts the record and the mark back if it raises (minor 3). `_declared` moved from `task_proof.py` to `task_footprint.py`, and `task_proof` imports it, so `consult_window`'s `from .task_proof import _declared` still works. `task_proof.py` goes from 400 to 392 lines (minor 2). 9 new tests in `tests/dag_goals/test_task_footprint.py`; `tests/dag_goals/INDEX.md` regenerated.
- Proof (all run fresh after the last edit):
  - `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider`: `39 passed`. At `80d3b0e` the 9 new tests failed for the right reasons. In the eight wrap tests, the hiding attempt passed (`'success' == 'failed'`). In the carry test, the record was lost after the raise (`[] == ['src/stray.py']`).
  - `python scripts/check_file_size.py`: `OK: 1085 source files checked; 16 known over 400 lines, none new, none grown.`, exit 0.
  - `python -m pytest tests/dag_goals -q -p no:cacheprovider`: `321 passed`, exit 0.
  - Also run: the 21 other test files that use `proof.tree`, `task_proof`, `task_footprint` or `consult_window` (`376 passed`); Quick (`134 passed`); `black --check src/ tests/` (clean); `mypy` on the 3 modules (no issues); `gen_test_index.py --check` (up to date); `lint-imports` (1 kept, 0 broken); `bandit -ll` on the 3 modules (clean).
  - Story 1 acceptance, 2 runs: `2 passed, 1 failed` each time. The failure is still only `assert task_row(second)["attempts"] == 1` (`2 == 1`), which the product owner ruled the tester's to replace.
- Review fixes:
  - Finding 1 (major, git state outside the tree hides changes): fixed by the "fail the footprint when the git state changed" route. Sparseness is decided by the state recorded when the window opened: a skip-worktree entry hidden at the end that was not hidden then is charged by path, and turning on `core.sparseCheckout` changes `git config`. A new exclude rule (`info/exclude`, `core.excludesFile` set or its file edited) is charged by the part's name. One test per route: `test_turning_on_a_sparse_checkout_cannot_hide_an_undeclared_deletion`, `test_in_a_sparse_checkout_a_new_skip_worktree_bit_cannot_hide_a_deletion`, `test_a_new_file_hidden_by_info_exclude_is_charged`, `test_a_new_file_hidden_by_setting_core_excludes_file_is_charged`, `test_a_new_file_hidden_by_editing_the_effective_excludes_file_is_charged`. The record-on-every-exit behaviour still holds: `test_a_git_setting_changed_by_an_attempt_that_reports_its_own_failure_is_charged`. Undoing passes: `test_a_retry_that_puts_the_exclude_back_and_removes_the_hidden_file_passes`. Putting the exclude back makes the file visible, and it is charged as an ordinary stray: `test_a_retry_that_puts_the_exclude_back_but_keeps_the_file_is_charged_for_it`.
  - Finding 2 (minor, `task_proof.py` at 400): `_declared` moved out; 392 lines.
  - Finding 3 (minor, carry loses its record on error): fixed; `test_carry_keeps_its_record_when_it_raises`.
  - Finding 4 (noted only): unchanged, as ruled.
- Decisions: I chose to charge a change to git's state by name over building snapshots under pinned exclude rules. A snapshot under pinned rules would have to force-add files the developer ignores on purpose (`.venv`, editor files), which is slow and gives false charges. The whole effective config is guarded, not only the ignore and sparse keys, because a clean filter or another config key can change what `git add -A` stages just as well. A guard part changed while another window overlapped is charged to each overlapping task, and its base is not kept, the same as the architect's ruling for overlapping strays.
- Shortcuts taken:
  - Any change to the effective git config during a declaring task's attempt fails its footprint, including a harmless one such as `user.email`. It names `git config` and the agent can put it back. If agents need to change config legitimately, guard only the keys that change what is staged.
  - A new untracked `.gitignore` that ignores itself (and the files beside it) is inside the tree and is not part of the guard, so it is still not seen. Charging ignored `.gitignore` files would also charge every one a package install writes. Per-task worktrees (tickets 07-09) narrow this.
  - The base is kept in process memory, like the carry record, and is bounded at `_MAX_TASKS`.
- For later tickets: ticket 17 (docs) should name `tree.guard` and the git-state part of the footprint (the names that can appear in `## Footprint`). Ticket 09 gets 8 free lines in `task_proof.py`.

**Ninth round, after the single review (round 5), from `4262f37`; test-only commits `6eb22b2` and `c0c6eaa`.**
- Built: `proof/tree.py` (391 lines): `guard` also lists the ignored untracked `.gitignore` files (`git ls-files -z -o -i --exclude-standard -- .gitignore ':(glob)**/.gitignore'`) and adds one entry per file, named `ignored <path>`, holding a digest of its bytes (`tree.IGNORED`). `supervisor/task_footprint.py` (377 lines): `charge` charges a declaring attempt with `UNREADABLE` ("the working tree (git could not snapshot it after this attempt or compare it with the one before; ...)") when it has a before snapshot but `outside` cannot diff from it. That covers a failed after snapshot (broken index) and a failed diff (pruned snapshot). A lone attempt charged with it keeps its before snapshot (`_BROKEN`, bounded at `_MAX_TASKS`), so a retry whose own before snapshot fails is diffed from that one. `charge` now compares guard state even when the diff is None. `_drift` does not count an ignored `.gitignore` that is gone, because removing one can only reveal files. `task_proof.py` is unchanged (392 lines). 5 new tests in `tests/dag_goals/test_task_footprint.py`; `tests/dag_goals/INDEX.md` regenerated.
- Proof (all run fresh after the last edit):
  - `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider`: `44 passed`, exit 0. At `6eb22b2` the 4 tests in it failed for the right reason: each attempt passed (`'success' == 'failed'`). At `c0c6eaa` the prune test failed the same way with the code stashed.
  - `python scripts/check_file_size.py`: `OK: 1085 source files checked; 16 known over 400 lines, none new, none grown.`, exit 0.
  - `python -m pytest tests/dag_goals -q -p no:cacheprovider`: `326 passed`, exit 0.
  - Also run: the 20 other test files that use `proof.tree`, `task_proof`, `task_footprint` or `consult_window` (`346 passed`); Quick (`139 passed`); `black --check src/ tests/` (clean); `mypy` on the 3 modules (no issues); `gen_test_index.py --check` (up to date); `lint-imports` (1 kept, 0 broken); `bandit -ll` on `tree.py` and `task_footprint.py` (clean).
  - Story 1 acceptance, 1 run: `2 passed, 1 failed`. The only failure is still `assert task_row(second)["attempts"] == 1` (`2 == 1`), which the product owner ruled the tester's to replace.
- Review fixes:
  - Finding 1 (major, a self-ignoring `.gitignore` in the tree hides new files): fixed the reviewer's way, in `tree.guard`. A new or edited ignored `.gitignore` shows as drift and is charged by name. Test: `test_a_new_file_hidden_by_a_self_ignoring_gitignore_in_the_tree_is_charged` (`docs/.gitignore` with `*` plus `docs/evil.py`).
  - Finding 2 (major, breaking the after snapshot makes the check fail open): fixed. An attempt with a before snapshot that cannot be diffed is charged with `UNREADABLE`. Test: `test_an_attempt_that_breaks_the_after_snapshot_fails_its_footprint` (stray plus garbage over `.git/index`). The retry then starts from a broken tree, so its own before snapshot fails. It is diffed from the kept snapshot: `test_a_retry_that_repairs_the_index_but_keeps_the_stray_is_charged`.
  - Finding 3 (minor, guard drift not charged when the diff is None): fixed. Test: `test_git_state_drift_is_charged_when_the_diff_itself_fails`.
  - Finding 4 (noted only): unchanged, as ruled.
  - Similar route closed: `git gc --prune=now` removes the unreachable before snapshot, so the diff fails even though both snapshots were taken. It is now charged with `UNREADABLE`. Test: `test_an_attempt_that_prunes_the_before_snapshot_fails_its_footprint`.
- Decisions: `outside` keeps its documented `None` (fail open). The stricter rule sits in `charge`, which knows whether a before snapshot was taken. A project git cannot snapshot from the start (no before snapshot) still fails open, as the ticket says.
- Shortcuts taken:
  - A package install that writes an ignored `.gitignore` (for example inside `.venv/` or a cache folder) during a declaring task's attempt is charged by name, though it is harmless. The agent can remove it, or the task can be widened. If this turns out to be common, guard only `.gitignore` files outside directories that were already ignored.
  - A kept before snapshot that git has since pruned keeps failing a retry that cannot take its own snapshot, until the repository is repaired. This fails closed.
  - A tracked `.gitignore` that the task declares can still be edited to hide new undeclared files. The edit is inside the task's own files.
- For later tickets: ticket 17 (docs) should name the `ignored <path>` guard entries and the `UNREADABLE` charge.

**Tenth round, after the single review (round 6), from `0ddeac1`; test-only commit `145640c`.**
- Built: `proof/tree.py` (397 lines) `guard`: the ignored-`.gitignore` listing runs `ls-files` with `--directory` and drops entries ending in `/`, so a `.gitignore` inside a folder git already ignores (a cache folder, a virtualenv) is no longer listed. The `git config` digest now covers only the sections in the new `_SEEN` (`core.`, `filter.`, `index.`, `extensions.`): what `git add -A` stages and how (excludes file, attributes file, sparse checkout, line endings, filters). Branch, remote and user config are not in it. `supervisor/task_footprint.py` (385 lines): `_drift` takes the covering paths (`declared | others`, as `outside` uses) and does not count an `ignored <path>` entry they cover. `tests/dag_goals/test_task_footprint.py`: 5 new tests, 6 with the parametrize. `_attempts` takes `files` (default `src/app.py`). `tests/dag_goals/INDEX.md` regenerated.
- Proof (all run fresh after the last edit):
  - `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider`: `50 passed`. At `145640c`, 4 failed for the right reasons, each `'failed' != 'success'` with a `## Footprint`: the cache folder (`.cache/.gitignore`, `.cache/sub/.gitignore` in a repo that ignores `.cache/`), the ignored `.gitignore` in a declared `docs` folder, and `branch.main.remote` / `user.email` (`git config`). The new-folder test (`lib/.gitignore` with `*`) and the clean-filter test passed there and still pass. They guard against the fix going too far.
  - `python scripts/check_file_size.py`: `OK: 1085 source files checked; 16 known over 400 lines, none new, none grown.`, exit 0.
  - `python -m pytest tests/dag_goals -q -p no:cacheprovider`: `332 passed`, exit 0.
  - Also run: Quick (`145 passed`); the 20 other test files that use `proof.tree`, `task_proof`, `task_footprint` or `consult_window` (`346 passed`); `black --check src/ tests/` (clean); `mypy` on both modules (no issues); `gen_test_index.py --check` (up to date); `lint-imports` (1 kept, 0 broken); `bandit -ll` on both modules (clean). `tree.guard('.')` on this repo takes 0.16 s.
  - Story 1 acceptance: `2 passed, 1 failed`. The only failure is still `assert 2 == 1` (`attempts`), which the product owner ruled the tester's to replace.
- Review fixes:
  - Finding 1 (blocker, a `.gitignore` inside an already-ignored folder is charged forever): fixed the reviewer's way (`--directory`, drop `/` entries). Test: `test_a_cache_folder_writing_its_own_gitignore_inside_an_ignored_dir_passes`. The round-5 route still holds for a new folder: `test_a_self_ignoring_gitignore_in_a_new_folder_is_still_charged`, plus the existing `docs/.gitignore` test.
  - Finding 2 (minor, any config change is charged): fixed for config. Only `core.`, `filter.`, `index.` and `extensions.` keys count. Tests: `test_a_git_setting_that_does_not_change_what_git_sees_is_not_charged` (`branch.main.remote`, `user.email`); `test_a_clean_filter_set_during_the_attempt_is_charged`. The `core.excludesFile` and `core.sparseCheckout` tests still pass. A change to the global excludes file is still charged, because it does change what git sees.
  - Finding 3 (minor, an ignored `.gitignore` in a declared folder is charged): fixed. Test: `test_an_ignored_gitignore_inside_a_declared_folder_is_not_charged`. A `.gitignore` can only ignore paths below its own folder, so a covered one hides only covered paths.
  - Finding 4 (minor, new files under already-ignored paths are never seen): unchanged by design. Noted for ticket 09 below.
  - Finding 5 (noted only): unchanged, as ruled.
- Shortcuts taken:
  - A tool that writes a self-ignoring `.gitignore` into a folder the repo does not already ignore is still charged by name, because it looks the same as the round-5 hiding route. For example, mypy writes `.mypy_cache/.gitignore`, and this repo's own `.gitignore` does not list `.mypy_cache/`. The agent can delete the file, or the project can ignore the folder.
  - `core.` is taken whole: a harmless `core.editor` change is still charged.
  - The content of a `core.attributesFile` is not digested. Only the setting is.
- For later tickets: ticket 09 (proof in a worktree) should know that new files under a folder git already ignores are never seen by a snapshot, and that a fresh worktree gets the charge above on the first run of mypy or pytest unless the project ignores their folders. Ticket 17 (docs) should name the `_SEEN` config sections and the `--directory` rule.


**Eleventh round, after the single review (round 7), from `3940268`; test-only commit `b224e69`.**
- Built: `supervisor/task_footprint.py` (400 lines): `_drift` no longer counts an ignored `.gitignore` in a tool-cache folder at any depth (`_CACHES`: `.mypy_cache`, `.pytest_cache`, `.ruff_cache`, `.tox`, `.nox`, `.hypothesis`, `.import_linter_cache`, `__pycache__`, `.venv`, `venv`), or one whose bytes are exactly a body a tool writes (`_BODIES`, sha256 of the mypy, ruff, pytest and virtualenv markers, each `# <marker>\n*\n`, compared with the digest `tree.guard` already keeps). `proof/tree.py` (398 lines): `changes_or_none` and `diff_text_or_none` both pass `--ignore-submodules=none` (new `_LISTED`, shared with `_DIFF_FLAGS`), so `diff.ignoreSubmodules` or `submodule.<name>.ignore` cannot hide a gitlink change. `tests/dag_goals/test_task_footprint.py`: 3 new tests, 6 cases with the parametrize. `tests/dag_goals/INDEX.md` regenerated.
- Proof (all run fresh after the last edit):
  - `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider`: `56 passed`. At `b224e69` the 6 new cases failed for the right reasons. The 4 tool-cache cases (`.mypy_cache/.gitignore` with mypy's body, `pkg/.pytest_cache/.gitignore` with `*`, `.venv/.gitignore` with uv's `*`, `build/out/.gitignore` with pytest's marker) each failed with a `## Footprint`. The embedded repo under `diff.ignoreSubmodules all` passed (`'success' == 'failed'`), and `diff_text_or_none` returned `''`.
  - `python scripts/check_file_size.py`: `OK: 1085 source files checked; 16 known over 400 lines, none new, none grown.`, exit 0.
  - `python -m pytest tests/dag_goals -q -p no:cacheprovider`: `338 passed`, exit 0.
  - Also run: the 17 other test files that use `proof.tree`, `task_proof` or `task_footprint` (`288 passed`); Quick (`151 passed`); `black --check` on the 3 changed files (clean); `mypy` on both modules (no issues); `gen_test_index.py --check` (up to date); `lint-imports` (1 kept, 0 broken); `bandit -ll` on both modules (clean).
  - Story 1 acceptance: `2 passed, 1 failed`. The failure is still only line 89, `assert 2 == 1` (`attempts`), which the product owner ruled the tester's to replace.
- Review fixes:
  - Finding 1 (blocker, a tool cache the repo does not ignore is charged): fixed in `_drift` by folder name or marker, as asked. Test: `test_a_tool_cache_the_repo_does_not_ignore_writing_its_own_gitignore_passes` (4 cases, in a repo that does not ignore any of them). `test_a_self_ignoring_gitignore_in_a_new_folder_is_still_charged` (`lib/`) and `test_a_new_file_hidden_by_a_self_ignoring_gitignore_in_the_tree_is_charged` (`docs/`) still pass.
  - Finding 2 (major, `diff.ignoreSubmodules` hides an embedded repo): fixed by making the plumbing ignore that config, not by widening `_SEEN`. Tests: `test_an_embedded_repo_hidden_by_diff_ignore_submodules_is_charged` (through `wrap`) and `test_diff_text_shows_an_embedded_repo_despite_diff_ignore_submodules`. I checked the other repo settings that could change what these two calls list. `diff.noprefix` is overridden by `_PREFIXES`, `diff.renames` by `--no-renames`, `diff.external` and textconv by `_DIFF_FLAGS`, and `diff.relative` has no effect because git runs at the repo top. `status.*` does not apply to `diff` or `ls-files`.
  - Findings 3 and 4 (minor): not changed, left for a later ticket. Finding 5: unchanged, as ruled.
- Decisions: the tool check sits in `task_footprint._drift`, not in `tree.guard`. `tree.py` has 2 free lines, and `guard` already keeps each `.gitignore`'s digest, so `_drift` can test the marker without reading the file again. The marker test needs the exact bytes, so an edited copy is still charged. uv writes a bare `*`, which is too common to treat as a marker, so a uv `.venv` is passed over by its folder name.
- Shortcuts taken:
  - An agent can still hide new files in a folder named like a tool cache, or in any folder whose `.gitignore` holds a tool's exact marker (for example `docs/.gitignore` with pytest's two lines). The rule asked for allows this. The route is narrow and visible in the diff of the marker file's folder name. Per-task worktrees (tickets 07-09) are what would make it worth closing.
  - A tool whose folder is not in `_CACHES`, and whose marker is not in `_BODIES`, is still charged by name (for example a stdlib `venv` in a folder not named `.venv`/`venv`). Adding a name or a body is one line each, but `task_footprint.py` is now at exactly 400 lines.
- For later tickets: ticket 17 (docs) should name `_CACHES`/`_BODIES` and `--ignore-submodules=none`. Any further change to `task_footprint.py` must move code out first.

**Twelfth round, after the single review (round 8), from `b6dea9a`; test-only commit `250812c`.**
- Built: the tool-folder exemption moved out of `supervisor/task_footprint.py` (400 -> 384 lines) into `proof/tree.py` (398 -> 399 lines). `tree.guard` no longer lists an ignored `.gitignore` whose own parent folder is a tool's (`_tool_folder`): the folder's name is in `_TOOL_NAMES` (`.mypy_cache`, `.pytest_cache`, `.ruff_cache`, `.tox`, `.nox`, `.hypothesis`, `.import_linter_cache`, `__pycache__`, `.venv`, `venv`), or the folder holds `pyvenv.cfg` (any virtualenv: stdlib `python -m venv`, `uv venv`, virtualenv) or `CACHEDIR.TAG`. Only the `.gitignore`'s own parent counts, not any ancestor. `_BODIES` (marker bodies) and `_CACHES` are gone, and `_drift` keeps only the gone and covered exemptions. The ls-files arguments moved to `tree._IGNORES`, and `_excludes_file` takes the XDG default in one line (same path), to fit the helper in 400 lines. `tests/dag_goals/test_task_footprint.py`: the tool-folder parametrize gained a marker-file column and 2 cases (`env/` with the stdlib venv body plus `pyvenv.cfg`; `tools/env/` with uv's `*` plus `pyvenv.cfg`). Its `build/out` case now writes `CACHEDIR.TAG` beside pytest's marker, since the marker text alone no longer passes. New tests: `test_a_tool_marker_in_an_ordinary_folder_is_still_charged` (pytest's marker and the stdlib venv body in `src/helpers/`), and `test_only_the_gitignores_own_folder_decides_whether_a_tool_wrote_it`. `tests/dag_goals/INDEX.md` regenerated.
- Proof (all run fresh after the last edit):
  - `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider`: `61 passed`, exit 0. At `250812c` 4 failed for the right reasons. The stdlib-venv and uv-venv cases were charged with a `## Footprint` naming `env/.gitignore`. The forged pytest marker in `src/helpers/` passed (`'success' == 'failed'`). `.mypy_cache/sub/.gitignore` passed (`'success' == 'failed'`).
  - `python scripts/check_file_size.py`: `OK: 1085 source files checked; 16 known over 400 lines, none new, none grown.`, exit 0. `task_footprint.py` 384, `tree.py` 399, `task_proof.py` 392.
  - `python -m pytest tests/dag_goals -q -p no:cacheprovider`: `343 passed`.
  - Also run: the 18 other test files that use `proof.tree`, `task_proof` or `task_footprint` (`318 passed`); Quick (`156 passed`); `black --check` on the 3 changed files (clean); `mypy` on both modules (no issues); `gen_test_index.py --check` (up to date); `lint-imports` (1 kept, 0 broken); `bandit -ll` on both modules (clean).
  - Story 1 acceptance: `2 passed, 1 failed`. The failure is still only line 89, `assert 2 == 1` (`attempts`), which the product owner ruled the tester's to replace.
- Review fixes:
  - Finding 1 (major, a custom-named virtualenv is charged): fixed. A `pyvenv.cfg` beside the `.gitignore` marks a virtualenv whatever its folder is called. Tests: the `stdlib-venv` and `uv-venv` cases.
  - Finding 2 (major, a forged marker body is honoured in any folder): fixed by dropping `_BODIES`. Only the folder decides. Test: `test_a_tool_marker_in_an_ordinary_folder_is_still_charged`.
  - Finding 3 (minor, a tool name at any depth): only the `.gitignore`'s own parent folder counts now. `src/venv/.gitignore` still passes, because its own folder is named `venv`; `.mypy_cache/sub/.gitignore` is charged. Test: `test_only_the_gitignores_own_folder_decides_whether_a_tool_wrote_it`. An honest virtualenv is not affected: `git ls-files -o -i --directory` collapses the folders below a `.venv/.gitignore` with `*` (`.venv/lib/`), so their own `.gitignore` files are never listed (checked in a scratch repo).
  - Finding 4 (minor, `task_footprint.py` at 400): fixed; 384 lines.
  - Finding 5 (minor, `.pyc` files in a repo that does not ignore `__pycache__`): not changed. They are untracked, not ignored, written files, and the rule charges them like any other; noted for the plan.
- Decisions: the exemption sits in `tree.guard`, so a tool's `.gitignore` is never part of the guarded state, and `_drift` no longer needs the file's digest or the root. The marker files are checked on disk when the guard is read, at the start and the end of the window.
- Shortcuts taken: the name and marker-file exemptions can be forged. An agent can hide new files in a folder named `venv` (or another `_TOOL_NAMES` name), or in any folder where it also writes a `pyvenv.cfg` or `CACHEDIR.TAG`. This is accepted: it spares honest tools a false charge, and the forged folder's name or marker file shows in the diff of the tree. Ticket 09's per-task worktrees are the real cure.
- For later tickets: ticket 17 (docs) should name `tree._tool_folder` (own parent folder: a `_TOOL_NAMES` name, `pyvenv.cfg` or `CACHEDIR.TAG`) in place of `_CACHES`/`_BODIES`. `tree.py` is at 399 lines: any further change there must move code out first.

## Ask: architect

**Question.** In a shared tree, a path that no task declared and that one task writes while another task's window is open: whose footprint is it charged to?

**What I checked.** The ticket says a stray path is one not covered by `declared` or by `others` (the paths declared by every overlapping task), the same rule the floor scan uses, and spec § Edge cases only says another task's *declared* paths are left out. Built that way, all 8 ticket tests and the `tests/dag_goals` suite pass, and acceptance tests 1 and 3 of Story 1 pass. Acceptance test 2 (`test_a_path_the_other_running_task_declared_is_not_charged`) has the first task write the undeclared `src/stray_first.py` while the second task runs, and asserts the second task's `attempts == 1`. Whether the second task's after-snapshot contains that file depends on timing: in 4 of 6 runs it does, so the second task is sent back with `## Footprint` naming `src/stray_first.py` (its `fail_reason`, printed from a scratch copy of the test). A shared tree cannot tell which agent wrote a path, so no rule inside `outside` can make this pass reliably while still charging the first task.

**Options I see.**
1. Keep the ticket's rule (charge every overlapping task), and change the acceptance test (a tester's call) to accept the second task being sent back too, or to write the stray file only after the second task has finished.
2. While another window overlaps, leave out of the footprint the paths that appeared in no task's declaration, charging them to nobody (weaker: a stray in a busy tree goes unseen; the goal-loop join gates still judge it).
3. Record each spawn's own changes some other way (per-task worktrees, ticket 07/08/09) and only check shared-tree footprints once no other window overlaps.
Also worth deciding: the `## Footprint` text tells the agent to "undo each change", which, under option 1, asks the second agent to undo a file the first wrote.

## Consulted (architect)

**Question:**

**Question.** In a shared tree, a path that no task declared and that one task writes while another task's window is open: whose footprint is it charged to?

**What I checked.** The ticket says a stray path is one not covered by `declared` or by `others` (the paths declared by every overlapping task), the same rule the floor scan uses, and spec § Edge cases only says another task's *declared* paths are left out. Built that way, all 8 ticket tests and the `tests/dag_goals` suite pass, and acceptance tests 1 and 3 of Story 1 pass. Acceptance test 2 (`test_a_path_the_other_running_task_declared_is_not_charged`) has the first task write the undeclared `src/stray_first.py` while the second task runs, and asserts the second task's `attempts == 1`. Whether the second task's after-snapshot contains that file depends on timing: in 4 of 6 runs it does, so the second task is sent back with `## Footprint` naming `src/stray_first.py` (its `fail_reason`, printed from a scratch copy of the test). A shared tree cannot tell which agent wrote a path, so no rule inside `outside` can make this pass reliably while still charging the first task.

**Options I see.**
1. Keep the ticket's rule (charge every overlapping task), and change the acceptance test (a tester's call) to accept the second task being sent back too, or to write the stray file only after the second task has finished.
2. While another window overlaps, leave out of the footprint the paths that appeared in no task's declaration, charging them to nobody (weaker: a stray in a busy tree goes unseen; the goal-loop join gates still judge it).
3. Record each spawn's own changes some other way (per-task worktrees, ticket 07/08/09) and only check shared-tree footprints once no other window overlaps.
Also worth deciding: the `## Footprint` text tells the agent to "undo each change", which, under option 1, asks the second agent to undo a file the first wrote.

**Answer:**

Take option 1 and keep the ticket's rule. A changed path that no overlapping task declared is charged to every task whose window saw it change. Do not leave such paths out of the check (option 2), and do not wait for worktrees (option 3).

What the builder should do now:
1. Leave `task_footprint.outside` as it is.
2. Change the wording of `footprint_body` so the agent is never told to undo another agent's file. Use the same text every time, so `_Window` needs no new field. For example: "This attempt's window saw paths change outside the task's files. Undo each of those changes that you made, or ask for the task to be widened to cover it. Another task may have been running in the same tree: leave alone any path you did not change, and say so in your report." Add a ticket test that checks the new wording.
3. In the ticket's `## Answer`, report that acceptance test 2 depends on timing, and hand it to the tester. That test's `attempts == 1` check on `second` asks for more than spec Story 1 bullet 3 promises. The tester should replace it with a check that matches the bullet: `second` ends `done`, and no `## Footprint` in any of `second`'s prompts names `src/api.py` or `src/other.py`. A retry caused by `src/stray_first.py` is allowed. Do not edit the acceptance test yourself.
4. Add one line to `learnings.md`: a stray path that no task declared, written while windows overlap, is charged to every overlapping task, because a shared tree cannot tell which agent wrote it.

A wrongly charged task costs only one retry. Its next attempt takes a fresh before-snapshot, and the stray file is already in it, so the file is not charged again unless someone touches it. The task that really wrote the stray file is still sent back on the attempt that wrote it, which is what test 2 checks for `first`.

## Review findings (round 1, acceptance tests)

the acceptance tests this ticket's `Acceptance:` line maps to it fail: `python -m pytest -p tests.conftest tower/features/parallel-lanes/acceptance/test_story_1_a_task_stays_inside_its_files.py -q -p no:cacheprovider`. the tester wrote them from spec.md, so make them pass; you cannot change them. if one asks for something spec.md does not say, add `## Ask: po` naming the test and the spec line, and stop. the last lines:

tmp_path = PosixPath('/tmp/tower-tests/tmpgrgugc9z')
lanes = <lanes_acceptance_support.Lanes object at 0x7f6a51773750>

    def test_a_path_the_other_running_task_declared_is_not_charged(tmp_path, lanes):
        root = make_project(tmp_path)
        goal = post_goal()
        first = post_task(goal, "Add the parser endpoint", ["src/api.py"])
        second = post_task(goal, "Tune the other module", ["src/other.py"])
    
        def agent_first(spawn):
            if spawn.attempt == 1:
                lanes.host.peers(2)
                append(spawn.cwd, "src/other.py", "FROM_FIRST = 1\n")
                append(spawn.cwd, "src/stray_first.py", "STRAY = 1\n")
            append(spawn.cwd, "src/api.py", f"API_{spawn.attempt} = 1\n")
    
        def agent_second(spawn):
            lanes.host.peers(2)
            append(spawn.cwd, "src/other.py", "FROM_SECOND = 1\n")
    
        lanes.host.plan.update({first: agent_first, second: agent_second})
        lanes.start(goal, root).wait()
    
        a, b = lanes.host.of(first), lanes.host.of(second)
        assert (
            a and b and a[0].overlaps(b[0])
        ), "the two shared-tree tasks did not run at once"
        assert len(a) >= 2, "the attempt with a stray path was not sent back"
        footprint = section(a[1].prompt, "Footprint")
        assert footprint is not None
        assert "src/stray_first.py" in footprint
        assert "src/other.py" not in footprint
        assert task_row(second)["task_status"] == "done"
>       assert task_row(second)["attempts"] == 1
E       assert 2 == 1

tower/features/parallel-lanes/acceptance/test_story_1_a_task_stays_inside_its_files.py:89: AssertionError
=========================== short test summary info ============================
FAILED tower/features/parallel-lanes/acceptance/test_story_1_a_task_stays_inside_its_files.py::test_a_path_the_other_running_task_declared_is_not_charged
1 failed, 2 passed in 11.17s

## Ask: po

**Question.** Acceptance test `test_a_path_the_other_running_task_declared_is_not_charged` (`tower/features/parallel-lanes/acceptance/test_story_1_a_task_stays_inside_its_files.py`, line 89) asserts `task_row(second)["attempts"] == 1`. That asks for more than spec.md § Story 1 bullet 3 ("While two shared-tree tasks run at the same time, a path the other task declared is not charged to this task") and the § Edge cases row for 01 promise. May the test be changed to match the bullet?

**What I checked.** Round 1's finding (`assert 2 == 1`). I ran a scratch copy of the test 3 times in `/tmp`, printing `second`'s `fail_reason` and each prompt's `## Footprint`. In all 3 runs `second` ends `done`, its first prompt has no Footprint, and its retry is caused only by `src/stray_first.py`, which `first` writes and no task declares. `src/other.py` (declared by `second`) and `src/api.py` (declared by `first`) are never charged. So bullet 3 holds. `src/stray_first.py` lands in `second`'s window only some of the time, depending on timing. Spec Story 1 bullet 1 requires every undeclared changed path to fail the attempt, and a shared tree cannot tell which agent wrote the file. The architect ruled the same way (see Consulted: keep `outside` as it is, and the test is the tester's to fix). The code is unchanged in this round.

**Options I see.**
1. (The architect's suggestion.) Replace the `attempts == 1` check with: `second` ends `done`, and no `## Footprint` in any of `second`'s prompts names `src/api.py` or `src/other.py`. A retry caused by `src/stray_first.py` is allowed.
2. Keep `attempts == 1` but have `first` write `src/stray_first.py` only after `second`'s window has closed.
3. Change the spec so that undeclared paths are not charged while windows overlap. This drops a promise in Story 1 bullet 1, so it is the user's call.

## Consulted (po)

**Question:**

**Question.** Acceptance test `test_a_path_the_other_running_task_declared_is_not_charged` (`tower/features/parallel-lanes/acceptance/test_story_1_a_task_stays_inside_its_files.py`, line 89) asserts `task_row(second)["attempts"] == 1`. That asks for more than spec.md § Story 1 bullet 3 ("While two shared-tree tasks run at the same time, a path the other task declared is not charged to this task") and the § Edge cases row for 01 promise. May the test be changed to match the bullet?

**What I checked.** Round 1's finding (`assert 2 == 1`). I ran a scratch copy of the test 3 times in `/tmp`, printing `second`'s `fail_reason` and each prompt's `## Footprint`. In all 3 runs `second` ends `done`, its first prompt has no Footprint, and its retry is caused only by `src/stray_first.py`, which `first` writes and no task declares. `src/other.py` (declared by `second`) and `src/api.py` (declared by `first`) are never charged. So bullet 3 holds. `src/stray_first.py` lands in `second`'s window only some of the time, depending on timing. Spec Story 1 bullet 1 requires every undeclared changed path to fail the attempt, and a shared tree cannot tell which agent wrote the file. The architect ruled the same way (see Consulted: keep `outside` as it is, and the test is the tester's to fix). The code is unchanged in this round.

**Options I see.**
1. (The architect's suggestion.) Replace the `attempts == 1` check with: `second` ends `done`, and no `## Footprint` in any of `second`'s prompts names `src/api.py` or `src/other.py`. A retry caused by `src/stray_first.py` is allowed.
2. Keep `attempts == 1` but have `first` write `src/stray_first.py` only after `second`'s window has closed.
3. Change the spec so that undeclared paths are not charged while windows overlap. This drops a promise in Story 1 bullet 1, so it is the user's call.

**Answer:**

Yes, the test changes, and the tester changes it, not the builder. Use option 1: drop `assert task_row(second)["attempts"] == 1`. In its place, assert that `second` ends `done` and that `src/api.py` (declared by `first`) appears in no `## Footprint` section of any of `second`'s prompts, and in none of its `fail_reason` values. Keep the existing checks that `first`'s Footprint names `src/stray_first.py` and does not name `src/other.py`. A retry of `second` caused only by `src/stray_first.py` is allowed, because Story 1 bullet 1 requires it. Do not take option 2: it keeps an assertion the spec does not promise and makes the test depend on timing. Option 3 is not needed, since nothing in the spec conflicts. Builder: leave the code as it is and send the test back to the tester with this ruling.

The product owner ruled the test wrong: leave it failing and finish the rest. The tester changes it once this ticket is resolved.

## Review findings (round 2, quality review)

Reviewed 217320d..HEAD (merge c936a48), since $END c820d59 lacks 217320d. Did not read the Answer. Done when commands pass: test_task_footprint.py 9 passed, check_file_size OK, tests/dag_goals 291 passed; Quick 104 passed. Story 1 acceptance: 2 passed, 1 failed (test 2 attempts == 1, given to the tester by the po).
Level 3 probes: task files (., /, .., absolute, globs, dirs), others from overlapping windows, storage/board home prefix, builder-writable paths, before/after snapshots (failure, retries, git index state the agent controls), run_id. No route updates a task's files after posting.

QUALITY
1. major src/sky_tower_orchestrator/supervisor/task_footprint.py (and task_proof._begin): the footprint is judged per attempt against a before snapshot taken fresh at each attempt, so a stray change from a failed attempt becomes the next attempt's baseline. A retry that ignores the `## Footprint` feedback and changes nothing passes, and the stray stays in the shared tree. Reproduced with `wrap`: attempt 1 writes src/app.py and src/stray.py and returns failed; attempt 2 writes nothing and returns {'outcome': 'success'}; src/stray.py still exists. Nothing later in goal-loop checks footprints (floor_gate at DRAINING->DONE scans only floor categories), so Story 1's guarantee is gone after one retry. Fix: carry the failed attempt's unresolved strays (or a per-task base snapshot from the first attempt) into the next proof, and fail the retry while any charged path still differs from that base.
2. major src/sky_tower_orchestrator/proof/tree.py (`snapshot`), relied on by task_footprint.outside: the snapshot copies the real index, so skip-worktree / assume-unchanged bits carry over. A builder that runs `git update-index --skip-worktree <undeclared tracked file>` and then edits it is invisible to the footprint check (confirmed in a scratch repo: changes_or_none returns [] after such an edit). Fix: in snapshot, clear those bits on the private index copy before `add -A` (`git update-index --no-skip-worktree --no-assume-unchanged` over the entries, GIT_INDEX_FILE set to the copy); or fail the proof when `git ls-files -v` shows such flags on undeclared paths not set at the before snapshot.
3. minor src/sky_tower_orchestrator/supervisor/task_proof.py: a footprint failure leaves TASK_PROOF `floor` as `clean`; the failure is only in warnings. Consider a distinct verdict field when record_task_proof next changes.
4. minor: followups.md items 1-5 from the earlier round still stand.

REVIEW: FAIL

## Review findings (round 3, floor guard)

floor guard: the diff weakens the bar instead of meeting it
ticket-edit: tower/features/parallel-lanes/followups.md: only your own ticket, map.md and learnings.md may change
if a finding is intended, the ticket needs a line like: Floor: allow <category>

## Review findings (round 4, footprint check)

the build changed paths outside the ticket's `Touches:` line (src/sky_tower_orchestrator/supervisor/task_footprint.py (new) src/sky_tower_orchestrator/supervisor/task_proof.py tests/dag_goals/test_task_footprint.py (new) tests/INDEX.md tests/dag_goals/INDEX.md): src/sky_tower_orchestrator/proof/tree.py. tickets run side by side because their Touches do not overlap, so change only what Touches names. if the ticket cannot be done inside it, say so in the Answer and stop: the plan has to change, not the footprint. one file the ticket truly needs (a test that pins the old behaviour, a generator) may be named in the Answer as `Extra file: <path> - <why>`, when it is the only one

## Review findings (round 1, single review)

SPEC
- `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider` passes and covers the six listed cases: MET (conductor). Read the test file: wrap with a fake spawn over a real git repo; declared-only write passes; undeclared write fails with ## Footprint and the path; declared directory covers a new file; overlapping windows not charged each other's paths; no files -> not checked; feedback file under run storage not charged.
- `python scripts/check_file_size.py` passes: MET (conductor). task_proof.py 397 lines.
- All existing tests under tests/dag_goals still pass: MET (conductor).
- Acceptance story 1: 1 failed (test 2 attempts == 1, covered by the po ruling), 2 passed.
- gen_test_index --check: up to date.
- scope: OK. $END 506a789 = HEAD. Files all in Touches or the flow's feature files.
- test first: OK. ceabe96 failed Quick before the code.

QUALITY
1. blocker src/sky_tower_orchestrator/supervisor/task_footprint.py (`carry`): a stray carried from a lone attempt stays charged even after another task legitimately takes that path over. retry_task puts the failed task back to pending, so other ready tasks run before its retry; their windows do not overlap the retry, so their files are never in `others`. Reproduced: task A declares src/a.py, attempt 1 (alone) also writes src/b.py and is charged; task B declares src/b.py, runs next, writes real work and passes; A's retry does nothing yet fails with `## Footprint ... Undo each of those changes that you made ... src/b.py`, telling A to revert B's finished work (lost data), or fail every retry until escalated. Fix: drop a carried path once a task other than this one has declared it (at least any task completed or claimed since the charged attempt, e.g. the goal's other tasks' files through _covered), or carry a path only while its blob still equals what the charged attempt left. Add a test for this sequence.
2. minor task_footprint.py (`carry`): the task's own declared paths are never subtracted from carried paths, only others. Pass declared in and drop carried paths it covers.
3. minor task_footprint.py (`footprint_note`): TASK_PROOF warning joins every stray path with no cap. Cap like footprint_body (20 named, then a count).
4. minor src/sky_tower_orchestrator/proof/tree.py (`_unhide`): a skip-worktree entry whose file is absent stays hidden, so deleting a non-sparse skip-worktree file is invisible. Consider checking core.sparseCheckout before treating absence as sparse.
5. minor task_footprint.py (`footprint_body`): path names joined by newline into the next prompt; a filename with a newline can inject lines (fake ## Checks). Quote/escape each name or drop control characters.
6. minor src/sky_tower_orchestrator/CLAUDE.md: "Task proof in the goal-loop drain" and the supervisor file map don't mention ## Footprint, task_footprint.py, or the snapshot's skip-worktree/assume-unchanged clearing (documentation-sync rule).

Hostile-caller probe (level 3): task files `.`/`/` cover nothing; filenames -> finding 5; index bits no longer hide edits, deletion still hidden (4); retry ordering -> lost data (1); overlap timing: one retry each, as intended.

REVIEW: FAIL

## Review findings (round 2, single review)

Range reviewed 65c11fd..2e108d4 ($END = HEAD). Read the ticket at base and the sections after the Answer heading; skipped the Answer. Scratch /tmp/ffprobe01 removed; worktree unchanged.

SPEC
- `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider` passes and covers the six listed cases: MET (conductor). Each case has its own test; also retries/carried strays, index flags, 20-path cap, control-char escaping.
- `python scripts/check_file_size.py` passes: MET (conductor). task_proof.py 399 lines.
- All existing tests under tests/dag_goals still pass: MET (conductor).
- Story 1 acceptance: ran once, 3 passed (test 2 timing-dependent; po ruled it the tester's). gen_test_index --check up to date.
- scope: OK (tree.py now in Touches).
- test first: OK. ceabe96 failed Quick before the code; f7a3eca adds the takeover tests met by 2e108d4.

QUALITY
1. major src/sky_tower_orchestrator/supervisor/task_proof.py (`wrap`) and task_footprint.py (`carry`): a stray can still be laundered through an attempt that reports its own failure. wrap returns early when the outcome is a failure, so outside and carry never run for that attempt; the next attempt takes a fresh before snapshot that already contains the stray. Reproduced with wrap over a real repo: attempt 1 writes src/app.py and src/stray.py and returns {"outcome": "failed"}; attempt 2 writes nothing and returns {"outcome": "success"}; src/stray.py stays, no ## Footprint ever raised. The agent controls its own outcome. Fix: when a lone attempt self-reports failure, still take the after snapshot and record its strays through carry (without proving the attempt or changing its outcome), or keep a per-task base snapshot from the first attempt. Add a test for this sequence.
2. minor task_footprint.py (`carry`): any change to a carried path between the charged attempt's end and the next attempt's start counts as taken over by another task, even when no other task ran (a detached process the agent left can rewrite it). Consider dropping only when another task's window ran in that gap.
3. minor task_footprint.py (`_CARRIED`): records of tasks that end escalated/abandoned are never removed; clear on complete/escalate or bound the dict.
4. minor (architect ruling, noted only): strays seen while windows overlapped are not carried; ticket 09's per-task worktrees close the gap.

Level 3 probes: files entries; others; storage/board-home prefix; builder-writable paths; index bits (edit and non-sparse deletion caught); retry ordering/takeover (fixed, tested); the agent's own outcome (finding 1); writes between attempts (2); control-char path names (escaped, capped); overlap timing (as ruled).

REVIEW: FAIL

## Review findings (round 3, single review)

Range reviewed 65c11fd..3469ecc ($END = HEAD). Read the ticket at base plus sections after the Answer heading; not the Answer. Worktree clean; /tmp/ffrev01 removed.

SPEC
- `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider` passes and covers the six listed cases: MET (conductor). Each case has its own test through wrap on a real repo.
- `python scripts/check_file_size.py` passes: MET (conductor). task_proof.py 399 lines.
- All existing tests under tests/dag_goals still pass: MET (conductor).
- Story 1 acceptance (one run): 3 passed; test 2's attempts check is the tester's per the po. gen_test_index --check up to date.
- scope: OK. test first: OK (ceabe96; 9ca0aa2 then 3469ecc).

QUALITY
1. major src/sky_tower_orchestrator/supervisor/task_proof.py (`wrap`, the `_parked_on_question` return): a stray can still be laundered through an attempt that asks a question. An attempt that reports success and asked a question is parked and returned unproven, so neither charge nor remember runs; after the answer the next attempt's fresh before snapshot already holds the stray, and it passes. The agent decides whether to ask. Reproduced with wrap over a real repo (patching _parked_on_question to park only attempt 1): attempt 1 writes src/app.py and src/stray.py, returns success (parked); attempt 2 writes nothing, returns success; src/stray.py remains, no ## Footprint raised. Fix: in the parked branch, call remember (or charge) before returning so strays are carried without proving the attempt; add a park-then-retry test. (Consider recording on every exit path of a lone attempt, so no further route stays open.)
2. minor task_footprint.py (`carry`): others_ran counts any window opened in the same root between attempts, including a task with no files or files not covering the path. Drop only when a task that opened in the gap declared a covering path.
3. minor task_footprint.py (`remember`): runs only on a self-reported failure; if the spawn raises, nothing is recorded. Low risk.

Level 3 probes: files entries (., /, dir, none); others/overlap (as ruled); storage/board-home/builder-writable; index bits (caught); own outcome (closed); asking a question to get parked (finding 1); writes between attempts (2); control chars (escaped, capped); carry record size (bounded 1000).

REVIEW: FAIL

## Review findings (round 4, single review)

Range reviewed 65c11fd..66ef7df ($END = HEAD). Read the ticket at base and the sections after the Answer heading; not the Answer. Worktree unchanged; scratch /tmp/ffrev01r4 removed.

SPEC
- `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider` passes and covers the six listed cases: MET (conductor). Each case has its own test through wrap on a real repo; round-3 routes (park-then-retry, spawn raises, non-declaring takeover) tested.
- `python scripts/check_file_size.py` passes: MET (conductor). task_proof.py at 400 lines (the limit).
- All existing tests under tests/dag_goals still pass: MET (conductor).
- Story 1 acceptance: only failure is test 2's attempts == 1 (po ruling). gen_test_index --check up to date.
- scope: OK. test first: OK (ceabe96; ade8ca4 then 66ef7df).

QUALITY
1. major src/sky_tower_orchestrator/proof/tree.py (`snapshot`, `_unhide`), relied on by task_footprint.outside: the builder can still hide changes by changing git state outside the tree: (a) set core.sparseCheckout=true in .git/config, `git update-index --skip-worktree` an undeclared tracked file, then delete it (_unhide treats the absent entry as sparse); (b) add a new undeclared file to .git/info/exclude (or set core.excludesFile) so `git add -A` never sees it. Reproduced both: deleting victim.py and creating hidden_new.py gave changes_or_none -> []. Fix: decide sparseness from state recorded at the before snapshot (or only keep the bit on entries that had it before); for ignored files, snapshot with exclude sources the agent cannot change, or compare `git ls-files -o -i --exclude-standard` before and after; or fail the proof when .git/config or info/exclude differ between the two snapshots. Add a test for each route.
2. minor src/sky_tower_orchestrator/supervisor/task_proof.py: exactly 400 lines; ticket 09 touches it and starts with no room. Move a few lines out now (e.g. window bookkeeping into task_footprint.py).
3. minor task_footprint.py (`carry`): the record is popped under the lock and written back only at the end; an exception in between (git or _covered) loses the carried strays and fails open. Write the old record back on error, or catch per group.
4. minor (as ruled, noted only): overlap strays not carried, carry record in memory only, docs are ticket 17's.

Level 3 probes: files entries; others/overlap (as ruled); storage/board home/builder-writable; index bits (edits and non-sparse deletions caught; repo config can switch sparse on: 1a); agent-controlled ignore rules (1b); failed outcome / park / raise (all recorded via remember in finally); writes between attempts and non-declaring takeover (charged as intended); control chars (escaped, capped 20); carry record (bounded 1000).

REVIEW: FAIL

## Review findings (round 5, single review)

Range reviewed 65c11fd..a2d819d ($END = HEAD). Read the ticket at base and the sections after the Answer heading; not the Answer. Worktree unchanged; /tmp/ffrev01r5 removed.

SPEC
- `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider` passes and covers the six listed cases: MET (conductor). Each case has its own test via wrap over a real repo; earlier-round routes all tested.
- `python scripts/check_file_size.py` passes: MET (conductor). task_proof.py now 392 lines.
- All existing tests under tests/dag_goals still pass: MET (conductor).
- Story 1 acceptance: only failure is test 2's attempts == 1 (po ruling). gen_test_index --check up to date.
- scope: OK. test first: OK (ceabe96; 80d3b0e then a2d819d).

QUALITY
Blocks the story's promise (Story 1 bullet 1):
1. major src/sky_tower_orchestrator/proof/tree.py (`guard`, `snapshot`), relied on by task_footprint.charge: a .gitignore inside the tree that ignores itself still hides new undeclared files. Reproduced with wrap: an attempt that writes docs/.gitignore containing `*` plus docs/evil.py (or lib/.gitignore plus lib/x.py) returns success with no ## Footprint; the floor scan misses them too. They stay in the shared tree (a hidden tests/conftest.py could change later check results: inference, not tested). Fix: add to guard a digest of the ignored untracked .gitignore files from `git ls-files -z -o -i --exclude-standard -- '.gitignore' ':(glob)**/.gitignore'` (checked: lists docs/.gitignore); a new self-ignoring .gitignore then shows as drift and is charged. Add a test.

Hardening a later ticket can take:
2. major src/sky_tower_orchestrator/supervisor/task_footprint.py (`charge`, `outside`): the agent can make the check fail open at will: write src/stray.py then garbage over .git/index; the after snapshot is None, outside returns None, charge returns before comparing guard state; warning `footprint: off`. Follows the ticket's own fail-open rule (and the floor scan's). Suggested: fail the attempt when the before snapshot was taken but the after cannot be, or at least compare guard state when the diff is None.
3. minor task_footprint.py (`charge`): guard drift not charged when before/after is None (same gap as 2).
4. minor (ruled, noted only): overlap strays not carried, carry record in memory, docs are ticket 17's.

Level 3 probes: files entries; overlap (as ruled); storage/board-home/builder-writable; index bits; sparse checkout; info/exclude, core.excludesFile, effective excludes file (caught); in-tree .gitignore (1); broken index (2); self-reported failure/park/raise (recorded); writes between attempts and non-declaring takeover (charged); control chars (escaped, capped 20); carry record (bounded 1000).

REVIEW: FAIL

## Review findings (round 6, single review)

Reviewed 65c11fd..47ec294 ($END = HEAD). Read the ticket at base and sections after the Answer heading; not the Answer. Worktree clean.

SPEC
- `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider` passes and covers the six listed cases: MET (conductor). Re-ran: 44 passed; round-5 routes tested.
- `python scripts/check_file_size.py` passes: MET (conductor). task_proof.py 392, task_footprint.py 375, tree.py 391.
- All existing tests under tests/dag_goals still pass: MET (conductor).
- Story 1 acceptance: 2 passed, 1 failed (test 2 attempts == 1, po ruling). gen_test_index --check up to date.
- scope: OK. test first: OK (ceabe96; 6eb22b2, c0c6eaa then 47ec294).

QUALITY
Breaks the story (a false positive this round introduced):
1. blocker src/sky_tower_orchestrator/proof/tree.py (`guard`, the `ls-files -o -i --exclude-standard -- .gitignore ':(glob)**/.gitignore'` call), used by task_footprint.charge/_drift: it also lists .gitignore files inside directories the repo already ignores, which common tools create on first run (pytest .pytest_cache/.gitignore, virtualenv/uv .venv/.gitignore, ruff and mypy caches). An honest attempt that writes only its declared file but runs pytest in a tree with no .pytest_cache yet fails with `## Footprint ... ignored .pytest_cache/.gitignore`; for a lone task the base is kept so every retry fails; reproduced via wrap (3 attempts, all failed -> escalation). Every fresh tree hits it, including tickets 07-09's worktrees. Fix: add `--directory` to that ls-files call and drop entries ending in `/` (checked: lists docs/.gitignore but only `.pytest_cache/` for the cache; also 0.73s -> 0.08s on the main repo). Add a test where a cache folder writes its own .gitignore inside a dir the repo already ignores during a passing attempt.

Hardening a later ticket can take:
2. minor task_footprint.py (`charge`/`_drift`): any change to git state outside the tree during a lone attempt is charged and its base kept until put back, including changes by the user or other tools (git config, `git push -u` branch config, global excludes file); every retry fails and the prompt invites reverting config the agent did not write. Consider charging drift once, or only for keys that affect what git sees (ignore rules, sparse checkout, attributes, filters).
3. minor task_footprint.py (`_drift`): an ignored .gitignore inside a declared directory is still charged; skip IGNORED entries _covered by the declared files.
4. minor tree.py (`snapshot`): new files under already-ignored paths are never seen (by design); note for ticket 09's worktree proof.
5. minor (ruled, noted only): overlap strays, memory-only carry record, docs are ticket 17's.

Level 3 probes: files entries handled; overlap as ruled; storage/board home/builder-writable exact prefix; index bits and sparse caught; info/exclude, core.excludesFile, config caught; self-ignoring in-tree .gitignore caught (with finding 1's false positive); broken index and pruned snapshot charged UNREADABLE; self-reported failure/park/raise recorded; writes between attempts and non-declaring takeover charged; control chars escaped, capped 20; `git worktree add -b` does not change the config digest; ignored-path writes invisible (4).

REVIEW: FAIL

## Review findings (round 7, single review)

Reviewed 65c11fd..bbfb08e ($END = HEAD). Read the ticket at base and sections after the Answer heading; not the Answer. Worktree unchanged.

SPEC
- `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider` passes and covers the six listed cases: MET (conductor). Round-6 cases added.
- `python scripts/check_file_size.py` passes: MET (conductor). task_proof.py 392, task_footprint.py 385, tree.py 397.
- All existing tests under tests/dag_goals still pass: MET (conductor).
- Story 1 acceptance: one run, 3 passed (test 2 timing; po ruling). gen_test_index --check up to date.
- scope: OK. test first: OK (ceabe96; 145640c then bbfb08e).

QUALITY
Breaks Story 1's promise:
1. blocker src/sky_tower_orchestrator/proof/tree.py (`guard`), used by task_footprint._drift: false positive failing an honest attempt. `--directory` only collapses cache folders the repo already ignores; a tool cache the repo does not ignore writes its own self-ignoring .gitignore, which is charged. This repo ignores .pytest_cache/ and .venv/ but not .mypy_cache/, and CI lint runs `mypy src/`. Reproduced with wrap: an attempt writing only src/app.py plus .mypy_cache/.gitignore (`*`) and a cache file fails with `## Footprint ... ignored .mypy_cache/.gitignore`; lone task keeps base, attempts 2 and 3 also fail -> escalation. Same for pytest, ruff, uv, virtualenv in projects not ignoring them. Fix: do not charge a new self-ignoring .gitignore in a known tool-cache folder at any depth (.mypy_cache, .pytest_cache, .ruff_cache, .venv, .tox, ...) or decide by the marker line the tool writes. Add a wrap test where the repo does not ignore the cache folder.
2. major src/sky_tower_orchestrator/proof/tree.py (`_SEEN`, `changes_or_none`): this round reopened a hiding route. Narrowing the config digest to core./filter./index./extensions. leaves out diff.ignoreSubmodules, which `git diff` honours. Reproduced with wrap: `git config diff.ignoreSubmodules all` plus an embedded repo vendor/x/ with a commit containing evil.py returns success with no ## Footprint. Fix: pass `--ignore-submodules=none` to the `git diff --name-status` call in changes_or_none (checked: prints `A v/x` despite the config) and to diff_text_or_none; or add diff. and submodule. to _SEEN. Making the plumbing ignore config is sturdier. Add a test.

Hardening a later ticket can take:
3. minor task_footprint.py (`outside`/`_drift`): a task that declares a tracked .gitignore (or its folder) can add ignore rules hiding new undeclared files under that folder; declared, so not charged.
4. minor tree.py (`_SEEN`): implied settings (feature.manyFiles -> core.untrackedCache) not in config --list; speculative, untested.
5. Not findings (ruled): overlap strays, memory-only carry, docs are ticket 17's.

Level 3 probes: files entries handled; overlap as ruled; prefixes handled; index bits and sparse caught; info/exclude, excludesFile, filter config caught; branch/user config not charged (intended); self-ignoring .gitignore in new folder caught; cache .gitignore the repo does not ignore charged (1); inside already-ignored folder passes; inside declared folder passes; diff.ignoreSubmodules plus embedded repo hidden (2); add.ignoreErrors -> UNREADABLE; gc prune -> UNREADABLE; declared .gitignore widening hidden (3); control chars escaped, capped 20.

REVIEW: FAIL

## Review findings (round 8, single review)

Reviewed 65c11fd..7a18b06 ($END = HEAD). Read the ticket at base and the Ask, Consulted and Review findings sections; not the Answer. Worktree clean. Scratch /tmp/ffrev01r8.

SPEC
- `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider` passes and covers the six listed cases: MET (conductor).
- `python scripts/check_file_size.py` passes: MET (conductor). task_proof.py 392, task_footprint.py 400 (at the limit), tree.py 398.
- All existing tests under tests/dag_goals still pass: MET (conductor).
- Story 1 acceptance: 2 passed, 1 failed (test 2 attempts == 1, po ruling). gen_test_index --check up to date.
- scope: OK. test first: OK (ceabe96; b224e69 tests fail on bbfb08e source, pass now).

QUALITY
Breaks Story 1's promise for honest work:
1. major src/sky_tower_orchestrator/supervisor/task_footprint.py (`_drift`, `_CACHES`/`_BODIES`): a virtualenv not named .venv or venv is still a false positive. Reproduced with wrap: an attempt that writes its declared file and runs `python3.13 -m venv env` fails with `## Footprint ... ignored env/.gitignore`; so does `uv venv env`. The stdlib body `# Created by venv; see https://docs.python.org/3/library/venv.html\n*\n` is not in _BODIES; uv writes `*`; `env` not in _CACHES. Fix: also skip an ignored .gitignore whose folder holds a pyvenv.cfg that appeared in the same window, and add the stdlib venv marker. Add a test for a custom-named venv.

Hardening against a deliberately hostile agent:
2. major task_footprint.py (`_drift`, `_BODIES`): this round reopened round 5's route: _BODIES is accepted in any folder. Reproduced: src/helpers/.gitignore (or lib/.gitignore) with pytest's exact marker plus src/helpers/evil.py returns success, no ## Footprint. Fix: honour a marker only inside a _CACHES folder or next to the tool's sibling file (CACHEDIR.TAG or pyvenv.cfg), or drop _BODIES. Any marker/name exemption can be forged; ticket 09's per-task worktrees are the real cure.
3. minor task_footprint.py (`_CACHES` at any depth): src/venv/.gitignore with `*` hides src/venv/evil.py; consider matching only the .gitignore's own parent folder.
4. minor task_footprint.py: at exactly 400 lines; move the exemption into proof/tree.py or a small helper.
5. minor (pre-existing): in a repo not ignoring __pycache__, running tests charges tests/__pycache__/*.pyc (untracked, not ignored, charged as written). Note for the plan.

Level 3 probes: --ignore-submodules=none on both diff calls (all callers get it, no honest regression); real pytest/mypy/ruff caches no longer charged (only finding 5's .pyc); custom-named venv charged (1); forged marker outside cache folder hidden (2); cache-named folder inside src hidden, only that folder (3); embedded repo with diff.ignoreSubmodules now charged.

REVIEW: FAIL

## Review findings (round 9, single review)

Reviewed 65c11fd..f372845 ($END = HEAD). Read the ticket at base and the Ask, Consulted and Review findings sections; not the Answer. Worktree clean.

SPEC
- `python -m pytest tests/dag_goals/test_task_footprint.py -q -p no:cacheprovider` passes and covers the six listed cases: MET (conductor). Re-ran: 61 passed, incl. this round's cases.
- `python scripts/check_file_size.py` passes: MET (conductor). tree.py 399, task_footprint.py 384, task_proof.py 392.
- All existing tests under tests/dag_goals still pass: MET (conductor).
- scope: OK. test first: OK (250812c's forged-marker and stdlib-venv cases fail on 7a18b06, pass now).

QUALITY
Breaks Story 1's promise for honest work (remaining, not introduced this round):
1. major src/sky_tower_orchestrator/proof/tree.py (`_TOOL_NAMES`, `_tool_folder`), used by task_footprint._drift: coverage.py writes a self-ignoring htmlcov/.gitignore ("# Created by coverage.py\n*\n") for an HTML report; htmlcov not in _TOOL_NAMES and coverage writes neither CACHEDIR.TAG nor pyvenv.cfg. Reproduced with wrap: an attempt writing only src/app.py plus htmlcov/.gitignore and htmlcov/index.html fails with `## Footprint ... ignored htmlcov/.gitignore`; lone task keeps base -> escalation. Fix: add htmlcov to _TOOL_NAMES and an htmlcov case to test_a_tool_cache_the_repo_does_not_ignore_writing_its_own_gitignore_passes. Not verified: other tools (pixi .pixi/).

Hardening (accepted per ruling):
2. minor tree.py (`_tool_folder`): forged CACHEDIR.TAG / pyvenv.cfg / tool-named folder still hides files (docstring says forgeable; ticket 09 is the cure).
3. minor tree.py: 399 lines; move tool-folder constants/helper out on the next change.
4. minor (pre-existing): .pyc charged in repos not ignoring __pycache__.
5. Not findings (ruled).

Level 3 probes: stdlib venv env passes; .venv/venv, cache names, CACHEDIR.TAG pass; htmlcov fails (1); own-folder-only rule works; root exempt only with pyvenv.cfg at root; forged marker body now charged; forged CACHEDIR.TAG/pyvenv.cfg hides (2, accepted).

REVIEW: FAIL

### Twelfth round (fixed directly by the conductor session)

- Review finding 1 (coverage.py writes a self-ignoring `htmlcov/.gitignore`): `htmlcov` added to `_TOOL_NAMES` in `proof/tree.py`; new `coverage-html` case in `test_a_tool_cache_the_repo_does_not_ignore_writing_its_own_gitignore_passes` (failed at the test-only commit, passes now). `tests/dag_goals/test_task_footprint.py`: 62 passed; black, check_file_size and gen_test_index --check clean.
