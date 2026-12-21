"""Shared constants and helpers for all comms blueprints."""

from __future__ import annotations

import json
import re

from flask import request

from sky_tower_orchestrator.scope_names import normalise_root

_LONE_SURROGATE = re.compile("[\ud800-\udfff]")

# Refusal text of every route that would retire a directive for a caller that may not.
BINDING_REFUSED = "only the chief retires a binding directive"


def has_lone_surrogate(value: object) -> bool:
    """True when a string, a key or a string at any depth of *value* holds a lone surrogate.

    Python's JSON parser accepts ``"\\ud800"`` and returns a ``str`` that SQLite cannot store (the
    write raises ``UnicodeEncodeError``). A valid surrogate pair is one character by now and does
    not count. The walk is iterative, so a deep body cannot make it recurse.
    """
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            if _LONE_SURROGATE.search(item):
                return True
        elif isinstance(item, dict):
            pending.extend(item.keys())
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    return False


def read_json_body(default: dict | None = None) -> dict | None:
    """Parse this request's JSON body, tolerating a non-UTF-8 encoding.

    Agents reach these routes through ``curl``. On Windows a shell that is not in UTF-8
    mode hands curl a **cp1252** body — one em-dash in an agent's prose is byte 0x97 —
    and Flask's ``request.get_json()`` decodes strictly, so the whole request dies. What
    that looked like before this helper existed, measured across all 36 comms POST routes
    with one em-dash in the body:

    - 22 routes (``tasks/claim|complete|fail``, ``goals/run|stop``, ``answer``,
      ``supersede`` …) raised, were caught by the route's own ``except Exception`` and
      returned **500** — the agent's write was simply lost.
    - The rest read ``get_json(silent=True) or {}``, so the body was **silently
      discarded** and the route then rejected the request for a "missing" field that was
      right there in it. That one is worse: it looks like the agent's mistake.

    ``/comms/post`` had already been hardened against exactly this, and the fix was
    copy-pasted into ``/comms/edit`` — but a copy-pasted fix cannot spread, which is the
    whole reason SOLID rule #5 puts shared helpers HERE. This is that helper; every comms
    route reads its body through it.

    Deliberately reads ``request.get_data()`` rather than ``get_json()``, so a client that
    omits ``Content-Type: application/json`` is still understood. That matches what
    ``/comms/post`` has always done, and an agent's write is worth more than header
    pedantry.

    Returns *default* (``None`` unless given) when the body is absent, undecodable, not JSON,
    or holds a lone surrogate (``"\\ud800"``, in a key or in a string at any depth) — so a
    caller keeps whichever contract it already had: ``read_json_body()`` for the routes that
    400 on a bad body, and ``read_json_body({})`` for the routes that fall back to their own
    defaults. A lone surrogate parses, but SQLite cannot store it and the route would answer
    500 with ``UnicodeEncodeError``; a body with other non-ASCII text, or in cp1252, reads as
    before.
    """
    raw = request.get_data()
    if not raw:
        return default
    for encoding in ("utf-8", "cp1252"):
        try:
            parsed = json.loads(raw.decode(encoding))
        except (UnicodeDecodeError, ValueError):
            continue
        if has_lone_surrogate(parsed):
            return default
        return parsed if isinstance(parsed, dict) else default
    return default


_EMBED_TYPES: frozenset[str] = frozenset(
    {"decision", "discovery", "constraint", "warning", "escalation", "artifact"}
)

# 'evaluator' is included on both non-feature tiers: it only ever runs human-initiated (the
# "Suggest tasks" / auto-eval of a board the human opened), so letting it post to the board it
# was launched on matches intent — and is what stops the scope leak where an evaluate run on a
# project/global board escaped to a feature board named after the scope. Keep this in sync with
# _DEFAULT_WRITE_PERMISSIONS in db/queries/app_settings.py (the live perm_table is built there).
_PROJECT_WRITERS: frozenset[str] = frozenset(
    {
        "builder",
        "tester",
        "reviewer",
        "explorer",
        "architect",
        "planner",
        "designer",
        "research",
        "evaluator",
        "director",
        "human",
        "chief",
    }
)
_GLOBAL_WRITERS: frozenset[str] = frozenset({"director", "evaluator", "human"})

# POST /comms/promote has its OWN gate, deliberately NOT _GLOBAL_WRITERS above.
# `retro` is the pipeline role for the RETRO stage (core/flows/team-build.flow.yaml
# `role_map: RETRO: retro`) whose entire job is capturing lessons — if promotion
# reused the raw global-write gate, the one headless stage designed for
# consolidation would be locked out of the higher boards, reproducing the exact
# "knowledge can never move upward" failure that promotion exists to fix.
# Promoting is safe to allow more widely than raw writing because it is
# CONSTRAINED: it can only copy an EXISTING decision/constraint upward, carrying
# provenance columns back to the source — it can never author new global content.
# Deliberately a fixed set, not perm_table-driven: the settings table describes
# who may AUTHOR on a tier, which is the very question promotion sidesteps.
_PROMOTE_WRITERS: frozenset[str] = frozenset(
    {"director", "evaluator", "human", "retro"}
)

_PATH_RE = re.compile(r"(?:[\w.\-]+[/\\])+[\w.\-]+\.[A-Za-z0-9]{1,8}")

_EXT_ARTIFACT_TYPE: dict[str, str] = {
    "md": "md",
    "markdown": "md",
    "txt": "md",
    "py": "code",
    "ts": "code",
    "tsx": "code",
    "js": "code",
    "jsx": "code",
    "go": "code",
    "rs": "code",
    "java": "code",
    "rb": "code",
    "c": "code",
    "h": "code",
    "cpp": "code",
    "css": "code",
    "html": "code",
    "sh": "code",
    "yaml": "code",
    "yml": "code",
    "toml": "code",
    "json": "json",
    "pdf": "pdf",
    "png": "image",
    "jpg": "image",
    "jpeg": "image",
    "gif": "image",
    "svg": "image",
}


