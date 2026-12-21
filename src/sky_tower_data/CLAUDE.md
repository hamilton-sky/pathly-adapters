# sky_tower_data — Data & Adapters Layer

Canonical source of truth for all agent role contracts, skill definitions, plan templates, and adapter configs.

## Core structure

```
core/
  agents/       agent role contracts, grouped by function:
                  building/   builder, designer
                  planning/   architect, planner, po
                  quality/    reviewer, tester
                  research/   scout, explorer, web-researcher, evaluator
                  support/    orchestrator, quick, human
                  director.md (top-level router)

  skills/       skill markdown, grouped by category:
                  controls/     start, go, ff, back, pause, end, status, tower
                  development/  build, review, test, design, debug, explore, fix,
                                quick-fix, execute-task, drain-dag, analyze, split,
                                summarize (+ -gist / -detailed), commit
                  planning/     plan, po, post, prd-import, storm, retro, evaluate,
                                consolidate, consult-answer, create-feature, dag-sketch,
                                feature-decompose, project-decompose, goalize
                  team/         team, discover, plan, design, architect, research,
                                build, review, test, retro
                  utilities/    archive, archive-artifacts, log, log-phase, log-agent-done,
                                lessons, meet, verify-state, fsm-call, scout-path, reflect,
                                dispatch, help
                  fix/          build (blocked-feedback quick fix)
                  custom/       user-defined custom skills
                  debug/        debug-specific skills (build, verify)
                  fragments/    reusable prompt fragments

  templates/    plan file templates:
                  plan/   USER_STORIES, IMPLEMENTATION_PLAN, FEATURE_INDEX,
                          EDGE_CASES, FLOW_DIAGRAM, HAPPY_FLOW,
                          ARCHITECTURE_PROPOSAL, MERMAID_DIAGRAM, VERIFY
                          (VERIFY is the BUILDING→REVIEWING gate contract: line 1 must be
                          `RESULT: PASS` for team/build to advance)
                  pipeline-walkthrough/   README (folder index), 01-PIPELINE-FLOW, 02-TOKEN-USAGE, 03-ARTIFACT-MAP
                  summary/   gist.md, topic-map.md, detailed.md — depth-format contracts
                             injected as <summary_format> by POST /skills/compose;
                             also served raw by GET /skills/summary-format/<style>

  flows/        flow YAML files read by the FSM:
                  team.flow.yaml         full pipeline (STORMING→PLANNING→DESIGNING→BUILDING→REVIEWING→TESTING→RETRO→DONE)
                  team-build.flow.yaml   trimmed team flow used by the goal `team` executor
                  consultation.flow.yaml PO→architect→researcher→designer→planner goal decompose
                  feature-consultation.flow.yaml PO→architect→researcher→designer→planner seeds GOALS onto a feature board (POST /comms/features/decompose)
                  project-consultation.flow.yaml same stages, one altitude up: seeds FEATURES onto the project board + scaffolds tower/features/<slug>/ (POST /comms/project/decompose)
                  debug.flow.yaml        debug flow
                  explore.flow.yaml      exploration flow
                  test.flow.yaml         test-only flow
                  quick-fix.flow.yaml    nano/lite fast path
                  goal-loop.flow.yaml    the goal `loop` executor (fsm-fan-out Phase E): ONE
                                         DRAINING state with `parallel_states`, so the FSM
                                         drains the goal's task-DAG. Flat by design — no
                                         REVIEWING/TESTING, unlike team-build

  design/       UI/UX design subsystem — powers `tower-design` command:
                  data/   colors.csv, google-fonts.csv, styles.csv, typography.csv,
                          ux-guidelines.csv, charts.csv, products.csv, icons.csv,
                          landing.csv, app-interface.csv, react-performance.csv, … (14 CSVs)
                          stacks/  (react, nextjs, vue, svelte, swiftui, flutter, …)
                  scripts/  design_system.py, core.py, search.py
                  cli.py

adapters/
  claude/        Claude Code adapter
                   _meta/          agent YAMLs + skill YAMLs (one per agent/skill)
                   .claude-plugin/ plugin.json, marketplace.json
  codex/         Codex adapter (_meta/ agent + skill YAMLs)
  copilot/       Copilot adapter (_meta/ agent + skill YAMLs)
  antigravity/   Antigravity CLI adapter (_meta/ agent + skill YAMLs; Gemini models)
```

