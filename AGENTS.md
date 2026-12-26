<!-- codeintel-map-start -->
## codeintel — reach for this before grep

This repo is wired to codeintel, a code-intelligence MCP server. Prefer `code.query` over grepping or reading files one by one for: "who calls X", "what breaks if I change Y", "trace how A reaches B", "find the code that does Z", "where is X defined" — it is graph-augmented and ranked, not a text match.

Tools: `code.query` (search, callers, callees, impact, chains), `code.map` (repo orientation), `code.status` / `code.doctor` (engine health, what to install or index).

Before editing, run `changed` to see what your uncommitted edits ripple into.

Every result is a safe envelope (`ok` is always true). Check `confidence`: `partial` means part of the answer is missing (see `gaps`) — treat it as "unknown", never as "none".

Full guide: [USING_CODEINTEL.md](USING_CODEINTEL.md). Refresh: `codeintel map --inject`.
<!-- codeintel-map-end -->

<!-- skywrights: start -->
## Skywrights

Before you start one of these jobs, run `skywrights get NAME` and follow what it prints:
  plan             before you change code
  plan/migration   when stored data or a file format changes, also in a small fix
  build            when the plan is approved
  debug            when a fix didn't work, or you don't know why something fails
  review           when finished work needs a check by someone who didn't write it
  review/security  when it touches sign-in, permissions, payments, secrets, a new package or input from outside
  po               when it's unclear what the user should get
  designer         when it's unclear how a screen should look or what it should say
  architect        when it's unclear how to build it, or the choice is hard to undo
Keep every test and check as strict as you found it. Do not special-case tests to make them pass.
Never merge a pull request or approve a plan yourself.
Ask the person about scope, cost, secrets and anything outside this repo.
None of these fits? `skywrights search WORDS`, 1 to 3 words for the kind of problem.
Finished? `skywrights check`

No `skywrights` command here? Use `uvx skywrights@1.0.0` instead.
<!-- skywrights: end -->
