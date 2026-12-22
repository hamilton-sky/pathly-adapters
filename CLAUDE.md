# Sky Tower Adapters — Claude Code Context

## What this repo is

`sky-tower` is the monorepo for the **Sky Tower AI development framework**:
- Python package (`sky-tower` v2.24.x) — FSM orchestrator, telemetry, install CLI
- Electron app (`studio/`) — the supervisory **board / Command Center** through which a human drives *headless* multi-agent runs (the visual flow builder + AI chat panel are surfaces within it)
- Agent/skill source (`src/sky_tower_data/`) — canonical role contracts, skill markdown, adapter configs

Features move through: **PLAN → DESIGN → BUILD → REVIEW → TEST → RETRO → DONE** (PLANNING is the seed state; STORMING/brainstorm is the interactive `/tower storm` on-ramp, not a headless team-flow stage)

## Primary goal — read this first

**Sky Tower is a board-driven control plane for orchestrating *headless* multi-agent software development.** A human supervises through the visual **board** (the Command Center) — setting goals, answering questions, adjudicating decisions — while the **app drives agents headlessly**, one step at a time, with **no human in the per-step loop** (`human` target in headless mode is an error). Interactive `/tower` slash-commands are a **secondary** affordance, not the design center.

The board is the substrate (goals → task-DAG → artifacts/decisions → context, read back into every prompt). Agents connect to Sky Tower through **fragments** — the un-editable system-prompt layer (`core/skills/fragments/`) that owns all board CRUD, context retrieval, progress logging, and completion. The standing direction is that **every prompt Sky Tower sends to a CLI should flow through fragments**.

Full narrative + diagrams: [docs/WHAT_IS_SKY_TOWER.md](docs/WHAT_IS_SKY_TOWER.md). When writing docs/READMEs, lead with this headless-board framing, not the installer/interactive framing.

---

## Layer files — read these for layer-specific detail

| Layer | File | Covers |
|---|---|---|
| Frontend (Electron/React) | [studio/CLAUDE.md](studio/CLAUDE.md) | TypeScript config, typecheck commands, IPC pattern, build artifacts |
| Data & Adapters | [src/sky_tower_data/CLAUDE.md](src/sky_tower_data/CLAUDE.md) | Core→adapter sync rule, agents, skills, templates, design subsystem |
| FSM / Orchestrator | [src/sky_tower_orchestrator/CLAUDE.md](src/sky_tower_orchestrator/CLAUDE.md) | HTTP server, state machine, curl commands, CLI shortcuts |

---

## Pipeline architecture

```
User → /tower <cmd>           skills (installed at ~/.claude/skills/tower-*)
     → tower-fsm MCP server   HTTP FSM at http://127.0.0.1:8765
     → Agent(subagent_type=…)  Claude Code sub-agents (architect, builder, reviewer, …)
     → tower/features/<feature>/  filesystem state (legacy: tower/plans/<feature>/)

Studio → Start button          FlowControlBar → POST /runner/start
       → supervisor/            drives FSM + delegates every agent spawn to the spawn host
       → TERMINAL_SPAWN SSE    a SPAWN HOST opens a process per pipeline stage. Two implement the
                               same contract: Studio (node-pty tab) and `tower-pty-host`
                               (src/sky_tower_orchestrator/pty_host/, plain pipes — server/CI, no
                               desktop). Run exactly one; the supervisor can't tell them apart.
       → terminal:spawn IPC    argv injected from adapters.yaml headless template, e.g.
                               claude: ['claude', '-p', '{prompt}', '--model', '{model}', '--output-format', 'json', '--dangerously-skip-permissions']
                               codex:  ['codex', 'exec', '--skip-git-repo-check', '--json', '--sandbox', 'workspace-write', '--model', '{model}', '--', '{prompt}']
       → process exits         POST /runner/terminal/result → FSM continues
     → fsm_events (DB)      Claude writes AGENT_DONE with `summary` mid-run to the central DB; supervisor reads it after PTY exits as the authoritative semantic result (stdout only used for session_id + cost_usd); EVENTS.jsonl is a downstream DB→disk export
```

**Adapter install step:** `tower-setup <host> --apply` stitches `core/agents/` and `core/skills/` with adapter-specific `_meta/*.yaml` files and writes deployable files to the host's install directory. Four adapters: `claude` → `~/.claude/`, `codex` → `~/.codex/` + `~/.agents/`, `copilot` → `~/.vscode/extensions/tower/`, `antigravity` → `~/.gemini/antigravity-cli/`.

**Skill delivery — two modes:**

| Mode | Trigger | How prompt reaches CLI | Skill files needed on disk? |
|---|---|---|---|
| **Interactive** | User types `/tower build` | CLI reads `~/.claude/skills/tower-build.md` | Yes — run `tower-setup claude --apply` |
| **Runner** | Studio Start button | `supervisor/` injects full prompt via `-p` argv | No — prompt assembled in Python at runtime |

In runner mode Sky Tower is the single source of truth for skill content. The CLI receives the complete prompt as a command-line argument and exits when done — it never reads a skill file.

**Dash-safety:** prompts delivered via CLI argv must never start with `---` (claude parses it as an unknown option). Three mirror implementations enforce this: `_dash_safe_prompt` in `src/sky_tower_orchestrator/adapters.py` (applied in `resolve_command`); `_strip_leading_frontmatter` in `src/sky_tower_orchestrator/skills/compose_base.py` (applied during skill composition, re-exported from `skills/compose.py`); and `dashSafePrompt` in `studio/src/renderer/src/services/cliEngine.ts` (applied in `buildHeadlessArgv`).

