# Tell the person when a task stops on a question

Type: task
Status: resolved
Blocked by: 25
Test first: yes
Level: 3
Touches: src/pathly_orchestrator/supervisor/task_wait_outcome.py, src/pathly_orchestrator/supervisor/chief_presets.py, src/pathly_orchestrator/http_server/blueprints/comms/messages_crud.py, tests/dag_goals/test_task_stops_tell_the_person.py (new), src/pathly_orchestrator/CLAUDE.md, tests/INDEX.md, tests/dag_goals/INDEX.md

Carried from HANDOFF 06 and HANDOFF 07 (round two cleanup plan, ticket 26; the person said yes
to 26 to 29 on 2026-12-21). Three ways a task can stop on a question with nobody told:

1. **A held loop task posts nothing.** Past `task_waits.wait_ceiling` waits, `park_and_recheck`
   returns `held` and the task stays parked for the person, but `task_wait_outcome.park_if_asked`
   only logs it. The run does not end, so the chief's notices show nothing and the run looks idle.
   When a park returns `held`, post one system escalation to `human` on the task's board and scope
   (`type="escalation"`, stamped with `system_stamp()`, as `consult_window.withhold` does) that
   names the task id, the question ids and the ceiling, and says that answering one of the
   questions starts the task again. One escalation per hold: a park that returns `held` for a task
   that already has an unanswered escalation from this hold posts no second one. A carried park
   (`_take_carried`) that is `held` posts it too. A failure to post is logged and never fails the
   park.
2. **The chief's Operator preset names only `waiting_for_answer`.** Since HANDOFF 07 a single run
   whose questions were answered ends with error `answer_ready` (`run_task_outcome.ANSWER_READY`):
   the task is `pending` and can start again. Add one line to `chief_presets.OPERATOR` saying so.
   `tests/http_api/test_chief_cli.py` asserts the preset stays under 4,000 characters and it is at
   3,997 today, so shorten other wording to make room (keep every command and route it names).
3. **`POST /comms/answer` never stamps the answering run.** `comms_answer` passes only
   `relayed_stamp()`, so an answer posted there with a run token has no `author_run_id`, and a run
   answering its own role question there is not seen as a self-answer by
   `task_waits.asked_questions_by_run` (bounded only by the ceiling). When the answer is not a
   chief's relayed one and the caller holds a run token, pass that run's stamp
   (`**stamp(caller_identity(request))`, from `runner/provenance`); a tokenless answer (the person
   in the UI) stays as it is today, and a chief's relayed answer keeps `chief_relayed`.

Update the loop-wait paragraph in `src/pathly_orchestrator/CLAUDE.md` (the escalation, the stamp).

## Not in this ticket

- A wait ceiling for single runs, and counting only waits on roles (not on the person) toward the
  ceiling.
- `free_tasks_of_failed_spawn` reporting `answer_ready`.

## Done when

- `python -m pytest tests/dag_goals/test_task_stops_tell_the_person.py -q -p no:cacheprovider`
  passes and covers: a loop task parked past the ceiling gets exactly one system escalation to
  `human` naming the task and its question ids, and a second `held` park of the same hold posts no
  second one; a park that is not `held` posts no escalation; a post that raises leaves the park
  `held` and the function's result unchanged; `chief_presets.OPERATOR` names `answer_ready` and is
  under 4,000 characters; an answer posted through `POST /comms/answer` with a run token stores
  that run's role and run id with source `token`, a tokenless answer stores none, and a chief's
  cited answer still stores `chief_relayed`; a loop run answering its own role question through
  `POST /comms/answer` is not counted as answered by `asked_questions_by_run`.
- The existing wait and chief tests (`tests/dag_goals`, `tests/http_api/test_chief_cli.py`,
  `tests/comms_board/test_comms_provenance.py`, `test_read_policy.py`) still pass, and
  `python scripts/check_file_size.py` and `python scripts/gen_test_index.py --check` pass.

