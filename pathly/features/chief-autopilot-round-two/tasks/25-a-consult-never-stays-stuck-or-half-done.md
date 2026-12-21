# A consult never stays stuck or half-done

Type: task
Status: open
Blocked by: 24
Test first: yes
Level: 3
Touches: src/pathly_orchestrator/supervisor/consult_run.py, src/pathly_orchestrator/supervisor/consult_deliver.py (new), src/pathly_orchestrator/db/queries/consult_routes.py, tests/runner_supervisor/test_consult_robustness.py (new), src/pathly_orchestrator/CLAUDE.md, tests/INDEX.md, tests/runner_supervisor/INDEX.md

Carried from HANDOFF 01 and HANDOFF 02 (round two cleanup plan, ticket 25; the person said go on
2026-12-21). Six small ways a consult route can end wrong:

1. **An exception after the claim leaves the route `running` forever.** `start_consult` moves the
   route `queued -> running`, then `_run_consult` runs on a daemon thread. Only the spawn and the
   delivery are inside a `try`: an exception from `open_window`, `cw.blamed`, `cw.withhold`,
   `_agent_done` or `parse_summary` kills the thread with the route still `running`, so the question
   waits until the next server start's `end_stale_routes`. Whatever raises, a route the thread
   leaves `running` ends `failed` and the question goes to the person (as `_fail` does).
2. **The answer has no length cap.** The `ANSWER:` text an agent writes is posted whole. Cap it at
   4,000 characters; a longer answer is cut there and ends with a line saying it was cut (a module
   constant, named in the CLAUDE.md paragraph).
3. **"Answered meanwhile" is check-then-post.** `_deliver` SELECTs for an existing answer, then
   moves the route and posts. An answer the person posts between the two gives the question two
   answers. Make the check and the consult's post one step under the database write lock: when an
   answer to the question exists at that moment, the consult's answer is not posted and the route
   ends `answered` with reason `answered while it ran`, as today.
4. **`hand_to_person` is not idempotent.** A second call for a question already handed re-addresses
   the row again and posts a second system status. A question is already handed when its row is
   addressed `human` and its route is not `queued` or `running` (a `to_person` route, or an ended
   one a hand already re-addressed): a call on it changes nothing, posts nothing and returns False.
   The first hand after `_fail` or `withhold` ended the route (`failed`, `withheld`; the row still
   addressed to the role) still hands the question on, as the spec's "a consult that fails ...
   hands the question to the person" and `test_hand_to_person_keeps_an_ended_route_status` in
   `tests/comms_board/test_consult_routes.py` require.
5. **`route_decision` cleans `to_agent` more loosely than round one.** It uses `_one_line` (every
   whitespace run, newlines included), while the round one queries (`task_waits.py`,
   `chief_session_runs.py`) use SQL `lower(trim(...))`, which trims spaces only. So a question to
   `"human\n"` is "a question to the person" for the router but not for the waits, and nobody
   answers it. `route_decision` decides "to the person" (`none`, reason `a question to the person`)
   with exactly the SQL rule: lower-cased and trimmed of spaces only, equal to `human` or `*`.
   Anything else that is not a consult role goes to the person as an unknown role, as today.
6. **`record_route` accepts a `none` decision.** It raises `ValueError` for a decision whose kind
   is not `route` or `person`, before writing anything.

`consult_run.py` is at 400 lines: it must not grow past 400 (the file-size ratchet). Move
`_deliver` (and what it needs) into a new `supervisor/consult_deliver.py` to make room.

Update the consult paragraphs in `src/pathly_orchestrator/CLAUDE.md` (the cap, the failure rule).

## Not in this ticket

- The cost details (the goal cost line counts only billed costs; the parent cost exclusion by
  category).
- Two threads per consult, and a consult queued behind the headless cap outliving the wait.

## Done when

- `python -m pytest tests/runner_supervisor/test_consult_robustness.py -q -p no:cacheprovider`
  passes and covers: with `cw.blamed` patched to raise, a started consult (block=True) ends its
  route `failed` and hands the question to the person; a 5,000-character `ANSWER:` is posted cut to
  the cap with the cut line; a person's answer posted after the consult read its summary but before
  delivery leaves exactly one answer row (the person's) and the route `answered`; a second
  `hand_to_person` on a handed question posts no second status and returns False; a question to
  `"human\n"` and one to `" Human "` get the same decision from `route_decision` as the waits'
  SQL rule gives; `record_route` with a `none` decision raises `ValueError` and inserts nothing.
- The existing consult tests (`tests/runner_supervisor/test_consult_run.py`,
  `test_consult_start_for_real.py`, `test_consult_read_only.py`,
  `tests/comms_board/test_consult_routes.py`, `test_consult_router.py`) still pass,
  `python scripts/check_file_size.py` passes, and `python scripts/gen_test_index.py --check`
  passes.

```check
$ python -m pytest tests/runner_supervisor/test_consult_robustness.py -q -p no:cacheprovider
exit 0
prints passed
$ python -m pytest tests/runner_supervisor tests/comms_board -q -p no:cacheprovider
exit 0
$ python scripts/check_file_size.py
exit 0
$ python scripts/gen_test_index.py --check
exit 0
```

## Reference

- `supervisor/consult_run.py` (`start_consult`, `_run_consult`, `_deliver`, `_fail`, `_move`) and
  `db/queries/consult_routes.py` (`route_decision`, `record_route`, `hand_to_person`, `_one_line`).
- `db/queries/task_waits.py` and `db/queries/chief_session_runs.py` (the SQL `to_agent` rule).
- HANDOFF 01 and HANDOFF 02 in `/mnt/project-files/chief-autopilot-round-two/handoffs.md`.
- Since ticket 24, a consult's `AGENT_DONE` posted through `/runner/event` needs that consult's own
  run token (`tests/comms_board/autopilot_round_two_support.py`'s `consult_says` sends it), and a
  window test's "other run" claim exempts files only when that run has a `run_tokens` row.

## Answer
