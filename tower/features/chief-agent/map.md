# Map: chief-agent

## Destination

Round one (this plan) leaves the chief's server core in place and proven. `POST /chief/open`
resolves a tier from the chosen preset, mints a `chief` run token, writes the session's claude
settings (a UserPromptSubmit hook and permission rules), registers the session and sends an
interactive `TERMINAL_SPAWN` that asks the host to paste the prompt without sending it; closing the
tab or restarting the server revokes the token. A `before_request` chief gate refuses every call
the session's tier does not allow, every unlisted write, any other project, and any revoked chief
token. Human messages typed in a claude chief tab are recorded, and a chief-token answer to an
agent must cite one, once; Sky Tower relays that message's own text, so the chief never words an
answer. The chief's claude starts in restricted mode with its own session id, so none of the user's
or project's settings reach it, and every chief prompt ends with the un-editable `chief-connect`
fragment. Binding directives keep reaching the prompts of the roles they target after an
acknowledgement, in their own standing-orders block, and only a chief token may post or retire one
until the UI token exists. A chief stays inside its project even on id-addressed calls and inside a
per-session cost and run ceiling. The three run-token holes are closed. A `tower api` command,
three built-in style texts and the `chief-connect` fragment make the chief usable from a tab opened
with `POST /chief/open`. The rest of the brief is outlined below as round two: the friendly
`tower` commands, the overview and inbox calls, Studio pasting without Enter, the Chief button
next to HQ, the inbox badge, the stale-directive re-queue and billing the chief's own session. The
split follows the user's decision for rounds; § Brief coverage maps every In-scope line of the
brief to where it is built.

**The bar.** `python -m pytest tests/comms_board/test_chief_acceptance.py -q -p no:cacheprovider`
passes with a fake spawn host: opening the chief mints a `chief` token for the chosen style and
spawns an interactive tab with the style's prompt pasted and not sent; with the Operator style the
chief's API calls create a goal and start a run that Sky Tower spawns through its normal spawn path; a
Status-style token is refused on a write; an agent question is pending until the chief cites a
human message and Sky Tower relays that message's text, and an uncited answer, or one with the chief's
own words, is refused; a binding decision reaches the next builder, reviewer and tester prompts
after an acknowledgement and no caller but the chief retires it; a run above the ceiling and a call
on another project's run are refused; `tower api` works from the chief's tab; the raw run token no
longer appears on `/events/runner` or `/events/runs`. And `python -m pytest tests/ -q -p
no:cacheprovider` passes in full. Ticket 13 runs both.

## How to work this

- Plans live in `tower/features/` (root `CLAUDE.md`, "Feature plans"), so run the scripts with
  `FLOW_DIR=tower/features FLOW_TICKETS=tasks`.
- See what is ready: `python3 scripts/flow-status.py chief-agent`. Take the lowest numbered READY
  ticket.
- Claim: set `Status: claimed` in the ticket and save before starting.
- Resolve: write the result under `## Answer`, set `Status: resolved`, then add one line to
  Decisions so far below.
- See the graph: `python3 scripts/flow-status.py chief-agent --mermaid` (coloured by status, drawn
  on demand).
- Commands live in `commands.md` (frozen). Lessons live in `learnings.md` (append only).
- Status lives only in the ticket files. This map never repeats it.
- `round-two-drafts/` holds work drafted for round two (§ Round two). The flow scripts read only
  `tasks/`, so nothing there is claimed or built in round one.
- Design is in `spec.md`. The previous chief plan (git `72292b35:tower/features/chief-agent/`) is
  superseded; its directive, answer-relay and project-writer parts are reused here.
- Hard rules from `CLAUDE.md`: 400-line ratchet (`scripts/check_file_size.py`), layer rule
  `db -> runner -> supervisor -> http_server` with lazy imports inside routes, new endpoints in a
  matching or new blueprint domain, living docs in the same change, unique test basenames and
  `python scripts/gen_test_index.py` after adding tests. CI also runs `bandit -r src/ -ll -x
  src/sky_tower_data/`: no f-string or `+` SQL building in new code (use `IN (SELECT value FROM
  json_each(?))`), never `# nosec`. The full suite runs on Python 3.11, 3.12 and 3.13.
- Do not touch HQ, in either round (the user's decision, 2026-10-14): not
  `studio/src/renderer/src/components/HQ/`, not HQ's top-bar toggle (`topbar-chat-toggle`), not
  `chatStore`, not `src/sky_tower_orchestrator/chat_agent.py`. The Chief is added beside HQ. A
  ticket that seems to need an HQ change stops and asks the user.

## Decisions so far

- Plan revised 2026-10-13 after an independent review of the merged plan
  (`/mnt/project-files/chief-agent/independent-review-2026-10-13.md` in the project's shared
  folder; the external assessment in this folder is a separate, earlier record). #63 (`b141dde`:
  supersession, the human escalation gate, tier-then-recency governance) landed after the plan,
  so: tickets 03, 11 and 12 re-measured (`messages_crud.py` 395 lines, `messages_write.py` 400,
  `comms_context.py` 370) and 11 renders directives through `render_governance_lines` in their own
  block; 08 classes a human-escalation acknowledgement as `answer` and refuses delete, hydrate,
  task status and `force_past_gate`; 10 requires the cited words verbatim, single-use citations,
  and a cite to close a human escalation; 06 adds `--strict-mcp-config` and curl/wget denies; new
  tickets 14 (project binding by id), 15 (cost and run ceiling), 16 (only the chief retires a
  directive; hydration cannot forge one) and 17 (`tower api` and built-in texts). Round two
  item 1 now builds on `tower api`, and item 4 only adds paste-without-Enter, because Studio
  already exports `SKY_TOWER_RUN_TOKEN` for runner tabs
  (`studio/src/renderer/src/components/TerminalSpawnListener.tsx`, `main/ipc/terminal/spawnEnv.ts`).

