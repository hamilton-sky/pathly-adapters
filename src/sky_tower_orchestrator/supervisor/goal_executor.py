"""Goal execution strategies: single, loop, and team executors."""

from __future__ import annotations

from typing import Callable, Optional

_DEFAULT_MODEL = "claude-sonnet-4-6"
_TEAM_FLOW = "team-build"
# `executor: loop` IS this flow (fsm-fan-out Phase E) — a single fan-out state whose
# per-task drain is the flat, gate-less product `loop` has always been, now driven by the
# ONE engine. The NAME matters beyond addressing the YAML: run_history classifies a
# bare-uuid run with adapter "goal-loop" as a loop PARENT (windowing its sched-* task rows
# into one run), and terminal_reconcile buckets the Monitor's RECENT list off the same
# string. Renaming the flow silently re-buckets every loop run as a flow.
_LOOP_FLOW = "goal-loop"

# Board-scoped run kind per flow (board-scoped-storage): a flow run ON a board nests under
# features/<f>/<kind>/<slug>. Known run-flows map to their kind; goal/feature-decompose flows
# use 'goals'; any OTHER (custom, user-created) flow gets its OWN name as the kind — a new flow
# 'audit' nests at features/<f>/audit/<slug>, self-describing on disk with no code change.
_FLOW_KIND = {"debug": "debugs", "explore": "explorations", "quick-fix": "fixes"}
_GOAL_FLOWS = frozenset({"team", "team-build", "consultation", "test", _LOOP_FLOW, ""})


def _flow_kind(flow: str) -> str:
    from sky_tower_orchestrator.scope_names import is_flow_name

    f = flow or ""
    if f in _FLOW_KIND:
        return _FLOW_KIND[f]
    if f not in _GOAL_FLOWS and not is_flow_name(f):
        raise ValueError(f"flow {f!r} is not one name")
    return "goals" if f in _GOAL_FLOWS else f


def _safe_call(fn: Optional[Callable], *args) -> None:
    """Invoke a lifecycle callback best-effort; a bad callback never breaks a run."""
    if fn is None:
        return
    try:
        fn(*args)
    except Exception:
        pass


def _reset_fsm_state_for_flow(flow_name: str, scope: str, project_root: str) -> None:
    """Re-seed a topic's persisted FSM state to *flow*'s initial state when it is stale.

    FSM state is keyed by TOPIC (the on-disk slug), NOT by flow — so a topic that previously
    ran any flow to ``DONE`` (or ran a *different* flow, leaving a ``current`` this flow does
    not declare) breaks a fresh FSM-driven run two ways:
      • ``current == "DONE"`` → ``next_action`` short-circuits to ``{done: True}`` and the loop
        exits having spawned ZERO stages — the "run started but no terminal opened" symptom.
      • ``current`` is a foreign state (e.g. team's ``BUILDING`` under the ``consultation`` flow)
        → ``agent_map[current]`` raises ``KeyError`` and the run errors.
    Before (re)launching an FSM flow from the goal layer we re-seed ``states[0]`` in exactly
    those two cases; a valid non-terminal state for *this* flow is left so it can resume.

    We write the raw row via ``eventlog._write_state_db`` (not ``write_state``) because
    ``write_state`` enforces transition validity and would reject ``DONE → <initial>``.
    Best-effort: callers already refuse when a run is actively running/paused/awaiting, so we
    only ever reset a finished/foreign/errored state — never a live one. Any failure is logged
    and swallowed so a reset hiccup never blocks the run.
    """
    try:
        from pathlib import Path

        from sky_tower_orchestrator import eventlog
        from sky_tower_orchestrator.fsm_ops import _load_flow, _resolve_storage_path

        flow_cfg = _load_flow(flow_name, project_root or None) or {}
        states = flow_cfg.get("states") or []
        if not states:
            return
        storage_path = _resolve_storage_path(flow_cfg, project_root or "", scope)
        cur = (eventlog.read_state(str(storage_path)) or {}).get("current")
        if cur is None:
            return  # no prior state — next_action defaults to states[0]
        if cur in states and cur != "DONE":
            return  # valid, non-terminal state for THIS flow — let it resume
        feature_dir = Path(str(storage_path))
        eventlog._write_state_db(feature_dir, feature_dir.name, {"current": states[0]})
    except Exception:
        import logging

        logging.getLogger(__name__).debug(
            "_reset_fsm_state_for_flow(%s, %s) failed", flow_name, scope, exc_info=True
        )


