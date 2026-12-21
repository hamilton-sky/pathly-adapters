# Claude Code Adapter

> **Note:** the `/tower` slash-commands + `tower-setup` install path described here are
> Sky Tower's **interactive (secondary)** mode. The **primary** runtime is headless — Studio's
> runner injects the full composed prompt into Claude via argv at spawn time (no installed skill
> file is read). See the repo `README.md` / `docs/WHAT_IS_SKY_TOWER.md`.

Claude Code should expose the cross-framework Sky Tower entry points:

```text
/tower ...
/path ...
```

`/tower` is canonical. `/path` is the short alias for daily use.

Claude Code can keep the existing command names for backwards compatibility:

```text
/go
/help
/debug
/explore
/team-flow
```

When docs or generated help describe the portable Sky Tower command surface, prefer
`/tower` examples and mention that `/path` is equivalent.

Skills are loaded directly from `core/skills/` — no adapter wrappers needed.
`adapters/claude/agents/` provides Claude Code-specific agent files with
`tools:[]` frontmatter and `Agent()` invocation syntax for subagent spawning.

## Install

```bash
pip install -e .
tower-setup claude --apply
```

Preview writes first:

```bash
tower-setup claude --dry-run
```

Current status: `src/sky_tower_data/core/skills/` and `src/sky_tower_data/adapters/claude/agents/` provide the working Claude Code install path via `tower-setup`.