## Adapters

Four adapters derive from `core/`:

| Adapter | Install destination |
|---|---|
| `claude/` | `~/.claude/agents/` and `~/.claude/skills/tower-*/` |
| `codex/` | `~/.codex/agents/`, `~/.agents/skills/`, and `~/.codex/plugins/tower/` |
| `copilot/` | `~/.vscode/extensions/tower/agents/` and `~/.vscode/extensions/tower/skills/` |
| `antigravity/` | `~/.gemini/antigravity-cli/agents/` and `~/.gemini/antigravity-cli/skills/` |

Each adapter's `_meta/` directory holds per-agent and per-skill YAML files that supply host-specific metadata (model name, tool list, `can_spawn` flag, install destination). `tower-setup <host> --apply` stitches `core/` content with `_meta/` and writes deployable files.

**Hooks** (`install.yaml` `hooks:` → the host's `settings.json`, `install_cli/hooks.py`). A command may contain
`{python}`, expanded at install time to the **interpreter running the installer** (absolute, shell-quoted): it
necessarily has the Sky Tower package and needs no `python` on `PATH` — the claude Stop hook is
`{python} -m sky_tower_hooks.stop_telemetry`; a bare `python -m …` exits 127 at every session end on a machine with only
`python3` or the package in a venv/pipx env. Entries containing `sky_tower_hooks` are Sky Tower-owned: a plain apply adds a
missing one and leaves an existing one; `--repair` replaces them **in place** (keeping the order of the user's other
hooks, keeping their own hooks that share a group, and writing nothing when already canonical). A moved or deleted
venv breaks the absolute path — `--apply --repair` rewrites it.

## Skill exposure — Tier-1 default + export-on-demand

Not every skill installs to a host. By default `tower-setup <host> --apply` writes only the
**Tier-1** skills — the interactive board on-ramps, the dispatcher/help that surface them, and the
two operational utilities that saw real use (`status`, `fsm-call`):

| Tier-1 (installed by default) | Role |
|---|---|
| `create-feature`, `post` | the two interactive board on-ramps (chat session → board) |
| `tower`, `help` | the dispatcher + help that make them discoverable |
| `status`, `fsm-call` | operational utilities: active-feature status, raw FSM HTTP calls |

The set is the same for every adapter (it is one constant); a skill an adapter has no
`_meta/*_skill.yaml` for (e.g. copilot has no `fsm-call`) is simply not installed there.

Every other skill (the pipeline — `plan`/`design`/`build`/`review`/`test`/`retro` — plus
`goalize`/`debug`/`explore`/`storm` and the remaining control/utility skills) is **export-on-demand**. This
is safe because in **runner mode the app injects each skill's prompt** (the CLI never reads a skill
file — see the root [CLAUDE.md](../../CLAUDE.md) "Skill delivery — two modes" table), so pipeline
skills don't need to be installed to *function* in the app; installing all ~60 would only clutter
the host's slash-command namespace with app-driven commands.

**The lever** is `DEFAULT_EXPOSED_SKILLS` — a frozenset keyed by the `skill:` field, defined in
`src/install_cli/skill_catalog.py` (re-exported from `orchestrate.py`, where the Studio endpoint imports
it); `_build_skill_files` in `orchestrate.py` skips any skill not in that set unless it is requested.
`skill_catalog.py` is the one reader of `adapters/<host>/_meta/*_skill.yaml` (key → file → default flag)
shared by the installer, `--list`/`--remove` and the Studio picker.