**Studio CLI spawn scheduler (`studio/src/main/ipc/terminal.ts`, with its concerns split across `studio/src/main/ipc/terminal/`):** a dual-cap concurrency gate controls how many CLI engine processes run simultaneously. Default caps: global ≤ 8, headless ≤ 5, interactive ≤ 5 (all configurable at runtime via the SpawnQueuePanel). Headless one-shots are queued (FIFO + priority); interactive sessions are rejected over cap with a toast. A headless run the *provider* refused (rate limit / quota / "at capacity" / 5xx — classified by `main/ipc/engineFailure.ts`, which requires a non-zero exit **or** an engine abort marker so an agent merely writing about rate limits isn't misread) arms a cooldown **and** is re-run up to 2× with backoff, re-entering the gate rather than bypassing it; the retry short-circuits `onExit` so consumers still see one exit per attempt chain. On Windows, headless argv is encoded as a PowerShell temp-script; `codex` headless additionally pipes `$null` as stdin to prevent it stalling on terminal input.

**FSM response contract (`agent_hint`):** Every `/next_action` response includes:
- `agent_hint.role` — `"worker"` or `"explorer"` (host-neutral delegation signal)
- `agent_hint.instructions` — full prompt for the next agent (Sky Tower role, phase, artifacts, limits)
- `AGENT_DONE.summary` in the central DB (`fsm_events`) — authoritative semantic result text (not truncated by PTY buffer); `--output-format=json` stdout is only used for `session_id` and `cost_usd`
- `AGENT_DONE.outcome` — `"success"` or `"failed"` (+ `error`); the authoritative pass/fail signal the supervisor's loop executor reads via `_outcome_is_failure`. A clean process exit that self-reports `outcome:"failed"` still fails the task (silent-failure guard #2)
- `decision` — `"continue"` / `"block"` / `"escalate"` (automation gate)
- `codex_subagent` — legacy compat field with frozen keys; new adapters should read `agent_hint`

**Ground truth — `command_gate` measures what other gates take on trust.** The FSM transition gates
`require_artifact` (a file exists), `verify_gate` (the file's line 1 is `RESULT: PASS`),
`require_tasks_done` (tasks marked done) and `scope_gate` (the git footprint matches the declared
one) read state an *agent produced*. `command_gate` (`fsm/gates/command.py`) **executes** — it
runs the project's own verify command, reads the process exit code, and routes the
real stdout/stderr back as feedback. So a builder that writes `RESULT: PASS` over code that does not
compile no longer advances the flow. Configure per project with `PUT /db/settings/verify.build` /
`verify.test`; **unconfigured means the gate skips**, so it is inert until a project opts in. Wired
into `team`/`team-build` at `BUILDING->REVIEWING` (`verify.build` → `BUILD_FAILURES.md`) and
`TESTING->RETRO` (`verify.test` → `TEST_FAILURES.md`). `task_checks` (`fsm/gates/task_checks.py`)
**executes** too: it runs each completed task's `check` block, from the text frozen at the claim
(`claimed_text`), with the same runner as `command_gate` (`proof/command.py`), so a builder that
completes a task whose checks fail is sent back (`TASK_CHECK_FAILURES.md`) whatever it reports. Each
completion is run once (a task an earlier gate or the goal-loop drain proved is skipped). Wired into
`team`/`team-build` at `BUILDING->REVIEWING`, `REVIEWING->TESTING` and `->DONE`, and into `goal-loop`
at `DRAINING->DONE`. `reviewer_unchanged`
(`fsm/gates/reviewer.py`) also measures instead of trusting: it compares the git working tree and
`HEAD` the supervisor recorded around each reviewer spawn, so a reviewer that changes a file other
than `REVIEW.md` or its feedback files, or commits, parks the run for a human
(`REVIEWER_CHANGED_FILES.md`) whatever it reports. Wired into `team`/`team-build` at
`REVIEWING->TESTING` and `REVIEWING->BUILDING`. Each goal-loop task also has a footprint check
(`supervisor/task_footprint.py`): an attempt that changed a path outside its declared `files`
fails. `floor_gate` (`fsm/gates/floor.py`) measures the
diff instead of trusting the agent too: it scans everything the run changed since a run-wide
`proof_base` for skipped or deleted tests, silenced linters, lowered thresholds, edited
lint/test/CI config, edited task text and plan edits, so a builder that gets green by weakening
the bar is sent back (`FLOOR_FAILURES.md`) whatever it reports. Wired into `team`/`team-build` at
`BUILDING->REVIEWING`, `REVIEWING->TESTING`, `TESTING->RETRO` and `->DONE`, and into `goal-loop` at
`DRAINING->DONE`; a human can allow a category for one task (`POST /comms/tasks/floor-allow`) or
set `floor.enabled` to `false`. A red base is caught the same way: before the
first spawn of `team`, `team-build` or `goal-loop` the supervisor runs `verify.smoke` (else
`verify.build`), and a failure parks the run (`base_red`) with a human escalation before any
agent is spawned. Detail:
[src/sky_tower_orchestrator/CLAUDE.md](src/sky_tower_orchestrator/CLAUDE.md).

**Agent roles** (full definitions in `src/sky_tower_data/core/agents/`):

| Role | Model | Job |
|---|---|---|
| director | sonnet | routes intent, chooses rigor |
| architect | opus | technical design |
| planner | sonnet | user stories, conversation breakdown |
| po | opus | interactive requirements / scope discussion |
| builder | sonnet | implementation |
| reviewer | sonnet | adversarial review → REVIEW_FAILURES.md |
| tester | sonnet | acceptance criteria → TEST_FAILURES.md |
| designer | sonnet | UI/UX design systems |
| explorer | sonnet | traces code paths, structural questions |
| web-researcher | sonnet | external knowledge gathering |
| evaluator | sonnet | classifies a board's context (CODE/RESEARCH/BOTH) → analysis artifact + next-step task posts |
| quick / scout | haiku | fast lookups |
| orchestrator | haiku | deterministic FSM recovery |
| human | — | placeholder for human-in-the-loop steps |

**Rigor levels:** `nano` (1 conv, no review/test) · `lite` (plan+build) · `standard` (full pipeline) · `strict` (standard + audit)

---

## Comms board (orchestration substrate)

A DB-backed message board (`comms_messages` + `comms_artifacts` tables, `/comms/*` routes) where agents and humans post decisions, discoveries, artifacts, and DAG tasks. It is the Studio **Command Center** surface and is injected into every agent prompt as governance + semantic context (`retrieve_board_context`). The **Board → Goals → per-goal Task-DAG → pluggable-executors** model is **live** (`goal_id`/`executor` columns; executors = `single`/`loop`/`team`, dispatched by `supervisor/goal_executor.py` (`goal_run.py` is a thin re-export shim; goals decompose via `goal_decomposer.py`); goals decompose via planner/consultation, run with a per-goal executor + CLI-engine selector, and stop via `/comms/goals/stop`). **Since fsm-fan-out Phase E, `loop` and `team` are both FSM runs** — `loop` runs the `goal-loop` flow (one fan-out `DRAINING` state; flat by design, no review/test round-trip), `team` runs `team-build` (reviewed); only `single` is agent-driven, via `development/drain-dag`. Each `loop` task is proven after it reports success (footprint against its declared `files`, floor scan of its own diff, frozen task text, its own check blocks); a failure goes through the existing per-task retry with the real output. Also live: a **context-retrieval** layer (per-task `context_refs` manifest → `/comms/artifacts/<id>/section` hydration → Board Catalog → client-side AI-Router summaries) and a **memory-consolidation** layer (relevance-gated context channel, near-duplicate dedup + a manual reflection pass via `/comms/consolidate`). **Parallel lanes** run several builders of one goal at once: `goal-loop` uses `isolation: mixed`, so tasks with disjoint `files` share the project tree and the rest build in worktrees under `.sky-tower/lanes/`; the supervisor merges those one at a time behind `verify.build` and lands the result in the project tree as uncommitted changes. The `lanes.setup` setting runs a command in each new worktree, and a project can opt `team-build`'s `BUILDING` into lanes (detail: [src/sky_tower_orchestrator/CLAUDE.md](src/sky_tower_orchestrator/CLAUDE.md), "Parallel lanes"). Design + roadmap live in `tower/features/comms-board/` (see `ROADMAP.md`). Details: [src/sky_tower_orchestrator/CLAUDE.md](src/sky_tower_orchestrator/CLAUDE.md).

---

## Feature plans (feature-centric layout)

Storage mirrors board scope — **one home per feature**. New features live under
`tower/features/<name>/` (flat — no `plans/` subfolder). Phase 3 migrated all feature *data*
out of `tower/plans/` and dropped the feature-discovery fallback; the `tower/plans/` path is
still referenced by a few subsystems (event log, artifact hydration, feedback/health probes),
so it is not fully removed from the code.
Design + phases (shipped, archived): [tower/features/.archive/storage-restructure/SPEC.md](tower/features/.archive/storage-restructure/SPEC.md).

```
tower/features/<name>/            FEATURE scope — team pipeline files live DIRECTLY here
  STATE.json                       current FSM state (DB→disk export; git-trackable)
  BOARD.json                       comms board export (gitignored; DB stays authoritative)
  EVENTS.jsonl                     event-log export (gitignored; DB→disk via event_mirror)
  USER_STORIES.md                  acceptance criteria
  IMPLEMENTATION_PLAN.md           phase-by-phase plan; each phase → one board task (build work-list = board DAG)
  feedback/                        REVIEW_FAILURES.md, TEST_FAILURES.md
  goals/<slug>/                    per-goal decompose (planner/plan)
tower/features/.archive/<name>/   completed features (mirrors the shape above)
tower/project/                    PROJECT scope: artifacts/, SEQUENCING.md, BOARD.json (board mirror),
                                   and PROJECT-board runs under <kind>/<slug>/ (kind ∈ goals|debugs|explorations|fixes)
tower/board-artifacts/            cross-feature board artifacts (e.g. BOARD_EVAL.md)
tower/lessons/                    promoted lessons (cross-feature)
tower/pipeline-walkthrough/<slug>/  point-in-time pipeline records (never sync these)

# Retired (board-scoped-storage P2+P3): the shared top-level buckets tower/debugs/,
# tower/explorations/, tower/fixes/ — runs now nest under their board
# (features/<f>/<kind>/<slug> or project/<kind>/<slug>); discovery no longer scans the old roots.
# A debug, explore or quick-fix run started with a bare topic (an interactive /tower skill,
# tower-fsm-call) has no board, so its flow's storage_path puts it on the project board:
# tower/project/<kind>/<topic>/.
~/.sky-tower/                         GLOBAL scope (cross-project): tower.db, lessons/, global/BOARD.json

# Legacy, still resolved for back-compat: tower/plans/<name>/
```

### Disk-file classification (state-one-authority)

*The SQLite DB is the single runtime authority. Every per-feature disk file is a SEED read
once into the DB or an EXPORT written DB→disk for git/audit — never round-tripped for a
runtime decision. Runtime code reads the DB (or a DB-first, allow-listed fallback), never
the mirror.* Enforced by `scripts/check_no_mirror_reads.py` (+ `scripts/mirror_reads_allowlist.txt`)
in the lint `consistency` job.

| File | Scope | Class | Direction | DB authority |
|---|---|---|---|---|
| `STATE.json` | feature | EXPORT (git-trackable) | DB→disk (atomic) | `fsm_state` |
| `BOARD.json` | feature/project/global | EXPORT (gitignored) | DB→disk (debounced) | `comms_*` |
| `EVENTS.jsonl` | feature | EXPORT (gitignored, like `BOARD.json` — the exporter rewrites it on every server start) | DB→disk (debounced) | `fsm_events` |
| `ARTIFACTS.jsonl` | feature | **DROPPED** (metadata lives in `BOARD.json`; also gitignored) | — | `comms_artifacts` |
| `*.flow.yaml` | core (packaged) | SEED | disk→DB on server start | `flow_nodes`/`flow_yaml` |
| `abilities/*.md`, `prompts/*.md` | project/global | SEED (file *is* authority) | disk→compose | n/a |

---

## Cross-cutting commands

```bash
# Python package
python -m pytest tests/ -q
python -m build                     # rebuilds all adapters from core
python3 scripts/check_version_sync.py
python3 scripts/check_file_size.py    # 400-line SOLID ratchet (--update after a split)
python scripts/gen_test_index.py    # regenerate tests/*/INDEX.md after adding/moving tests
tower api GET '/chief/session?project_root=<root>'  # a chief agent's only door to the server (uses $SKY_TOWER_RUN_TOKEN); `tower help`

# Install / propagate agent+skill changes to ~/.claude
tower-setup claude --apply           # first install
tower-setup claude --apply --repair  # update already-installed files (fragments, skills, agents)
tower-setup claude --list            # skills: default / installed / available (read-only)
tower-setup claude --remove <skill>  # drop an installed non-default skill (--dry-run to preview)
```
Default install = 6 skills (`DEFAULT_EXPOSED_SKILLS`); `--export <skill>` adds more (pulling in what each `requires:`).
Details + tests: [src/sky_tower_data/CLAUDE.md](src/sky_tower_data/CLAUDE.md) "Skill exposure".

**Test layout:** tests live in domain folders under `tests/` (index: [tests/INDEX.md](tests/INDEX.md)), each with a generated `INDEX.md`. A new test goes in the matching domain folder. To locate a repo file, import `REPO_ROOT`/`SRC`/`SNAPSHOT_DIR` from `tests/_paths.py` (or use the `repo_root`/`snapshot_dir` fixtures) — never `Path(__file__).parent.parent`, which silently resolves to `tests/` once a file is nested. Rerun `scripts/gen_test_index.py` after adding, moving, or removing a test (`--check` fails if an index is stale). **Test file basenames must be unique across all domain folders** (no `__init__.py`, pytest's default import mode) — a clash (e.g. two `test_hooks.py`) only surfaces as a collection error in a *full* `pytest` run, never in a single-folder run, so run the whole suite before pushing. **A test never reaches the real `~/.sky-tower`:** `tests/conftest.py` points `Path.home()` at a per-test temp home in each test and at a throwaway home for the rest of the process, so a thread that outlives its test (the mirror flushers, a board run's spawn) writes there, not into the developer's database; a module that starts work on a thread imports `_no_watcher_outlives_its_test` from `tests/chief_session_guard.py`, which fails the test whose thread outlives it. Nor does a test reach the developer's FSM server: `tests/conftest.py` refuses a connection to a loopback address on port 8765 and the start of `python -m sky_tower_orchestrator.http_server` (which `fsm_http_client` would otherwise launch, detached, when nothing answers), so a supervisor loop in a test runs the FSM in process; a test that needs a server starts its own on a free port.

---

## Code intelligence — query through Sky Tower

Understanding code structure or finding code (who calls X, a file's symbols, blast radius)?
Query **Sky Tower's `/code/query` proxy** first, not raw Grep — it's the same path Sky Tower's
agents use: it **self-heals the graph index** (re-indexes on demand), caches, and logs real
queries to the board as shared context. Use a **parenthesized `scope` like `(interactive)`**
for ad-hoc exploration — those are NOT board-logged, so they add no board noise.

```bash
# TARGET must be a FILE PATH (the graph is keyed by file — a bare symbol name misses).
# op ∈ impact | callers | chain | context | symbol | pattern ; role=architect → full tier.
curl -s -X POST http://127.0.0.1:8765/code/query -H 'Content-Type: application/json' \
 -d '{"op":"impact","target":"src/sky_tower_orchestrator/http_server/sse.py","role":"architect","project_root":"<repo-root>","scope":"(interactive)"}'
```

The result is an **advisory** block (symbols + caller/callee counts) that says *"verify
before acting"* — the graph can lag recent edits, so confirm against live code (Read/Grep)
before relying on it. It returns **safe-null** (never 500s) when the FSM server is down or
the backend is off → then just use Grep/Read. (`tower-fsm-call code-query --op … --target …`
is a shim, but the HTTP form passes `project_root`, which the proxy needs to resolve
relative targets.)

**`codeintel` backend (sketch).** When the `codeintel` package is installed (`pip install codecortex`),
`auto` resolves to it and `/code/query` hands the op to codeintel unchanged — real caller/callee/impact
rows and semantic `search` (new ops: `callees`, `search`), instead of the per-file symbol-count block
below. Sky Tower calls a running `codeintel serve-http` (`code_context.codeintel_url`, default
`http://127.0.0.1:8766`; token via `CODEINTEL_TOKEN` or `code_context.codeintel_token`), else one-shot
`codeintel query --json`. `engine` is forwarded to codeintel (`graph|lsp|semantic|both|all`);
`engine: cli` still reaches the legacy graph. Prompt injection (`build_block`) still uses the `cli` block.

Two legacy backends sit behind the one proxy — pick per request with `"engine": "graph" | "lsp" | "both"`
(omit → the `code_context.backend` setting decides — default `auto` (detect the installed
backend), else `off` | `cli` | `lsp` | `both`):

| Engine | Backend | Strength | Freshness | Cost | Use for |
|---|---|---|---|---|---|
| `graph` | codebase-memory-mcp (whole-repo index) | breadth — whole repo | can **lag** recent edits (advisory; self-heals via `maybe_reindex`) | fast every call | "who calls X", impact, blast radius, architecture |
| `lsp` | Serena (LSP, no index) | precision — one symbol's exact defn/refs | **always fresh** | ~1-min warm-up **once** per project, then fast | a specific symbol, **especially right after an edit** |
| `both` | union of the two | breadth + precision | mixed | slowest | need both and can wait |

The `lsp` backend boots ONE long-lived Serena MCP session **server-side** on first use
(`runner/code_context_lsp.py`), so the FIRST `engine=lsp` query for a project returns `null`
(~1 min warm-up → degrade to Grep); later calls are fast, and the session is torn down on root
change / exit. Serena is ALSO wired as a direct agent MCP tool via
`src/sky_tower_data/adapters/*/_mcp/serena.json` (independent of the proxy). Fallback when the FSM
server isn't running: query the graph directly (`codebase-memory-mcp cli <tool> …`).

**Code-intelligence setup on a new machine.** Both `/code/query` backends are **external tools —
NOT in this repo and NOT pip/npm deps** — but code-intel **defaults to `auto`** (`_resolve_backend`):
it probes `shutil.which` and turns on whichever backend is installed (`codebase-memory-mcp` on PATH
→ `graph`; else `uvx` → `lsp`; else `none`). So on a fresh machine it just-works once a backend is
present — **no manual toggle**. It stays **optional**: with neither tool, every caller safely
degrades to Grep/Read. Per-project graph indexes cache in `~/.cache/codebase-memory-mcp/<project>.db`
(**per-machine, not git-tracked** → a fresh machine re-indexes).

- **`graph` — `codebase-memory-mcp`** (`runner/code_context_cli.py::CliProvider`, found via
  `shutil.which`): a standalone binary from **GitHub → [`DeusData/codebase-memory-mcp`](https://github.com/DeusData/codebase-memory-mcp)**
  (OS-native GitHub Releases; the Windows build here is a ~269 MB self-contained
  `…/Python313/Scripts/codebase-memory-mcp.exe`, v0.8.1). Setup: download the OS-native build from
  `…/releases/latest` onto PATH (or run its own `codebase-memory-mcp update`) → `codebase-memory-mcp
  install` (self-registers into Claude Code + Codex/Gemini/Zed/…) → `codebase-memory-mcp cli
  index_repository '{"repo_path":"<repo>"}'` (or let `maybe_reindex` / `auto_index` build it).
- **`lsp` — Serena** (`runner/code_context_lsp.py`; also a direct agent MCP tool via
  `adapters/*/_mcp/serena.json`): launched via **`uvx --from git+https://github.com/oraios/serena
  serena start-mcp-server …`**, so the only prerequisite is **`uv`/`uvx`**
  (`curl -LsSf https://astral.sh/uv/install.sh | sh`) — `uvx` auto-fetches Serena, **no binary
  download, no index** (always fresh; ~1-min cold warm-up per project).
- **Override the `auto` default** per project via app_settings (DB, **per-machine**):
  `PUT /db/settings {"code_context.backend":"off|cli|lsp|both"}` (or Studio → Settings → Code
  Intelligence). The **code default is `auto`** so it travels via git; the DB setting does not.

---

## Code architecture — SOLID rules

These rules apply to all Python in `src/sky_tower_orchestrator/` and all TypeScript in `studio/src/`. Claude Code must enforce them when writing or reviewing code.

**1. Single Responsibility — one file, one domain.**
- A blueprint file owns exactly one HTTP domain (messages, tasks, artifacts, runs, goals, settings).
- A module file owns exactly one concern (DB queries, embeddings, output parsing, …).
- **Hard limit: 400 lines per file.** If a file approaches this, split it before adding more code.
- **Gated in CI** by `scripts/check_file_size.py` (lint `consistency` job) as a *ratchet* against
  `scripts/file_size_baseline.txt`: the 18 files already over the limit are frozen at their current
  size and may only shrink. A NEW oversized file fails, and so does **growing an already-oversized
  one** — which is rule #2 mechanically enforced. Adding a new file is always allowed. When a
  baseline file drops to 400 or under, the check fails until you run
  `python3 scripts/check_file_size.py --update`, so the debt can never silently creep back.

**2. Open/Closed — extend by adding files, not by growing existing ones.**
- New endpoints → new file in the correct domain subpackage. Never append to an already-large file.
- New query type → new file under `db/queries/`, not a longer `comms.py`.

**3. Layer dependency rule (no upward imports).**
```
db/ → (nothing internal)
runner/ → db/
supervisor/ → db/, runner/
http_server/ → all (lazy imports inside route handlers only)
```
- Imports that violate this direction are architecture bugs, not style issues.
- All supervisor/db imports inside Flask route functions (`from X import Y` inside the `def`), never at module top-level — prevents circular imports and keeps startup fast.

**4. Blueprint domain map — where each route family lives.**
```
blueprints/
  core/       health, fsm (FSM lifecycle)
  runner/     api (runner control), streams (SSE)
  flows/      defs (flow CRUD), stage_configs (per-stage overrides)
  catalog/    items (file-tree catalog)
  skills/     editor (skill notebook routes)
  comms/      messages, directives, tasks, tasks_claim, tasks_status, tasks_floor, artifacts, runs, goals, settings, context (board subsystems)
  ops/        telemetry, menu, db_api, chat, export (operational/infra)
  code/       query (codebase-intelligence query)
  hq/         context (GET /hq/context — board packet, for inspection) · prompt (POST /hq/prompt — the HQ copilot's model turn: system prompt + board packet + message, or a redirect for an action request; with enabled_actions, the operator turn + the function definitions offered) · actions (GET /hq/actions catalog, PUT /hq/actions/available) · actions_run (POST /hq/actions/check|run|report — operator proposals → confirm cards → execution through the real routes + audit)
  control/    runs_read (unified run read API: GET /runs, /runs/<id>) · runs_control (POST /runs/<id>/stop — run_id-addressed stop · POST /runs/<id>/<action> for pause|resume|advance|reroute|retry|abort — run_id-addressed control, mirrors /runner/* — board-lock runs support only abort)
  chief/      session (POST /chief/open — open the project's chief agent, 201 / 409 if one is open · POST /chief/close — close it and kill its tab · GET /chief/session?project_root= — is one open; open and close refuse a live run token) · human (POST /chief/human-messages — the chief's UserPromptSubmit hook, `sky_tower_hooks.chief_prompt`, records the prompts that reach the tab as typed; needs the session's hook secret and claude session id, and a chief token cannot call it) · hook_secret (POST /chief/hook-secret {run_id} — Studio's main process claims a claude chief's hook secret once, tokenless; 200 once, 409 and the chief closed on a second claim, 404 unknown/closed/codex, 403 any run token) · notices (GET /chief/notices?project_root= — the runs a chief started that ended and are unread, with status, outcome, error, cost and open questions to the person · POST /chief/notices/read — mark them read; refuses a run token, a chief's included)
```
A new endpoint goes into the matching domain file. If no domain matches, create a new domain file — do not add it to an unrelated file.

**5. Shared helpers belong in `_helpers.py`, not copy-pasted.**
- Constants, regex, and pure utility functions shared across files in a subpackage → `<subpackage>/_helpers.py`.
- Never duplicate a helper across files.

---

## Commit policy

- **Never push to master without explicit user request.**
- Always confirm branch target before pushing.
- Plans go in `tower/features/<feature>/` (feature-centric layout — files directly under the feature dir, no `plans/` subfolder), never bare `plans/<feature>/`. Legacy `tower/plans/<feature>/` is still resolved for back-compat, but new plans do NOT go there.
- `studio/*.tsbuildinfo` files are build artifacts — do not commit them.

---

## Documentation sync

**When you change code, update the matching *living* doc in the same change.** These docs are contracts about the *current* codebase and are loaded into agent context — drift silently misleads both humans and agents.

| Code you touched | Living doc to check |
|---|---|
| Root behavior / architecture / pipeline | this `CLAUDE.md` |
| Frontend (Electron/React) | [studio/CLAUDE.md](studio/CLAUDE.md) |
| Data / adapters / skills / composition | [src/sky_tower_data/CLAUDE.md](src/sky_tower_data/CLAUDE.md) |
| FSM / orchestrator / HTTP / supervisor | [src/sky_tower_orchestrator/CLAUDE.md](src/sky_tower_orchestrator/CLAUDE.md) |
| User-facing behavior / install / value | `README.md`, [docs/WHAT_IS_SKY_TOWER.md](docs/WHAT_IS_SKY_TOWER.md) |

- **Verify-then-fix, don't rewrite:** check each claim against the code and change only what's demonstrably stale — a blind rewrite introduces drift instead of removing it.
- **Records are off-limits:** `tower/features/*/SPEC.md`, retros, `pipeline-walkthrough/`, and `.archive/` are point-in-time records — never "sync" them to current code.
- A doc fix rides in the **same commit** as the code change it describes, not a separate pass.

---

## Telemetry

**Billing authority — the spawn gate, run-keyed, adapter-agnostic.** Every runner spawn
(any adapter) flows through ONE chokepoint: `POST /runner/terminal/result`
(`blueprints/runner/api_lifecycle.py`). That handler parses the CLI stdout with the
**spawn-time adapter** (sent by `terminal.ts`, not the racy live `current_adapter`) and
writes the authoritative `BILLING_UPDATE` for THAT run via `_patch_last_agent_done(...,
run_id=…)` — so the invocation projection folds the REAL cost/tokens onto the run's
`AGENT_DONE`, overriding the agent's (often-wrong) self-estimate. claude → real
`total_cost_usd`; codex → tokens (cost estimated downstream). This fires reliably even
when the supervisor's own `_reconcile_billing_now` races run completion (which is why
consultation codex stages + the no-subagent planner used to show `$0`).

**Every run gets a row, even one that self-reports nothing.** `BILLING_UPDATE` *patches an
existing* `AGENT_DONE`; a run that writes none has nothing to patch → no projected invocation →
it never appears in the Monitor's RECENT list and its cost is lost. This bit the board
**evaluator** + **consolidate** runs (their `planning/evaluate` / `planning/consolidate` skills
lacked the `completion-report` fragment, unlike every other terminal emitter). Two fixes close
it: (1) both skills now compose `completion-report`, and `supervisor/board_run.py`
(`_inject_board_prompt_vars`) substitutes the `<fsm_feature>`/`<feature_path>` placeholders it
needs (board runs bypass `fsm_compose`); (2) a safety net — `supervisor/terminal.py`
(`_synthesize_agent_done_if_missing`) writes a synthetic `AGENT_DONE` for any **executor-owned**
run (board/single/loop) whose agent self-reported none, keyed by `run_id` and run *before*
`_reconcile_billing_now` so the `BILLING_UPDATE` folds onto it (not a stale same-feature event).
So a missing `completion-report` no longer means "vanished + unbilled."

**Run TYPE is a stamped column, not a guess.** The Monitor's RECENT list buckets finished runs
into `flow` / `single` / `loop` / `consult`, but the invocation's `scope_tier` (feature/project/global) is the
board tier, not the run type — so board/single runs used to mis-bucket as `flow`. Now
`agent_invocations.category` carries the real type, stamped INTO the `AGENT_DONE` event (so it
survives the startup backfill): `completion-report` writes `<run_category>`, substituted to `flow`
by `fsm_compose._inject_prompt_vars` (default) and to `single` by
`board_run._inject_board_prompt_vars`, and to `consult` by `consult_run` for a role
consultation; Fix A's synthetic `AGENT_DONE` stamps `single` (or `loop` for
`flow=='goal-loop'`, `consult` for `flow=='consult'`). The projection guards it to the valid set (an unsubstituted placeholder →
NULL), and `useRecentEngines` prefers it, falling back to the old `scope_tier` heuristic only when
NULL.

Stop hook (`src/sky_tower_hooks/stop_telemetry.py`) is now a **fallback for INTERACTIVE claude
only**. It fires after every Claude Code session, but runner spawns carry
`SKY_TOWER_GATE_BILLED` (set in `terminal.ts` for `runnerTabMeta` tabs), so the hook **skips
them** — it would otherwise double-bill / mis-attribute (it can only guess the target via
"the most recently active feature", racy under concurrent/goal runs). Interactive claude
(no runner tab, no result callback) has no other cost source, so the hook still bills it:
reads the session usage from stdin, finds the active feature, appends a `BILLING_UPDATE`.
Always exits 0 — telemetry failure never blocks the user.

**`agent_invocations` is a projection of the `AGENT_DONE` event stream** (telemetry-reconciliation).
The DB-explorer roll-up (`/db/rollup`), header strip (`/db/stats`), feature cards
(`/db/features`), per-flow rollup (`/db/runs/<run_id>/cost`) and cost chart
(`/telemetry/trends`) all read `agent_invocations` — but the authoritative per-agent
cost/tokens live in `fsm_events` (each agent writes `AGENT_DONE`; the stop hook /
reconciliation window appends a `BILLING_UPDATE` that **supersedes** it). So the
projector (`db/queries/invocation_projection.py`) writes exactly one invocation row
per `AGENT_DONE`, keyed by its `fsm_events.seq` (`source_seq`), with the superseding
`BILLING_UPDATE` folded in (billing wins when priced — never summed, so no
double-count). It runs two ways: a **live hook** in `append_event` (every
`AGENT_DONE`/`BILLING_UPDATE` write projects immediately) and an **idempotent startup
backfill** (`_run_migrations` → `backfill_invocations_from_events`). Editor/chat
one-shots posted via `/db/invocation` (feature `"(project)"`, no event) keep
`source_seq IS NULL` and are a disjoint, untouched population. Because of this, the
writers in `runner/telemetry.py` (`project_agent_done`, called with
`write_invocation=False`) and `api_lifecycle._write_stage_telemetry` now write only the
OTel **span** (for the Traces tab) — the invocation comes from the event projection.
`/db/stats` and `/db/features` both honor `project_root` (scoped SUM/GROUP BY over the
same table), so the header total always equals the sum of the feature cards for that
project.

**Two strategies: token-counting is universal, cost is per-provider.** Tracking every CLI
spawn's usage splits into two independent layers so a rate change never disturbs token
extraction and a new engine never disturbs pricing: **Strategy A — token counting**
(`runner/output.py::extract_tokens` + the per-adapter `_TOKEN_STRATEGIES` registry: claude →
result-envelope `usage`/`modelUsage`, codex → JSONL usage event, antigravity/agy → a local
`estimate_tokens_from_text` char heuristic since it emits no usage; unknown adapter → the
claude/generic parser) answers *how many tokens*; **Strategy B — cost pricing** (`db/pricing.py`,
below) answers *how many dollars*. Adding an engine = one entry in `_TOKEN_STRATEGIES`; changing
a rate = one entry in `PRICING`. Tokens are the must-capture primitive — cost is always derivable
from them via Strategy B when the CLI reports none.

**Large claude envelopes survive the PTY tail buffer — `parse_result` truncation recovery.** A run
with heavy cache reads emits a big `--output-format=json` envelope; Studio's rolling PTY tail
(`terminal.ts`, last ~500 chunks) can drop its opening brace, so `_extract_json_payload` falls back
to an inner `modelUsage` entry and the structured parse reads cost=0 / tokens=0 — which recorded a
**headless board single-agent run at `$0`** despite a real $1.25 (the cost was right there in the
CLI's own JSON, just past the truncation point). `runner/output.py::parse_result` regex-recovers
`total_cost_usd` (or summed per-model `costUSD`) + the camelCase `modelUsage` token fields from the
raw text, firing ONLY when the structured parse yields 0 (so a full envelope is never double-counted).

**Cost is priced from tokens when the CLI reports none — `db/pricing.py` (Strategy B).** The
pricing table/`PricingRegistry`/`estimate_cost`/`infer_provider` live in
`db/pricing.py` (the layer-safe home — the projector is in `db/` and cannot import
upward into `http_server/`); `http_server/telemetry_registry.py` re-exports them for
back-compat. The projector applies a `_price_if_needed` chokepoint on every projected
row (idempotent: only fires when `cost_usd==0` and `tokens_in+tokens_out>0`; a
provider-reported or already-estimated cost is never re-priced). **Cache-aware:** both
token strategies fold cached tokens INTO `tokens_in`, so `parse_result` also returns the
cached subset (`cache_read_tokens`/`cache_write_tokens`, via `runner/output.py::extract_cache_tokens`
— claude: `cache_read`/`cache_creation`; codex: `cached_input_tokens`), every billing path
carries it on `BILLING_UPDATE` (`_patch_last_agent_done(..., **cache_tokens_of(parsed))`), and
`PricingRegistry.compute` prices it at the `CACHE_RATES` multiple of the input rate (claude read
0.1x / write 1.25x; GPT-5 family cached 0.1x). Without that a heavily-cached codex run was
overstated ~3-4x; a model with no `CACHE_RATES` entry keeps the flat price. Per-adapter behavior:
`codex exec --json` (JSONL events on stdout) never reports a dollar cost, so its token
strategy (`runner/output.py::_codex_tokens` → `_codex_usage`) scans the stream for a
token-usage event (defensive — the exact field shape is unconfirmed, several layouts are
tolerated) and the chokepoint estimates cost from those tokens (`cost_source="estimated"`);
`agy` (Antigravity) reports no usage, so its strategy estimates output tokens locally and the
chokepoint prices them, while a genuinely token-less row is marked
`cost_source="unavailable"` rather than a misleading `$0`. `model`/`run_id` are now
threaded into `BILLING_UPDATE` (`runner/events.py::_patch_last_agent_done` →
`supervisor/terminal.py::_reconciliation_window`) so the projected row's `provider` and
`run_id` columns get stamped even when the originating `AGENT_DONE` didn't carry them. `model`/`run_id` are now
threaded into `BILLING_UPDATE` (`runner/events.py::_patch_last_agent_done` →
`supervisor/terminal.py::_reconciliation_window`) so the projected row's `provider` and
`run_id` columns get stamped even when the originating `AGENT_DONE` didn't carry them.

**Renderer one-shots (editor Diagram/Analyze) get the same codex treatment via a parallel
path**, because they post to `/db/invocation` (`source_seq NULL`) and so bypass the event
projector + its `_price_if_needed`. Two mirrors close the gap: (1) the Studio spawn gate parses
the codex stream itself — `studio/src/main/ipc/codexJson.ts::parseCodexResult` (mirror of
`_codex_usage`) so a codex one-shot reports tokens instead of `0`; (2) the one-shot writer
`runner/telemetry.py::project_agent_done` estimates cost from those tokens via
`db/pricing.py::estimate_cost_for` — keyed by the **adapter slug** (`codex`→`gpt-5` family),
since a one-shot spawns with no explicit `--model`. Same outcome: codex → `cost_source="estimated"`,
token-less agy → `"unavailable"`.

**Spawn-parse-unification — the server is the single telemetry parser.** The two-parser design
above (Python `parse_result` for runner spawns; Studio `parseClaudeJsonResult`/`parseCodexResult`
for one-shots) is why **claude editor one-shots recorded `$0`**: the *Studio* parser bailed to
`null` when a large envelope overflowed the PTY tail buffer (the `"type":"result"` marker fell off
the front) — the same truncation the Python parser now regex-recovers. Closed on both sides: (1)
`parseClaudeJsonResult` (`claudeJson.ts`) gained the same regex recovery (`recoverClaudeUsage`,
using the once-per-run camelCase `modelUsage` token fields, never the per-turn snake `usage`, so
stream-json never double-counts); (2) more fundamentally, `terminal.ts` now sends the **raw
`stdout_tail`** on the `/db/invocation` post, and `db_api_invocation.py` parses it with the **one**
robust server parser (`runner/output.py::parse_result`) and PREFERS it over the client-parsed
cost/tokens (kept only as a fallback). So the same parser (incl. truncation recovery) now backs
BOTH the runner path (`/runner/terminal/result`) and the one-shot path (`/db/invocation`); the
Studio parsers remain for the live terminal display.

<!-- codeintel-map-start -->
@AGENTS.md
<!-- codeintel-map-end -->