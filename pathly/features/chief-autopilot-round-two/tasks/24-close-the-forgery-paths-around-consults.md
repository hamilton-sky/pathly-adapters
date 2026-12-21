# Close the forgery paths around consults

Type: task
Status: resolved
Blocked by: 23
Test first: yes
Level: 3
Touches: src/pathly_orchestrator/http_server/blueprints/comms/tasks_claim.py, src/pathly_orchestrator/supervisor/consult_window.py, src/pathly_orchestrator/http_server/blueprints/runner/api_control.py, src/pathly_orchestrator/http_server/consult_guard.py, src/pathly_data/core/skills/fragments/completion-report.md, tests/snapshots/, tests/comms_board/autopilot_round_two_support.py, tests/runner_supervisor/test_consult_read_only.py, tests/http_api/test_consult_forgery_paths.py (new), src/pathly_orchestrator/CLAUDE.md, tests/INDEX.md, tests/http_api/INDEX.md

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
   golden snapshots it changes, and make the test helper `consult_says` in
   `tests/comms_board/autopilot_round_two_support.py` send the spawn payload's `run_token` the same
   way.

The new `_claimed_by_others` rule changes what one existing test sets up:
`tests/runner_supervisor/test_consult_read_only.py`'s during-the-window case claims as
`sched-<task>#1` with no `run_tokens` row, so that claim no longer exempts the file. Mint that
run's token first, as a real loop spawn does (`terminal_identity._mint_spawn_token`), and leave its
assertion unchanged.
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

Work started at `db1b0fba0865888264a9252285af997830c4a0b9`; test-only commit `13d7b0c`.

- **Built**:
  - `src/pathly_orchestrator/supervisor/consult_window.py`: new `minted(conn, run_id)` (a
    `run_tokens` row with that `run_id`, revoked or not); `_claimed_by_others` counts a task only
    when its `claimed_by` is not the consult and `minted` (a made-up id exempts nothing); module
    docstring updated.
  - `src/pathly_orchestrator/http_server/blueprints/comms/tasks_claim.py`: a tokenless claim whose
    body `run_id` starts `consult-` or is `minted` answers 403
    `{"error": "claim as that run, with its own run token"}` before `claim_task` (nothing claimed);
    `"build"` and other made-up ids claim as before.
  - `src/pathly_orchestrator/http_server/blueprints/runner/api_control.py`: `_forges_a_consult`;
    `runner_event` answers 403 `{"error": "an event of a consult run needs that run's own run
    token"}` and writes nothing when `payload.run_id` starts `consult-` and the caller's live
    token (`caller_identity`) does not name that run.
  - `src/pathly_orchestrator/http_server/consult_guard.py`: matches `request.endpoint` against
    `comms_messages.comms_answer` / `comms_messages.comms_post` instead of `request.path`.
  - `src/pathly_data/core/skills/fragments/completion-report.md`: imports `os`, adds
    `X-Pathly-Run-Token: os.environ['PATHLY_RUN_TOKEN']` to the `/runner/event` request only when
    the variable is set (read in Python, never `$PATHLY_RUN_TOKEN` in the double-quoted shell text).
  - Six golden snapshots regenerated (`development__build`, `planning__plan`, `team__build`,
    `team__design`, `team__review`, `team__test`).
  - `tests/comms_board/autopilot_round_two_support.py`: `consult_says` sends the spawn
    payload's `run_token`.
  - `tests/http_api/test_consult_forgery_paths.py` (new, 17 tests); `tests/INDEX.md`,
    `tests/http_api/INDEX.md` regenerated.
  - `src/pathly_orchestrator/CLAUDE.md`: claim route line, the claim note under tasks, the
    `/runner/event` route line, the consult result paragraph (old "takes an AGENT_DONE from anyone"
    replaced), the guard paragraph, the window paragraph and two file-map lines.
  - `tests/runner_supervisor/test_consult_read_only.py` (in Touches since the plan repair
    `1aa57c9`): its during-the-window case mints the `sched-<task>#1` builder's token with
    `mint_run_token` (what `terminal_identity._mint_spawn_token` calls) before the claim; its
    assertion is unchanged.