```bash
tower-setup claude --apply                          # Tier-1 only (default)
tower-setup claude --export build --export review   # Tier-1 + these (repeatable)
tower-setup claude --all-skills                     # every skill (the pre-tier behavior)
tower-setup claude --list                           # every skill: default / installed / available
tower-setup claude --remove review [--dry-run]      # remove an installed non-default skill
```

Skills are addressed by their `skill:` key (`build`, `fsm-call`, `team/build`); `--export`/`--remove`
also accept the directory name (`tower-team-build`). An unknown name is an error (it used to silently
install nothing). `--list` and `--remove` are skills-only: they cannot be combined with
`--apply`/`--repair`/`--force`/`--export`/`--all-skills`/`--uninstall`.

**Export is declarative — `--repair` reconciles.** An apply with `--repair` writes exactly
{Tier-1 ∪ requested} and **removes** any previously-exported skill no longer requested. So:
- **export** a skill → `--export <skill>` installs it;
- **unexport** a skill → re-apply with `--repair` and the skill omitted; repair prunes it as an
  obsolete owned file (see `tests/install_skills/test_setup.py::test_materialize_repair_removes_obsolete_owned_files`).

**`--remove` is the same reconcile, scoped.** The desired set is *installed − removals*, so only the
removed skills' files fall outside it and only those are pruned (same `materialize` prune primitive and
reporting as a full repair). It is all-or-nothing, refuses a default-tier skill (defaults are always
reinstated by the declarative contract — `--uninstall` removes everything), and refuses a skill present
on disk but not in the manifest. Unlike `--apply --repair` it does not rewrite kept skills or touch
agents, flows, templates, hooks or MCP config.

**Dependencies — `requires:`.** A skill's `_meta/<x>_skill.yaml` may list `requires: [<skill key>, …]`: the
skills its *own text* tells the host to invoke, on any branch (e.g. `build` → `review` in fast/auto
mode, `end` → `lessons`/`retro`, `plan` → `scout-path`, `review` → `log-agent-done`). The installer
adds the transitive closure of `defaults ∪ requested` and prints what it pulled in; `--remove` refuses
a skill an installed skill needs (directly or through another requirement) and names the
`--remove a --remove b` that would cascade; `--list` shows a REQUIRES column and `GET /ops/export/skills`
returns `requires` per row. A required skill is installed as an ordinary skill — removing its dependent
does not auto-remove it. Requirements apply only in **interactive** installs; runner mode never reads
skill files.

What is **not** a requirement (declaring these would be wrong — `tests/install_skills/test_skill_requires.py`
scans the composed skill text and fails on an undeclared invocation, with a short `_NOT_DEPENDENCIES`
allow-list): the shell command `tower-fsm-call …` (a console script the skills run in bash — it is
not the `fsm-call` *skill*, and the bodies say to skip silently if it is unavailable); `Spawn <agent>`
(an agent, not a skill); a "never route to X" warning; a passive "consumed by X" mention; and the
`tower` router's fan-out (it dispatches to ~19 skills — as `requires` it would drag them all into
the default tier, which must stay exactly `DEFAULT_EXPOSED_SKILLS`). The default tier must be closed
under `requires` (asserted). Declared for the **claude** adapter only; an adapter without `requires:`
simply has no dependency edges.

**Untracked skills are adopted.** Repair, prune and `--uninstall` only reach manifest-owned files, so a
skill dir the manifest lost (a partial run, an older install) used to survive a trim and every uninstall.
`install_cli/adopt.py` records such a file in the manifest — on `--apply`/`--repair`, `--remove` and
`--uninstall`, never on `--list`/`--dry-run` (those preview it: "Would adopt …", and the prune preview counts
the adoptees) — **only if** it sits at the exact path Sky Tower writes for a known skill **and** its frontmatter
`name:` equals that skill's `skill:` key (the signature the stitcher writes, so it is provably
Sky Tower-generated; the content is not rewritten by adoption itself). Anything else at a Sky Tower path — a foreign
frontmatter, a symlinked skill dir — is left untouched with a warning (`--force` still takes a file over
explicitly). `--list` shows `installed (untracked)` for the adoptable and `installed (foreign)` for the rest.
Skills only; agents/flows/templates are not adopted.

