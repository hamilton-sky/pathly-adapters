# The planner task lint stores nothing and cannot be dodged

Type: task
Status: open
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
