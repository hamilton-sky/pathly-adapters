# Codex Adapter

Codex exposes Sky Tower as plugin skills, not as custom slash commands in current
Codex builds. Do not document `/tower` as a Codex command unless a future Codex
release supports plugin-defined slash commands.

Use explicit natural-language skill prompts. These give Codex the strongest
signal to select the Sky Tower plugin:

```text
Use Sky Tower help
Use Sky Tower doctor on this project
Use Sky Tower to add password reset
Use Sky Tower to debug checkout button does nothing
Use Sky Tower to explore how auth state flows
Use Sky Tower flow for checkout-flow
```

Once the plugin is selected, use the packaged `tower-fsm-call` helper for the
HTTP lifecycle steps instead of hand-writing raw `curl` calls. That bridge is
the Codex-side equivalent of the fully wired host integration:

```text
tower-fsm-call next-action ...
tower-fsm-call complete-stage ...
tower-fsm-call record-activity ...
```

Short forms may work when Codex confidently selects the plugin:

```text
Sky Tower help
Sky Tower doctor
Sky Tower add password reset
Sky Tower debug checkout button does nothing
Sky Tower explore how auth state flows
Sky Tower flow checkout-flow
```

If Codex responds by inspecting the current workspace instead of saying it is
using Sky Tower, the plugin was not selected. Retry with `Use Sky Tower ...`, confirm
Sky Tower is enabled in Settings -> Plugins, then restart Codex after changing a
local marketplace plugin.

Codex reserves slash commands such as `/help` for its own UI. If a user types
`/tower`, current Codex versions may report it as an unrecognized command.

## Install Globally On One Machine

Codex local plugins are registered through a marketplace root. Once the
marketplace is added, Sky Tower is available from any Codex workspace on that
machine.

```powershell
git clone https://github.com/hamilton-sky/pathly-adapters sky-tower
cd sky-tower
pip install -e .
tower-setup codex --apply
```

`tower-setup codex --apply` writes the local marketplace under
`~/.codex/tower-marketplace`, enables `tower@tower-local` in
`~/.codex/config.toml`, and refreshes the marketplace with
`codex plugin marketplace remove/add` when the Codex CLI is available. If the
CLI is not available or the refresh fails, the config file registration remains
as a fallback.

Restart Codex after installing or changing the local marketplace. If the plugin
was enabled but not selected in an existing thread, start a fresh thread after
the restart.

## Role Execution In Codex

Core Sky Tower skills use host-neutral directions such as `Spawn builder`.
Generated Codex skills prepend `SKILL_EXECUTION.md` so those directions match
the capabilities exposed in the current Codex session:

- If a named Sky Tower role is callable, Codex may invoke it directly.
- Otherwise, Codex executes lifecycle-role work in the current agent.
- Generic sub-agent delegation is used only when the user requested delegation
  and the active Codex tool policy permits it.

The installed `agents/*.toml` files preserve role contracts for Codex surfaces
that load custom agents; their presence does not guarantee named-agent
invocation in an already running session.

Manual PowerShell equivalent:

```powershell
$market = "C:\tmp\tower-marketplace"
$plugin = "$market\plugins\tower"
New-Item -ItemType Directory -Path "$market\.agents\plugins" -Force
New-Item -ItemType Directory -Path "$plugin" -Force
New-Item -ItemType Junction -Path "$plugin\.codex-plugin" -Target ".\adapters\codex\.codex-plugin"
New-Item -ItemType Junction -Path "$plugin\skills" -Target ".\adapters\codex\skills"
New-Item -ItemType Junction -Path "$plugin\core" -Target ".\core"

# Write marketplace.json as shown in the root README, then:
codex plugin marketplace remove tower-local
codex plugin marketplace add $market
```

Every user needs their own local clone or installed package path. Do not point a
friend's Codex install at a path that only exists on your machine.

Recommended CLI fallback from inside a Codex workspace:

```text
tower-setup codex --dry-run
tower-setup codex --apply
```

The Codex adapter uses `_meta/*.yaml` metadata files that are stitched with
content from `core/agents/` and `core/skills/` at install time. The resulting
agent files are deployed to `~/.codex/agents/`, skills to `~/.agents/skills/`,
and a plugin bundle to `~/.codex/plugins/tower/` by
`tower-setup codex --apply`.

Claude Code keeps its own model-specific wrappers under
`adapters/claude/` for the Claude plugin package.

## Multi-agent setup

Sky Tower can delegate pipeline stages to native Codex sub-agents using the
`spawn_agent` / `wait_agent` / `close_agent` tool set introduced in
Codex CLI v0.131.0.

**Requirements:** Codex CLI v0.131.0 or later.

### Enable multi-agent mode

Copy the Sky Tower config template to your project root or your global Codex config:

```powershell
# Project-local (applies to one project)
Copy-Item ~/.codex/tower-marketplace/plugins/tower/.codex/config.toml .codex/config.toml

# Global (applies to all Codex sessions on this machine)
Copy-Item ~/.codex/tower-marketplace/plugins/tower/.codex/config.toml ~/.codex/config.toml
```

The template enables two settings:

```toml
[features]
multi_agent = true       # enables spawn_agent / wait_agent / close_agent tools

[agents]
max_depth   = 1          # Sky Tower sub-agents must not spawn further sub-agents
max_threads = 6          # max concurrent workers
```

### Agent TOML files

`tower-setup codex --apply` installs a TOML file for each Sky Tower role to
`~/.codex/agents/`. These files define the role contract and model that Codex
uses when an orchestrator calls `spawn_agent(agent_type=<name>)`.

Roles installed:

| Role | Model |
|---|---|
| director, architect, orchestrator | gpt-5.5 |
| builder, reviewer, tester, designer, planner, po, explorer | gpt-5.4 |
| scout | gpt-5.4-mini |
| quick | gpt-4.1-nano |
| web-researcher | gpt-4o |

### Verify installation

After running `tower-setup codex --apply`, check that agent files are present:

```powershell
ls ~/.codex/agents/
# Expected: builder.toml, reviewer.toml, tester.toml, architect.toml, ...
```

If your Codex CLI version supports it, `codex --list-agents` will show registered agents.

### Known limitation

Project-local `.codex/agents/` directories may not be visible inside
MCP-backed Codex sessions. For this reason, `tower-setup` installs all
agent TOML files to the global `~/.codex/agents/` location rather than
the project-local `.codex/agents/`. The project-local `.codex/config.toml`
(with `multi_agent = true`) is still used for feature flags.