**Removals are never silent.** `--dry-run` lists every owned file the repair would delete
(`install_cli/report.py::report_would_prune`, fed by `materialize.plan_prunes`); without `--repair`
it says the files are kept but `--repair` would remove them. The real run prints what it pruned.
Flow YAMLs share the agents manifest but are reconciled separately by `materialize_flows`
(always-repair), so the agents sync excludes them from its prune.

**Studio surface:** Settings → **Export** (`studio/src/renderer/src/components/Settings/ExportSettings.tsx`
+ `ExportSkillPicker.tsx`) drives this via `POST /ops/export` (`{adapters, repair, skills, all_skills}`)
and `GET /ops/export/skills` — which lists each skill flagged `{default, installed}` so the picker
pre-checks what's live (check to export, uncheck to unexport). Route:
`src/sky_tower_orchestrator/http_server/blueprints/ops/export.py`.

**Adding a skill:** a new Tier-1 skill = add its `skill:` name to `DEFAULT_EXPOSED_SKILLS`; any other
new skill installs only via `--export`/`--all-skills`. Either way it still needs an
`_meta/*_skill.yaml` in every adapter (sync rule below) and a `_SKILL_GROUPS` entry (in
`orchestrate.py`) to resolve its core file.

## Skill composition

`src/sky_tower_orchestrator/skills/compose.py` assembles stage skills from reusable fragments. It is the
resolver plus a re-export surface; the pieces live beside it — `compose_base` (constants +
`_strip_leading_frontmatter`), `compose_resources` (manifest/skill/fragment I/O), `compose_caps`
(adapter capability gates), `compose_segments` (the labeled-parts view the editor renders), and
`compose_validate`. Import from `skills.compose` as before; every name is re-exported. One resolver serves both skill-delivery modes — runtime (runner builds the prompt in Python) and build-time (`tower-setup` writes installed skills to disk).

**Manifest:** `core/skills/composition.yaml` is the authoritative map. Keys are core-skills-relative paths without `.md` (e.g. `team/build`, `development/build`).

**Agnosticism principle — skill = *what*, fragments = *how it connects to Sky Tower*.** A skill `.md` body must be the agnostic TASK: no board endpoints, no `/comms/*` or `/runner/*` calls, no FSM transitions baked in. ALL connection to Sky Tower comes from fragments (selected by the skill's work-kind + the spawn context — together its *profile*). Two categories are the deliberate exception, where the board/FSM call IS the job: (1) operational/utility skills (`log-*`, `fsm-call`, `commit`, the control skills); (2) **board-native skills** whose purpose is board orchestration — `development/drain-dag`, `planning/evaluate`, `planning/consolidate`, `planning/feature-decompose`, `planning/project-decompose`, `planning/prd-import`, and the DAG-drain path inside `team/build`/`development/build` (they claim/complete tasks or seed goals — the board IS their domain). `planning/plan` keeps only its decomposer-specific goal find-or-create in-body (per-task posting is the `task-dag-post` fragment, and a task's `text` carries its phase's ```check block verbatim: `planning/plan` teaches the `Check:` field and its grammar, `task-dag-post` the posting, and `tests/install_skills/test_planner_check_blocks.py` parses both examples with `proof.checks.checks_in`). **Migrated** — `team/architect` + `team/research` now take board write-back from the `comms-post` fragment instead of a body curl (unified-cli-finish Phase 1). See `tower/features/unified-cli-finish/plans/SPEC.md`.

**Run token on every board call.** Every `curl` to `http://127.0.0.1:8765/comms` under `core/` (skills, fragments, `agents/research/evaluator.md`) sends `-H "X-Tower-Run-Token: $SKY_TOWER_RUN_TOKEN"`, so the server resolves the caller from the run's token (role-read-policy SPEC C4); an interactive run has no token and sends an empty header (resolves to `anonymous`). `tests/consistency/test_fragments_run_token.py` fails on any board `curl` without it. Bare pseudo-request lines (`GET|POST|PUT|PATCH|DELETE [http://127.0.0.1:8765]/comms/…`, written in ten skill and fragment `.md` files such as `development/drain-dag.md`, `team/build.md` and `fragments/consult.md`) are not commands: the agent turns them into calls itself, so each such file carries one instruction line, outside any curl, telling it to send the same header, and the test fails on a `.md` file with such a line but no instruction line. A new fragment that adds either shape must follow it. The scan is textual: a curl to a shell-variable URL, or a call written without a verb and a `/comms` path, is not seen. Composed-skill snapshots under `tests/snapshots/` pin the header and instruction lines.

**`team/review` never asks the reviewer to run anything.** The `reviewer` agent has no Bash
(`adapters/claude/_meta/reviewer.yaml`; its contract says "Do not run Bash"), yet the skill's
Phase 1 and Phase 3 prompts told it to `Run: git diff HEAD~1 HEAD` and to call
`GET /comms/artifacts/section`. The stage orchestrator, which does have Bash, now hands the reviewer
the change: it pastes the prompt's Review packet `### The task` and `### The diff` sections
verbatim (headless, built by `fsm_compose_review`), or runs `git diff HEAD` itself when there is no
packet (interactive), and it hydrates the task's `context_refs` itself. It never passes the
builder's report or `VERIFY.md`. `development/review.md` (run by the user's own session, which has
Bash) is unchanged. The golden snapshot `tests/snapshots/team__review.claude.md` pins the text.

