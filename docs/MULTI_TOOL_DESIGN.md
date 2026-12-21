# Multi-Tool Architecture Design

Sky Tower is no longer a Claude-only file layout. The current repository already
uses a core-plus-adapters structure so the same workflow contracts can be
packaged for Claude Code, Codex, the Python CLI, and future hosts.
Sky Tower is the local desktop surface over the same project files and FSM
HTTP runtime; it is not a separate workflow source of truth.

> **Primary runtime is headless, board-driven orchestration** — the Studio Start button /
> supervisor drives each host headlessly, injecting the composed prompt via argv. The per-host
> **User invocation** column below is the **interactive (secondary)** affordance, not Sky Tower's
> design center. See [WHAT_IS_SKY_TOWER.md](WHAT_IS_SKY_TOWER.md).

## Current Structure

```text
sky-tower/                 ← repo root (single package)
├── src/
│   ├── install_cli/             ← Python CLI: detect, stitch, setup_command
│   ├── sky_tower_orchestrator/     ← FSM engine package (HTTP server, supervisor, comms board)
│   ├── sky_tower_hooks/            ← Hook scripts deployed by installer into host tool settings
│   └── sky_tower_data/             ← installed package data
│       ├── core/                ← single source of truth (tool-agnostic)
│       │   ├── agents/          ← grouped: building/, planning/, quality/, research/, support/
│       │   ├── skills/          ← grouped: controls/, development/, planning/, team/, utilities/, …
│       │   ├── flows/           ← nine .flow.yaml definitions
│       │   ├── design/          ← UI/UX design subsystem
│       │   └── templates/plan/
│       └── adapters/            ← thin tool-specific wrappers
│           ├── claude/
│           ├── codex/
│           ├── copilot/
│           └── antigravity/
├── docs/
└── pyproject.toml
```

## Source Of Truth

- Shared workflow behavior belongs in `src/sky_tower_data/core/skills/`.
- Shared role behavior belongs in `src/sky_tower_data/core/agents/`.
- Plan file structure belongs in `src/sky_tower_data/core/templates/plan/`.
- Host metadata belongs under the matching adapter in `src/sky_tower_data/adapters/<tool>/_meta/`.
- Python runtime code belongs in `src/install_cli/`, not in `core/`.

Adapters should stay thin. They load or wrap core content, add host-specific
metadata, and expose the host-native invocation style.

## Current Adapters

Each adapter exposes a host-native **interactive** invocation (below). In the **primary** runner mode the supervisor injects the composed prompt via argv instead — the user does not type these.

| Adapter | User invocation (interactive/secondary) | Files |
|---|---|---|
| Claude Code | `/tower <request>` or `/path <request>` (slash commands) | `src/sky_tower_data/adapters/claude/` |
| Codex | `Use Sky Tower <request>` or `Sky Tower <request>` (natural language) plus `tower-fsm-call` for HTTP lifecycle steps | `src/sky_tower_data/adapters/codex/` |
| Copilot | Native skill invocation (VS Code Copilot agent spec; skills are native as of Aug 2025) | `src/sky_tower_data/adapters/copilot/` |
| Antigravity | `/tower <request>` slash commands (Gemini CLI layout); models: `gemini-2.5-pro` / `gemini-2.5-flash` | `src/sky_tower_data/adapters/antigravity/` |

## Studio Surface

Studio uses the same core runtime rather than defining another adapter:

- Canvas reads bundled `src/sky_tower_data/core/flows/*.flow.yaml`.
- Plan reads and writes project-local `tower/features/**` files (legacy `tower/plans/**` still resolved).
- Monitor consumes `tower-fsm-http` events.
- Conductor routes chat work to Claude, Codex, or shell targets.
- Terminal uses `window.tower.terminal` and a shared `xtermRegistry` so the
  chat mini terminal and full terminal reparent one xterm instance per `tabId`.

The terminal control contract is consistent across surfaces: X hides a view and
keeps the PTY alive; the bin icon kills/disposes/removes the terminal instance.

## Installed Manifests

- Claude plugin manifest: `src/sky_tower_data/adapters/claude/.claude-plugin/plugin.json`
- Claude marketplace metadata: `src/sky_tower_data/adapters/claude/.claude-plugin/marketplace.json`
- Codex plugin manifest: `src/sky_tower_data/adapters/codex/.codex-plugin/plugin.json`

There is no root `.codex-plugin/` directory in the current repository. Root
`.agents/` is empty (reserved); there is no `.agents/skills/` directory.

## Future Adapter Work

Cursor, Windsurf, BMAD chat modes, and generic copy-paste prompt packs remain
planned work. Add them only when there is real demand, and keep the same rule:
core owns reusable behavior, adapters own packaging.

Suggested future layout:

```text
src/sky_tower_data/adapters/
|-- cursor/
|-- windsurf/
|-- bmad/
`-- generic/
```

## Release Guidance

Current public positioning: Sky Tower ships four adapters — Claude Code, Codex,
Copilot, and Antigravity (Gemini CLI). Do not describe Cursor, Windsurf, BMAD,
or generic adapters as shipped; those remain roadmap items.
