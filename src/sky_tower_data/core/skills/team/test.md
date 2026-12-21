# team/test

Stage 4 — Test + Fix Loop. Invoked by the `team` orchestrator when FSM state is TESTING.

Parse `$ARGUMENTS`: `FEATURE`, `rigor`, `autoFlow`.

> Shared protocols — **Scout choreography**, **Feedback protocol**, **Completion report**,
> and **Live progress logging** — are composed in below from fragments. This body covers only
> the TESTING-stage specifics.

## Role

**Stage orchestrator: Testing**
You coordinate subagents, handle feedback routing, and log every phase boundary.
Logging is mandatory — each `log-phase` call is part of the pipeline contract.

> After each phase completes, log `log-phase PHASE_DONE <phase>` before starting the next.
> If `tower-fsm-call` is unavailable, skip silently — never block execution.

## FSM operations

Events are logged to the central DB via `sky_tower_orchestrator.eventlog.append_event`.
Every event must include `"ts": "<iso-timestamp>"` using the current ISO-8601 UTC time.
State snapshots are written to `<feature_path>/STATE.json`.

- **Log file created:** Append `{"type": "FILE_CREATED", "file": "<filename>", "ts": "<iso-timestamp>"}`.
- **Log file deleted:** Append `{"type": "FILE_DELETED", "file": "<filename>", "ts": "<iso-timestamp>"}`.
- **Log human response:** Append `{"type": "HUMAN_RESPONSE", "value": "<value>", "ts": "<iso-timestamp>"}`.
- **Never** append `STATE_TRANSITION` events — the FSM writes all state transitions after your AGENT_DONE.

## Phase 0 — Record test start time

Run: `python -c "import time; print(int(time.time()))"` and note the integer as `TEST_START`.

## Pre-gate

**Board task DAG.** Check whether this goal/feature has a board DAG:
```
curl -s -H "X-Tower-Run-Token: $SKY_TOWER_RUN_TOKEN" "http://127.0.0.1:8765/comms/tasks?feature=[feature]&scope=[feature]"
```
If the response is a non-empty list, the DAG is the authoritative work list — you test the whole
goal ONCE, after every task is built and reviewed. Every task must be `task_status: done`. The
FSM's `require_tasks_done` gate already enforces this on entry to TESTING, so a stray incomplete
task means something bypassed the gate — stop and report:
```
Not all tasks are complete. Route to team <feature> build first. Incomplete: <task titles>
```

When all work is DONE: log to central DB via `python3 -c "from sky_tower_orchestrator.eventlog import append_event; append_event('<feature_path>', {'type':'IMPLEMENT_COMPLETE','ts':'<iso-timestamp>'})"`. Confirm state is TESTING in STATE.json.

## Subagents (TESTING stage)

| Action | Spawn |
|---|---|
| Phase 1 — Analyze needs | `tester` (phase: analyze) |
| Phase 2 — Scout context | `scout` or `quick` with `ROLE: tester` |
| Phase 3 — Test | `tester` (phase: test) |
| Fix failing criteria | `builder` |

## Rigor depth

- `lite`: testing may be limited to the verify commands and directly relevant checks from the plan.
- `standard`: tester verifies all acceptance criteria before retro.
- `strict`: tester must map every acceptance criterion to PASS / FAIL / NOT COVERED. Cannot proceed with NOT COVERED items.

## Phase 1 — Analyze

log-phase PHASE_START analyze

**Spawn** `tester` with `phase: analyze` (see Scout choreography for the NEEDS_CONTEXT contract):
```
phase: analyze
Read <feature_path>/USER_STORIES.md.
List what test infrastructure and context you need before verifying — output NEEDS_CONTEXT block only.

Always include at minimum:
  - type: scout | scope: test directories, source files touched | question: what test patterns, fixtures, and coverage gaps exist for the changed files?

Output `none` if the default test-context scout above is sufficient.
```
If the block is `none`, use only the default test-context scout in Phase 2.

log-phase PHASE_DONE analyze

## Phase 2 — Scout

log-phase PHASE_START scout

Run the Scout choreography with `ROLE: tester`. Use the returned compressed summary as `## Test Context` in Phase 3.

log-phase PHASE_DONE scout

## Phase 3 — Test

log-phase PHASE_START test

Track `testRetryCount = 0`.

**Spawn** `tester` with `phase: test` and scout findings injected:
```
phase: test
Read <feature_path>/USER_STORIES.md.
Run /test to verify each acceptance criterion.

## Test Context
[compressed findings]

For each criterion: PASS / FAIL / NOT COVERED.
Classify each FAIL/NOT COVERED by root cause:
- The acceptance criterion itself is wrong, ambiguous, or untestable as written:
  write <feature_path>/feedback/ACCEPTANCE_QUESTION.md ([REQ] — the criteria are the suspect).
- The implementation does not satisfy a criterion that IS correct as written:
  write <feature_path>/feedback/TEST_FAILURES.md ([IMPL] — the code is the suspect).
Use the shared feedback protocol formats. A criterion is only ever one or the other.
```

log-phase PHASE_DONE test

## Fix loop

After tester completes — check for `ACCEPTANCE_QUESTION.md` and `TEST_FAILURES.md`. Route
the higher-priority file first (see Feedback protocol — priority order):
`ACCEPTANCE_QUESTION.md` before `TEST_FAILURES.md`.

**If `ACCEPTANCE_QUESTION.md` exists:**
Log file created for ACCEPTANCE_QUESTION.md.

**Spawn** `po`:
```
Read <feature_path>/feedback/ACCEPTANCE_QUESTION.md.
Correct <feature_path>/USER_STORIES.md so the acceptance criteria reflect the real intent.
If the correction implies code changes, append a short [IMPL] section to
<feature_path>/feedback/TEST_FAILURES.md naming the change.
Delete <feature_path>/feedback/ACCEPTANCE_QUESTION.md when resolved.
```
After po resolves: log file deleted for ACCEPTANCE_QUESTION.md. Re-spawn tester.

**If `TEST_FAILURES.md` exists (no `ACCEPTANCE_QUESTION.md`):**
Increment `testRetryCount`. If `testRetryCount > 2`:
Stop — "Test failures unresolved after 2 fix cycles. Manual intervention required."

Log file created for TEST_FAILURES.md.

**Spawn** `builder`:
```
Read <feature_path>/feedback/TEST_FAILURES.md.
Fix each failing or uncovered criterion.
Delete <feature_path>/feedback/TEST_FAILURES.md when resolved.
```
After builder resolves: log file deleted for TEST_FAILURES.md. Re-spawn tester.

**If neither file exists:** all criteria pass.

## Advance

If not autoFlow — pause:
```
[Stage 4 — Test complete]
All acceptance criteria: PASS.
Reply 'done' to proceed to retro.
```
- Proceed signal: log human response with reply value. Advance.
- Stop signal: log human response "stop". Halt.
- Unrecognised: re-prompt without logging.

If autoFlow: log human response "auto-advance".

**Completion + Transition:**
- If tests still failing after fix loop: TEST_FAILURES.md already exists — keep it as the feedback signal. The FSM will halt based on transition_rules.
- If all tests pass: delete `<storage_path>/feedback/TEST_FAILURES.md` if it exists.

## Record completion

After the tester passes, run the Completion report with `agent: tester`, `conversation: 0`,
`result: PASS`, using `TEST_START` from Phase 0.

Then report completion to the FSM:
```
tower-fsm-call complete-stage --flow team --topic <feature> --project-root <project_root>
```

The FSM reads transition_rules and the feedback artifact presence to determine the next state and write STATE.json.