**Composition contract:**

```
assembled = _strip_leading_frontmatter(skill body) + defaults fragments + per-skill fragments
```

**Segmented composition (the composed prompt as labeled parts):** `compose_skill_segments(skill, caps, *, extra_segments=…)` returns the SAME assembly as an ordered list of labeled `{id, kind, label, text, source, requires, included}` segments (body + each fragment as a unit); `segments_to_prompt(segments)` joins them **byte-identical** to `compose_skill` (asserted in `tests/install_skills/test_compose.py`). `POST /skills/compose` returns `segments` + `tokens` alongside `prompt`; `extra_segments` is where layer-3 abilities append — so a UI can render "what the agent will see" as togglable pieces without the prompt string ever drifting from the parts.

**Layer-3 abilities — user FILES, never in `core/`.** An *ability* is a user-authored approach/domain pack (React-web vs desktop, TDD-per-task vs at-the-end): the **voluntary** layer, orthogonal to the skill (the task) and distinct from the **un-editable** platform fragments. Abilities are markdown files read at compose time exactly like fragments — ONE authority, no DB/file duality — so they're browsable in the Library, editable in the MD editor, `##`-splittable, and git-trackable. They live in **user-owned** dirs (never `core/`, which `tower-setup --repair` overwrites and `python -m build` regenerates from):

```
<project_root>/tower/abilities/<category>/<name>.md   project-scoped (git-trackable)
~/.sky-tower/abilities/<category>/<name>.md               global (cross-project)
```

A project ability overrides a global one with the same `<category>/<name>`; an ability's **id is that `<category>/<name>` path**; categories are `plan|build|review|test`. `src/sky_tower_orchestrator/skills/abilities.py` owns read/write/list + `ability_segments(ids, project_root)` → `compose_skill_segments(extra_segments=…)`, and is the single helper shared by `POST /skills/compose` and `supervisor/board_run._compose_skill_body`, so the gate preview and the actual spawn can never disagree. (System-prompts — `kind='preset'`, the dropdown alternatives — are now FILES too, mirroring abilities: `tower/prompts/<category>/<name>.md` + `~/.sky-tower/prompts/`, categories `system|analyze|split|comment|diagram`, owned by `skills/prompt_files.py`; `prompt_library` keeps only the legacy `kind='ability'` rows + a one-time lazy DB→files migration on first list.)

