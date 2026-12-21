# The planner task lint stores nothing and cannot be dodged

Type: task
Status: resolved
Blocked by: 22
Test first: yes
Level: 2
Touches: src/pathly_orchestrator/http_server/blueprints/comms/_task_post_lint.py, src/pathly_orchestrator/http_server/blueprints/comms/messages_write.py, src/pathly_orchestrator/http_server/blueprints/comms/messages_crud.py, tests/comms_board/test_task_lint_cannot_be_dodged.py (new), src/pathly_orchestrator/CLAUDE.md, tests/INDEX.md, tests/comms_board/INDEX.md

Carried from HANDOFF 08 and its late quality review (round two cleanup plan, ticket 23; the person
said go on 2026-12-21). Ticket 08 refuses a planner run's `type: task` post that has no check
block and no `Check: none <why>` line (`decompose_refusal` in `_task_post_lint.py`, called from
`comms_post` in `messages_write.py`). Three holes remain:

1. **A refused post still writes.** The refusal runs after the `context_refs` block, which indexes
   artifacts (`ensure_indexed`, `find_or_create_artifact_by_path`) and can post a system `nudge`
   about an unresolved anchor. So a refused task (422) can leave artifact rows and a nudge on the
   board. Run the refusal before that block, so a refused post writes nothing at all.
2. **The `Check: none` reason can be a different line.** `_CHECK_NONE`'s `\s*` crosses a newline,
   so `Check: none` followed by a new line that starts `- some bullet` counts the bullet as the
   reason. The reason must be on the `Check: none` line itself.
3. **An edit can drop the check afterwards.** `POST /comms/edit` (`comms_edit` in
   `messages_crud.py`) changes a row's text with no lint, so a planner can post a task with a
   check block and then edit it away. When the caller is a planner run (the same identity test as
   `decompose_refusal`: live run token, role `planner`) and the edited row is a `type: task` row,
   run the same `task_check_refusal` on the new text and answer the same 422 body, changing
   nothing. Every other caller and every other row type edits as today.

`messages_write.py` is at 398 lines: moving the call must not grow it past 400 (the file-size
ratchet fails a grown baseline file, and it is not on the baseline). Put any new helper in
`_task_post_lint.py`.

Update the sentence in `src/pathly_orchestrator/CLAUDE.md` that describes the decompose check lint
so it says an edit is linted too.

## Not in this ticket

- Linting tasks posted by the person, the chief or other roles.
- Changing which roles count as a decompose.

## Done when

- `python -m pytest tests/comms_board/test_task_lint_cannot_be_dodged.py -q -p no:cacheprovider`
  passes and covers: a planner-token task post with no check and an unresolved `context_refs`
  anchor answers 422 and leaves no new `comms_artifacts` row and no `nudge` message; `Check: none`
  alone on its line followed by `- a bullet` is refused, while `Check: none - the docs only change`
  passes; a planner-token `/comms/edit` of a task row to text with no check answers 422 and leaves
  the old text in place; the same edit by a tokenless caller, and a planner edit of a non-task row,
  still succeed; a planner edit that keeps a check block succeeds.
- The existing lint tests (`tests/comms_board/test_decompose_check_lint.py`) still pass,
  `python scripts/check_file_size.py` passes, and `python scripts/gen_test_index.py --check`
  passes.

```check
$ python -m pytest tests/comms_board/test_task_lint_cannot_be_dodged.py -q -p no:cacheprovider
exit 0
prints passed
$ python -m pytest tests/comms_board/test_decompose_check_lint.py -q -p no:cacheprovider
exit 0
$ python scripts/check_file_size.py
exit 0
$ python scripts/gen_test_index.py --check
exit 0
```

## Reference

- `src/pathly_orchestrator/http_server/blueprints/comms/_task_post_lint.py` (`_CHECK_NONE`,
  `task_check_refusal`, `decompose_refusal`).
- `messages_write.py` (`comms_post`, the `context_refs` block and the `decompose_refusal` call) and
  `messages_crud.py` (`comms_edit`).
- HANDOFF 08 and LATE QUALITY 08 in `/mnt/project-files/chief-autopilot-round-two/handoffs.md`.

## Answer

Work started at `b88b80a941dd23b114e17811ad23b2e9d2a86677`; test-only commit `ed1a81d`.

- **Built**:
  - `src/pathly_orchestrator/http_server/blueprints/comms/_task_post_lint.py`: `_CHECK_NONE` uses
    `[ \t]` instead of `\s` (the reason must be on the `Check: none` line); new
    `edit_refusal(conn, identity, message_id, text)` (planner run token only, reads the row's
    `type`, then reuses `decompose_refusal`); module docstring names the edit.
  - `messages_write.py`: the three-line `decompose_refusal` call moved above `if context_refs:`
    (still 398 lines).
  - `messages_crud.py`: `comms_edit` calls `edit_refusal` before `update_message_text` and
    answers `422` with its body (imports `caller_identity` and `edit_refusal`).
  - new `tests/comms_board/test_task_lint_cannot_be_dodged.py` (9 tests);
    `src/pathly_orchestrator/CLAUDE.md` (the `POST /comms/post` plan-lint sentence: reason on the
    same line, lint runs before `context_refs`, an edit is linted too; one clause on the
    `POST /comms/edit` line); `tests/INDEX.md`, `tests/comms_board/INDEX.md` (regenerated).
- **Proof**:
  - `python -m pytest tests/comms_board/test_task_lint_cannot_be_dodged.py -q -p no:cacheprovider`:
    `9 passed`, exit 0. At the test-only commit: 4 failed, 5 passed (refused post left
    `(1 artifact, 1 nudge)` vs `(0, 0)`; `Check: none\n- a bullet` returned None / 200; planner
    edit answered 200 `{'ok': True}`). Covers: a control showing the same unresolved-anchor refs
    on an accepted planner task do add a `comms_artifacts` row and one `nudge`; the refused
    planner task (422) adds neither and stores no message; `Check: none` + `- a bullet` on the
    next line is 422 (route and function), `Check: none - the docs only change` is 200; planner
    edit of a task to no check is 422 `{error, reason, task}` and the old text stays; tokenless
    edit of the task 200 and text changed; planner edit of a `discovery` row 200; planner edit
    keeping a check block 200 and text changed.
  - `python -m pytest tests/comms_board/test_decompose_check_lint.py -q -p no:cacheprovider`:
    `17 passed`, exit 0.
  - `python scripts/check_file_size.py`: "OK: 1080 source files checked; 16 known over 400
    lines, none new, none grown.", exit 0.
  - `python scripts/gen_test_index.py --check`: "All test INDEX.md files up to date.", exit 0.
  - Also: every test file naming `/comms/edit`, the lint, `Check: none` or the provenance scan,
    plus `test_comms_sections_fixes.py` (14 files): `436 passed`; `black --check src/ tests/`
    clean; mypy on `blueprints/comms/` clean; `lint-imports` 1 kept, 0 broken.
- **Decisions**: the refusal sits right after the `context_refs` shape check (a malformed refs
  list still 400s first; nothing above it writes). The edit lint checks the stripped text, the
  same text `update_message_text` stores. An edit of a missing row falls through to the existing
  404. `caller_identity` is a top-level import in `messages_crud.py`, as in `messages_write.py`.
- **Shortcuts taken**: none.
- **For later tickets**: none.
