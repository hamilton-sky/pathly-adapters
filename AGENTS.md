<!-- codeintel-map-start -->
## codeintel — reach for this before grep

This repo is wired to codeintel, a code-intelligence MCP server. Prefer `code.query` over grepping or reading files one by one for: "who calls X", "what breaks if I change Y", "trace how A reaches B", "find the code that does Z", "where is X defined" — it is graph-augmented and ranked, not a text match.

Tools: `code.query` (search, callers, callees, impact, chains), `code.map` (repo orientation), `code.status` / `code.doctor` (engine health, what to install or index).

Before editing, run `changed` to see what your uncommitted edits ripple into.

Every result is a safe envelope (`ok` is always true). Check `confidence`: `partial` means part of the answer is missing (see `gaps`) — treat it as "unknown", never as "none".

Full guide: [USING_CODEINTEL.md](USING_CODEINTEL.md). Refresh: `codeintel map --inject`.
<!-- codeintel-map-end -->