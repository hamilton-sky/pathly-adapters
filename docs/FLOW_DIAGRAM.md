# Sky Tower Adapters Flow Diagram

How a user invokes Sky Tower from each supported host, what install produces, and
where files land.

> **Primary runtime is headless, board-driven orchestration.** Sky Tower's design center is the
> Studio **Start** button: `POST /runner/start` → the supervisor drives the FSM and spawns each
> pipeline stage as a **visible PTY tab**, agent-by-agent, with no human in the per-step loop,
> while a human supervises through the Command Center board (goals → task-DAG → executors). The
> per-host `/tower` invocations below are the **interactive (secondary)** affordance. See
> [WHAT_IS_SKY_TOWER.md](WHAT_IS_SKY_TOWER.md).

## Host Entry Points

The interactive entry points below are the **secondary** affordance — the primary path is the
headless Studio runner above. Sky Tower exposes four interactive entry points:

- Claude Code: via the `/tower` dispatcher (`/tower go`, `/tower build`, etc.) or direct skill invocations (`/go`, `/build`, `/start`, etc.)
- Codex: `Use Sky Tower ...` (natural language)
- Antigravity: `/tower ...` slash commands (Gemini CLI layout)
- Sky Tower: `tower-studio`, then use Canvas, Plan, Monitor, Conductor,
  and Terminal inside the local desktop UI.

`tower-setup` is the install-time CLI only — it deploys agents and skills; it is not a runtime workflow command.

```mermaid
flowchart TD
    A[plain-English request] --> B{host}
    B --> CC["Claude Code\n/tower <subcommand>\nor /skill-name directly"]
    B --> CX["Codex\nUse Sky Tower <request>"]
    B --> CP["Copilot\nCopilot-native skill invocation"]
    B --> AG["Antigravity\n/tower <subcommand>"]
    B --> ST["Sky Tower\nConductor + Canvas + Monitor"]

    CC --> CA[claude adapter\n~/.claude/agents/ + ~/.claude/skills/]
    CX --> XA[codex adapter\n~/.codex/agents/ + ~/.agents/skills/]
    CP --> PA[copilot adapter\n~/.vscode/extensions/tower/agents/ + skills/]
    AG --> AA[antigravity adapter\n~/.gemini/antigravity-cli/agents/ + skills/]
    ST --> FS[tower-fsm-http\nproject tower/features/**\nwindow.tower.terminal]
```

## Install Flow

```mermaid
flowchart TD
    A[tower-setup] --> B[detect.py\nscans for host tools]
    B --> C{detected hosts}
    C --> D[Claude Code]
    C --> E[Codex]
    C --> F[Copilot]
    C --> AG[Antigravity]
    D --> G[stitch.py\ncore/ + claude/_meta/*.yaml]
    E --> H[stitch.py\ncore/ + codex/_meta/*.yaml]
    F --> I[stitch.py\ncore/ + copilot/_meta/*.yaml]
    AG --> J2[stitch.py\ncore/ + antigravity/_meta/*.yaml]
    G --> J[materialize.py\n→ ~/.claude/agents/\n→ ~/.claude/skills/]
    H --> K[materialize.py\n→ ~/.codex/agents/\n→ ~/.agents/skills/]
    I --> L[materialize.py\n→ VS Code agents folder]
    J2 --> M[materialize.py\n→ ~/.gemini/antigravity-cli/agents/\n→ ~/.gemini/antigravity-cli/skills/]
```

## What Files Get Deployed Where

### Claude Code

```text
~/.claude/
├── agents/                    ← 14 stitched behavioral contracts
│   ├── builder.md
│   ├── reviewer.md
│   ├── architect.md
│   └── ... (11 more)
├── skills/                    ← stitched skill files (nested: each skill is a folder)
│   ├── tower/
│   │   └── SKILL.md           ← main dispatcher
│   ├── tower-build/
│   │   └── SKILL.md
│   ├── tower-review/
│   │   └── SKILL.md
│   ├── tower-team/
│   │   └── SKILL.md
│   ├── tower-test/
│   │   └── SKILL.md
│   ├── tower-commit/
│   │   └── SKILL.md           ← transition-action (spawned by orchestrator)
│   ├── tower-archive-artifacts/
│   │   └── SKILL.md           ← transition-action (spawned by orchestrator)
│   └── tower-*/              (one folder per sub-skill, all prefixed)
└── plugins/tower/
    └── templates/tower plan/
        └── *.template.md
```

Source: `src/sky_tower_data/adapters/claude/_meta/*.yaml` + `src/sky_tower_data/core/` content
Plugin manifest: `src/sky_tower_data/adapters/claude/.claude-plugin/plugin.json`

### Codex

```text
~/.codex/
├── agents/                    ← stitched optional named role contracts (.toml)
└── plugins/tower/            ← local plugin bundle, templates, flows, skill copies

~/.agents/
└── skills/                    ← stitched Codex skills (natural language, not slash commands)
```

Source: `src/sky_tower_data/adapters/codex/_meta/*.yaml` + `src/sky_tower_data/core/` content
Plugin manifest: `src/sky_tower_data/adapters/codex/.codex-plugin/plugin.json`
Public marketplace metadata: `.agents/plugins/marketplace.json`

