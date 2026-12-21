# Close the forgery paths around consults

Type: task
Status: open
Blocked by: 23
Test first: yes
Level: 3
Touches: src/pathly_orchestrator/http_server/blueprints/comms/tasks_claim.py, src/pathly_orchestrator/supervisor/consult_window.py, src/pathly_orchestrator/http_server/blueprints/runner/api_control.py, src/pathly_orchestrator/http_server/consult_guard.py, src/pathly_data/core/skills/fragments/completion-report.md, tests/snapshots/, tests/comms_board/autopilot_round_two_support.py, tests/http_api/test_consult_forgery_paths.py (new), src/pathly_orchestrator/CLAUDE.md, tests/INDEX.md, tests/http_api/INDEX.md

Carried from HANDOFF 02 and HANDOFF 03 (round two cleanup plan, ticket 24; the person said go on
2026-12-21). A consult run is a headless agent whose answer Pathly posts for it, and whose edits
`consult_window` measures. Three paths let it (or anything on the machine) forge around that:

1. **A tokenless claim names any run.** `POST /comms/tasks/claim` (`tasks_claim.py`) takes a
   tokenless caller's body `run_id` as is. A consult can drop its token header and claim a pending
   task that covers the file it edits as `"build"` or as another run's id; at the end of the
   window `_claimed_by_others` (`consult_window.py`) counts that task's files as claimed by another
   run, so the edit is exempt. Fix both ends:
   - `tasks_claim`: a tokenless claim whose body `run_id` starts `consult-`, or names a run that
     Pathly minted a token for (any `run_tokens` row with that `run_id`, revoked or not), answers
     403 `{"error": "claim as that run, with its own run token"}` and claims nothing. A tokenless
     claim with any other id (the interactive build skills send `"build"`) works as today.
   - `_claimed_by_others`: a task counts only when its `claimed_by` names a run Pathly minted a
     token for and is not the consult. A made-up id exempts nothing.
2. **A forged `AGENT_DONE` for a consult is delivered.** `POST /runner/event`
   (`runner/api_control.py`) needs no token. When the consult writes no `AGENT_DONE`,
   `consult_run._agent_done` reads anyone's event that carries the consult's `run_id`. Refuse, with
   403 and nothing written, an event whose `payload.run_id` starts `consult-` unless the caller's
   live run token names that same run. So the honest consult can still report, the
   completion-report fragment (`fragments/completion-report.md`) sends the
   `X-Pathly-Run-Token` header with the value of the `PATHLY_RUN_TOKEN` environment variable on its
   `/runner/event` request when the variable is set (and no header when it is not). Regenerate the
   golden snapshots it changes, and make the test helper `consult_agent` in
   `tests/comms_board/autopilot_round_two_support.py` send the spawn payload's `run_token` the same
   way.
3. **The consult guard matches path strings.** `consult_guard.py` compares `request.path` with
   `/comms/answer` and `/comms/post`. Decide by the routed endpoint instead
   (`request.url_rule` / `request.endpoint`, matched against the endpoints of those two routes), so
   any spelling Flask routes to them is covered.

Update the consult paragraphs in `src/pathly_orchestrator/CLAUDE.md` (the claim rule, the event
rule and the guard).

## Not in this ticket

- The completion-report fragment's local fallback (it writes the event straight to the database
  when the HTTP call fails): a process on the machine can always write the database.
- What a consult may write under `pathly/` (needs a design choice).

## Done when

- `python -m pytest tests/http_api/test_consult_forgery_paths.py -q -p no:cacheprovider` passes and
  covers: a tokenless claim with run id `consult-abc`, and one naming a run that has a `run_tokens`
  row, answer 403 and leave the task `pending`; a tokenless claim as `"build"` still claims;
  `_claimed_by_others` leaves out a task claimed during the window by a made-up id and keeps one
  claimed by a minted run; a tokenless `/runner/event` whose payload `run_id` is `consult-…`, and one
  carrying another run's token, answer 403 and write no event; the same event with the consult's
  own token is written; a consult's answer post through a path Flask routes to `/comms/answer`
  with a different spelling is refused 403.
- The completion-report fragment's `/runner/event` request carries the run token header when
  `PATHLY_RUN_TOKEN` is set (a test reads the composed text).
- The existing consult tests (`tests/http_api/test_consult_answer_guard.py`,
  `tests/runner_supervisor/test_consult_run.py`, `test_consult_start_for_real.py`,
  `test_consult_read_only.py`), the round-two acceptance tests under `tests/comms_board`, the golden
  snapshot tests (`tests/install_skills`) and the fragment token scan
  (`tests/consistency/test_fragments_run_token.py`) still pass, and
  `python scripts/gen_test_index.py --check` passes.

```check
$ python -m pytest tests/http_api/test_consult_forgery_paths.py -q -p no:cacheprovider
exit 0
prints passed
$ python -m pytest tests/http_api/test_consult_answer_guard.py tests/runner_supervisor tests/comms_board tests/install_skills tests/consistency -q -p no:cacheprovider
exit 0
$ python scripts/gen_test_index.py --check
exit 0
```

## Reference

- `tasks_claim.py` (`comms_tasks_claim`), `consult_window.py` (`_claimed_by_others`, `blamed`),
  `runner/api_control.py` (`runner_event`), `supervisor/consult_run.py` (`_agent_done`),
  `http_server/consult_guard.py`, `db/queries/run_tokens.py`, `http_server/run_identity.py`.
- HANDOFF 02 and HANDOFF 03 in `/mnt/project-files/chief-autopilot-round-two/handoffs.md`.

## Answer
