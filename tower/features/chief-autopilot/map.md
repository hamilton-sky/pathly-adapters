# Map: chief-autopilot

## Destination

Round one (this folder's tickets) makes an Operator chief on claude safe to leave open: it runs in
`dontAsk` mode and cannot read outside its project, an unknown run token is refused instead of
passing as anonymous, no stored text carries a raw run token, a chief-started flow runs headless,
every task claim names its real run, a run cannot report success over an unfinished task, an
agent's question parks its task (single and loop) until answered and the answer reaches the next
attempt, and Studio's Chief button shows when a chief's run has ended. Rounds two to four (outlined below) build on it to the
autopilot: agents answer agents, tasks run in parallel worktrees, and the server carries a granted
goal or feature to done.

**The bar.** `python -m pytest tests/comms_board/test_autopilot_round_one_acceptance.py -q -p
no:cacheprovider` passes (ticket 09 writes it and runs it), and `python -m pytest tests/ -q -p
no:cacheprovider` passes in full.

## How to work this

- Plans live in `tower/features/` (root `CLAUDE.md`, "Feature plans"), so run the scripts with
  `FLOW_DIR=tower/features FLOW_TICKETS=tasks`.
- See what is ready: `python3 scripts/flow-status.py chief-autopilot`. Take the lowest numbered
  READY ticket.
- Claim: set `Status: claimed` in the ticket and save before starting.
- Resolve: write the result under `## Answer`, set `Status: resolved`, then add one line to
  Decisions so far below.
- See the graph: `python3 scripts/flow-status.py chief-autopilot --mermaid`.
- Commands live in `commands.md` (frozen). Lessons live in `learnings.md` (append only).
- Status lives only in the ticket files. This map never repeats it.
- Design is in `spec.md`. The spike this round answers is
  `tower/features/chief-agent/spike19-part-b-report.md` ("Proposed tickets" there are numbered
  S1 to S16 below).
- Hard rules from `CLAUDE.md`: 400-line ratchet (`scripts/check_file_size.py`), layer rule
  `db -> runner -> supervisor -> http_server` with lazy imports inside routes, new endpoints in a
  matching or new blueprint domain, living docs in the same change, unique test basenames and
  `python scripts/gen_test_index.py` after adding tests. CI runs `bandit -r src/ -ll -x
  src/sky_tower_data/`: keep SQL one literal, never `# nosec`. The full suite runs on Python 3.11,
  3.12 and 3.13.

## Round one tickets and the spike

| Ticket | Spike / review |
|---|---|
| 01 dontAsk permission mode | S1 |
| 02 hook secret out of the chief's reach | S2, review M2, M3 |
| 03 redact run tokens at the DB writes | S3, review M4, M5, M6 |
| 04 headless chief flows, `kind: flow` in `GET /runs` | S11, S12, review M7 |
| 05 no success over an unfinished task (single) | S6, review M11 |
| 06 park a task on its question, unblock on any answer | S5, review M8, M9, M10, B3 |
| 07 Operator text fixes | S8, S9, S10 |
| 08 record chief runs, `GET /chief/notices` | S13 (part 1) |
| 09 acceptance | |
| 10 refuse unknown run tokens | review M1 |
| 11 `claimed_by` from the caller's run token | review B1 |
| 12 park and resume loop tasks in the scheduler | review B2 |
| 13 Chief button badge and the codex note | S13 (part 1), review m3, m4 |
| 14 loop goals drain from the goal's own board | found by 09 |

## Round two: agents answer agents (outline, own folder later)

From feature-flow 0.13.0 (`## Ask: <role>`, `REVIEW: ASK <role>`, `ANSWER: USER`). Sky Tower's
`consult` fragment already tells agents to post a `question` with `"to": "<role>"`, but nothing
answers it.

- A question router (supervisor): a board `question` whose `to` is `architect`, `designer`, `po`,
  `planner`, `tester` or `reviewer` starts a one-shot headless agent of that role, read-only
  (`scope_gate`-style footprint: no files outside `feedback/` and board posts), with the question,
  the asking task and the board context. It answers with `type: answer`, `reply_to` the question.
- `ANSWER: USER`: the role agent may hand the question on to the person instead; it then becomes
  a `to: human` question and parks the task (round one's ticket 06).
- Caps: at most three routed questions per task and a per-goal cost line for consults; past the
  cap the question goes to the person.
- Decisions: an architect answer may post a non-binding `decision` row (the approach chosen and
  why); only the person or the chief makes a decision binding.
- Plan lint (feature-flow 0.8.0): a decompose that posts a task with no check block and no
  `Check: none` is refused back to the planner.
- Leftovers from the spike: S4 (trust dialog on first open), S7 (stamp chief-relayed answers),
  S15 and S16 (measurements).
- The hook secret out of every same-user process's reach (headless agents run with
  `--dangerously-skip-permissions` and can read `~/.sky-tower/chief/`, `blueprints/chief/human.py`
  says so; a codex chief's read-only sandbox reads the whole file system): the server keeps the
  secret it generated (`chief_session._write_session_folder`) and hands it to the hook in a way
  agents cannot read. Then a codex chief can be called safe to leave alone.

## Round three: parallel lanes in worktrees (outline)

From feature-flow 0.10.0. Sky Tower has the scheduler half: `supervisor/fan_out.py` drains a goal's
frontier through `AuditedLaneIsolation` (`supervisor/lane_partition.py`), which runs lanes in
parallel only when the tasks' declared `files` are disjoint, all in one working tree.
`WorktreeIsolation` in `supervisor/isolation.py` is a stub.

- Two kinds of lane, picked per task by the server (the person's decision, 2026-10-26):
  - **Shared tree:** tasks whose declared `files` are disjoint (for example backend under
    `src/` and frontend under `studio/`) build at the same time in the one working tree. This is
    today's `AuditedLaneIsolation`, which already runs lanes in parallel when the partition audits
    safe; round three makes it the default for disjoint tasks and enforces the footprint.
  - **Own worktree:** a task whose files overlap a running task's, or that declares none, or that
    the plan marks `isolation: worktree`, gets a git worktree under `.sky-tower/lanes/<goal>/<task>`
    on branch `tower/<goal>/<task>` from the goal's integration head, instead of waiting. The
    agent's cwd is the worktree; the DB and server stay shared (spec Decisions).
  - Several builders at once is the point: disjoint tasks never wait, overlapping ones run apart
    and meet at the merge.
- Footprint enforced: a task's diff outside its declared `files` is sent back (per-task
  `scope_gate`), with or without lanes.
- Fan-in (own-worktree tasks): the supervisor merges a passed task with `git merge --no-ff` in an integration
  worktree, one at a time, runs `command_gate` (`verify.build`, then `verify.test` on the last),
  and only then advances the goal's branch. No agent resolves a conflict: a conflict or a red merge
  gate rebuilds the task once from the new head; a second one parks the goal for the person.
- Across goals: two goals whose task files are disjoint run at the same time (replaces the
  `file_claims` serialisation in `goal_executor` once worktrees hold).
- Several single agents at once falls out of this: the chief starts several goals or tasks, and
  the server runs them in parallel where their files allow.
- Cleanup: worktrees and branches removed on done, abort and server start.

## Round four: the autopilot (outline)

- The grant is set in Studio, not typed (the person's decision, 2026-10-26): the chief launcher
  (`ChiefButton` → `ChiefLauncher`, beside engine and style) gets an **Autopilot** switch and
  budget fields (dollars, runs, hours), with defaults from settings. When the switch is on, the
  launcher asks which goal (or which feature's goals) it covers. Studio sends the grant through a
  route a chief token cannot call (like `POST /chief/notices/read`), so the grant is the person's
  click, recorded with who and when; the chief only reads it (`GET /chief/session` shows it) and
  can never raise it. A grant can be stopped or changed from the same menu while it runs.
  Prerequisite (review M12): "a route a chief token cannot call" is still open to every tokenless
  loopback caller, headless builders included (they can read the server secret). The grant route
  needs a credential only Studio holds, for example a per-launch secret kept in Electron main and
  never written to disk. Round one's ticket 10 closes the unknown-token pass-through it also
  relies on.
- The driver is the server, not the chief (spec Decisions): decompose (planner or consultation
  flow) if the goal has no tasks, run with the `team` executor in lanes, retry a failed task within
  the budget, route questions (round two), and move to the next goal.
- Hard stops: the run, cost or time budget; a proof gate that fails after its rework cap; an
  escalation or question to the person; the person typing "stop". It reports and waits.
- Notices into the chief's tab, marked by the server as relayed so they are never citable (spike
  "Plan discussed" part 2), so the chief can tell the person what happened.
- The run record (feature-flow 0.15.0): per goal, the runs, reviews, rework, every catch by the
  gate that made it, where it needed the person, minutes, tokens and cost; a verdict form where
  the person marks each catch real or false. This is the "verified completion rate".
- Time budget (feature-flow 0.14.0): over budget, stop and offer a re-plan only the person can
  approve.
- Chief engine billing (the chief's own tokens), still open from chief-agent round two.

## Later, not planned here

Per-task review levels and the fast path (feature-flow 0.9.0, 0.11.0), the quick gate (0.7.0),
scouts (0.12.0), plugin packaging, profiles and Spec Kit import (0.16.0 to 0.18.0). See
`/mnt/project-files/feature-flow-assessment/chief-operator-and-feature-flow-gaps.md`.

## Decisions so far

Outside facts the tickets rely on, from the Claude Code docs as read on 2026-10-26 (the person's
claude is 2.1.310; the docs name no version for most of these, so each is re-measured, see Open
questions):

- `dontAsk` "auto-denies every tool call that would otherwise prompt you"; allow rules still run
  matching calls. docs: https://code.claude.com/docs/en/permission-modes
- Claude's built-in read-only commands (`ls`, `cat`, `grep`, `find`, read-only `git`, ...) "run
  without a permission prompt in every mode"; reads outside the working directories need approval
  (so `dontAsk` denies them), and `permissions.blockReadsOutsideWorkingDirectories` exists for
  those paths. docs: https://code.claude.com/docs/en/permissions (Read-only commands)
- Deny rules win over allow rules, from any scope. docs: same page (Manage permissions,
  Settings precedence)
- `Read` deny rules apply to Grep and Glob (to the directory they search), to file commands in
  Bash such as `cat`, and to `< file` input redirects; not to a program that opens files itself.
  docs: same page (Read and Edit, Redirections)
- An allow rule does not match past a leading assignment of a variable outside a known-safe set,
  so `SKY_TOWER_RUN_TOKEN=x tower api ...` is not matched by `Bash(tower *)`; a deny rule matches
  past any assignment. docs: same page (Compound commands)
- Deny and ask rules apply to every subcommand, including command substitutions; a compound
  command needs every part allowed. docs: same page (Compound commands)
- auto mode is claude's built-in starting mode for interactive sessions from v2.1.283; the
  `--permission-mode` flag comes first in the order that picks the mode. docs:
  https://code.claude.com/docs/en/permission-modes (Startup behavior)
- 01 — the claude chief argv carries `--permission-mode dontAsk` (`CLAUDE_PERMISSION_MODE` in `runner/chief_argv.py`), right after `--tools`, before `--settings`; codex unchanged.
- 03 — run tokens are redacted at the DB writes by `db/secret_scan.py` (43-char window hashes looked up in `run_tokens`, plus `SKY_TOWER_RUN_TOKEN=`/`:` values, never `$SKY_TOWER_RUN_TOKEN`), replaced by `[run token]`; `insert_artifact` moved to `comms_artifact_rows.py`; `contains_secret_hash` is ready for 02.
- 03 — (round 2) `fail_task` moved to `comms_task_fail.py` and redacts `fail_reason` for every route (re-exported from `comms_tasks` via `__all__`); `update_artifact_summary` redacts; `post_message` redacts before taking the write lock.
- 10 — `http_server/run_token_guard.py` (before `chief_gate`) answers 401 `unknown run token` to a non-empty `X-Tower-Run-Token` that is unknown or revoked; a revoked chief token keeps `chief session closed`; no header or an empty one stays anonymous.
- 02 — the chief's settings deny `Read`/`Grep`/`Glob` on `~/.sky-tower/**` and set `permissions.blockReadsOutsideWorkingDirectories`; `http_server/chief_secret_text.py` makes the gate answer 400 to a non-GET chief body whose string values (any depth, every reading) hold the session's hook secret, after the per-body 403 checks and before cite and budget.
- 04 — `POST /runs` kind=flow passes `interactive=False` for a chief token or a body `"interactive": false` (non-boolean 400, `interactive` is `not_for_chief`); `FLOW_NAMES` is read from the packaged flow files' `flow:` keys minus `goal-loop`.
- 11 — `/comms/tasks/claim` and `/run` live in `blueprints/comms/tasks_claim.py`; a live run token's run id is `claimed_by` (body `run_id` only when tokenless); `/run` mints a uuid4, claims, then `start_board_run(run_id=…)` (new optional kwarg).
- 05 — at the end of a board/single run `supervisor/run_task_outcome.settle_run_tasks` frees tasks still `in_progress` with `claimed_by` = the run (pending, `task_unfinished`; failed + escalation at `goal.task_max_attempts`), fails the run (synthetic AGENT_DONE `failed`, or a `RUN_OUTCOME` event beside the agent's own; run_history `error`); `GET /runs/<id>` has `run.outcome`/`run.error`.
- 06 — a single run's open question to `human`/`*` parks its `in_progress` task (`blocked`, `fail_reason='waiting_for_answer:<ids>'`, `waits+1`; run error `waiting_for_answer`); `post_message` frees it on any answer (`db/queries/task_waits.py`); limits compare `attempts - waits`; `GET /comms/tasks` rows carry `answered_questions`.
- 07 — the Operator text shows the goal/task post bodies, which runs take `max_cost_usd` (flow start, retry), the no-workaround rule, `team`/`team-build` headless and waiting tasks; the `from` 403 says `send "from": "chief"`; `tower help` names the post types by action.
- 08 — a chief token's 2xx start with `ok` + `run_id` records `chief_session_runs` (hook `http_server/chief_run_record.py`, registered after `refund_run_slot`); `GET /chief/notices` lists ended (`done`/`error`/`aborted`) unread runs via `get_run_detail` + open human questions on the run's board; `POST /chief/notices/read` refuses any run token.
- 12 — the scheduler's completion handler parks a loop task whose `sched-<task>#N` spawn left an open human question (`supervisor/task_wait_outcome.park_if_asked`, no attempt counted, `task_waiting` event, result key `waiting`); `fan_out` records the parked tasks on the run and `orchestrator_stage` ends the goal-loop run `error`/`waiting_for_answer` before `complete_stage`; the next claim's prompt has `## Answers to your questions`.

## Open questions

- Re-measure on the person's machine after ticket 01 (spike question 1): the tab shows "don't ask
  on"; `python3 -c 1` and `SKY_TOWER_RUN_TOKEN=x tower api GET /health` are denied; `cat
  ~/.sky-tower/chief/<id>/hook_secret` and `Grep` on `~/.sky-tower/` are denied; `ps e`, `ps auxe` and
  `printenv` (which could show another process's live token) are denied or show nothing of the
  kind; `ls` in the project still runs. Ticket 09 cannot run a real claude.
- What a claude that does not know `dontAsk` does with the flag (exit or ignore): not in the docs.
- Round four's grant wording, default budgets and the Studio-only credential are the person's call
  when round four is planned.
- 08 (round 2) — `parked` is a notice too: `run_history` is final on park and a resume starts a new run id; a notice reads the run through `chief_session_runs.run_notice` (the `run_history_read` kind/cost/outcome helpers), not the full `get_run_detail`; question counts are by board scope, which has no project column.
- 13 — `ChiefButton/hooks/useChiefNotices` polls `GET /chief/notices` (mount, 15 s while focused, on focus); badge `topbar-chief-badge` = unread count; opening lists them (`ChiefNotices`) and calls `markChiefNoticesRead` with the listed ids; the launcher's footer note warns when `codex` is picked.
- 14 — a goal-loop drain reads the board from the goal's own row (`fan_out._goal_board` via `get_goal_board_scope`), "feature" with no goal or no board; project-board loop goals drain.
- 09 — round one proven end to end in `tests/comms_board/test_autopilot_round_one_acceptance.py` (fake spawn host + fake agents, server in process); a parked goal-loop run has no RUN_OUTCOME, so the test reads `/runner/status` for `waiting_for_answer`.