### Copilot

```text
VS Code agents folder/
└── stitched agent + skill files (Copilot-compatible format)
```

Source: `src/sky_tower_data/adapters/copilot/_meta/*.yaml` + `src/sky_tower_data/core/` content

## Host-Specific Invocation

### Claude Code

All Sky Tower commands go through the `/tower` dispatcher. Sub-skills are installed
with a `tower-` prefix so they never collide with other tools' slash commands.

```text
Command                   Purpose
──────────────────────────────────────────────────────────────────────
/tower start             welcome screen + journey map
/tower go                director routes intent (describe what you want)
/tower build             implement next conversation (auto-detects feature)
/tower storm             brainstorm with architect
/tower plan              create/update feature plan (auto-detects feature)
/tower goalize           create a goal + task-DAG from chat (interactive)
/tower review            code review
/tower test              run acceptance tests (auto-detects feature)
/tower debug             investigate a bug
/tower explore           explore codebase (explorer + scout-flow)
/tower po                clarify requirements with PO
/tower meet              consult a role mid-flow
/tower verify*           check for stale feedback
/tower pause             pause session
/tower end               retro + archive
/tower retro             write retrospective (auto-detects feature)
/tower team              run full team pipeline (auto-detects feature)
/tower scout-path        targeted code-path scout (read-only lookup)
/tower archive           archive completed feature (auto-detects feature)
/tower lessons           promote lessons from retros
/tower prd-import        import a PRD file
/tower help              state-aware menu
/tower fix               resolve open feedback for active feature
/tower ff                fast-forward FSM to next state (skips current stage agent)
/tower back              roll back FSM one state (with confirmation)
/tower status            cross-feature dashboard (all active flows + states)
/tower log               event timeline for active or named feature
/tower design            generate DESIGN.md visual spec (after plan, before build)
```

*`/tower verify` dispatches to `verify-state` (different stem from all other `/tower <x>` → `<x>` pairs).

### Codex

```text
Use Sky Tower help
Use Sky Tower flow for checkout-flow
Use Sky Tower po for checkout-flow
Use Sky Tower to debug checkout button does nothing
Use Sky Tower to explore how checkout state flows
```

Current Codex builds do not expose `/tower` slash commands. Use explicit
natural-language invocation. If Codex replies by inspecting the current repo
instead of using Sky Tower, the plugin was not selected — retry with `Use Sky Tower ...`.
Generated skills prepend a Codex execution contract: a named Sky Tower role is used
only when exposed as callable; otherwise lifecycle work runs in the current
agent, and generic delegation is used only when requested and permitted.

### Copilot

```text
@tower start
@tower go
@tower build
@tower end
@tower help
```

Invocation syntax varies by VS Code / Copilot version. If `@tower` is not available in your
Copilot chat, try referencing the agent by name (e.g. `#tower`) or check Copilot chat settings
after install.

### Sky Tower

```text
tower-studio
```

Studio is a local UI over the same files and HTTP runtime:

- Command Center is the board — goals, task-DAGs, artifacts, decisions, questions.
- Pipeline shows the selected feature's FSM stage stepper + a global live engine board.
- DB Explorer surfaces telemetry: cost/token rollups, the event stream, and traces.
- Markdown Editor edits project markdown with one-shot AI actions (Split, Analyze, Diagram).
- Canvas reads and edits bundled + user flow YAMLs (graph + raw YAML, synced).
- Settings holds app + runtime configuration.

A floating Engines dock monitors every live CLI engine; a full Terminal hosts the PTY
tabs — mini and full views share one xterm instance per `tabId` through `xtermRegistry`
(hiding a view preserves the process; the bin action kills and removes the instance).

## tower-setup Commands

```bash
tower-setup                          # detect hosts; launch interactive menu
tower-setup --dry-run                # preview what would be written
tower-setup --apply                  # install into all detected hosts
tower-setup claude --apply           # install for Claude Code only
tower-setup codex --apply            # install for Codex only
tower-setup copilot --apply          # install for Copilot / VS Code only
tower-setup antigravity --apply      # install for Antigravity (Gemini CLI) only
tower-setup --repair                 # overwrite Sky Tower-owned files
tower-setup --force                  # overwrite all files, even non-Sky Tower-owned
tower-setup --uninstall              # remove all Sky Tower-owned files
```

Dry-run output shows: detected hosts, Sky Tower version, planned adapter writes,
existing files that would be replaced, final start command per host.

## Stitch: Core + Adapter Metadata

`src/sky_tower_data/core/skills/` contains skill *logic* in natural language. Each
adapter renders role directions for its host. Codex prepends
`adapters/codex/SKILL_EXECUTION.md`; Claude may add tool-specific spawn calls:

```
# src/sky_tower_data/core/skills/team.md
Delegate implementation to the builder agent.
Then delegate review to the reviewer agent.

# src/sky_tower_data/adapters/claude/_meta/go_skill.yaml  (adds Agent() spawn calls for Claude Code)
Spawn Agent(subagent_type="builder") for implementation.
Spawn Agent(subagent_type="reviewer") for review.
```

This keeps `core/` host-neutral. A new host adapter only needs new `_meta/` files.
