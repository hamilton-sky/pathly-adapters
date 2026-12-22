# Docs and test names say what is true

Type: task
Status: resolved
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

- **Built**: docstrings of `src/sky_tower_orchestrator/http_server/blueprints/chief/hook_secret.py`,
  `.../blueprints/chief/human.py`, `src/sky_tower_orchestrator/supervisor/chief_secret_claim.py`
  (Studio's main process claims the secret at the chief's spawn, `chiefSecret.ts`; a tokenless
  same-user first claim makes Studio's the second, which closes the chief) and
  `src/sky_tower_orchestrator/http_server/chief_cite.py` (no secret file: the secret is in the chief
  claude's environment); root `CLAUDE.md` run-type paragraph names `consult` (stamped by
  `consult_run`, and by the synthetic AGENT_DONE for `flow == 'consult'`); `studio/CLAUDE.md`
  `chiefSecret.ts` row: no other Studio child gets the secret, but the chief claude and every
  process it starts inherit it (an agent it has Studio spawn does not, `buildSpawnEnv` strips it);
  `tests/dag_goals/test_task_waits_for_answer.py`: renamed to
  `test_a_question_to_a_role_parks_the_task` (asserts unchanged);
  `tests/comms_board/test_read_policy.py`: `SOURCES` gains `SOURCE_CHIEF_RELAYED` imported from
  `db/provenance_values`.
- **Proof**: check 1 (`until ticket 18` in src/*.py) printed `[]`, exit 0; `grep -rn "until ticket
  18" src` exit 1 (no hit). Check 2 exit 0. `python -m pytest tests/dag_goals/test_task_waits_for_answer.py
  tests/comms_board/test_read_policy.py tests/http_api -q -p no:cacheprovider`: 2668 passed in
  575.86s, exit 0. `python scripts/gen_test_index.py --check`: "All test INDEX.md files up to date",
  exit 0 (a rename keeps the counts, so no INDEX changed). Root CLAUDE.md line 393 reads
  `flow` / `single` / `loop` / `consult`.
- **Decisions**: verified each claim first: `consult_run.py` passes `run_category="consult"`,
  `terminal_reconcile.py` maps `consult` → `consult`, the projection's valid set includes it;
  `runner/chief_argv.py` sets no env scrubbing for the chief's Bash, so its children inherit the
  secret, while Studio-spawned children get it deleted by `buildSpawnEnv`. `chief_prompt.py`'s
  docstring was already right (no ticket-18 or secret-file wording), left unchanged. Adding
  `chief_relayed` to `SOURCES` showed no gap: `row_allowed` and the SQL predicate agree on it.
- **Shortcuts taken**: none.
- **For later tickets**: `tests/dag_goals/test_loop_task_waits.py` still has
  `test_a_question_to_a_role_does_not_park_the_loop_task` (its comment says the name is round
  one's); it is outside this ticket's Touches and was left as is.