- `defaults` applies to every skill listed in the `skills:` map (currently `progress-logging`).
- **Board retrieval is push-first with two pull affordances**, composed as a pair onto the five
  skills that consume board context (`team/build`, `team/review`, `development/build`,
  `development/review`, `debug/build`): `catalog-pull` reads an artifact section BY PATH, and
  `board-search` re-queries the board BY QUESTION via `/comms/search`. The injected context is
  one query the runner derives from the task description before the agent has read the task;
  `board-search` is the agent's own second query when that guess falls short. Its reach is the
  `<search_tiers>` prompt var — the SAME tier selection that decides what gets pushed
  (`runner/board_scope.py`), rendered as ready-to-use `board`+`scope` pairs because the scope
  is a different shape per tier and a mismatched pair returns `[]`, which reads to an agent
  exactly like "nothing on the board". So search extends INSIDE the board-scope governance,
  never around it: a tier the run does not read is a tier it may not search.
- A skill **absent** from `skills:` is returned **raw and unchanged** — no fragments, no defaults. Skills are converted incrementally; not all are in the map yet. **Exception — board/flow runs:** the two runtime call sites (`start_board_run` → `_compose_skill_body`, and `fsm_compose.build_prompt`) pass `board_default=True`, so an *unrecognized* skill (a user-created `custom/*` skill from the Run modal) instead composes the **`board_defaults`** bundle (`progress-logging` + `comms-post`) — the "always compose through fragments" guarantee, so a custom skill still posts its artifacts/progress to the board. Build-time install (`stitch.py`, which pre-checks manifest membership) and editor previews (`/skills/preview`, `/skills/compose`) leave `board_default` False and keep the raw contract. Board *context* injection is separate and already fires for raw skills (run-level `board_context_for` / `retrieve_board_context`).
- `no_defaults: true` on a skill entry opts it out of the global defaults entirely. Used on thirteen skills: the five pure-transform derivations (`development/summarize`, `development/summarize-gist`, `development/summarize-detailed`, `development/analyze`, `development/split`) plus eight task/board skills with no pipeline phases (`planning/create-feature`, `planning/post`, `development/drain-dag`, `development/execute-task`, `planning/feature-decompose`, `planning/project-decompose`, `planning/prd-import`, `planning/goalize`) — where `progress-logging` is dead weight in their prompt.
- `fragments/root-cause-debug.md` (`## Root-cause debugging`) is one of two fragments **outside** `composition.yaml` (the other is `chief-connect`, below): the retry paths read it at runtime through `compose_resources.root_cause_guide()` and append it to a DAG task's prompt from its second attempt (`supervisor/task_retry.build_retry_context`) and to every `builder` prompt given a feedback file (`fsm_compose.build_prompt_for_agent`), so no composed skill or golden snapshot carries it. Keep the words "Retry attempt" out of it (`tests/fsm_flows/test_retry_ladder.py` looks for them to tell attempts apart).
- `fragments/chief-connect.md` is the other fragment outside `composition.yaml`, and it is not part of any skill: the chief's open path reads it at call time (`supervisor/chief_presets.compose_prompt`, through `compose_resources._read_fragment("fragments", "chief-connect")`) and appends it to **every** chief prompt, the user's own style included, between the style and the line that gives the chief its project root. It owns what a saved style must not drop: `tower api` as the one door to the server, quoting a path that has a query string and running one `tower` command per call, reading the session, goals, pending questions, pending escalations and runs first, answering an agent with `cite=<id>` only, and that only the user gives orders. Its `tower api` examples must be reads (the fragment goes to every tier) and are checked against the chief gate's tables by `tests/http_api/test_chief_prompt_text.py`; the three built-in styles it follows (`status`, `planner`, `operator`) are Python strings in `supervisor/chief_presets.py`, not skill files.
- A fragment entry is a bare name (`feedback-protocol`) or a gated object (`{ name: spawn-rules, requires: can_spawn }`). Gated entries are dropped when the adapter's capability flag is false.
- `blocks:` is an optional top-level key for named fragment lists (`full-build`, `lite-build`, `review-strict`) — callers resolve these via `compose_skill_with_block()`. *(The unified-cli-composition plan renames `blocks:` → `profiles:` — a profile being a named, context-selected fragment bundle — but that rename is plan P1d, not yet built; `blocks:` remains the live manifest key and helper name.)*

