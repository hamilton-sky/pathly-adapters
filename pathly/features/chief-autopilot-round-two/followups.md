# Follow-ups: chief-autopilot-round-two

What the run left for later: minor findings of passing reviews, the findings a level 2 ticket passed with after 2 review rounds, and Done when checks this host could not pass. Each is a candidate for a cleanup ticket.

## 22-floor-gate-fails-closed-when-it-cannot-snapshot (left for later)

- 1. minor src/pathly_orchestrator/fsm/gates/floor.py: `_snapshot_failure_text` tells the builder to run plain `git add -A` to see git's error. That stages every untracked file into the repo's real index, and the builder may later commit them. Suggest `git add -A --dry-run`, or wording that does not touch the real index. (single review)
- 2. minor src/pathly_orchestrator/fsm/gates/floor.py: when the cause is outside the agent's control (git missing, a permissions problem), the builder is sent back every time until the flow's retry cap. The text could tell the agent to report the blocker instead of editing code to try to fix it. (single review)

## 23-planner-task-lint-stores-nothing-and-cannot-be-dodged (left for later)

- 1. minor src/pathly_orchestrator/http_server/blueprints/comms/_task_post_lint.py: `edit_refusal` repeats the `identity.kind`/`identity.role` test that `decompose_refusal` makes again. It does save a DB read for callers who are not planners, so it is harmless. Change: none needed, or add a one-line comment saying why it is there. (single review)
- 2. minor src/pathly_orchestrator/http_server/blueprints/comms/_task_post_lint.py: with CRLF text, `Check: none - reason\r\n` puts a trailing `\r` in the reason (it is stripped, so this is fine). A bare `Check: none\r\n` is refused, which is the safe direction. Change: nothing; just noting that CRLF fails closed. (single review)

## 24-close-the-forgery-paths-around-consults (left for later)

- 1. minor src/pathly_orchestrator/http_server/blueprints/comms/tasks_claim.py (POST /comms/tasks/run, unchanged): a consult, with or without a token, can call /comms/tasks/run on a pending task posted before the window that covers a file it edits. This starts a real builder whose run id gets minted, so _claimed_by_others exempts the consult's edit. It forges no claim: a real Pathly run is started, it is visible and it costs money. The issue predates this ticket and lies outside its Touches. Write a follow-up: refuse /comms/tasks/run for a consult- token, or have the window ignore runs started by the consult. (single review)
- 2. minor src/pathly_data/core/skills/fragments/completion-report.md: urlopen raises HTTPError on the new 403, and the bare `except Exception: pass` treats that the same as an unreachable server. The fragment then falls through to the direct-DB fallback, so a refused event is written anyway. The fallback itself is ruled out of this ticket, but the 403 is new. Fall back only on URLError/connection errors, never on an HTTP 4xx answer (follow-up). (single review)
- 3. minor src/pathly_orchestrator/supervisor/consult_window.py: `minted()` is a pure run_tokens query that the HTTP claim route imports from supervisor. It belongs in db/queries/run_tokens.py next to mint/revoke (SOLID #5/#1); move it when that file is next touched. (single review)
- 4. minor tests/http_api/test_consult_forgery_paths.py: CLAIM_REFUSAL repeats the route's string literally. Import tasks_claim.CLAIM_REFUSAL so the two cannot drift. (single review)

## 25-a-consult-never-stays-stuck-or-half-done (left for later)

- 1. minor src/pathly_orchestrator/supervisor/consult_deliver.py: capped() cuts the text before post_message redacts run tokens. A run token that straddles character 4000 is cut to a prefix that redact_run_tokens no longer matches, so part of the token is posted. This is only defence in depth, since an agent can evade exact-match redaction anyway. Fix: redact before cutting, or cut so that no known token is split. (single review)
- 2. minor src/pathly_orchestrator/supervisor/consult_run.py (_run_consult): if _fail itself raises after its _move set the route to failed (for example, hand_to_person hits a DB error), the wrapper's second _fail does a compare-and-set from running, which fails. It returns "failed" without handing the question on, so the question stays addressed to the role and end_stale_routes does not cover failed routes. The same happens after withhold has set the route to withheld. Fix: in the wrapper, when the route is already ended and the row is not addressed to human, call hand_to_person anyway (hand_to_person is now idempotent). (single review)
- 3. minor src/pathly_orchestrator/supervisor/consult_deliver.py: the DECISION line is posted without a length cap (it is one line but unbounded). The ticket caps only the answer. Consider passing the decision through capped() as well. (single review)
- 4. minor src/pathly_orchestrator/supervisor/consult_deliver.py: there is a mutual function-local import between consult_deliver and consult_run (deliver imports _fail, _move and _status). It works, but those three helpers would sit more cleanly in a small shared module. (single review)

## 26-tell-the-person-when-a-task-stops-on-a-question (left for later)

- 1. minor src/pathly_orchestrator/http_server/blueprints/comms/messages_crud.py (/comms/edit, existing behaviour, not this diff): any run token can rewrite the text of the new system escalation. The row is restamped with the editor's `token` stamp, so provenance shows who wrote it and the next held park posts a fresh system escalation. The person can still be shown misleading text in the meantime. Consider refusing a run's edit of a `system`-stamped row (in a later ticket; out of this one's Touches). (single review)
- 2. minor src/pathly_orchestrator/supervisor/chief_presets.py: to make room, "Start the plan only when the user says so." was dropped. "so ask the user first" remains, but asking is weaker than waiting for a yes, and the ticket asked to shorten wording, not to drop instructions. OPERATOR is now 3992 of 4000 characters, so the next line added will need the same squeeze. Consider restoring the consent clause in shorter words (for example "ask the user first and wait for a yes"). (single review)
- 3. minor src/pathly_orchestrator/supervisor/task_wait_outcome.py: a hold's escalation is never closed when an answer frees the task. A later hold on other question ids adds a new pending escalation beside the stale one, so the person's list can grow with escalations that are already settled. The ticket does not ask for this. Note it for follow-ups. (single review)
