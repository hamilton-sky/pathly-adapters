# Follow-ups: chief-autopilot-round-two

What the run left for later: minor findings of passing reviews, the findings a level 2 ticket passed with after 2 review rounds, and Done when checks this host could not pass. Each is a candidate for a cleanup ticket.

## 22-floor-gate-fails-closed-when-it-cannot-snapshot (left for later)

- 1. minor src/pathly_orchestrator/fsm/gates/floor.py: `_snapshot_failure_text` tells the builder to run plain `git add -A` to see git's error. That stages every untracked file into the repo's real index, and the builder may later commit them. Suggest `git add -A --dry-run`, or wording that does not touch the real index. (single review)
- 2. minor src/pathly_orchestrator/fsm/gates/floor.py: when the cause is outside the agent's control (git missing, a permissions problem), the builder is sent back every time until the flow's retry cap. The text could tell the agent to report the blocker instead of editing code to try to fix it. (single review)

## 23-planner-task-lint-stores-nothing-and-cannot-be-dodged (left for later)

- 1. minor src/pathly_orchestrator/http_server/blueprints/comms/_task_post_lint.py: `edit_refusal` repeats the `identity.kind`/`identity.role` test that `decompose_refusal` makes again. It does save a DB read for callers who are not planners, so it is harmless. Change: none needed, or add a one-line comment saying why it is there. (single review)
- 2. minor src/pathly_orchestrator/http_server/blueprints/comms/_task_post_lint.py: with CRLF text, `Check: none - reason\r\n` puts a trailing `\r` in the reason (it is stripped, so this is fine). A bare `Check: none\r\n` is refused, which is the safe direction. Change: nothing; just noting that CRLF fails closed. (single review)