- **Proof**:
  - `python -m pytest tests/http_api/test_consult_forgery_paths.py -q -p no:cacheprovider`:
    `17 passed`, exit 0. Covers: tokenless claim as `consult-abc` and `consult-0123456789ab` → 403,
    task `pending`, `claimed_by` NULL; tokenless claim naming a minted run (live and revoked) → 403,
    pending; tokenless `"build"` → 200 claimed; `_claimed_by_others` returns `{"minted"}` only (the
    made-up claimer's `made/` left out) and nothing for the consult's own minted claim; tokenless
    consult `AGENT_DONE` and one with another run's token → 403, 0 events; the consult's own token →
    200, 1 event; tokenless event of a non-consult run still written; a consult answer through
    `/v2/comms/answer` and `/v2/comms/post` (the real messages blueprint registered under a prefix
    on a second Flask app with the real `consult_guard`) → 403, no answer row. Before the fix 11 of
    them failed (200 instead of 403, `{'made','minted'}`, missing header).
  - Fragment: `test_the_completion_report_sends_the_run_token_when_it_is_set` extracts the
    `python3 -c` program from `compose_skill("development/build", "claude")`, runs it with
    `urlopen` captured: header `X-Pathly-Run-Token: tok-from-env` with the variable set, no header
    when unset; the program text holds no `$PATHLY_RUN_TOKEN`.
  - `python -m pytest tests/http_api/test_consult_answer_guard.py tests/runner_supervisor
    tests/comms_board tests/install_skills tests/consistency -q -p no:cacheprovider`:
    `2575 passed, 2 skipped in 315.16s`, exit 0 (the 2 skips are existing ones).
  - `python scripts/gen_test_index.py --check`: "All test INDEX.md files up to date.", exit 0.
  - Also run: the other tests that hit the claim or event routes (`tests/dag_goals/
    test_claim_names_its_run.py`, `test_single_role_questions.py`, `test_task_waits_for_answer.py`,
    `tests/http_api/test_token_redact_writes.py`, `tests/storage_paths/
    test_storage_layout_invariant.py`, `tests/telemetry/test_goal_telemetry_key.py`): 50 passed;
    `black --check`, `check_file_size.py` (none grown), mypy on the four source files, `lint-imports`
    (kept), `bandit -ll` exit 0.
- **Decisions**:
  - The "minted" query lives in `consult_window.minted` (supervisor), which the claim route
    imports lazily: `db/queries/run_tokens.py` is not in Touches, and one helper serves both ends.
  - The event rule keys on `payload.run_id` (what `consult_run._agent_done` reads), whatever the
    event type, and uses `caller_identity`, so a revoked token is still `run_token_guard`'s 401.
  - Guard endpoints are named constants (the blueprint name `comms_messages` plus view name); a
    second spelling was proven with the real blueprint under a URL prefix, since the live app's
    url map has no alias (`//`-forms redirect 308 to the canonical path, which the guard catches).
- **Review fixes**:
  - Round 1, footprint check (`tests/runner_supervisor/test_consult_read_only.py` outside
    Touches): the plan was repaired (`1aa57c9`) to add that file to Touches and to say what it
    must change; the build already did exactly that, so no code changed in this round. Re-verified
    at `1aa57c9`: every path in `git diff db1b0fb HEAD --stat -- src tests` is now in Touches;
    `test_consult_forgery_paths.py` 17 passed, exit 0; the second check command 2575 passed,
    2 skipped (existing), exit 0; `gen_test_index.py --check` exit 0. No skip or noqa text added.
- **Shortcuts taken**: a SQL query in a supervisor module rather than `db/queries/run_tokens.py`
  (Touches); moving it there is a one-line import change if the ticket footprint allows later.
  No index on `run_tokens.run_id` was added: the query is one row lookup per in-progress task at
  window close and per tokenless claim; worth an index if `run_tokens` grows very large.
- **For later tickets**: any test or tool that posts a consult's `AGENT_DONE` through
  `/runner/event` must send that consult's run token; a test that claims tokenlessly with an id it
  also minted a token for now gets 403; a window test whose "other run" claim should exempt files
  must mint that run's token. The fragment's fallback (direct DB write on HTTP failure, including
  a 403) remains, as the ticket said.

## Review findings (round 1, footprint check)

the build changed paths outside the ticket's `Touches:` line (src/pathly_orchestrator/http_server/blueprints/comms/tasks_claim.py src/pathly_orchestrator/supervisor/consult_window.py src/pathly_orchestrator/http_server/blueprints/runner/api_control.py src/pathly_orchestrator/http_server/consult_guard.py src/pathly_data/core/skills/fragments/completion-report.md tests/snapshots/ tests/comms_board/autopilot_round_two_support.py tests/http_api/test_consult_forgery_paths.py (new) src/pathly_orchestrator/CLAUDE.md tests/INDEX.md tests/http_api/INDEX.md): tests/runner_supervisor/test_consult_read_only.py. tickets run side by side because their Touches do not overlap, so change only what Touches names. if the ticket cannot be done inside it, say so in the Answer and stop: the plan has to change, not the footprint. one file the ticket truly needs (a test that pins the old behaviour, a generator) may be named in the Answer as `Extra file: <path> - <why>`, when it is the only one
