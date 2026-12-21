# Refuse a decompose's task that declares no files

Type: task
Status: open
Blocked by: —
Test first: yes
Level: 3
Builder: backend
Acceptance: python -m pytest -p tests.conftest tower/features/parallel-lanes/acceptance/test_story_7_a_planner_cannot_turn_parallelism_off.py -q -p no:cacheprovider
Touches: src/sky_tower_orchestrator/http_server/blueprints/comms/_task_post_lint.py, src/sky_tower_orchestrator/http_server/blueprints/comms/messages_write.py, src/sky_tower_data/core/skills/fragments/task-dag-post.md, tests/snapshots/, tests/comms_board/test_decompose_files_lint.py (new), tests/comms_board/test_decompose_check_lint.py, tests/comms_board/test_task_lint_cannot_be_dodged.py, tests/comms_board/autopilot_round_two_support.py, tests/INDEX.md, tests/comms_board/INDEX.md

Brief item 4. A planner that posts a task with no `files` makes that task overlap everything, which
serialises a `lane` drain and sends the task to a worktree under `mixed`. Refuse it at the post,
like round two's refusal of a decompose task without a check block.

1. `_task_post_lint.decompose_refusal(identity, msg_type, text, files=None)`: for a planner run
   (the same identity test as today), when `files` is absent, `None` or an empty list (or only blank
   strings), return a 422 body `{"error": "task declares no files", "reason": "a decompose must
   post each task with the files it will write", "task": task_title(text)}`. The check-block
   refusal comes first when both apply. Export the two strings as constants
   (`NO_FILES`, `FILES_REASON`) so tests import them.
2. `messages_write.py`: pass the validated `files` to `decompose_refusal` (search
   `refused = decompose_refusal(`). The file is at 398 lines: the change is one argument.
3. `src/sky_tower_data/core/skills/fragments/task-dag-post.md`: say that every task must declare `files`, that the board refuses a
   planner's task without them (422, nothing stored), and that the server now derives lanes from
   `files` (overlapping tasks wait for or are isolated from each other), so `lane` is only needed to
   keep tasks with disjoint files one at a time. Regenerate the golden snapshots
   (`tests/install_skills`, see `src/sky_tower_data/CLAUDE.md` for the command).

`POST /comms/edit` cannot change `files`, so `edit_refusal` is unchanged.

Existing tests post a planner's task without `files` and expect it stored: round two's
`test_decompose_check_lint.py` and `test_task_lint_cannot_be_dodged.py` (`_post`), and
`autopilot_round_two_support.planner_posts` (the round-two acceptance test's step 7 expects its
second, checked task stored). Give those posts a `files` list; change no assertion about the
check-block refusal. They belong to round two, not to its cleanup tickets 26-29.

## Not in this ticket

- What a `mixed` drain does with a person's or chief's task without `files` (it runs in a
  worktree): ticket 03 Part E.

## Done when

- `python -m pytest tests/comms_board/test_decompose_files_lint.py -q -p no:cacheprovider` passes
  and covers, through the Flask test client with a minted planner run token: a task with `files`
  absent, `null`, `[]` and `[" "]` is 422 with `error` = `NO_FILES` and no row stored; with files
  it is stored; a tokenless post, a chief token and a builder token without `files` are stored as
  before; a task missing both a check block and files gets the check-block refusal.
- `python -m pytest tests/install_skills -q -p no:cacheprovider` passes with the regenerated
  snapshots.
- All existing tests under `tests/comms_board` still pass (`test_task_lint_cannot_be_dodged.py`).

```check
$ python -m pytest tests/comms_board/test_decompose_files_lint.py -q -p no:cacheprovider
exit 0
prints passed
$ python -m pytest tests/install_skills -q -p no:cacheprovider
exit 0
$ python -m pytest tests/comms_board -q -p no:cacheprovider
exit 0
```

## Reference

- spec.md § Story 7, § Interfaces
- `tower/features/chief-autopilot-round-two/tasks/08-refuse-a-decompose-task-without-a-check.md`
  (read-only: the same refusal, its tests and snapshot regeneration)
- `tests/comms_board/test_task_lint_cannot_be_dodged.py`

## Answer
