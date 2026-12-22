# Refuse a decompose's task that declares no files

Type: task
Status: resolved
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

**Built**
- `src/sky_tower_orchestrator/http_server/blueprints/comms/_task_post_lint.py`: `NO_FILES`, `FILES_REASON`; `decompose_refusal(identity, msg_type, text, files=<not judged>)` refuses a planner run's task whose `files` is absent/`None`/`[]`/only blank strings, after the check-block refusal; `_declares_files`; docstring.
- `src/sky_tower_orchestrator/http_server/blueprints/comms/messages_write.py`: passes the validated `files` (one argument; file stays at 400 lines).
- `src/sky_tower_data/core/skills/fragments/task-dag-post.md`: `files` is required (422, nothing stored, `task declares no files`); the server derives lanes from `files`; `lane` only keeps disjoint tasks one at a time. Removed "Omitting both is allowed and safe".
- Tests: new `tests/comms_board/test_decompose_files_lint.py` (11 tests); a `files` list added to the planner posts in `test_decompose_check_lint.py` (`_post` and the ref-warning test's own post), `test_task_lint_cannot_be_dodged.py` (`_post`) and `autopilot_round_two_support.planner_posts`; no assertion changed. `tests/INDEX.md`, `tests/comms_board/INDEX.md` regenerated.
- Commits: `e35a3f8` test-only (fails at collection: `ImportError: cannot import name 'FILES_REASON'`), then the code commit.

**Proof**
- `python -m pytest tests/comms_board/test_decompose_files_lint.py -q -p no:cacheprovider`: `11 passed` (absent/null/[]/[" "] -> 422 with `NO_FILES` and no row; with files stored; tokenless, chief, builder stored; neither -> check-block refusal; function-level cases).
- `python -m pytest tests/install_skills -q -p no:cacheprovider`: `419 passed, 2 skipped`. No golden snapshot contains this fragment (it is included only with `goal_id`; grep of `tests/snapshots` finds none of its text), so regeneration changes no file.
- `python -m pytest tests/comms_board -q -p no:cacheprovider`: `1605 passed` (includes `test_task_lint_cannot_be_dodged.py` and `test_autopilot_round_two_acceptance.py`).
- Also: story 7 acceptance `7 passed`; `tests/consistency` `95 passed`; `check_file_size.py` OK, `gen_test_index.py --check` OK, `black --check` clean, mypy clean on the lint module.

**Decisions**
- `files` defaults to a private sentinel (not judged) instead of the ticket's literal `files=None`, so `edit_refusal` stays byte-for-byte unchanged and still lints only the check block (an edit cannot change `files`); with `None` as "refuse", every planner edit of a task would be refused. The route always passes `files`, where `None` means none declared.
- A non-list or non-string entry is already a 400 from the route's validation; the lint treats anything but a list with a non-blank string as "no files".

**Shortcuts taken**: none.

**For later tickets**
- Ticket 17 (docs): `src/sky_tower_orchestrator/CLAUDE.md` still says "same files ⇒ same lane" / "Omitting both is allowed and safe" for `lane`/`files` and its `POST /comms/post` line does not mention this 422; it is outside this ticket's `Touches:`.
- Any new test that posts a planner run's task through `/comms/post` must give it `files`.

**Review fixes (round 1)**
- Major 1 (wildcard): `_declares_files` now normalises the list with `file_claims._norm` (lazy import of `supervisor.file_claims`, http_server -> supervisor is allowed) and refuses when the result holds `file_claims.WILDCARD`; that one test covers absent/empty/blank (which `_norm` turns into the wildcard) and any `*` entry (`["*"]`, `[" * "]`, `["*/"]`, `["*", "src/a.py"]`). Same 422 body (`NO_FILES`). `src/*.py` is not the wildcard token and is stored. Fragment `task-dag-post.md` now names the `*` entry. Tests: `wildcard`, `padded`, `with-wildcard` cases in the parametrised 422 test, plus `["*/"]` and `["src/*.py"]` at function level.
- Minor 2 (blank entries): `messages_write.py` stores `[f for f in files if f.strip()]` (one-line change; the file stays at 400 lines). It applies to every caller, not only planners. Test `test_a_planner_task_is_stored_without_its_blank_files`.
- Commits: `94533b5` test-only (5 failures: 200 != 422 for the three wildcard cases, `None` subscript at function level, `[' ', 'src/a.py', ''] != ['src/a.py']`), then the code commit.
- Proof after the fix: `test_decompose_files_lint.py` 15 passed; `tests/install_skills` 419 passed, 2 skipped; `tests/comms_board` 1609 passed; story 7 acceptance 7 passed; `tests/consistency` 95 passed; `check_file_size.py` OK; `gen_test_index.py --check` up to date; `black --check` clean.

## Review findings (round 1, single review)

Review of ticket 04, range 2b933815..a975757 (HEAD). Read ticket at base, not the Answer. No files changed.

SPEC
- `python -m pytest tests/comms_board/test_decompose_files_lint.py -q -p no:cacheprovider` covers absent/null/[]/[" "] 422 nothing stored, files stored, tokenless/chief/builder stored, both-missing gets check-block refusal: MET - 11 passed.
- `python -m pytest tests/install_skills -q -p no:cacheprovider` passes with regenerated snapshots: MET - 419 passed, 2 skipped; fragment is in no golden snapshot.
- All existing tests under tests/comms_board pass: MET - 1605 passed.
- scope: OK (learnings.md/map.md flow bookkeeping, ticket Status).
- test first: OK (e35a3f8).

QUALITY
1. major src/sky_tower_orchestrator/http_server/blueprints/comms/_task_post_lint.py: a planner can still turn parallelism off (Story 7). _declares_files accepts any non-blank string, so files ["*"], [" * "], ["*", "src/a.py"] are stored; "*" is file_claims.WILDCARD (normalised by file_claims._norm, overlaps everything in _pair_overlap; used by lane_groups, lane_partition, mixed_isolation). Probe: decompose_refusal(planner, "task", t, ["*"]) -> None; file_claims.overlaps(["*"], ["docs/x.md"]) -> True. Fix: refuse when any entry normalised like file_claims._norm equals file_claims.WILDCARD (lazy import keeps the layer rule); add ["*"] and ["*", "src/a.py"] to the parametrised 422 test.
2. minor messages_write.py: a planner list mixing blank and real entries ([" ", "src/a.py"]) is stored with the blank kept; scheduling unaffected but scope_gate sees a junk path. Consider storing files without blank entries.

LEVEL: 3
REVIEW: FAIL