```check
$ python -m pytest tests/dag_goals/test_task_stops_tell_the_person.py -q -p no:cacheprovider
exit 0
prints passed
$ python -m pytest tests/dag_goals tests/http_api/test_chief_cli.py tests/comms_board/test_comms_provenance.py tests/comms_board/test_read_policy.py -q -p no:cacheprovider
exit 0
$ python scripts/check_file_size.py
exit 0
$ python scripts/gen_test_index.py --check
exit 0
```

## Reference

- `supervisor/task_wait_outcome.py` (`park_if_asked`, `_take_carried`), `db/queries/task_waits.py`
  (`park_and_recheck`, `wait_ceiling`, `asked_questions_by_run`; 380 lines, not in Touches).
- `supervisor/consult_window.py` `withhold` (a system escalation to the person).
- `supervisor/run_task_outcome.py` (`ANSWER_READY`), `supervisor/chief_presets.py` (OPERATOR, the
  `waiting_for_answer` line).
- `http_server/blueprints/comms/messages_crud.py` (`comms_answer`), `http_server/chief_cite.py`
  (`relayed_stamp`), `runner/provenance.py` (`stamp`), `db/queries/comms_messages.py`
  (`answer_question` takes `author_role`, `author_run_id`, `author_source`).
- HANDOFF 06 and HANDOFF 07 in `/mnt/project-files/chief-autopilot-round-two/handoffs.md`.

## Answer

Work started at `b54077d7729f25ebf71b01223af12127e1cf5301`; test-only commit `db3b4cb`.

**Built**
- `src/pathly_orchestrator/supervisor/task_wait_outcome.py`: `park_if_asked` calls the new
  `_tell_the_person(conn, task_id, question_ids)` when the park (fresh or carried) is `held`. It
  reads the task's `board`, `scope` and `fail_reason`, skips when a pending, live escalation to
  `human` with `reply_to=<task>` already names the same `waiting_for_answer:<ids>`, else
  `post_system(..., type="escalation", to_agent="human", reply_to=task_id)` with text naming the
  task, the question ids, the ceiling (`wait_ceiling`) and that answering one starts the task
  again. Everything is inside one try/except that logs a warning; the park's result is unchanged.
- `src/pathly_orchestrator/http_server/blueprints/comms/messages_crud.py`: `comms_answer` uses
  `relayed_stamp()`, else, when `caller_identity(request).kind == "run"`,
  `stamp(caller_identity(request))`; tokenless passes nothing (stored `none` as before).
- `src/pathly_orchestrator/supervisor/chief_presets.py`: OPERATOR gains
  "- A single run ends with error `answer_ready` once its questions are answered: its task is
  `pending` again." To make room (3,997 -> 3,992 chars): dropped "Start the plan only when the
  user says so." (the sentence before already says to ask first), "stage after stage", "addressed"
  (escalation `to human`), "Pathly starts consult runs to answer" -> "Consult runs answer", and
  merged "Its questions are the pending `question` rows. Answering them" into "Answering its
  pending `question` rows". Every command, route and pinned phrase kept.
- `src/pathly_orchestrator/CLAUDE.md`: loop-wait paragraph (escalation + the answer stamp), the
  `POST /comms/answer` route line and the "Author provenance" paragraph (no longer "any other
  answer is `none`").
- `tests/dag_goals/test_task_stops_tell_the_person.py` (new, 9 tests), `tests/INDEX.md`,
  `tests/dag_goals/INDEX.md` (regenerated).

**Proof**
- `python -m pytest tests/dag_goals/test_task_stops_tell_the_person.py -q -p no:cacheprovider`:
  `9 passed in 1.63s`. At the test-only commit: 5 failed, 4 passed (no escalation, no
  `answer_ready`, answer stored `none`/no run id).
- `python -m pytest tests/dag_goals tests/http_api/test_chief_cli.py tests/comms_board/test_comms_provenance.py tests/comms_board/test_read_policy.py -q -p no:cacheprovider`:
  `443 passed in 63.76s`, exit 0.
- `python scripts/check_file_size.py`: `OK: 1081 source files checked; 16 known over 400 lines,
  none new, none grown.` exit 0. `python scripts/gen_test_index.py --check`: `All test INDEX.md
  files up to date.` exit 0.
- Also run: the operator-text, prose-rule, prompt-text, tier, relayed-answer, comms-answer and
  consult-answer-guard tests (147 passed) and every other test file that posts to
  `/comms/answer` (520 passed); black and mypy clean on the changed files.

**Decisions**
- "One escalation per hold" is keyed by the task (`reply_to`) plus the hold's waiting reason
  (`waiting_for_answer:<ids>` from the task row, quoted in the escalation text) and the
  escalation's `status='pending'` (the "unresolved" test `get_active_escalations` uses;
  `/comms/acknowledge` sets it `active`). A later hold on new questions posts again.