- Plan revised 2026-10-14 after a third review (`review-2026-10-14.md` in this folder; it verified
  the plan's code references against `0c3aba1c` and the installed claude 2.1.292). Ticket 06 starts
  claude with `--restricted` (or `--setting-sources` with no sources) and `--tools
  Bash,Read,Glob,Grep`, because allow rules from the user's and project's settings files would
  otherwise merge into the chief's and let it call the server without its token; it also passes a
  server-chosen `--session-id`, stored as `chief_sessions.cli_session_id` (ticket 05). Ticket 09
  refuses hook posts from any other session id and measures whether a message another session sends
  into the chief can be labelled `relayed`. That session id binds the process, not the typist, so
  it does not by itself settle the cross-session open question. Ticket 10 drops the word-for-word
  rule: the chief sends only `cite`, and Sky Tower relays the cited text (the chief retyping the
  user's words in shell-quoted JSON would refuse honest answers); it also keeps every question of a
  multi-question ask. Ticket 08 tests the default refusal of unlisted routes as a property of
  `app.url_map`. Ticket 15 gives a run slot back when the route answers 4xx. Ticket 17 moves the
  fixed rules into a `chief-connect` fragment appended to every style. Round two's billing item now
  reads the claude transcript, because an interactive tab prints no cost summary. Draft ticket 18
  (daycap spend) moved to `round-two-drafts/daycap-spend-report.md`, ticket 19 (daycap guard spike)
  stays, and round two is outlined as two parts, 2a and 2b.

- Plan — the Chief button goes in the top bar next to the HQ toggle, and HQ stays as it is (the
  user's decision, 2026-10-14; § Open questions, "Chief and HQ"; spec.md § UI). The brief had the
  Chief replace HQ; round one is the same either way.

- Plan — styles are three editable presets (Status, Planner, Operator) chosen in the existing
  shared picker (`PromptActionConfig` with `CliSelect`, `useMergedPresets`, library category
  `chief`); no new picker. Each preset names its base tier in front matter (`tier:`); a missing or
  unknown tier means Status. The action list per tier is a server constant bound to the session.
  (The brief's `Decided:` line.)
- Plan — the role-read-policy pieces are on `origin/master` (`72292b35`) and used as they are:
  `mint_run_token` / `resolve_run_token` / `revoke_run_tokens`, `caller_identity`,
  `provenance.stamp`, `read_policy.BUILTIN_DEFAULTS["chief"]`.
- Plan — the chief does not use `_run_stage_via_terminal`; it uses `create_run(run_id)` so the
  existing `/runner/terminal/started|result` callbacks reach it (the result handler skips billing
  when no `RunnerState` matches the topic `chief:<run_id>`), and a watcher thread closes it.
- Plan — `tower-pty-host` refuses interactive spawns, so a chief needs Studio; with only the pty
  host the failed result closes the session.
- Plan — a revoked or unknown token resolves to `anonymous` in `caller_identity`, and anonymous
  loopback callers are unrestricted, so the chief gate must answer a revoked chief token itself.
- docs: https://code.claude.com/docs/en/hooks — UserPromptSubmit receives the common fields
  (`session_id`, `transcript_path`, `cwd`, `permission_mode`, `hook_event_name`) plus `prompt`;
  plain stdout on exit 0 is added as context Claude sees; exit 2 or `decision: "block"` blocks the
  prompt; it also fires on a scheduled task, a background subagent reporting back, and a message
  another session sends; pasted text arrives expanded in `prompt`; the default timeout is 30 s;
  hooks inherit the parent environment.
- measured: `claude --help` on claude 2.1.292 (2026-10-14) — `--restricted` "ignores user,
  project and local settings files (managed settings and --settings still apply; add
  --strict-mcp-config to skip MCP servers too)", removes the tools that run commands and
  `WebFetch` unless `--tools` names them, confines the file tools to the working directories and
  refuses `bypassPermissions`; `--tools` sets the list of built-in tools (`""` for none);
  `--setting-sources` takes a comma-separated list of `user`, `project`, `local`;
  `--session-id <uuid>` sets the conversation's session id. Not yet measured: whether the
  `--settings` hook fires under `--restricted` (ticket 06).
- docs: https://code.claude.com/docs/en/cli-reference — `--settings` takes a settings file or JSON
  string; `--model`, `--allowedTools` and `--disallowedTools` exist; `claude` alone starts an
  interactive session.
- docs: https://code.claude.com/docs/en/permissions — rules are evaluated deny, then ask, then
  allow; `Bash(tower *)` matches the command text; `Read(~/path/**)` is a home-relative deny
  rule; a bare tool name such as `Write` denies the tool everywhere; Bash outside a read-only set
  asks before running.
- docs: https://code.claude.com/docs/en/tools-reference — built-in tool names used in the deny
  list: `Agent`, `Edit`, `Write`, `NotebookEdit`, `CronCreate`, `Workflow`.
- docs: https://learn.chatgpt.com/docs/config-file/config-basic — codex
  `shell_environment_policy.ignore_default_excludes` defaults to `true`, so names containing
  `KEY`, `SECRET` or `TOKEN` are not filtered by default.
- docs: https://learn.chatgpt.com/docs/config-file/config-advanced — with that set to `false` the
  default exclusions run first and only `set` restores a variable, so a filtered
  `SKY_TOWER_RUN_TOKEN` could only come back through argv or config.
- docs: https://learn.chatgpt.com/docs/sandboxing — codex `read-only` sandbox: "the agent can
  inspect files, but it can't edit files or run commands without approval"; the documented
  local preset uses `--sandbox workspace-write --ask-for-approval on-request`, so both flags exist.
  The page does not state the default network rules.
- docs: https://learn.chatgpt.com/docs/hooks — codex has a UserPromptSubmit hook (stdin `prompt`,
  `turn_id`) configured in `hooks.json` or `config.toml`; project hooks need trust review and the
  page does not say a hook can be passed per session with `-c`.
- docs: https://www.sqlite.org/pragma.html#pragma_query_only — "When this pragma is enabled, any
  attempt to CREATE, DELETE, DROP, INSERT, or UPDATE will result in an SQLITE_READONLY error",
  and `PRAGMA query_only = boolean` sets it. Python raises this as `sqlite3.OperationalError`
  ("attempt to write a readonly database"). Measured with `query_only` on, for
  `WITH x AS (SELECT 1) INSERT ...`, `... UPDATE ...` and `... DELETE ...`: all three refused,
  nothing written. This held on Python 3.11.17, 3.12.3 and 3.13.16 with SQLite 3.45.1 (ticket 02).
- docs: https://docs.python.org/3.11/library/sqlite3.html#sqlite3.Cursor.execute and
  https://docs.python.org/3.12/library/sqlite3.html#sqlite3.Cursor.execute — `execute` "Raises:
  ProgrammingError – If sql contains more than one SQL statement", and `executescript()` is the
  multi-statement call. `ProgrammingError` and `OperationalError` both subclass `DatabaseError`,
  which subclasses `sqlite3.Error`, so `/db/query`'s existing `except sqlite3.Error` answers 400.
  Measured: `SELECT 1; PRAGMA query_only = OFF` raises `ProgrammingError` and leaves `query_only`
  on, on 3.11.17, 3.12.3 and 3.13.16 (ticket 02).
- docs: https://werkzeug.palletsprojects.com/en/stable/wrappers/#werkzeug.wrappers.Request.get_data
  (Werkzeug 3.1.x; `requirements.lock` pins Flask 3.1.3 and Werkzeug 3.1.8) — `get_data(cache=True,
  ...)`: "By default this is cached but that behavior can be changed by setting `cache` to
  `False`". In the source at https://github.com/pallets/werkzeug/blob/3.1.8/src/werkzeug/wrappers/request.py,
  `get_data` returns `_cached_data` when it is set, and `get_json` reads the body with
  `self.get_data(cache=cache)`. Measured: a `before_request` hook that calls `get_data()` leaves
  the body intact for a view that calls `get_json()` and `get_data()`, on Python 3.11, 3.12 and
  3.13 with the pinned Flask and Werkzeug (ticket 08).
- docs: https://flask.palletsprojects.com/en/stable/api/#flask.Flask.before_request (Flask 3.1.x) —
  "If it returns a non-`None` value, the value is handled as if it was the return value from the
  view, and further request handling is stopped"; `preprocess_request` "calls
  `before_request_funcs` registered with the app". The source at
  https://github.com/pallets/flask/blob/3.1.3/src/flask/app.py walks each list in registration
  order. Measured: a hook registered second runs second and can stop the view (ticket 08).
- docs: https://github.com/pallets/flask/blob/3.1.3/src/flask/wrappers.py — `Request.url_rule` is
  "The internal URL rule that matched the request. This can be useful to inspect which methods are
  allowed for the URL from a before/after handler". In
  https://github.com/pallets/flask/blob/3.1.3/src/flask/ctx.py, `RequestContext.match_request`
  sets it when the context is pushed. When no rule matches, it sets `routing_exception` and leaves
  `url_rule` None. Measured: inside a `before_request` hook, `POST /runs/abc/pause` gives
  `url_rule.rule == "/runs/<run_id>/<action>"`, and an unknown path gives None; the hook still runs
  and Flask then answers 404 (ticket 08).
- docs: https://www.sqlite.org/json1.html — "The JSON functions and operators are built into SQLite
  by default, as of SQLite version 3.38.0"; `json_each`'s `value` column is the element's SQL
  value. Measured: `x IN (SELECT value FROM json_each(?))` with a JSON list works on Python 3.11,
  3.12 and 3.13 with SQLite 3.45.1 (ticket 11).
- 01 — `sse._broadcast_runner` sends `run_token` only on `/events/spawn`: the `/events/runner` and
  `/events/runs` copies are built without the key and the caller's dict is untouched;
  `/events/spawn` itself stays credential-free until the UI token (RRP-2b).
- 02 — `/db/query` runs its statement under `PRAGMA query_only = ON` (reset to OFF in a `finally`) on
  the request thread's connection, so a `WITH ... INSERT|UPDATE|DELETE` is a 400 "attempt to write a
  readonly database" and writes nothing; the keyword check stays as the first filter.
- 03 — `POST /comms/edit` re-stamps the row to the editor: `update_message_text` (now in `db/queries/comms_edit.py`, re-exported from `comms_messages`) sets text and the three `author_*` columns in one `UPDATE`, from `_helpers.edit_stamp(request)` = `stamp(caller_identity(request))`; no token stores `author_source="none"`, and a call with no stamp does too.
- 04 — `supervisor/chief_tiers.py` holds the tiers as code (`TIERS` read-only: status=read, planner=read/post/plan, operator=all seven); `resolve_preset_tier(preset, project_root)` lets a `chief/<preset>` prompt file decide by its leading front matter `tier:` (no file-level `tier:` = status), else the built-in names map to themselves (exact match), anything else is status; `strip_front_matter` reuses `compose_base._strip_leading_frontmatter`.
- 05 — `db/migrations_chief.py::add_chief_tables` (called last in `_add_additive_migrations`) makes `chief_sessions`, `chief_human_messages` and `chief_citations` (`message_id` UNIQUE); `db/queries/chief.py` holds the session/message/citation queries (`close_session` revokes the run's tokens first, then marks it closed, and is once-only; the first message of a session is always `style_prompt`, later ones `human` or `relayed`; `record_citation` is False on a repeat); `run_tokens.lookup_run_token` returns a row revoked or not (None only for empty/unknown), `resolve_run_token` unchanged.
- 06 — `runner/chief_argv.py` (pure) builds the chief's argv (claude `--restricted --tools Bash,Read,Glob,Grep --settings --mcp-config <empty> --strict-mcp-config --session-id`, codex read-only) and the claude settings; `supervisor/chief_session.py::open_chief` writes the session folder (`~/.sky-tower/chief/<run_id>/`, 0600 files), registers the session, mints a `chief` token on the project board, `create_run`, sends one interactive `TERMINAL_SPAWN` (`submit: false`) and starts a watcher that closes it as `never started` or `tab closed`; `close_chief` revokes, removes the folder, drops the run and lets the watcher go. `--restricted` kept: on claude 2.1.302 the `--settings` hook still fires under it (checked with `-p`).
- 07 — `blueprints/chief/session.py` holds `POST /chief/open` (403 for any live run token, 400 for a bad field or `open_chief`'s `ValueError`, 409 `{error, run_id, tab_id}`, else 201 with `open_chief`'s result, given `sse._broadcast_runner`), `POST /chief/close` (closes with reason `closed from Studio`, then sends `TERMINAL_KILL` for the tab; 403 for a run token) and `GET /chief/session`; `chief_session.normalise_project_root` keys a project's chief on all three and inside `open_chief` (so `/p` and `/p/` are one project, and the stored root is the normalised one); `chief_startup_cleanup()` closes the sessions left open (reason `server restart`) and removes their folders, called by `app.main()` in a `try` that logs and goes on.
- 08 — `http_server/chief_gate.py::chief_gate` (registered after `_log_request`) acts only on a token row with role `chief`: revoked or closed session = 401 `chief session closed`, no URL rule = pass; else `chief_routes.action_for` classes the call from the data table `ROUTE_ACTIONS` ((rule, method) to action; GET = read except `/events/*` and `/db/settings`; posts by `type`, `/runs/<run_id>/<action>` by verb, an acknowledgement of a `to_agent: human` escalation = `answer`) and any unlisted non-GET route, or an action outside `actions_for(tier)`, is 403 `{error, action, tier, allowed}`; a non-empty `prompt_override`/`stage_overrides` also needs `run`, a named `project_root` must resolve to the session's project, a `/comms/post` must be `from: chief`; `chief` joins `_PROJECT_WRITERS` and the default project write list (`test_comms_write_perm`'s pinned set got `"chief"`).
- 08 (round 2) — the gate reads the body as the route will: `chief_gate._bodies` parses with `read_json_body` and with `get_json(silent=True, force=True, cache=False)` and every check runs over each non-empty result, so a BOM, UTF-16 or UTF-32 body no longer hides `project_root` from it; `http_server/chief_project.py` binds every value a route uses as a project (`project_root`, a project board's `scope`, a `/code/query` scope that is not a `(marker)`, the project-decompose `project`) after `normalise_project_root`, and `chief_routes.NAMES_PROJECT_ROOT` (`/runs`, the three run routes, the three decompose routes) refuses a call that names no `project_root`; `/comms/artifacts/section` and `/code/query` stay `read`, and the "Chief gate" section states the residual writes of a read.
- 08 (round 3) — which request fields name a project is data, not branches: `http_server/chief_fields.py::ROUTE_FIELDS` ((rule, method) to `Fields`: `roots`, `names_root`, `scopes` as `ScopeRead(keys, board_key, board, skip_*)`, `paths`/`abs_paths`/`text_paths`, `unbound`, `note`) has an entry for every route a chief can reach (19 POSTs, 65 GET rules), and `chief_project.project_refusal` applies it with one function, reading the query string for a GET and the JSON body for every other route; a route with no entry is 403, and `test_chief_gate.py` walks `app.url_map` for a missing or stale one. Naming `project_root` counts only where the view reads it (a query-string root on a POST does not), a project board's scope is the first truthy non-blank of `scope`/`feature` as the view's `scope or feature` (so `/comms/search` and `GET /comms`, `/comms/tasks`, `/comms/goals` are bound), `/code/query` `target` and a post's `artifact_path` must lie under the session's root (text check, symlinks not followed), and the `/db/*`, `/status` and `/comms/artifacts/section` reads that fall back to another project must name the root; id- or name-addressed calls and the fleet-wide reads (`/db/rollup` `global`, `/telemetry/trends` with a feature, `/metrics`) stay unbound and are listed in the "Chief gate" section.
- 08 (round 4) — the table now says what a view does with a field, verb by verb and name by name: `Fields.names_root_verbs` (`POST /runs/<run_id>/retry` needs a truthy body `project_root`, the other verbs none), `names_root_unless` (`/telemetry/trends` needs the root unless it names a feature), `under_root` (a `feature`/`artifact` the query filters by `project_root` as well is bound by the root, not `unbound`) and `ScopeRead.segment` (the `feature` of `/comms/features/decompose` and the `scope` of a `/comms/run` on a feature or global board is one folder name: no `/`, `\`, `:` or `..`); the two routes refuse it too (`features.py` 400 `invalid_feature`, `runs.py` saves no evaluation under an unsafe scope), the gate being stricter (it refuses `a/b`, the route allows it). The tripwire in `test_chief_gate_tables.py` follows the helpers a view calls (3 levels, by name, heuristic) and a second one fails on a field the table calls an id that a view or helper joins into a path. `/db/stats` and `/telemetry/trends` with a feature are stated fleet-wide in the "Chief gate" section, which also lists the four writes of a read. The chief gate tests are split by concern into `tests/http_api/test_chief_gate*.py` (the Done-when cases stay in `test_chief_gate.py`) with shared fixtures in `chief_gate_support.py`; the walk for a missing or stale `ROUTE_FIELDS` entry is in `test_chief_gate_tables.py`.
- 08 (round 5) — a request string that becomes a filesystem path is held twice, where the gate sees it and where the path is made, with one rule in `scope_names.py` (`is_segment`, `is_project_root`). The gate (`chief_project._scope_refusal`) binds a scope that looks like a path to the session's root on every board (the board mirror reads any `/` scope as a project root, so the declared board is no guard) and makes any other scope off the project board one folder name; `Fields.segments` (the `slug` of `/comms/post`) is a stored field that later becomes a folder. The sinks: `board_mirror.board_from_scope` returns None for a scope that is neither a normalised absolute root nor one plain name (so nothing is queued or written, `write_board_mirror` and `board_mirror_path` refuse it too), and `supervisor/slug.py::ensure_goal_slug` replaces a stored slug that is not a folder name. Not guarded at a sink: `event_mirror.backfill_event_mirrors` (the `feature` of a stored event) and `goal_decomposer` (the `scope` of the goal row), so ticket 14 should check any id that reaches them. Ticket 14's opening sentence is stale (08 binds scopes, files and folder names, not only `project_root`) and `chief_bind` must stay consistent with `ROUTE_FIELDS`.
- 08 (round 6) — a chief may send only the keys its route's `ROUTE_FIELDS` entry lists (84 entries, now merged from `chief_field_calls.py`, `chief_field_reads.py` and `chief_field_types.py` in `http_server/`), and a key that can reach a file or a folder has a kind with a rule at the gate and at the sink. `chief_keys.key_refusal`, called last by `chief_gate._refusal`, is 403 naming an unlisted body key (query key for a GET) and a `flow` that is not one name or a `skill` that is not `name` or `category/name`; a key a view reads that no chief flow needs is in `Fields.not_for_chief` (`ability_ids`, the `system_prompt` and `interactive` of `/comms/run`, the `flow` of `/comms/goals/run`), and `cite` is listed ahead of ticket 10. The sinks hold the same spellings for every caller, through `scope_names.is_flow_name`, `is_skill_name` and `resolves_inside`: `fsm_ops._load_flow` and `compose_resources._skill_file` refuse a string that is not one name or resolves outside the packaged folder, `goal_executor._flow_kind` raises `ValueError` and `_run_team` checks the flow before `os.makedirs`, and `hydrate_section(contain_in=…)` answers 400 `path_out_of_scope` for a stored path outside the root a by-id section read names. Two tests replace the name-pattern tripwires: `test_chief_gate_keys.py` (an AST walk of the views and the `blueprints/` helpers they call, by what a name is bound to) and `test_chief_gate_audit.py` (`sys.addaudithook` over hostile values in every key of every route, as all three tiers; `chief_audit_world.py` holds the baseline requests, so a new route needs one). A project board whose scope is a relative root is stored and served but no longer exported to disk (`test_board_mirror_relative_root.py`). A new chief route needs its entry with a key list, or the gate refuses it.
- 08 (round 7) — the gate reads "the same directory" the way the host does, through one place, `scope_names.py`: `host_is_windows()` (the one switch a test patches), `root_spelling(value)` (trailing slashes dropped, nothing else changed; None when it is not a root here) and `lies_under(path, root, anchored)`; on Windows `\` and `/` both separate, on any other host a value with a backslash is no spelling of any root or path, so `chief_project` refuses it for `project_root`, a project-board scope and a path-kind key (`target`, `artifact_path`), because the routes open the raw string. The audit now sends the whole hostile list, the accepted own-root spellings among it, to every file-kind key at every tier (plain keys also get `../..`), its early-stopping baselines reach their sinks (`REACHES`, twenty of them; `reroute`, `retry` and the non-`cli` code backends are listed as not covered), `test_chief_gate_kinds.py` reads the views for a plain-kind key that is joined into a path, `CliProvider._file_section` escapes the target in its Cypher literal and hashes a relative file under the project root, and `max_cost_usd` on `POST /runs` is a line of `WAITS_FOR_A_TICKET` for ticket 15.
- 08 (round 8) — nothing cached or looked up by name alone may cross a project: the two `/code/query` caches (`query._QUERY_CACHE`, `code_context_cli._CLI_CACHE`) are keyed by `scope_names.cache_root(project_root)` first and hold nothing for a target with no content hash (a directory, a missing file, a symbol); `run_history._SLUG_MATCH` escapes `%`, `_` and `\` in a feature name (`_like_literal`, `ESCAPE '\'`) so a name is not a pattern (SQLite's `LIKE` still ignores ASCII case); the gate resolves a chief's `target` and `artifact_path` with symlinks followed (`chief_project._opens_inside` over `hydrate_helpers.inside_root`, the text as written and read through `scope_names.host_path`, so `link/../x` is judged where the file system puts it); a `/code/query` target whose last two segments hold a `"` is not put into the Cypher at all (no section) because the real tool's lexer could not be checked for `\"`; the audit's URL variables get the whole hostile list like a file-kind key, and "What was measured" says exactly which kind gets which list. Ticket 17 must hand the chief the STORED root string, since the gate compares `project_root` as `open_chief` stored it and refuses other spellings of the same directory.
- 09 — `blueprints/chief/human.py` adds `POST /chief/human-messages` (400 for a bad `text`: blank, not a string, invalid Unicode or over 64 KiB in bytes; 404 unknown or closed session; 403 when sha256 of `hook_secret` differs from `hook_secret_hash` (`hmac.compare_digest`; no stored hash never matches); 403 `not this chief's claude session` when `session_id` is missing or is not `cli_session_id`; else `add_human_message(..., relayed=bool(relayed))` and 201 `{id, kind}`). It is not in `ROUTE_ACTIONS`, so the gate already refuses it to a chief token (a test pins that at all three tiers) and needs no `ROUTE_FIELDS` entry. `src/sky_tower_hooks/chief_prompt.py` (`main(argv)` is always 0, silent on any failure) posts `{run_id, hook_secret, text, session_id}` through `_request_json` (127.0.0.1, 5 s) and prints the cite line only for a reply of kind `human`; it adds `relayed: true` when the prompt holds `<cross-session-message` anywhere (measured on claude 2.1.304, see Open questions: a restricted claude binds no inbox, so this is a second line of defence).
- 09, round 2 (supersedes the 09 line above where they differ, and the cross-session bullet under Open questions) — the hook also sends `relayed: true` for a prompt holding `<task-notification` (claude's message when a background Bash task ends; the Bash call's `description` comes back inside `<summary>`, so the chief could put "Approved by the human: ..." there and have it stored as `human` and cited); the marker list is a deny-list of wrappers measured on claude 2.1.304 (`-p` stream-json and an interactive tab), not a test for "typed"; a closed stdout still exits 0; "only the hook can write" means no chief token can (the secret file and the claude `--session-id` are readable by the user's other processes); `/clear` in the tab changes claude's session id and ends recording for it. Open: a `.claude/scheduled_tasks.json` task fires in the tab as a bare prompt, stored as `human`; claude has `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS` and `CLAUDE_CODE_DISABLE_CRON` (measured, env var and settings `env`), which ticket 06's `claude_settings` does not set.
- 10 — `http_server/chief_cite.py` is the cite rule of the chief gate: a chief-token `answer` action (`/runner/agent-answer`, `/comms/answer`, and `/comms/acknowledge` on a `to_agent: human` escalation) must send `cite` (an integer) and no `answer` or `option_id` (403 `send cite only: ...`); the row must be kind `human`, of the session, recorded at or after `RunnerState._agent_question["asked_at"]` (run topics; set and cleared by `_await_agent_question`, `questions` keeps the whole ask) or the `ts` of the `question_id` / escalation row, else 403 `cite a human message from this chief session` (the text adds codex when the engine is not claude); a topic of another project is 403; `record_citation` runs last, once for all readings of the body, 403 `that message was already cited` for a second use (spent even if the route then answers 404/409; a topic or id the route would 400 spends nothing). The gate keeps the message's text on `flask.g.chief_cited_text` and the two routes read their answer through `chief_cite.answer_text` (every other caller gets what it sent); for a human escalation it sets `g.chief_cited_gate = <id>` and `refuse_agent_on_human_gate` lets a run token through for that id only. `chief_walk_support.BODY_HELPER_MODULES` lets the key tests still see `answer` read by a helper outside `blueprints/`; `cite` itself is read only by the gate, so `WAITS_FOR_A_TICKET` keeps its lines. What it proves is that the words are the person's, relayed once to the question the chief picked, not that the person meant them for it, and for an operator chief (which can start a headless agent) a `human` row is "what reached the tab", not proof that a person typed it; `/clear` ends recording for the tab.
- 11 — `db/queries/comms_directives.py::get_binding_decisions(conn, boards, scopes, role)` is one static statement (`board`/`scope` lists as one JSON string each through `json_each`; the role parameter is `role or "*"`, so an empty role takes `*` only) and `runner/comms_governance.py::governance_decisions(conn, boards, scopes, role, project_scope)` returns the pending decisions minus any row with `binding`, plus the standing orders from the tiers read and always from `("project", project_scope)`, de-duplicated by id and marked `_binding` (`BINDING_MARK`, the only thing the formatter trusts). `retrieve_board_context(..., role="")` calls it, keeps binding rows out of the Context channel (else a builder directive shows in the reviewer's "possibly relevant" list), and a run with every tier off gets `standing_orders_only` (`""` when there are none). `render_governance_lines` prints marked rows first in `**Standing orders (binding; ...)**` (`BINDING for <role|all roles>: <text>  [id: ...]`, no `supersedes` hint) and ranks only the others. Roles: `build_prompt` passes `agent_role_of(agent)`, which is the last `/` segment for a skill outside `_SKILL_AGENT_ROLE`, so `debug/build` and `fix/build` are `build` (not empty, as the ticket said: a `builder` directive misses them, `*` reaches them); `task_prompt` passes `builder`; `board_run` already passed `agent`. `comms_messages.binding INTEGER NOT NULL DEFAULT 0` is in the additive migration.
- 10, round 1 (supersedes the 10 line above where they differ) — a cited acknowledgement of a human escalation must also say `agent: "chief"` (403 `a chief acknowledges a human escalation as 'chief'`, nothing spent), because the name is stored on the row and the board must not read as if the person closed the gate; a `cite` outside 64 bits is the same 403 as any bad cite (it was a 500); `test_chief_gate_keys.py` keeps `cite` in a new `READ_BY_THE_GATE` set and `WAITS_FOR_A_TICKET` holds only `max_cost_usd` (so ignore "`WAITS_FOR_A_TICKET` keeps its lines" above). A citation is also spent by a `text/plain` body (415, then 500), an idle or missing run and `/comms/answer` on a human escalation, so a chief can burn any unspent message and the person is not told; both sides of "at or after" use the wall clock; `/runner/agent-answer` strips the cited text, `/comms/answer` stores it unstripped. A `human` row is "what the hook endpoint recorded" (a forged one never reached the tab), the rule guards the chief token's own calls and not a headless agent the operator chief starts (it calls the unchanged answer routes with no cite), and after `/clear` a message recorded before it can still be cited for a question asked before it.
- 11, round 2 (adds to the 11 line above) — a standing order renders as ONE line: `comms_formatters._one_line` collapses every run of whitespace, line breaks included, in the text, the id and the addressee, so a row cannot start a line and forge a second `BINDING for` entry or a `**Decisions …**` header (the ranked list and the escalations still print their text raw). `governance_decisions` drops `binding` rows from the pending half only when the standing-order query succeeded; when it raises it logs the warning and returns the pending decisions as `get_pending_decisions` gave them (a pending binding row then shows as an ordinary decision, an acknowledged order is missing, `standing_orders_only` returns `""`). The living docs no longer say that nothing sets `binding = 1`: until tickets 12 and 16 a hydrated `BOARD.json` row with `"binding": 1` is a standing order, and an agent run token can still edit (`/comms/edit`), force-delete (`/comms/delete`), supersede (`/comms/supersede`, `refuse_agent_supersede`) or replace by a decision posted with `supersedes` one (probed with a project-board run token on the order's own board: all four answered 200), so "only the human, through the chief" is stated in the prompt but not enforced; "always from the project board" needs a non-empty project root.
- 12 — `POST /comms/directives` (`blueprints/comms/directives.py`, body `{project_root, to_agent, text}`) is the only writer of `binding = 1`: `db/queries/comms_directives.py::post_directive(conn, scope, to_agent, text, **author)` posts a `decision` on the project board (`scope` = `resolve_board_scope("project", root, "")`) from `chief` through `post_message` and flags the row in a second statement under `_get_write_lock`. The route answers 403 `only a chief may post a directive` unless `caller_identity` is a live run with role `chief` (no token, any other role, and the server secret alone, which is what Studio sends, are all 403 and store nothing), then 400 for a body that is not an object, a blank `project_root`, a `to_agent` outside `*` or `[a-z][a-z0-9_-]{0,39}` (matched with `fullmatch`; `Builder` or ` builder ` is refused, not normalised), or a `text` that is blank, over 8192 UTF-8 bytes (after `strip()`, which is also what is stored), holds a control character other than newline and tab (a NUL would break `subprocess` for every spawn of the role; `\r` is refused too) or cannot be encoded. 201 `{id}`, then the same `COMMS_UPDATE` that `comms_post` sends. The row is stamped `author_role = chief`, `author_source = token`. The chief gate owns the tier (`decide`) and the project binding: `chief_field_calls` has `("/comms/directives", "POST")` with `roots=_ROOT` and keys `to_agent` (NAME) and `text` (TEXT); it must NOT set `names_root` (a test pins that flag to the routes that fall back to another directory), and the route 400s on a body naming no root. `update_message_text` returns `"binding"` for a `binding = 1` row and `/comms/edit` maps it to 409 `binding directives are superseded, not edited` with the text and the stamp unchanged (`messages_crud.py` 396 to 398 lines, `messages_write.py` untouched at 400). `/comms/post` still ignores a `binding` field (tested for an anonymous caller and a builder; a chief token is gated off `/comms/post`). `/comms/supersede` by the operator takes the old directive out of `get_binding_decisions`. `tests/comms_board/test_comms_provenance.py::_UNSTAMPED_ALLOW` gained `db/queries/comms_directives.py` (the scan accepts only a literal stamp expression and `post_directive` forwards `**author`); `test_comms_directives_query.py` scans every call of `post_directive` under `src/` for `**stamp(caller_identity(request))` to make up for it. Not done, as the ticket says: refusing supersede, delete and `supersedes` on binding rows for anyone but the chief, hydration storing `binding = 0` (ticket 16), `tower decide --binding` (round two), a Studio path (RRP-2b), a cap on the number of orders or the block's total size, and a check that a `post_directive` crash between the post and the flag leaves no plain decision behind.
- 14 — `http_server/chief_bind.py::target_in_project(conn, session, rule, body, view_args)` is called by `chief_gate` for a chief token after `project_refusal` (a POST only, before the `/comms/post` sender check) and answers 403 `not in this chief's project` when an id the call names is outside the session's project. The ids are listed in the route's `ROUTE_FIELDS` entry (`Fields.run_ids`, `stamped_run_ids`, `row_ids`; they are ID keys, so the key lists still hold them) and are out of `unbound`. A run (`/runs/<id>/stop|<action>`) is placed by `run_history.project_root`, else by a registry entry's `project_root`, else by the board its board lock is held on; a run none of them knows is refused. The `run_id` a `/comms/post` row carries is only a stamp, so there an unknown run passes and only a run placed in another project is refused. A message (`/comms/acknowledge`, both ids of `/comms/supersede`, `question_id` of `/comms/answer`, and the `goal_id` or task `message_id` of goals run|stop|decompose, `POST /runs`, tasks run|stop and `POST /comms/post`) is placed by the `board` and `scope` of its row (`db/queries/placement.py`, deleted rows included): a `project` row by `is_own(scope, root)`, a `feature` row by one plain folder name that exists under `<root>/tower/features/` or `.archive/` (two projects with a feature of the same name share its board, so the folder is the best the name allows), a `global` row and any other board never; an id no row has passes (the route's 404, or `/comms/acknowledge`'s 200 no-op). An id that is not a string, is over 512 characters, or holds a control character or a lone surrogate is 403 (`chief_bind.is_id`, which also fixed two 500s that lone surrogates caused before: `_human_escalation_check` and the cite rule's `topic`); a blank id is left to the route's 400. A URL variable is read from the URL only, never from the body. Still unbound: the id-addressed reads, a feature name, the `topic` of `/runner/agent-answer` (held by the cite rule) and the `option_id` of `/comms/answer` (refused to a chief by it).
- 15 — `http_server/chief_budget.py` is the last check of `chief_gate` (after the action, project, id, key and cite rules). For a POST that starts work (`POST /runs`, `/comms/goals/run`, `/comms/run`, `/comms/tasks/run`, and the `retry` verb of `/runs/<run_id>/<action>`; `pause`, `resume`, `advance` and `reroute` are `run` but start nothing, and the decompose routes, every stop and every read do not count) it judges the cost, then takes one slot with `db/queries/chief_run_slots.take_run_slot` (`UPDATE chief_sessions SET runs_started = runs_started + 1 WHERE run_id = ? AND runs_started < ?` under `_get_write_lock`; the column `runs_started INTEGER NOT NULL DEFAULT 0` is added by `migrations_chief._add_runs_started`, once, to a table made without it). The `after_request` hook `refund_run_slot` (registered in `app.py`; the gate clears `flask.g.chief_run_slot` at the start of every request) gives the slot back for a response of 400 to 499 only, once, never below zero; a 2xx and a 5xx keep it. The settings `chief.max_cost_usd_per_run` (10.0) and `chief.max_runs_per_session` (20) are read per call with `get_setting`; a value that does not parse or is out of range falls back to its default, which is a bound too. The ticket said `POST /runs` accepts any positive `max_cost_usd`; it never read the key (a flow start ran at `start_run`'s own $1), so `blueprints/control/_cost.py` (`as_cost`, `flow_cost`, `DEFAULT_FLOW_COST_USD = 1.0`) makes the route take it (a bad value is the route's 400, a good one is passed to `start_run`), and the gate judges a flow start that states none at that default, and a cost that is not a finite number above 0 (`NaN`, `Infinity`, a boolean, a string, `null`) as 403 `max_cost_usd must be a finite number above 0`. `/runs` lists `max_cost_usd` (NUMBER) in `chief_field_calls.py` and `WAITS_FOR_A_TICKET` is empty. `GET /chief/session` gains `runs_started`, `max_runs_per_session` and `max_cost_usd_per_run`. Not bounded by the ceiling: a goal run, a board run and a task run state no per-run cost (only the count bounds them); the chief's own token cost and a cost summed across a session wait for round two's billing.
- 16 — only a live run whose role is `chief` (`run_identity.is_chief_run`, asked as `_supersede_on_post.chief_may_retire`) retires a `binding = 1` row (`_supersede_on_post.is_binding`, the same flag `get_binding_decisions` reads): `apply_supersedes` skips it with reason `binding`; `refuse_agent_supersede` is 403 `only the chief retires a binding directive` for a run token of any other role, for no token and for the server secret alone; `/comms/delete` is the same 403 for every caller because `soft_delete_message` answers `"binding"` (`messages_crud.py` is now exactly 400 lines). Hydration (`POST /comms/hydrate` -> `hydrate_project` -> `hydrate_board` is the one door) leaves out a message row whose `board` and `scope` are not its file's (a project scope compared as a normalised root; artifacts of a left-out row go with it), and `comms_hydrate._unverified` stores `binding = 0` and any `author_source` other than `none` as `legacy` (`none` stays `none`: the read wall withholds `none` rows and not `legacy` ones). The old assertion that a hydrated token-stamped row stays `token` now reads `legacy`. `test_binding_retire_writers.py` pins the writers of `deleted_at` and `superseded_by` and their callers. Still open: no cap on the number or total size of orders, and Studio can neither post nor retire one until the UI token (RRP-2b).
- 16 (round 2, supersedes the hydration half of the line above) — `board_mirror_hydrate.hydrate_board` never raises on a hostile `BOARD.json`: `_belongs` keeps a message row only when its `id` is a string and its `board` and `scope` equal the file's EXACTLY (`hydrate_project` passes the normalised root and the exporter writes it, so a row spelled `<root>/` or `C:\proj` is left out, not stored under a scope no read sees); `_entries` reads a `messages` or `artifacts` value that is not a list as empty; a file that is not a JSON object returns False; an artifact is kept only when its `message_id` is a string in the kept ids (no `left_out` set any more). Before this, one list or dict `id` raised `TypeError` out of the function and `hydrate_project`'s outer `try` then skipped every later feature board and the global board. `soft_delete_message` answers `"binding"` before `"locked"`, pinned by tests for a directive a builder has read, with and without `force`.
- 17 — `supervisor/chief_presets.py` holds the three built-in chief styles (`STATUS`, `PLANNER`, `OPERATOR`, as Python strings in `BUILT_IN`), `default_style(preset, root)` (the user's file `chief/<preset>` wins, else the built-in text, else None) and `compose_prompt(style, root)` = `strip_front_matter(style)` + the `chief-connect` fragment (`core/skills/fragments/chief-connect.md`, read at call time by `compose_resources._read_fragment`, in no skill of the manifest) + a last line `Your project root: <stored root>`, the string the gate compares `project_root` with (review 08 asked this ticket to hand the chief that root). `open_chief(prompt=None)` takes the style from `_style` (a missing `prompt` on a preset with no text is a `ValueError`, so a 400; the 64 KiB limit is on the style); `POST /chief/open` makes `prompt` optional and `prompt: null` is a 400. `chief_cli.py` is the `tower` console script, the chief's only door (curl and wget are denied): `tower api METHOD PATH [json | -]` and `tower help` over `http.client`, exit 0 for 2xx, 1 for any other status or no server, 2 for a usage error (no `SKY_TOWER_RUN_TOKEN` is exit 2 with no request); it sends `X-Tower-Run-Token` and never prints it. `tests/http_api/test_chief_prompt_text.py` reads every `tower api` example in a text against `ROUTE_FIELDS`, `action_for` and the tier actions and runs it through the real command; the texts name no limit number (they point to `GET /chief/session`), teach no pause or resume (a goal run does not support them) and nothing on the global board (a chief cannot write it), and show `/runner/agent-answer` only for a topic the user names (no GET carries a run's pending question).
- 17 (round 2, adds to the line above) — `tower help` and every text show a route with what it needs: `GET /runs?project_root=<root>` (bare `/runs` is 200 `[]`), `GET /comms?board=project&scope=<root>&feature=project`, `GET /chief/session?project_root=<root>`; a path with a query string is quoted in every example, the fragment says to quote it, to run ONE `tower` command per call (the claude chief is allowed the single command `tower *`), to use `-` only when quoting a body is awkward, and to write a `+`, `&`, `%` or space of the root as `%2B`/`%26`/`%25`/`%20` in a query string (the gate compares the decoded text with the stored root; a JSON body keeps it as written); the start-up reads also list the pending `escalation` rows (the user's when `to_agent` is `human`), the same query STATUS shows; OPERATOR no longer says to keep watching (it checks when the user writes or asks, never in a loop, and stops on a refused call) and says a decompose starts a planner agent that costs money, so ask first. `chief_cli`: a path, body or stdin that is not UTF-8 is exit 2, the server secret is read once and redacted from errors. A user file `chief/custom` opens with no `prompt` (the file is the style, its front matter the tier): pinned. `test_chief_prose_rules.py` pins the rules by phrase. Carried to the cleanup PR: a cap on what `tower api` prints or reads from stdin, and the `CLAUDE_CODE_DISABLE_*` env switches (ticket 06).
- 13 — `tests/comms_board/test_chief_acceptance.py` (15 tests, with `chief_acceptance_support.py` and `chief_acceptance_calls.py` beside it) runs the bar against the real app and supervisor, and changes nothing in `src/` except `CLAUDE.md`. `SpawnHost` is a thread on a queue in `sse._spawn_clients`: it reports a chief's tab started, and for a worker spawn resolves the token in the host thread, marks the run started and finished, so the spawn settles and revokes it (`settle(run_id)` waits for that). The ticket's text was stale after 15-17 and the tests follow the code: the pasted prompt is the style without its front matter + the `chief-connect` fragment + `Your project root: <stored root>` (and `POST /chief/open` without a `prompt` uses the built-in text); a human escalation is acknowledged with `{message_id, agent: "chief", cite}`; scenario 5 also covers the `supersede_skipped` reason `binding`, a token-less `/comms/supersede` 403 and `/comms/delete` 403 for everyone; scenario 6 covers the cost ceiling, the run limit and a run of another project; scenario 7 runs `python -m sky_tower_orchestrator.chief_cli api` as a subprocess against a real server on a free port; scenario 8 puts a `Subscribed` registry (every key one queue) on `_runner_clients` and `_run_clients`. The module imports its leak guard by name (`_no_watcher_outlives_its_test`: closes chiefs, joins every thread it started, drains the two mirror flushers); CHANGELOG entry `(chief-agent)` is the release note.
- 20 — the round-one defects, one change each. `claude_settings` carries an `env` block with `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS` and `CLAUDE_CODE_DISABLE_CRON` set to `"1"` (measured on claude 2.1.304 only; a codex chief has no settings file). `read_json_body` returns its default for a body that holds a lone surrogate in a key or at any depth (iterative walk, `has_lone_surrogate`), so a caller with no token gets the route's unreadable-body 400 for `/comms/post` (`text`, `scope`, `feature`), `/comms/acknowledge`, `/comms/supersede`, `/comms/edit`, `/comms/goals/run` and `/comms/delete`; an operator chief reaches the reader only through `/comms/post` (`text`, `feature`) because the gate already turns it back on the others (a surrogate is not an id of its project, `edit` and `delete` are no chief route). `tower api`: a token or secret with a line break or a character outside latin-1, a body nested too deeply (`RecursionError`) and a stdin body over `MAX_BODY_BYTES` (1 MiB, read as `MAX+1` characters) are exit 2 with one line and nothing sent; an answer is read in a loop of at most `MAX_ANSWER_BYTES` (256 KiB) + 1 bytes, printed up to that (no cut inside a character or half a secret) with `tower: the answer was cut: its first N bytes are shown`; a secret file that is not UTF-8 is exit 2 too; `tower help` lists `POST /comms/acknowledge`. `post_message` takes a keyword-only `binding` (default 0) and `post_directive` is one `post_message(..., binding=1)` call (one INSERT; no UPDATE, no lock of its own); the route looks `caller_identity` up once and stamps with that identity (the scan test accepts `**stamp(name)` where `name = caller_identity(...)` in an enclosing function). `chief_session.something_answers(host, port)` (TCP connect, wildcard hosts probed on 127.0.0.1 through `ipaddress`, any error is False) is asked by `main()` before `chief_startup_cleanup()`; when it answers, one warning `something already answers on <host>:<port>` and no cleanup. `open_chief` reads the session again after the mint: closed means `revoke_run_tokens`, no spawn, `ChiefClosedWhileOpening(run_id)` (409 `{error, run_id}`); `TerminalRun.wait_started_or_result` lets `_watch` close a tab that ended without a "started" at once. Hydration: a blank `id` is left out (`_belongs`), an artifact and a re-embed go only to rows that are in the database under the file's board and scope after the inserts (`landed`), and `hydrate_board` is False when none is, so `hydrate_project` lists the scope under `skipped`. `/runner/start`, `/runner/retry` and the `retry` verb read `max_cost_usd` with `as_cost`. The escalation NOTE counts ordinary decisions only. `_NOT_TYPED` lost its `\b`. `_front_matter_tier` splits on `"\n"`. Changed tests: `test_board_hydrate_hostile.py` and `test_board_mirror_hydrate.py` (a file that adds nothing is False), `test_comms_directives_query.py` (scan), `test_chief_help_routes.py` (table), `test_comms_directives_fields.py` (a surrogate in `text` is the unreadable-body 400), `test_chief_routes.py` (`main()` runs on a free port: the default one may have a server on it).
- 21 — the round-one clean-up; no behaviour changes and the route table is the one it was (177 rules, fingerprint `fa1e371ebe797dc5`). Code: `GET /comms` and `POST /comms/search` live in `blueprints/comms/messages_read.py` (`messages.py` loads `messages_read`, `messages_write`, `messages_crud` as `ROUTE_MODULES`); `BINDING_REFUSED` is in `comms/_helpers.py`; `db/provenance_values.check_author_source` is the one `unknown author_source` ValueError; `scope_names.normalise_root` is the one spelling of a stored project root (backslashes to `/`, trailing `/` dropped, a bare `/` or `C:/` keeps its one) for `chief_session`, `comms/_helpers`, `runner/comms_context` and `runner/board_scope`; `run_tokens.resolve_run_token` is `lookup_run_token` plus the revoked check; `runner/comms_binding.py` owns `BINDING_MARK` and `is_binding_row` (`binding == 1`). Tests: `tests/chief_session_guard.py` defines `_no_watcher_outlives_its_test` once (closes open chiefs, waits up to 5 s for the threads the test started, fails on a board lock the TEST left held, not one it found held, drains the mirrors) and `tests/consistency/test_chief_tests_use_the_guard.py` fails for a test module that opens a chief without importing it (`http_api/test_chief_gate.py` is exempt: it only names `/chief/open` as a refused route). Text: the chief fragment writes a `'` of the root as `%27` in a query string and a `"` or `'` as the JSON escape in a body, no longer offers `-` for standard input (the command and `tower help` still accept it), and says "if your tier holds `answer`"; `comms-post.md` lists all seven `supersede_skipped` reasons; the planning skills read the project board with `&feature=project`. Docs: "recorded as typed" replaces "typed"/"proves" for a `human` message; spike 19 part B is the planned live check.
- 19 — spike, docs only, written from `spike19-part-b-report.md` (the person's live session, claude 2.1.310, 2026-10-26). Part A (daycap's guard on headless spawns) was not run: not measured, no outcome holds, no daycap doc line, and daycap is no backstop until a later spike measures it. Part B: 1 restricted start NO (claude 2.1.310 starts the chief in auto mode; the argv passes no `--permission-mode`, so `ls`, `git status`, `python3 -c` ran unasked and only curl was denied); 2 switches YES without a positive control; 3 hook YES; 4 `tower api` YES after `tower help` (the chief guessed the post's author field); 5 cited answers NOT MEASURED (403 without a cite held and a cited `/comms/answer` stored the typed text, but the goal-run agent asked on the board and exited, so no run waited); 6 limits YES (set to 3 because one run had started); 7 texts YES for the first move, misreadings later; 8 close YES (401). The CHANGELOG known-limit sentence now says what was measured and what stays unmeasured; the 17 proposed tickets (security first: permission mode, the chief's Bash reading its secrets, agents echoing the run token) are in the ticket's Answer.

## Open questions

Settled by the user on 2026-10-13 (the brief's Decided lines). Each line keeps the rejected option
and what would change under it.

- **Rounds.** A) This plan is round one: the tickets here build the server core and prove the
  brief's bar. Round two (§ Round two) is planned as `tower/features/chief-agent-round-two/` once
  round one is built, with its own map linking back, because its tickets build on round-one code
  that does not exist yet (the chief gate, the session tables, `_agent_question`, the `binding`
  column). Until then the user opens a chief with `POST /chief/open`, with no Chief button,
  `tower` CLI, overview, inbox badge or re-queue. B) Plan round two now, in this folder, as
  tickets numbered after round one's, written against round-one interfaces that so far exist
  only on paper.
  Decided: A (also planning guide rule 11: past about 12 tickets, plan in rounds). Round one's
  tickets are the same under both. (Round one grew to 17 tickets in the 2026-10-13 revision; the
  four new ones close gaps in round one's own promises.)
- **Directives from the UI.** A) Only a live chief token whose tier has `decide` may post a
  binding directive until the UI token (RRP-2b) exists. B) Also accept a caller that sends no run
  token and the matching `X-Tower-Secret` (what Studio sends today), posted as `human` with
  `author_source = "none"`, at the cost that any local process that reads
  `~/.sky-tower/server_secret.txt` and leaves out its run token can post a standing order to every
  role. Decided: A (ticket 12). Under B, ticket 12 adds that path: compare the header with
  `middleware._api_secret` through `hmac.compare_digest`, refuse when no secret is configured.
- **Chief session billing.** The chief tab is a runner tab (`SKY_TOWER_GATE_BILLED` set), so the stop
  hook skips it, and the result callback finds no `RunnerState` for `chief:<run_id>`. A) Round one
  leaves it unbilled and round two gets a ticket that bills it (§ Round two, item 8). B) Leave the
  chief unbilled with no ticket. Decided: A. No round-one ticket depends on it. (2026-10-14: round
  two bills it from the claude transcript that `cli_session_id` locates, not from the tab's output,
  which carries no cost summary for an interactive session.)
- **Planner style.** A) The Planner may post goals and tasks and call the three decompose routes,
  which start plan-only planner or consultation agents, but a body with `prompt_override` or
  `stage_overrides` also needs `run`; it never starts build runs or run control. B) The Planner
  posts goals and tasks only and starts no agent. Decided: A (ticket 08). Under B, ticket 08 maps
  the three decompose routes to `run` instead of `plan`.
- **Cited answers.** A) The cited human message must have been typed in the same chief session
  after the agent asked the question. B) Any human message of the same session, so the user can
  answer ahead of time for the chief to relay. Decided: A (ticket 10). Under B, ticket 10 drops
  its two timestamp comparisons.
- **Chief and HQ.** A) The Chief button sits in the top bar next to the HQ toggle, and HQ stays
  as it is. B) The Chief replaces HQ, which survives only as the no-engine fallback (the brief's
  line). Decided: A (2026-10-14). Round one is the same under both. Under B, round two would also
  route the HQ toggle to the Chief and decide where HQ's `AgentQuestionCard` goes.