**Skills currently in the manifest (converted):** `team/build`, `team/review`, `team/test`, `team/plan`, `team/design`, `team/retro`, `team/architect`, `team/research`, `development/build`, `development/review`, `development/test`, `development/design`, `development/explore`, `development/debug`, `development/summarize`, `development/summarize-gist`, `development/summarize-detailed`, `development/analyze`, `development/split`, `debug/build`, `debug/verify`, `fix/build`, `planning/plan`, `planning/po`, `planning/create-feature`, `planning/post`, `planning/dag-sketch`, `planning/evaluate`, `planning/consolidate`, `planning/consult-answer`, `planning/retro`, `planning/feature-decompose`, `planning/project-decompose`, `planning/prd-import`, `planning/goalize`, `development/execute-task`. (`development/drain-dag` composes `code-query` + `consult` + `completion-report` (`no_defaults`) — it does its board CRUD inline as the `single` executor's drain loop. The `loop` executor's per-task agents compose `development/execute-task` → `comms-post` + `code-query` + `consult` + `completion-report` (`no_defaults` — a per-task agent has no pipeline phases). `consult` tells both how a role question is answered for them: a loop task is held and run again with the answer; a drain-dag task whose build depends on the answer is left unfinished and parked at run end (chief-autopilot-round-two 07). Per-task **progress** is NOT a fragment: it is guaranteed **server-side** — the loop via `scheduler._post_task_status`, the single via the `/comms/tasks/{claim,complete,fail}` handlers (`blueprints/comms/_helpers.post_task_status`) — so an agent-side progress fragment would only duplicate it.) The `completion-report` fragment requires the `AGENT_DONE` it writes to set an explicit `outcome: success|failed` (+ `error`) — the supervisor's loop executor reads it as the authoritative pass/fail signal, so a clean exit over failed work is not counted as success. **`planning/evaluate` + `planning/consolidate` now also compose `completion-report`** (they are board-native emitters run via `/comms/run`; previously they carried only `comms-post`, so they wrote NO `AGENT_DONE` → no projected invocation → they vanished from the Monitor's RECENT list and went unbilled). Because a board run assembles its prompt in `start_board_run` (bypassing `fsm_compose.build_prompt`), `supervisor/board_run.py::_inject_board_prompt_vars` substitutes the `<fsm_feature>`/`<feature_path>`/`<feature>`/`<board>`/`<agent>` placeholders these fragments need (reusing `fsm_compose._inject_prompt_vars` so board + flow substitution never drift; `<run_id>` is handled downstream in `_run_stage_via_terminal`). **`planning/consult-answer`** (`code-query` + `comms-post` + `completion-report`) is runner-only like `planning/consolidate` (empty front matter, no `_meta/*_skill.yaml`, never installed): `supervisor/consult_run.py` composes it for a consult run, which answers one routed question in its completion-report `summary` (`ANSWER: <text>` / `ANSWER: USER <why>`, plus an optional `DECISION:` line for architect, po or designer) and posts no `answer` row itself.

**Dash-safety — `_strip_leading_frontmatter`:** several skill bodies begin with `---` (empty/doubled horizontal rule, or real YAML frontmatter). A prompt delivered via `claude -p <prompt>` is parsed as a CLI argument; an argument starting with `--` is rejected as an unknown option (`error: unknown option '---...'`). `_strip_leading_frontmatter` removes any leading `--- … ---` block before the skill body is used in a composed prompt. Two mirror implementations enforce this:
- Python: `src/sky_tower_orchestrator/skills/compose_base.py` — `_strip_leading_frontmatter` (called in `compose_skill`, `compose_skill_with_block`)
- Python: `src/sky_tower_orchestrator/adapters.py` — `_dash_safe_prompt` in `resolve_command` (covers raw/absent skills and any other prompt source)
- TypeScript: `studio/src/renderer/src/services/cliEngine.ts` — `dashSafePrompt` in `buildHeadlessArgv`