- The ticket's last Done-when clause: `asked_questions_by_run` lists the questions a task waits
  on; one only the asking run answered is left out (it read its own answer). So the test asserts
  the self-answered question is *not listed* (before this ticket, with no stamp, it was listed
  and freed the task at once: a free attempt), and contrasts it with a tokenless answer, which
  is listed. The test-only commit had asserted the opposite list result; it failed earlier, on
  the missing `author_run_id`, and I corrected that assertion in the code commit.
- A role-less run token goes through `stamp()`, which stores `none` and logs, as `/comms/post`.

**Shortcuts taken**: none.

**For later tickets**
- OPERATOR is at 3,992 of 4,000 characters.
- Any run token's `/comms/answer` (not just chiefs) is now attributed; a chief answer without a
  cite (if the gate ever lets one through) would be stamped `chief`/<run>/`token`.

## Review findings (round 1, single review)

Reviewed range b54077d7729f25ebf71b01223af12127e1cf5301..e7b026bb45 (END = HEAD; 681e107 test, e7b026b feat; no later commits left out). I read the ticket from the base blob, which stops at an empty `## Answer`, and the diff without the ticket folder. The Answer never reached me. The ticket hunk's Status goes from open to resolved. The working tree was clean before and after my test run.

SPEC
- test_task_stops_tell_the_person.py passes and covers every listed case: MET (conductor). I re-ran it too: passed, along with test_chief_prose_rules.py, test_chief_cli.py and test_comms_provenance.py (179 passed). By reading the tests I confirmed each named case is covered: one escalation to human naming the task, its question ids and the ceiling; a second held park of the same hold posts none; a carried held park posts it; a park that is not held posts none; a post that raises leaves the task held and the result True; OPERATOR names answer_ready and is under 4000 characters; a token answer stores role, run and `token`; a tokenless answer stores `none`; a chief's cited answer stores `chief_relayed`; a self-answer is left out of asked_questions_by_run.
- The existing dag_goals, chief_cli, comms_provenance and read_policy tests still pass, and check_file_size and gen_test_index --check pass: MET (conductor)
- scope: OK. All files are in Touches, plus the feature's map.md and learnings.md, which take one line per ticket by the feature's convention.
- test first: OK. 681e107 adds the test before the code, and the conductor saw it fail. Without the change the escalation, OPERATOR and token-stamp tests cannot pass.

