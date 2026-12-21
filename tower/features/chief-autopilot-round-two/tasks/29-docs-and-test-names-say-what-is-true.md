# Docs and test names say what is true

Type: task
Status: open
Blocked by: 28
Test first: no
Level: 2
Touches: src/sky_tower_orchestrator/http_server/blueprints/chief/hook_secret.py, src/sky_tower_orchestrator/http_server/blueprints/chief/human.py, src/sky_tower_orchestrator/supervisor/chief_secret_claim.py, src/sky_tower_orchestrator/http_server/chief_cite.py, src/sky_tower_hooks/chief_prompt.py, CLAUDE.md, studio/CLAUDE.md, tests/dag_goals/test_task_waits_for_answer.py, tests/comms_board/test_read_policy.py, tests/dag_goals/INDEX.md, tests/INDEX.md

Carried from HANDOFF 07, 11, 15, 16 and 18 (round two cleanup plan, ticket 29; the person said
yes to 26 to 29 on 2026-12-21). Docs and names that no longer match the code. Change text only;
no behaviour changes.

1. **"Until ticket 18 nothing claims."** The docstrings of `hook_secret.py`, `human.py` and
   `chief_secret_claim.py` still say nothing claims the chief's hook secret. Since ticket 18,
   Studio's main process claims it at the chief's spawn. Say that, and keep what is still true
   (a tokenless same-user process that claims first makes Studio's claim the second one, which
   closes the chief). `chief_cite.py` still mentions the session's secret file (there is none
   since ticket 15), and check `sky_tower_hooks/chief_prompt.py`'s docstring the same way.
2. **The root `CLAUDE.md` run-type paragraph** ("Run TYPE is a stamped column") lists
   `flow` / `single` / `loop`; add `consult` (stamped for a consult run since ticket 16).
3. **`studio/CLAUDE.md` on who gets the secret.** The `chiefSecret.ts` row says only the chief
   claude and its hook get it; really every process the chief starts inherits it. Say so.
4. **A test name contradicts its asserts.** `test_a_question_to_a_role_does_not_park` in
   `tests/dag_goals/test_task_waits_for_answer.py` asserts the task does park since ticket 06.
   Rename it to say what it checks (asserts unchanged) and regenerate the test index.
5. **`test_read_policy.py`'s `SOURCES` list lacks `chief_relayed`.** Add it (from
   `db/provenance_values`), and fix whatever the parametrised tests then show is missing, if it is
   only test data; if a test then shows a real gap, say so in the Answer and stop.

Dropped from the plan: `scripts/flow-status.py`'s default folder. That script is the
feature-flow install's own reader, which takes its folder from `FLOW_DIR`; it is not this repo's
code.

Verify each claim against the code before changing it (the root CLAUDE.md rule: verify, then fix).

## Not in this ticket

- Records (`tower/features/*/SPEC.md`, retros, `.archive/`): never synced.

## Done when

- `grep -rn "until ticket 18" src` finds nothing; the root `CLAUDE.md` run-type paragraph names
  `consult`; `test_read_policy.py`'s `SOURCES` includes `chief_relayed`; no test is named
  `test_a_question_to_a_role_does_not_park`.
- `python -m pytest tests/dag_goals/test_task_waits_for_answer.py tests/comms_board/test_read_policy.py tests/http_api -q -p no:cacheprovider`
  passes, and `python scripts/gen_test_index.py --check` passes.

```check
$ python -c "import pathlib,sys; hits=[p for p in pathlib.Path('src').rglob('*.py') if 'until ticket 18' in p.read_text(encoding='utf-8').lower()]; print(hits); sys.exit(1 if hits else 0)"
exit 0
$ python -c "import sys; t=open('tests/dag_goals/test_task_waits_for_answer.py',encoding='utf-8').read(); sys.exit(1 if 'def test_a_question_to_a_role_does_not_park(' in t else 0)"
exit 0
$ python -m pytest tests/dag_goals/test_task_waits_for_answer.py tests/comms_board/test_read_policy.py tests/http_api -q -p no:cacheprovider
exit 0
$ python scripts/gen_test_index.py --check
exit 0
```

## Reference

- HANDOFF 07, 11, 15, 16 and 18 in `/mnt/project-files/chief-autopilot-round-two/handoffs.md`.
- `db/provenance_values.py` (`SOURCE_CHIEF_RELAYED`, `AUTHOR_SOURCES`).

## Answer