def start_goal_run(
    goal_id: str,
    *,
    executor_override: str | None = None,
    flow_override: str | None = None,
    project_root: str = "",
    adapter: str = "claude",
    model: str = "",
    progress: str = "",
    ability_ids: Optional[list] = None,
    prompt_override: str = "",
    stage_overrides: Optional[dict] = None,
    broadcast_fn: Optional[Callable] = None,
    event_broadcast_fn: Optional[Callable] = None,
    on_start: Optional[Callable] = None,
    on_done: Optional[Callable] = None,
    spawn_fn: Optional[Callable] = None,
    start_fn: Optional[Callable] = None,
    block: bool = False,
) -> dict:
    """Read the goal's executor and dispatch its DAG.

    Returns a dict with `ok` and, on failure, a `reason` the HTTP layer maps to a
    status code (not_found→404, not_goal→400, board_busy→409, not_implemented→501).
    executor_override wins over the goal's stored executor and is persisted back.
    ``stage_overrides`` (the flow gate's transient {state: prompt} map) applies only to
    the 'team' executor's FSM flow — single/loop ignore it (they use prompt_override).
    """
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.comms import set_goal_executor

    conn = get_db()
    row = conn.execute(
        "SELECT id, board, scope, text, type, executor FROM comms_messages "
        "WHERE id=? AND deleted_at IS NULL",
        (goal_id,),
    ).fetchone()
    if row is None:
        return {
            "ok": False,
            "reason": "not_found",
            "error": f"goal {goal_id!r} not found",
        }
    if (row["type"] or "") != "goal":
        return {
            "ok": False,
            "reason": "not_goal",
            "error": f"message {goal_id!r} is type={row['type']!r}, not 'goal'",
        }

    board = row["board"] or "feature"
    scope = row["scope"] or ""
    goal_text = row["text"] or ""
    if executor_override and executor_override.strip():
        executor = executor_override.strip().lower()
        if executor != (row["executor"] or ""):
            set_goal_executor(conn, goal_id, executor)
    else:
        executor = (row["executor"] or "single").strip().lower()

    if executor not in ("single", "loop", "team"):
        return {
            "ok": False,
            "reason": "unknown_executor",
            "error": f"unknown executor {executor!r} (expected single|loop|team)",
        }

    # ── Cross-feature collision gate (overlap-aware, pre-isolation) ───────────
    # Features whose file sets are DISJOINT (e.g. a backend feature vs a frontend
    # feature) run in PARALLEL; a feature that would touch files an ACTIVE feature is
    # already claiming is serialized (reason=project_busy). A feature that declared
    # no files claims "*" → overlaps everything → conservative serialize. Flip the
    # `serialize_feature_builds` setting to false to drop the gate entirely (full
    # parallel — you accept the risk). Superseded by worktree isolation later.
    from sky_tower_orchestrator.db.queries.app_settings import get_setting
    from sky_tower_orchestrator.db.queries.comms_tasks import feature_task_files
    from sky_tower_orchestrator.supervisor import file_claims

    _serialize = (
        get_setting(conn, "serialize_feature_builds", "true") or "true"
    ).strip().lower() not in ("false", "0", "off", "no")
    _claimed_scope = scope or (project_root or "project")
    if _serialize:
        _my_files = feature_task_files(conn, scope, goal_id) if scope else set()
        _conflict = file_claims.try_claim(_claimed_scope, _my_files)
        if _conflict is not None:
            return {
                "ok": False,
                "reason": "project_busy",
                "error": (
                    f"feature {scope!r} overlaps files an active feature "
                    f"({_conflict!r}) is editing — overlapping features build one at a time"
                ),
                "holder": _conflict,
            }

    def _release_project() -> None:
        if _serialize:
            file_claims.release(_claimed_scope)

    def _on_done_release(*args) -> None:
        try:
            _release_project()
        finally:
            _safe_call(on_done, *args)

    try:
        if executor == "single":
            result = _run_single(
                goal_id,
                board,
                scope,
                goal_text,
                project_root=project_root,
                adapter=adapter,
                model=model,
                progress=progress,
                ability_ids=ability_ids,
                prompt_override=prompt_override,
                broadcast_fn=broadcast_fn,
                on_start=on_start,
                on_done=_on_done_release,
                spawn_fn=spawn_fn,
                block=block,
            )
        elif executor == "loop":
            result = _run_loop(
                goal_id,
                board,
                scope,
                project_root=project_root,
                adapter=adapter,
                model=model,
                broadcast_fn=broadcast_fn,
                event_broadcast_fn=event_broadcast_fn,
                on_start=on_start,
                on_done=_on_done_release,
                spawn_fn=spawn_fn,
                block=block,
                start_fn=start_fn,
            )
        else:  # team
            result = _run_team(
                goal_id,
                board,
                scope,
                flow=(flow_override or _TEAM_FLOW),
                project_root=project_root,
                adapter=adapter,
                model=model,
                broadcast_fn=broadcast_fn,
                on_start=on_start,
                on_done=_on_done_release,
                start_fn=start_fn,
                stage_overrides=stage_overrides,
            )
    except Exception:
        _release_project()
        raise

    # Free the project gate when on_done will NOT fire it asynchronously:
    #  • block=True → the run already finished synchronously (idempotent if on_done did it);
    #  • dispatch refused/failed → on_done never fires.
    # A successful async run (block=False) keeps the gate until its on_done releases it.
    if block or not (isinstance(result, dict) and result.get("ok")):
        _release_project()
    return result