## FSM response contract

`/next_action` returns `agent_hint` as the primary routing contract for all adapters:
- `agent_hint.role` — `"worker"` or `"explorer"` (host-neutral delegation signal)
- `agent_hint.instructions` — full prompt for the next agent
- `decision` — `"continue"` / `"block"` / `"escalate"` (automation gate)
- `preferred_adapter` — per-stage adapter from the flow's `adapter_map` (passive relay; FSM never launches processes)
- `codex_subagent` — **frozen legacy field**; present for backward compat only — new adapters must read `agent_hint`, not `codex_subagent`

## Canonical `adapter_map` shape

`adapter_map` is an **optional** top-level key in any `.flow.yaml`. When present it tells the FSM which CLI adapter should handle each pipeline stage. The FSM emits `preferred_adapter` in every `/next_action` response — passive relay only; it never launches processes.

```yaml
adapter_map:
  default: claude          # REQUIRED if adapter_map is present; must be in {claude, codex, copilot, antigravity}
  BUILDING: codex          # optional per-state override; key must be a declared state
  REVIEWING: claude
```

**Resolution precedence (highest → lowest):**
1. *(reserved: per-feature STATE.json override — follow-up, not implemented yet)*
2. `adapter_map[current_state]`
3. `adapter_map["default"]`
4. `""` — no `adapter_map`; fully backward-compatible

**Known adapter set:** `claude`, `codex`, `copilot`, `antigravity`. The FSM validator (`fsm/state.py`) enforces this set and requires `default` whenever `adapter_map` is present. Both serialization layers guarantee this so a flow-editor round-trip can never emit an invalid file: the backend graph round-trip (`db/queries/flow_graph_ops.py` — `ensure_adapter_map_default` + `_assemble_from_parts`) and the Studio serializer (`studio/src/renderer/src/components/FlowEditor/utils/serializeFlow.ts`, the canonical `FlowYaml`→YAML serializer used by every save/export path) both inject `default: claude` (first, for readable output) when a flow declares per-stage adapters but no default, and drop an empty `adapter_map`. Round-trip tests (`tests/dag_goals/test_flow_decompose.py`, `serializeFlow.test.ts`) assert a per-stage-adapter flow passes the validator.

---

## Adapter sync rule — CRITICAL

`core/` is the **single source of truth**. The four adapters (`claude/`, `codex/`, `copilot/`, `antigravity/`) are derived outputs.

**Any change to a core agent or skill must be reflected in all four adapter `_meta/` directories.**

The right way to do this:

```bash
# After editing any core file for the FIRST TIME (new installs):
tower-setup claude --apply    # syncs to ~/.claude/ and regenerates claude adapter

# After editing a core file that is ALREADY INSTALLED (updates fragments, skill bodies, agents):
tower-setup claude --apply --repair   # --repair overwrites existing Sky Tower-owned files

# Rebuild all adapters (codex, copilot) from core:
python -m build
```

> **Why `--repair`?** `--apply` alone skips files already tracked in the manifest. Use `--repair`
> every time you update an existing core agent, skill, or fragment — otherwise installed files
> stay stale and the changes never reach the running agent.

If you manually edit `_meta/` files in one adapter, you **must** make the same change in the other three, or run the build step above. Never patch one adapter and leave the others stale.

## Editing an agent or skill

1. Edit the **core file**: `core/agents/<category>/<role>.md` or `core/skills/<category>/<skill>.md`
2. Run `tower-setup claude --apply` to propagate to `~/.claude/` and the claude adapter
3. Run `python -m build` to rebuild all adapters (codex, copilot) from core
4. Never edit `~/.claude/skills/tower-*/SKILL.md` directly — those are generated outputs

## Design subsystem

`core/design/` is separate from agents/skills. It provides the data and scripts behind `tower-design "…" --design-system`. When adding new colors, fonts, or stacks, edit the relevant CSV in `core/design/data/`, not any adapter file.
