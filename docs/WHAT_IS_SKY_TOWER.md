# What Sky Tower Is

> **Sky Tower is a board-driven control plane for orchestrating *headless* multi-agent software development.** A human supervises through a visual board — setting goals, answering questions, adjudicating decisions — while an application drives AI coding agents through a governed pipeline, one step at a time, with **no human in the per-step loop**.
>
> Typing `/tower` slash-commands into a single CLI is a **secondary** affordance, not the primary product.

This document is the north star: read it first. For package layout see [SKY_TOWER_ARCHITECTURE.md](SKY_TOWER_ARCHITECTURE.md); for the install/adapter surface see [ARCHITECTURE.md](ARCHITECTURE.md).

---

## The one picture

```
        HUMAN = SUPERVISOR   (sets goals · answers questions · adjudicates)
              │  goal / decision / answer          ← NOT per-step driving
              ▼
   ╔══════════════════════════════════════════════════════════╗
   ║              THE BOARD   (comms_messages)                  ║   the substrate:
   ║   goals → task-DAG → artifacts → decisions → context       ║   everything
   ╚═══════════════╤═══════════════════════════▲════════════════╝   routes through it
                   │ decompose / dispatch       │ progress · artifacts ·
                   ▼                            │ decisions · completion
   ┌───────────────────────────────┐           │
   │  APP ORCHESTRATION (headless)  │           │
   │  supervisor loop + passive FSM │           │   the app decides each
   │  decides each next step        │           │   next step; a 'human'
   └───────────────┬───────────────┘           │   target in headless
                   │ spawn per stage / task     │   mode is an ERROR
                   ▼                            │
   ┌───────────────────────────────┐           │
   │  CLI AGENT  (claude/codex/…)   │───────────┘
   │  prompt = skill + FRAGMENTS    │   fragments ARE the wires back to the
   │  comms-post · catalog-pull ·   │   board: read/write/update context,
   │  progress-log · completion     │   post progress, report completion
   └───────────────────────────────┘
```

Read it as a loop: the human seeds the **board**, the **app** decides and spawns the next agent, the **agent** does the work and connects back to the board through **fragments**, and the app advances — repeating until done.

The same loop as a graph:

```mermaid
flowchart TB
    H["👤 Human = supervisor<br/>sets goals · answers · adjudicates<br/><i>not per-step driving</i>"]
    B["THE BOARD — comms_messages<br/>goals → task-DAG → artifacts → decisions → context"]
    APP["APP ORCHESTRATION — headless<br/>supervisor loop + passive FSM<br/>decides each next step"]
    CLI["CLI AGENT — claude / codex / …<br/>prompt = skill + FRAGMENTS<br/>comms-post · catalog-pull · progress · completion"]
    H -->|"goal / decision / answer"| B
    B -->|"decompose / dispatch"| APP
    APP -->|"spawn per stage / task"| CLI
    CLI -->|"progress · artifacts · decisions · completion<br/>(fragments ARE the wires back)"| B
    B -.->|"context read into every prompt"| APP
```

---

## 1. The board is the substrate

Everything in Sky Tower is mediated by a DB-backed message board (`comms_messages` + `comms_artifacts`, served at `/comms/*`). It is the Studio **Command Center** surface and is injected into every agent prompt as governance + semantic context.

```
   GOAL  ──decompose──►  TASK-DAG  ──run──►  ARTIFACTS + DECISIONS  ──►  CONTEXT
 (type=goal,           (type=task,         (type=artifact,            (read back into
  executor=            depends_on,          decision, warning,         every agent's
  single|loop|team)    claim/complete/fail)  question, status)          next prompt)
```

- A **goal** is decomposed into a **task-DAG** (dependency-ordered `type=task` rows).
- An **executor** (`single` · `loop` · `team`) drains the DAG — the board *is* the queue, not an agent's memory.
- Agents post **artifacts, decisions, discoveries, warnings, and progress** back to the board; the board is read back into the next agent's prompt. No agent is blind to what came before.

```mermaid
flowchart LR
    G["GOAL<br/>type=goal<br/>executor = single | loop | team"]
    G -->|decompose| DAG
    subgraph DAG["TASK-DAG · type=task · depends_on"]
      direction LR
      T1["task 1"] --> T2["task 2"]
      T1 --> T3["task 3"] --> T4["task 4"]
    end
    DAG --> EX{"executor<br/>drains the DAG"}
    EX -->|single| S["one agent drains<br/>the whole DAG"]
    EX -->|loop| L["supervisor owns the frontier<br/>≥1 worker, one per lane"]
    EX -->|team| TM["FSM flow per task<br/>build → review → test"]
    S --> ART["artifacts + decisions<br/>→ board → context"]
    L --> ART
    TM --> ART
```

