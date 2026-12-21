# Tell the person when a task stops on a question

Type: task
Status: open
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