def _run_single(
    goal_id: str,
    board: str,
    scope: str,
    goal_text: str,
    *,
    project_root: str,
    adapter: str,
    model: str,
    progress: str,
    ability_ids,
    prompt_override,
    broadcast_fn,
    on_start,
    on_done,
    spawn_fn,
    block: bool,
) -> dict:
    """ONE agent drains the whole goal via start_board_run + drain-dag skill."""
    from sky_tower_orchestrator.supervisor.board_run import start_board_run

    instructions = (
        f"Drain the task-DAG for goal_id={goal_id!r} on the '{board}' board, "
        f"scope '{scope}'. Pass goal_id={goal_id!r} as the goal_id query param when "
        f"polling ready tasks so you run only THIS goal's tasks."
        + (f"\n\nGoal: {goal_text}" if goal_text else "")
    )
    result = start_board_run(
        board,
        scope,
        "single-agent",
        instructions=instructions,
        project_root=project_root,
        model=model or _DEFAULT_MODEL,
        adapter=adapter or "claude",
        skill="development/drain-dag",
        ability_ids=ability_ids or None,
        prompt_override=prompt_override or "",
        progress=progress,
        broadcast_fn=broadcast_fn,
        on_start=on_start,
        on_done=on_done,
        spawn_fn=spawn_fn,
        block=block,
    )
    if isinstance(result, dict) and result.get("ok"):
        result["executor"] = "single"
        result["goal_id"] = goal_id
    return result


def _run_loop(
    goal_id: str,
    board: str,
    scope: str,
    *,
    project_root: str,
    adapter: str,
    model: str,
    broadcast_fn,
    event_broadcast_fn,
    on_start,
    on_done,
    spawn_fn,
    block: bool,
    start_fn=None,
) -> dict:
    """`executor: loop` runs the FSM — the second engine is gone (fsm-fan-out Phase E).

    This used to BE an engine: it built its own ``RunnerState``, took a board lock, and drove
    ``scheduler_loop`` top-level as a peer of ``orchestrator._loop``. Everything it did is now
    done by the FSM running the ``goal-loop`` flow, whose single ``DRAINING`` state declares
    ``parallel_states`` and so hands the frontier to ``supervisor/fan_out.py`` — the same
    scheduler, as the executor OF a state instead of a rival to the one that owns the flow.

    **The product is unchanged.** ``goal-loop`` is a flat drain (``development/execute-task``
    per task, no REVIEWING/TESTING/RETRO between tasks), not ``team-build``. Retiring ``loop``
    INTO the team flow — which is what "``executor: loop`` becomes a parallel flow" was
    originally scoped as — would have handed a user who picked ``loop`` for speed a fully
    reviewed pipeline instead. It is the ENGINE that was retired, not the fast path.

    What the goal run gains, all of it from the DB being the authority: a ``fsm_state`` row (so
    ``tower-status`` and the ``STATE.json`` export can see it), a ``STATE_TRANSITION`` audit
    trail, park/resume on a human checkpoint, the escalation ladder, and the two verify
    ``command_gate``s as ROUTED gates — ``goal_verify.verify_clean_drain`` ran the same two
    commands but could only post an escalation and stop, where a gate re-drives a fix.

    ``spawn_fn``/``event_broadcast_fn``/``block`` are kept in the signature because
    ``start_goal_run`` passes them positionally for every executor; they belonged to the drain
    this no longer performs. ``start_fn`` is the seam that replaces them — the same one
    ``_run_team`` uses.
    """
    result = _run_team(
        goal_id,
        board,
        scope,
        flow=_LOOP_FLOW,
        project_root=project_root,
        adapter=adapter,
        model=model,
        broadcast_fn=broadcast_fn,
        on_start=on_start,
        on_done=on_done,
        start_fn=start_fn,
        event_broadcast_fn=event_broadcast_fn,
    )
    if isinstance(result, dict) and result.get("ok"):
        # The dispatcher's own label, NOT the flow's: callers (and the persisted goal row)
        # address this as `loop`, and `_run_team` stamps "team".
        result["executor"] = "loop"
    return result