The human's role here is **supervisory**: create goals, answer non-blocking questions, adjudicate escalations — outside the per-step loop.

**Several builders at once.** In a `loop` goal, tasks that declare different files build side by side in your working tree. A task that would write the same files as another (or declares none) builds in its own git worktree, and the supervisor, never an agent, merges those one at a time, behind your build command when you set one. No agent resolves a merge conflict: the task is rebuilt once from the new head, and a second conflict parks the run for you. The result arrives in your tree as uncommitted changes.

### 1a. Two axes of "layering" — don't conflate them

Sky Tower is a **blackboard system** in the classic sense (Hearsay-II / BB1): one shared board for
knowledge, knowledge-source agents that connect back through fragments, and a separate control
component (the passive FSM + supervisor loop) that decides what runs next. The board is the shared
*knowledge/context* memory — with one important split: the authoritative per-stage **result** signal
(`AGENT_DONE`, written by the mandatory `completion-report` fragment via `/runner/event`) lives in
the separate **`fsm_events`** control-event stream that the supervisor reads as the stage outcome. So
"everything is on the board" is true for *knowledge/context*; *control/result* state lives in
`fsm_events`. Both matter for auditability.

**One qualification — direct sub-agent delegation.** The pure "agents never call each other" model
holds for the headless `single`/`loop` executors, where the supervisor spawns each agent as a fresh
CLI process and all state flows through the board. But on **spawn-capable hosts** (the `team`
executor / Claude Code's Task capability), composed skills include the `spawn-rules` fragment, which
tells an orchestrating agent to spawn `builder`/`reviewer`/`scout` **sub-agents directly** (up to 4
at once). That is a real **agent-to-agent invocation tree**, not solely board-mediated flow — the
spawned workers still post to the board, but the *invocation and result* can travel parent→child
outside it. So auditability via "everything is on the board" is strongest in `single`/`loop` and
partial under `team`.

Within that, the word "layer"/"scope" gets used for **three distinct things that compose
differently**. Keep them apart:

| | **Abstraction levels** | **Board tiers** | **Ability / skill scopes** |
|---|---|---|---|
| Ladder | `task → goal` (within one board) | `feature → project → global` (across boards) | `project → global` (files) |
| Backed by | `goal_id` / `type` / `depends_on` | the **`board`** column (tier) + **`scope`** column (the board-instance key: feature name / project_root / `global`) | `tower/abilities/`, `~/.sky-tower/abilities/`; composition |
| Compose rule | **decompose downward, roll up as a read-model** — a goal decomposes into a task-DAG; completion *aggregates* by a computed rollup (`get_goals_with_rollup`), **not** an automatic goal-state write (`complete_task` only sets the task's `task_status`; no upward "goal done" transition exists today) | **aggregate across tiers** — `retrieve_board_context` deliberately unions feature+project+global, with feature priority + stricter cross-tier relevance cutoffs | **override by nearest scope** — a project ability shadows a global one of the same id |
| Blackboard? | **Partly** — the abstraction ladder + downward decompose (`goal_decomposer`) are real; the upward "completion" is a computed rollup view, not a state-writing KS | **Yes** — cross-board context union is a KS reading several panels | **No** — this is lexical scoping / prototype-chain override, a *composition input*, not the board |

Two traps this dissolves:

- **Board tiers do NOT override — they aggregate.** `retrieve_board_context`
  (`runner/comms_context.py`) enables feature, project, *and* global boards by default and collects
  from all three. The **override** ("nearest scope wins") belongs to **abilities/skills** — files, a
  composition input — not to the message board.
  - **The relevance cutoff gates only *scored semantic* matches.** Feature-priority + per-tier cosine
    cutoffs (`{feature:0.75, project:0.55, global:0.50}`) keep tangential cross-tier items out **when
    an embedding is present**. Two deliberate exceptions bypass that gate: (1) **governance** —
    pending decisions + active escalations are injected *unconditionally* across all tiers ("always
    applies — do not override"), and a *binding* decision (a standing order) stays in the prompts of
    the roles it targets after it is acknowledged, read from the project board whatever the run's tier
    toggles say (only the chief's `POST /comms/directives` creates one, `/comms/edit` refuses to
    rewrite one, only a chief's token supersedes one and nobody deletes one, and a hydrated
    `BOARD.json` row never carries the flag, so a fresh clone loses its standing orders and the chief
    posts them again); (2) **recency fallback** — when embeddings are unavailable, unscored
    cross-tier rows are kept so cross-tier context isn't starved. So "only genuinely-close cross-tier
    items" is true for semantic matches, not for governance or the no-embedding path.
- **A board instance is the `(board, scope)` PAIR, not `scope` alone.** `board` is the tier;
  `scope` is the instance key (and `global`'s scope value is literally `global`). Isolation therefore
  requires matching **both** columns — a `scope`-only filter can mix records when two tiers share a
  `scope` value. Because `board`, `scope`, and `goal_id` are all plain columns on the **one flat
  `comms_messages` table**, a board boundary is a **query predicate, not a structural wall**: the
  invariant is "every read targets the intended `(board, scope)` pairs," *not* "never cross tiers"
  (crossing, relevance-gated, is the feature).

A fuller blackboard-lens critique + the open invariants this implies live in
[`tower/project/explorations/blackboard-architecture-assessment/ASSESSMENT.md`](../tower/project/explorations/blackboard-architecture-assessment/ASSESSMENT.md).

---

## 2. How a headless run actually works

The FSM is a **passive decision layer** — it computes *what to do next* (state, role, prompt, which CLI) but **never launches a process**. A separate **supervisor loop** owns execution.

```
  supervisor loop                         FSM (passive)              CLI agent
  ───────────────                         ───────────                ─────────
   │  POST /next_action  ───────────────►  compute next state,
   │                                       role, prompt, adapter
   │  ◄───────────  agent_hint.instructions (a COMPLETE prompt) + preferred_adapter
   │
   │  spawn the chosen CLI headlessly  ──────────────────────────►  run the agent
   │  (prompt injected via -p argv;                                  (writes files,
   │   TERMINAL_SPAWN tells Studio to                                 posts to board,
   │   open a PTY for the stage)                                      writes AGENT_DONE)
   │  ◄──────────────────────────────────────────────────────────  PTY exits
   │
   │  read AGENT_DONE.summary (authoritative result)
   │  POST /complete_stage  ────────────►  resolve gates / feedback,
   │                                       compute next state
   └───────────────────────────────────  ...repeat until DONE
```

Key facts (each independently confirmed by reading the code):
- The supervisor decides every next step; **a `human` target in headless mode is treated as an error** (`cannot block waiting for human in headless mode`).
- The agent's semantic result is **`AGENT_DONE.summary`** written to the DB by the agent itself (via the `completion-report` fragment) — *not* scraped from stdout. Stdout is only used for `session_id` + `cost_usd`. The same fragment writes an explicit **`AGENT_DONE.outcome`** (`success`/`failed`, + `error`) — the supervisor treats a clean process exit with `outcome:"failed"` as a task failure, not a success (silent-failure guard).
- The same flow is **adapter-agnostic**: different stages can route to different CLI back-ends (`claude`, `codex`, …) via the flow's `adapter_map`.

The full `team` pipeline the FSM walks (trimmed flows like `team-build`, `consultation`, `debug`, and `quick-fix` are subsets or reshapes of it — and a user can author any flow in the Canvas):

```mermaid
stateDiagram-v2
    direction LR
    [*] --> STORMING
    STORMING --> PLANNING
    PLANNING --> DESIGNING
    DESIGNING --> BUILDING
    BUILDING --> REVIEWING
    REVIEWING --> BUILDING: review fails → route to owner
    REVIEWING --> TESTING
    TESTING --> BUILDING: test fails
    TESTING --> RETRO
    RETRO --> DONE
    DONE --> [*]
```

Failure feedback is **routed to the role that owns the root cause** (a design flaw → architect, a scope gap → po/planner) which fixes its artifact before the builder re-implements — not blindly bounced back to the builder.

---

## 3. Fragments: how agents connect to Sky Tower

An agent's prompt is **composed**, not hand-written: a stage **skill body** is stitched together with reusable **fragments** at the moment the stage runs (`compose_skill`, manifest `composition.yaml`, DB-overridable via `skill_composition`).

**Fragments are the un-editable system-prompt layer** — the wires every agent uses to talk to Sky Tower. They own all the board CRUD, context retrieval, progress, and completion:

| Fragment | What it wires the agent to do |
|---|---|
| `comms-post` | **write** to the board — decisions, discoveries, warnings, artifacts, questions |
| `catalog-pull` | **read** board/catalog context on demand (artifact sections) |
| `code-query` | ask Sky Tower's **code graph** (`POST /code/query`) — symbols, callers, impact — before Grep; safe-nulls to Grep when the backend is off |
| `progress-logging` | emit **phase telemetry** (`PHASE_START`/`PHASE_DONE`) mid-run |
| `completion-report` | write the **authoritative result** (`AGENT_DONE`: summary, tokens, cost) |
| `feedback-protocol` | honor the feedback-file gate + escalation routing |
| `spawn-rules` | delegate to sub-agents (gated on adapter `can_spawn`) |
| `scout-choreography` | three-phase parallel context gathering |
| `board-init` | seed a new board / feature with its initial context |
| `board-start-context` | inject the board's starting context block at run start |
| `task-dag-post` | post decomposed tasks as a `depends_on` DAG (planner path) |
| `artifact-register` | register a produced file as a board artifact |
| `artifact-transform` | transform / derive an artifact (summarize, split, analyze) |
| `client-file-output` | capture engine output via a file, not the stdout tail |
| `consult` | mid-flow consultation with another role |

> The standing goal: **every prompt that Sky Tower sends to a CLI should flow through these fragments**, so all agents connect to the board the same way. (This was the *Unified CLI Composition* initiative — now largely shipped; design archived under `tower/features/.archive/unified-cli-composition/` + `unified-cli-finish/`.)

---

## 4. Two delivery modes (and which is primary)

| Mode | Trigger | How the prompt reaches the CLI | Skill files on disk? | Role |
|---|---|---|---|---|
| **Runner (headless)** | Studio Start / board run / goal execute | supervisor composes the full prompt and injects it via `-p` argv | **No** — assembled in Python at runtime | **PRIMARY** |
| **Interactive** | A human types `/tower build` | the CLI reads `~/.claude/skills/tower-*.md` | Yes — `tower-setup --apply` writes them | secondary |

In runner mode Sky Tower is the single source of truth for prompt content; the CLI receives the complete prompt and exits. The interactive on-disk skills exist for humans who want to drive a single CLI by hand — useful, but not the design center.

> **Why this matters for the docs:** the pip package's job (`tower-setup`) is to *install the interactive skill files*, which historically made the docs read interactive-first. The engine — supervisor, FSM, board, executors, Studio — is built headless-first. This document corrects the framing: **headless board-orchestration is the goal; interactive is the add-on.**

---

## 5. Core concepts (glossary)

- **Board** — the `comms_messages` substrate; the Command Center surface; injected into every prompt.
- **Goal → Task-DAG → Executor** — a goal decomposes into a dependency-ordered task DAG, drained by a `single` / `loop` / `team` executor.
- **Feature** — the unit of work (`project_root` + feature key); its state + artifacts live directly under `tower/features/<feature>/` (STATE.json, plan docs, `feedback/`, `goals/`, …). Legacy features under `tower/plans/<feature>/` are still resolved for back-compat.
- **FSM** — the passive pipeline brain (`PLAN → DESIGN → BUILD → REVIEW → TEST → RETRO → DONE`); computes the next step, never spawns.
- **Supervisor** — the loop that actually drives: poll FSM → spawn the stage's CLI → read the result → advance.
- **Adapter** — a CLI back-end (`claude`, `codex`, `copilot`, `antigravity`); the same flow can route stages to different adapters.
- **Skill** — a per-stage workflow body; **Fragment** — a reusable prompt block composed onto skills.
- **Agent role** — director, architect, planner, po, builder, reviewer, tester, designer, explorer, … (contracts in `core/agents/`).
- **Rigor** — `nano` / `lite` / `standard` / `strict`: how much of the pipeline runs.

---

## The vision this is building toward

A user can **define, analyze, and create** agents, skills, and multi-agent flows in any shape — with help from CLI-spawning agents — drive them with **visual control through the board**, and **monitor them at runtime**. The board is the control plane; the agents are interchangeable workers; fragments are how they stay connected to Sky Tower.
