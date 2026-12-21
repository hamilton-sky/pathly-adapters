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
