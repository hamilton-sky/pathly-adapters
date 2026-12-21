# Follow-ups: chief-autopilot-round-two

What the run left for later: minor findings of passing reviews, the findings a level 2 ticket passed with after 2 review rounds, and Done when checks this host could not pass. Each is a candidate for a cleanup ticket.

## 22-floor-gate-fails-closed-when-it-cannot-snapshot (left for later)

- 1. minor src/pathly_orchestrator/fsm/gates/floor.py: `_snapshot_failure_text` tells the builder to run plain `git add -A` to see git's error. That stages every untracked file into the repo's real index, and the builder may later commit them. Suggest `git add -A --dry-run`, or wording that does not touch the real index. (single review)
- 2. minor src/pathly_orchestrator/fsm/gates/floor.py: when the cause is outside the agent's control (git missing, a permissions problem), the builder is sent back every time until the flow's retry cap. The text could tell the agent to report the blocker instead of editing code to try to fix it. (single review)