def _run_team(
    goal_id: str,
    board: str,
    scope: str,
    *,
    flow: str = _TEAM_FLOW,
    project_root: str,
    adapter: str,
    model: str,
    broadcast_fn,
    on_start,
    on_done,
    start_fn,
    stage_overrides: Optional[dict] = None,
    event_broadcast_fn=None,
) -> dict:
    """Run an FSM flow (default team-build) on the goal's scope via start_run."""
    from sky_tower_orchestrator.supervisor import board_lock
    from sky_tower_orchestrator.supervisor.registry import get_state

    if board_lock.holder(board, scope) is not None:
        return {
            "ok": False,
            "reason": "board_busy",
            "error": "board is busy (a run holds the lock)",
        }
    existing = get_state(scope)
    if existing is not None and existing.status in (
        "running",
        "paused",
        "awaiting_decision",
    ):
        return {
            "ok": False,
            "reason": "board_busy",
            "error": f"a pipeline run is already active for {scope!r} (status={existing.status})",
        }

    # Board-scoped on-disk home + FSM topic for the run (board-scoped-storage): a flow run on a
    # board nests under that board — features/<feature>/<kind>/<slug> (project/global under
    # tower/project/<kind>/<slug>), where <kind> is the flow's kind (debug->debugs,
    # explore->explorations, quick-fix->fixes, else goals). The dir is materialized below, so
    # _resolve_storage_path's tower/<topic> candidate lands the run there regardless of the flow
    # template; the slug is the run identity within it.
    from sky_tower_orchestrator.supervisor.goal_decomposer import board_run_topic

    slug = scope  # fallback
    if project_root and goal_id:
        try:
            from sky_tower_orchestrator.db.connection import get_db
            from sky_tower_orchestrator.supervisor.slug import ensure_goal_slug

            slug = ensure_goal_slug(get_db(project_root or None), goal_id)
        except Exception:
            pass
    # The flow is one name, and it exists, before a folder is made for it.
    try:
        kind = _flow_kind(flow)
        if start_fn is None:
            from sky_tower_orchestrator.fsm_ops import _load_flow

            _load_flow(flow, project_root or None)
    except Exception:
        return {
            "ok": False,
            "reason": "unknown_flow",
            "error": f"flow {flow!r} not found (run any seeded flow: team-build, debug, quick-fix, …)",
        }

    topic = board_run_topic(board, scope, kind, slug)
    if project_root:
        try:
            import os

            os.makedirs(
                os.path.join(project_root, "tower", *topic.split("/")), exist_ok=True
            )
        except Exception:
            pass

    _start = start_fn
    if _start is None:
        from sky_tower_orchestrator.supervisor.api import start_run as _start

        # Only re-seed when driving the REAL FSM — a test start_fn owns its own state.
        _reset_fsm_state_for_flow(flow, topic, project_root)

    try:
        state = _start(
            topic=topic,
            flow=flow,
            project_root=project_root or "",
            model=model or _DEFAULT_MODEL,
            broadcast_fn=broadcast_fn,
            # Goal executors are headless one-shots per stage — never the interactive REPL
            # path (which start_run defaults to). interactive=True would spawn a bare REPL
            # and hang waiting on prompt injection. Mirror _decompose_consultation.
            interactive=False,
            # Carry the goal context and fire the lifecycle on_done on terminal status so
            # the goal-run indicator clears even when the FSM flow ends in error.
            goal_id=goal_id,
            on_done=on_done,
            stage_overrides=stage_overrides,
            # A fan-out state's per-task board events (goal-loop); none for other flows.
            event_broadcast_fn=event_broadcast_fn,
            board=board if flow == _LOOP_FLOW else "",  # loop task prompts post on it
        )
    except ValueError as exc:
        return {"ok": False, "reason": "board_busy", "error": str(exc)}

    run_id = getattr(state, "run_id", "") or ""
    _safe_call(on_start, run_id)
    return {
        "ok": True,
        "run_id": run_id,
        "executor": "team",
        "flow": flow,
        "goal_id": goal_id,
        "status": "started",
    }