def check_write_permission(
    from_agent: str, board: str, perm_table: dict | None = None
) -> bool:
    """Return True when from_agent is allowed to write to the given board tier."""
    if board == "feature":
        return True
    if perm_table is not None:
        roles = perm_table.get(board)
        if roles is not None:
            return "*" in roles or from_agent in roles
    if board == "project":
        return from_agent in _PROJECT_WRITERS
    if board == "global":
        return from_agent in _GLOBAL_WRITERS
    return False


def check_promote_permission(from_agent: str) -> bool:
    """Return True when *from_agent* may promote a message to a higher tier.

    Separate from ``check_write_permission`` on purpose — see _PROMOTE_WRITERS.
    """
    return from_agent in _PROMOTE_WRITERS


def extract_artifact_path(text: str) -> str | None:
    """Recover a file path mentioned in prose when artifact_path was omitted."""
    if not text:
        return None
    match = _PATH_RE.search(text)
    return match.group(0) if match else None


def guess_artifact_type(path: str) -> str | None:
    """Map a file extension to an artifact_type bucket; None when unrecognized."""
    ext = path.rsplit(".", 1)[-1].lower() if "." in path else ""
    return _EXT_ARTIFACT_TYPE.get(ext)


def norm_project_root(project_root: str) -> str:
    return normalise_root(project_root)


def post_task_status(conn, message_id: str, verb: str, reason: str = "") -> None:
    """Post a guaranteed board ``status`` line for a task state transition.

    The SINGLE executor's drain agent transitions each task through
    ``/comms/tasks/{claim,complete,fail}``; this makes each transition emit a
    ``Started`` / ``Done`` / ``Failed`` status on the board, so a headless
    single-agent run shows per-task progress WITHOUT relying on the agent posting
    it. The LOOP executor emits the equivalent supervisor-side via
    ``scheduler._post_task_status`` — the two paths are disjoint (loop claims
    in-process, single via HTTP), so there is no double-post.

    Best-effort: never raises — a status-post failure must not fail the task
    transition. Matches the supervisor's format (Started/Done use text[:110];
    Failed uses text[:80] + reason[:80]).
    """
    try:
        from sky_tower_orchestrator.db.queries.comms import post_message
        from sky_tower_orchestrator.runner.provenance import system_stamp

        row = conn.execute(
            "SELECT board, scope, text FROM comms_messages "
            "WHERE id=? AND deleted_at IS NULL",
            (message_id,),
        ).fetchone()
        if row is None:
            return
        text = row["text"] or message_id
        if reason:
            line = f"{verb}: {text[:80]} — {reason[:80]}"
        else:
            line = f"{verb}: {text[:110]}"
        post_message(
            conn,
            board=row["board"] or "feature",
            scope=row["scope"] or "",
            from_agent="supervisor",
            type="status",
            text=line,
            **system_stamp(),
        )
    except Exception:
        import logging

        logging.getLogger("tower.http").debug("post_task_status failed", exc_info=True)


def task_duration_seconds(task: dict) -> float | None:
    """Wall-clock seconds from claim to completion for a task row.

    Uses ``completed_at`` (done) or ``failed_at`` (failed) as the end stamp. Returns
    ``None`` when either bound is missing (still pending/in_progress, or a legacy row
    predating the columns). Negative deltas from clock skew clamp to 0.
    """
    from datetime import datetime

    claimed = task.get("claimed_at")
    completed = task.get("completed_at") or task.get("failed_at")
    if not claimed or not completed:
        return None
    try:
        start = datetime.fromisoformat(str(claimed).replace("Z", "+00:00"))
        end = datetime.fromisoformat(str(completed).replace("Z", "+00:00"))
        secs = (end - start).total_seconds()
        return secs if secs > 0 else 0.0
    except Exception:
        return None


def refuse_agent_on_human_gate(conn, request, message_id: str):
    """403 when an agent run (live run token) tries to close a human-addressed escalation.

    Only a human closes a human gate (fsm_human_gate.py). Acknowledging or deleting the row is
    how one is closed, and both routes trust the body's ``agent`` / nothing at all, so an agent
    could otherwise clear the gate "as human". Returns None when the call may proceed; a caller
    with no run token is unaffected until the UI token (RRP-2b) can tell Studio from an agent.
    The one run token let through is a chief's, for the one escalation whose acknowledgement the
    chief gate has just checked cites a human message typed after it (``g.chief_cited_gate``).
    """
    from flask import g, jsonify

    from sky_tower_orchestrator.http_server.run_identity import caller_identity

    if caller_identity(request).kind != "run":
        return None
    row = conn.execute(
        "SELECT type, to_agent FROM comms_messages WHERE id=?", (message_id,)
    ).fetchone()
    if row is None or row["type"] != "escalation":
        return None
    if str(row["to_agent"] or "").strip().lower() != "human":
        return None
    if getattr(g, "chief_cited_gate", None) == message_id:
        return None
    return jsonify({"error": "only a human closes a human-addressed escalation"}), 403


def edit_stamp(request) -> dict:
    """Author columns for an edit: the editor's own stamp, never the original author's.

    ``POST /comms/edit`` passes this to ``update_message_text`` so the row carries whoever
    last changed its words. No token gives ``author_source="none"``.
    """
    from sky_tower_orchestrator.http_server.run_identity import caller_identity
    from sky_tower_orchestrator.runner.provenance import stamp

    return stamp(caller_identity(request))