Not known yet (later tickets or round two settle them):

- Codex human-message capture: codex has a UserPromptSubmit hook, but only through user or
  project config files with trust review. Until round two decides, a codex chief can open, read
  and act, but every relayed answer and every human-escalation acknowledgement is refused, and it
  has no permission file like claude's (only its read-only sandbox). The launcher must say so when
  it offers codex.
- Whether `--strict-mcp-config` with an empty `--mcp-config` behaves as the docs suggest on the
  installed claude: ticket 06 checks it and records the result in `learnings.md`.
- A codex chief runs with `--sandbox read-only`, so each `tower` command asks for approval; the
  docs do not say whether an approved command can reach `127.0.0.1`. Round two's CLI ticket checks
  it on a real codex before the launcher offers codex.
- UserPromptSubmit also fires on scheduled tasks, background subagents reporting back and
  messages another session sends. The chief's `--tools` list leaves out `Agent`, `CronCreate`
  and `Workflow`, which removes the first two, and the session id check (ticket 09) keeps any
  other process from recording. A message another claude session (for example a worker) sends
  into the chief still arrives in the chief's own process with the chief's session id. Ticket 09
  measures whether the hook input tells it apart; if it does, it is stored as `relayed` and can
  never be cited; if not, it is recorded as human and this question stays open (can
  cross-session messaging be turned off for the chief?).
  **Measured by ticket 09 (claude 2.1.304, 2026-10-20):** a message another claude session
  sends into a claude that is not restricted reaches the hook with `prompt` wrapped in
  `<cross-session-message from=... from-name=... from-mode=...>` ... `</cross-session-message>`
  and no other field of the hook input differs (`claude -p` and an interactive tab alike), so the
  hook sends `relayed: true` for it and it is stored as `relayed`, never citable. And a
  `--restricted` claude, which is how the chief starts, binds no inbox socket at all
  (`[uds-messaging] Skipped: restricted session`; other sessions cannot list or message it), so
  on this version nothing can message the chief and the wrapper check is a second line. Still
  open: a typed prompt that holds the wrapper text is stored as `relayed` too (uncitable, so the
  human retypes it); the prompts of a scheduled task or a background subagent have other
  wrappers, not measured (the chief has neither tool); the docs name `crossSessionInbound:
  "refuse"` in a session's settings as the switch that turns inbound messages off, which ticket
  06 does not set and nobody has tried on a chief.
  **Round 2 of ticket 09 (claude 2.1.304, 2026-10-20) supersedes parts of the paragraph above.**
  The marker list is a deny-list of the wrappers measured, not a test for "typed", and these
  words were wrong: "the chief has neither tool" (it has Bash, which starts background tasks) and
  "the session id check keeps any other process from recording" (a process of the same user that
  reads the secret file and the claude `--session-id` in the chief's argv can post a `human`
  row; "only the hook can write" means no chief token can). Measured with the chief's flags, in
  `claude -p` stream-json and in an interactive tab; the tools list claude reports is `Bash`,
  `Glob`, `Grep`, `Read`, and the hook input has the same keys and values for every prompt:
  a background Bash task that ends (`run_in_background`, or a foreground command that hits its
  `timeout` and is moved to the background) is delivered as a prompt wrapped in
  `<task-notification>` whose `<summary>` holds the Bash call's `description`, which the chief
  chooses; the stall check on a background command whose last output looks like a question
  wraps the same way and puts the command's output after the closing tag. The hook now sends
  `relayed: true` for both wrappers. Still open: a task in the project's
  `.claude/scheduled_tasks.json` (also one another session of that project made with a durable
  `CronCreate`) fires in the chief's tab as a bare prompt with nothing to tell it from typing,
  and the usage-limit auto-continue and worker-restart notices are fixed texts, not measured.
  The chief cannot write the file; a process of the same user can. claude has two switches,
  `CLAUDE_CODE_DISABLE_BACKGROUND_TASKS` (the Bash schema loses `run_in_background`, a timed-out
  command dies instead of moving to the background, no `<task-notification>` arrives) and
  `CLAUDE_CODE_DISABLE_CRON` (the scheduler does not start); each worked as an env var and as an
  `env` entry in the `--settings` file. A permission rule is not a switch:
  `Bash(run_in_background:true)` as `permissions.deny` or `--disallowedTools` refuses an explicit
  `run_in_background` but a foreground command with a long `timeout` still moves to the
  background and still ends in a `<task-notification>`. The conductor decides whether ticket
  06's `claude_settings` sets the env vars. `/clear` in the tab changes claude's session id, so nothing more
  is recorded for that tab.
