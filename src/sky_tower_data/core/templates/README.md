# Core Templates

Tool-agnostic plan, debug, feedback, and retro templates belong here.

`core/templates/` is the canonical template source. Adapter and runtime install
surfaces copy these files into host-specific locations, but workflow prompts
should refer back to these core templates first.

Current template sets:

- `plan/`: Sky Tower plan files used by planning and import workflows.
- `pipeline-walkthrough/`: Per-run metrics templates (pipeline flow, token usage, artifact map).
- `summary/`: depth-format contracts (`gist.md`, `topic-map.md`, `detailed.md`) injected as `<summary_format>` by `POST /skills/compose`, and served raw by `GET /skills/summary-format/<style>`.

Repo-root `templates/` is intentionally absent; do not add a duplicate install
surface there.