QUALITY
Inputs probed as a hostile caller: the run token on POST /comms/answer (own run, another run's question, a chief token with and without a cite, no token); the body's question_id and answer; and board rows an agent can write that `_tell_the_person` reads (agent posts to /comms/post with type, to, reply_to and text). The answer stamp comes only from the validated token (`stamp(caller_identity(request))`), never from the body. A chief without a cite is refused by the cite gate first, and a forged run id is impossible. No way through on that route.

1. major src/pathly_orchestrator/supervisor/task_wait_outcome.py (`_tell_the_person` dedupe query): an agent can suppress the system's notice to the person. The "already told" check matches any pending `escalation` with `reply_to=<task>`, `to_agent='human'` and the waiting reason in its text, whoever wrote it. A loop run knows its own task id and question ids. It can POST /comms/post `{"type":"escalation","to":"human","reply_to":"<task>","text":"... waiting_for_answer:<its qids> ..."}` before it ends. When the park is then `held`, no system escalation is posted. The only row the person sees is agent-written text, which can say anything ("nothing to do"), and the agent cannot be made to close it. The ticket asks for dedupe on an escalation "from this hold", which means the server's own. Fix: add `AND author_source='system'` to the query (from_agent can be set by the caller, author_source is stamped by the server). Add a test where an agent-stamped escalation with the same reason does not stop the system one.
2. minor src/pathly_orchestrator/supervisor/task_wait_outcome.py: the dedupe uses a substring match (`instr(text, reason)`). A pending escalation for `waiting_for_answer:a,b` also matches a later hold on `waiting_for_answer:a`, and an id that is a prefix of another would match too. Fix: end the match on a delimiter (for example, put the reason in the text followed by ` (` and match on that), or compare against a stored field.
3. minor tests/comms_board/test_comms_provenance.py (`_UNSTAMPED_ALLOW` comment for answer_question, around line 950): it still says POST /comms/answer passes only `chief_cite.relayed_stamp()`. It now also passes `stamp(caller_identity(request))` for a run token. Update the comment.

LEVEL: 3
REVIEW: FAIL

## Answer (round 2)

Work started at `7125a1a81215f67b082522dfb70ab7d2ad25fb7d`; test-only commit `6069e95`
(2 new tests, both failed there: the agent-written escalation suppressed the system one, 0 == 1;
a later hold on fewer questions was not told again, 1 == 2).

**Built**
- `src/pathly_orchestrator/supervisor/task_wait_outcome.py`: `_tell_the_person`'s "already told"
  query adds `AND author_source='system'` and matches `(waiting_for_answer:<ids>)`, parentheses
  included, as `_held_text` writes it, so the reason must match whole.
- `tests/dag_goals/test_task_stops_tell_the_person.py`: two new tests (an agent's escalation with
  the same `(reason)` text, stamped `token`, does not stop the system one; a later hold on a subset
  of the questions posts a second escalation).
- `tests/comms_board/test_comms_provenance.py`: the `_UNSTAMPED_ALLOW` comment.
- `src/pathly_orchestrator/CLAUDE.md`: the loop-wait paragraph names the system-only, whole-reason
  dedupe. `tests/dag_goals/INDEX.md` regenerated.

Extra file: tests/comms_board/test_comms_provenance.py - review finding 3 asks for its comment to
name the new run-token stamp; the comment only, no assertion changed.

**Proof**
- `python -m pytest tests/dag_goals/test_task_stops_tell_the_person.py -q -p no:cacheprovider`:
  `11 passed`, exit 0.
- `python -m pytest tests/dag_goals tests/http_api/test_chief_cli.py tests/comms_board/test_comms_provenance.py tests/comms_board/test_read_policy.py -q -p no:cacheprovider`:
  `445 passed in 61.24s`, exit 0.
- `python scripts/check_file_size.py`: `OK: 1081 source files checked; 16 known over 400 lines,
  none new, none grown.` exit 0. `python scripts/gen_test_index.py --check`: `All test INDEX.md
  files up to date.` exit 0. black clean on the changed Python files.

**Review fixes**
1. major (agent can suppress the notice): fixed, the dedupe reads only `author_source='system'`
   rows (stamped by `post_system`, never from a request body). Test
   `test_an_agents_escalation_naming_the_hold_does_not_stop_the_system_one`.
2. minor (substring match): fixed, the match is on `(<reason>)`, closed by `)`, so
   `waiting_for_answer:a,b` no longer matches a hold on `waiting_for_answer:a`, nor an id that is a
   prefix of another. Test `test_a_later_hold_on_fewer_questions_is_told_again`.
3. minor (stale comment): fixed in `test_comms_provenance.py`.

**Shortcuts taken**: none.