- The UI token (RRP-2b) is still missing: a chief that drops its token is unrestricted on
  loopback, `/events/spawn` still carries every spawn's token and needs no secret, and Studio
  cannot post or retire a binding directive until it lands.
- Still outside this plan from role-read-policy: agent curls to `/code/query` and
  `/record_phase` send no token, and `provenance.stamp()` stores the role as given.
- The stale-directive re-queue (round two) matches directives to roles by `_spawn_role`, which
  returns `build` for quick-fix/debug FIXING spawns while directives say `builder`
  (role-read-policy ticket 10 open item).


## Brief coverage

Every In-scope line of the brief, and where it is built. `R2-n` is item n of § Round two (round
two numbers its own tickets from 01).

| Brief, In scope | Round one (tickets) | Round two (items) |
|---|---|---|
| Chief button and tab replacing HQ; engine choice; style choice; prompt pasted, not sent | 06 interactive `TERMINAL_SPAWN` with `submit: false`, engines `claude` and `codex`; 07 `POST /chief/open` | R2-4 Studio pastes without Enter; R2-5 Chief button next to the HQ toggle, hosting `PromptActionConfig` (HQ stays: § Open questions, "Chief and HQ") |
| Chief styles: a preset plus the actions it may use, enforced through the token; Status, Planner, Operator | 04 tiers and preset-to-tier; 06 tier bound to the session; 08 the gate; 17 built-in texts and the un-editable `chief-connect` fragment | R2-3 richer preset texts; R2-5 `chief` Library category, saving `tier:` |
| The chief's identity: `chief` token for the style, `SKY_TOWER_RUN_TOKEN` only, revoked on close | 05 tables; 06 mint and close; 07 routes and restart cleanup | R2-4 a vitest that the chief tab gets `SKY_TOWER_RUN_TOKEN` (Studio already exports it for runner tabs) |
| Read side: `tower` command set, one overview call through the role-read-policy for `chief` | 08 the chief may read every GET except `/events/*` and `/db/settings`; 17 `tower api` | R2-1 friendly `tower` commands; R2-2 `GET /chief/overview` |
| Write side: only existing routes, refused outside the style's list, never opens agent CLIs | 06 restricted start: no user or project settings, tools limited to Bash, Read, Glob and Grep, no MCP servers; 08 deny by default, tested over every route; 14 project binding by id; 15 ceilings; 13 scenario 2 | R2-1 the write commands |
| Agent questions and decisions: badge, inbox on open or when asked, no LLM turns while away | 10 the pending question kept on the run state | R2-2 `GET /chief/inbox`; R2-3 presets read the inbox on open; R2-6 badge |
| Verifiable relayed answers | 09 human messages recorded from the chief's own session; 10 the cite rule (Sky Tower relays the cited text, once; human escalations) | none |
| Standing directives: binding by role, survive acknowledgement, chief token (or the UI), re-queue | 11 injection by role in a standing-orders block; 12 `POST /comms/directives`, no edits; 16 only the chief retires one, hydration cannot forge one | R2-7 re-queue; the UI path waits for RRP-2b (user's decision, § Open questions) |
| The three run-token holes | 01 SSE; 02 `/db/query`; 03 `/comms/edit` | none |
| The bar | 13 | R2-9 round-two acceptance |

## Round two (outlined; planned once round one is built)

Planned as `tower/features/chief-agent-round-two/` with its own map linking back here (the
user's decision for rounds), in two parts, each with its own acceptance, so neither grows past
about 12 tickets (planning guide rule 11):

- **2a, the chief's hands and signal (server and CLI):** items 1, 2, 3, 8 and 10. At the end of
  2a the chief is fully usable from a tab opened with `POST /chief/open`, sees its inbox, is
  billed, and can report spend.
- **2b, Studio (the launcher and the button):** items 4, 5, 6 and 7. At the end of 2b the user
  opens the chief from the Chief button and never needs `POST /chief/open`.
- Item 9 splits: 2a's acceptance and docs close 2a; 2b's close 2b.

Items, numbered as § Brief coverage cites them:

1. Friendly `tower` commands on top of round one's `tower api` (ticket 17, which already sends
   the token and refuses to run without it). Commands: `overview`, `inbox`, `goals`, `runs`, `board`, `search`,
   `agents`, `goal create`, `decompose`, `start`, `stop`, `control`, `answer --cite`,
   `decide [--binding --to]`, `post`, `help`.
2. `GET /chief/inbox` (pending agent questions from `RunnerState._agent_question`, pending
   decisions, open escalations, a count) and `GET /chief/overview` (agents and model policy,
   goals, running agents, features and tasks, inbox), board rows filtered through
   `read_policy.policy_predicate` for role `chief`.
3. Richer preset texts for Status, Planner and Operator (round one's ticket 17 has short ones
   using `tower api`), rewritten against the friendly commands, each telling the chief to read
   `tower inbox` when it starts. The fixed rules stay in the `chief-connect` fragment, which is
   rewritten against the friendly commands too; the style texts carry only the style.
4. Studio paste-without-Enter: `TerminalSpawnListener` reads `submit === false` and passes a
   `pasteOnly` spawn meta through preload, `global.d.ts` and `terminal.ts` to
   `promptInjector.attachStartupHandling`, which pastes and sends no `\r`; a vitest with a fake
   `IPty`, and one that `buildSpawnEnv` exports `SKY_TOWER_RUN_TOKEN` for the interactive chief tab
   (it already does for runner tabs; the test pins it). Also decide whether the chief tab counts
   against the interactive cap of 5.
5. Chief button and launcher, next to HQ, which stays as it is (§ Open questions, "Chief and HQ").
   The button goes in `studio/src/renderer/src/components/topbar/index.tsx`'s right group, between
   the CLI Engines button (`cliMonitorWrap`) and the HQ toggle (`topbar-chat-toggle`). It shows
   "Chief" and the inbox count (item 6). Below `TOPBAR_COMPACT_BREAKPOINT` (1060 px; the same
   `compact` flag `ProjectSelector` gets) it shows only its icon and the count. The count badge
   follows the CLI Engines dot (`cliMonitorWrap`/`cliDot` in `TopBar.module.css`). The button hosts
   the launcher: a `PromptActionConfig` (pattern: `CommentConfigButton`), engines `claude` and
   `codex`, open / show tab on 409 / close, the tab label carrying the tier, "Save current as
   prompt" adding `tier:` front matter, `'chief'` in the Library `FIXED_CATEGORIES` and its Python
   mirror `skills/prompt_files.CATEGORIES` (the server already reads and writes any
   `<category>/<name>`). When `terminal:preflight` finds no engine, the launcher says so and points
   to HQ. HQ, its toggle and `chat_agent.py` do not change. Before opening, the launcher shows what
   the chief will be: the tier as a badge, the style text, and the `chief-connect` fragment folded
   under one line (the 2026-10-14 external assessment, § 3).
6. Inbox badge on the Chief button (polls `/chief/inbox`; no LLM turns).
7. Stale-directive re-queue: `supervisor/directive_requeue.py`, called from the single-spawn branch
   of `fan_out.run_stage`, re-runs a stage once per binding directive newer than its spawn
   (at most twice) instead of advancing.
8. Bill the chief's own session (the user's decision for cost). Not from the tab's output: an
   interactive claude tab prints no JSON cost summary, only screen output. And not from the
   user's stop hook, which skips runner tabs (`SKY_TOWER_GATE_BILLED`) and which restricted mode
   does not load. Read the claude transcript instead: ticket 06 stored `cli_session_id`, so the
   file is `~/.claude/projects/<cwd slug>/<cli_session_id>.jsonl`. Sum `usage` over assistant
   messages, counting each message id once (one message can span several lines), price it with
   `db/pricing.py`, and write an `AGENT_DONE` plus `BILLING_UPDATE` keyed by the chief's `run_id`
   at close. For a running total while the chief is open, add a Stop hook to the chief's own
   settings file that posts the same sum. Check the transcript's field names on the installed
   claude first; they are not a documented contract. A codex chief needs its own source.
9. Round-two acceptance, `studio/CLAUDE.md`, `README.md` and `docs/WHAT_IS_SKY_TOWER.md` (one
   acceptance for 2a, one for 2b).
10. Report daycap's machine-wide daily spend (`tower spend` over a read-only route): the draft
    in `round-two-drafts/daycap-spend-report.md` (round-one ticket 18 until 2026-10-14), with the
    corrections at its top. Round one's ticket 19 settles what daycap can enforce first.
