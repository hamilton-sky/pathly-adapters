"""Fan-out execution for ONE FSM state — the DAG scheduler as a stage executor.

``scheduler_loop`` was wired as a rival ENGINE: ``goal_executor._run_loop`` called it
top-level, as a peer of ``orchestrator._loop``. This module makes it the fan-out executor
*of a state* instead, which is what turned two engines into one:

    next_action() -> current_state = "BUILDING"
          |
          +- NOT parallel --> spawn one agent          (unchanged)
          |
          +- parallel ------> scheduler_loop(...)      <- the fan-out
          |                     returns when the frontier is drained
          v
    run_gates(BUILDING -> REVIEWING)   <- the JOIN. ONE gate run, after every worker
          |                               finished. Not called here.
          v
    complete_stage() -> write_state("REVIEWING")

``fsm_state.current`` stays the scalar ``"BUILDING"`` for the whole drain — the FSM keeps
ownership of flow, states, gates and transitions; the scheduler owns only "run these N
ready tasks". The parallelism lives inside a state's *execution*, not in the state
vocabulary, so ``write_state``'s legality check, the ``STATE.json`` export, the ``tower-*``
CLI and Studio's flow editor are all untouched.

Phase C moved the fan-out here with ``SerialIsolation`` pinned; Phase D unpinned it behind
``AuditedLaneIsolation`` (parallel only while the frontier's lane partition audits safe);
**Phase E made this the ONLY drain** — ``executor: loop`` is now the ``goal-loop`` flow,
whose single ``DRAINING`` state comes through here like any other fan-out state.

See: tower/features/.archive/fsm-fan-out/SPEC.md
"""

from __future__ import annotations

import logging
from typing import Callable, Optional

logger = logging.getLogger("tower.fan_out")


def load_flow_config(flow_name: str, project_root: str) -> dict:
    """The flow's own dict, or ``{}`` when it cannot be loaded.

    ``{}`` answers ``parallel_config`` with ``None`` -> the single-spawn path, i.e. today's
    exact behaviour. So a flow that fails to load degrades the loop to its pre-fan-out
    self rather than failing a run that never needed the flow dict before this.
    """
    try:
        from sky_tower_orchestrator.fsm_ops import _load_flow

        config = _load_flow(flow_name, project_root)
        return config if isinstance(config, dict) else {}
    except Exception:
        logger.debug("fan_out: could not load flow %r", flow_name, exc_info=True)
        return {}


def parallel_config(flow_config: dict, state_name: str) -> Optional[dict]:
    """The state's ``parallel_states`` entry, or ``None``.

    ``None`` means today's single spawn — the answer for every state of every packaged
    flow, since none declares ``parallel_states`` (Phase B). A bodiless YAML entry
    (``BUILDING:`` -> ``None``) is a real opt-in with all defaults, hence ``{}`` rather
    than ``None``: the two must not collapse.
    """
    states = (flow_config or {}).get("parallel_states")
    if not isinstance(states, dict) or state_name not in states:
        return None
    entry = states[state_name]
    return dict(entry) if isinstance(entry, dict) else {}


def _resolve_isolation(
    config: dict, state_name: str, board: str, scope: str, goal_id: Optional[str]
):
    """The isolation this state drains with (Phase D — parallelism is on, but gated).

    ``serial`` is obeyed literally. ``worktree`` is legal vocabulary whose implementation
    is still a stub (``WorktreeIsolation`` raises ``NotImplementedError``), so it degrades
    to serial with a warning rather than crashing a run.

    ``lane`` — the default — returns ``AuditedLaneIsolation``: real lane parallelism, but
    only for as long as the frontier's lane partition actually audits safe, re-checked
    every scheduling round. On today's DAGs (no declared footprints) that audits UNSAFE
    and the drain stays serial, which is the correct answer, not a failure: the swap can
    never be worse than Phase C's behaviour, and becomes parallel exactly when a planner
    has declared lanes and footprints that hold up.
    """
    from sky_tower_orchestrator.supervisor.isolation import SerialIsolation

    requested = config.get("isolation") or "lane"
    if requested == "serial":
        return SerialIsolation()
    if requested == "worktree":
        logger.warning(
            "fan_out: state %s asks for isolation='worktree', which is still a stub — "
            "draining serially instead.",
            state_name,
        )
        return SerialIsolation()

    from sky_tower_orchestrator.supervisor.lane_partition import AuditedLaneIsolation

    max_workers = config.get("max_workers")
    return AuditedLaneIsolation(
        board,
        scope,
        goal_id,
        max_workers=max_workers if isinstance(max_workers, int) else None,
    )


def _frontier_scope(state) -> str:
    """The board scope whose ready tasks this stage drains.

    NOT ``state.topic``. For a plain feature pipeline the two are the same string, but a
    GOAL-scoped run's FSM topic is the run's own storage slug —
    ``features/<feature>/goals/<slug>`` — while its tasks live on the parent board at
    ``scope=<feature>``. ``get_ready_tasks`` ANDs ``scope IN (…)`` with ``goal_id``, so
    draining by the topic returns an EMPTY frontier: measured 0 ready tasks against 3 for
    the same goal. That made every goal run through a parallel flow a silent no-op — the
    stage would "drain" nothing and advance.

    ``_run_board_scope`` is the SAME derivation the spawn chokepoint stamps telemetry with
    (prefer the identity issued at spawn, else ``resolve_board_scope``), so the frontier, the
    prompt's ``<feature>`` and the run's ``board_scope`` column can never disagree about which
    board this run belongs to. It degrades to ``state.topic`` — today's exact behaviour — when
    nothing better resolves.

    The join still agrees: ``require_tasks_done`` counts by ``goal_id`` when a run has one and
    by ``(board, scope)`` otherwise, which is precisely the pair used here.
    """
    try:
        from sky_tower_orchestrator.supervisor.terminal_identity import _run_board_scope

        return _run_board_scope(state, None) or state.topic
    except Exception:
        logger.debug("fan_out: board-scope resolution failed", exc_info=True)
        return state.topic


def _goal_board(goal_id: str | None) -> str:
    """The board whose ready tasks this stage drains: the goal's own, else ``"feature"``.

    A chief posts its goals and tasks on the project board, where ``_frontier_scope``
    resolves the project root; asking for ``("feature", <root>)`` found nothing, so a
    project-board loop goal drained no task. ``"feature"`` stays the answer for a run with no
    goal, or a goal row with no board.
    """
    if not goal_id:
        return "feature"
    try:
        from sky_tower_orchestrator.db.connection import get_db
        from sky_tower_orchestrator.db.queries.comms_goal_fields import (
            get_goal_board_scope,
        )

        found = get_goal_board_scope(get_db(), goal_id)
        return found[0] if found else "feature"
    except Exception:
        logger.debug("fan_out: goal board lookup failed", exc_info=True)
        return "feature"


def _merge_drain_result(drained: dict, cost_usd: float) -> dict:
    """Fold a ``scheduler_loop`` result into the shape a single spawn returns.

    ``_loop``'s downstream handling reads ``cost_usd`` / ``session_id`` /
    ``_outcome_is_failure``, so returning that exact shape is what keeps the orchestrator
    untouched below the call site.

    ``session_id`` is **None by construction**: a fan-out cannot carry one CLI session
    across N agents, and threading one through would corrupt context the moment Phase D
    lets two workers run at once. The FSM loop treats that as "open a new session next
    stage", which is correct here.

    ``outcome="failed"`` when tasks ESCALATED (retries exhausted — ``task_retry``) or
    DEADLOCKED (an unsatisfiable ``depends_on``; the frontier can never drain). Both mean
    the stage did not finish its work. It is deliberately not fatal to the stage: the join
    is ``require_tasks_done``, which blocks the transition on exactly these tasks, and the
    plain-failure path already reports a self-reported failure as a RUNNER_WARNING while
    letting the gate decide. "Frontier drained, these escalated" is the honest report.

    ``outcome="failed"`` too when tasks WAIT on a question (``task_wait_outcome``): a parked task
    is not done, and ``_drain`` records it on the run so the stage ends the run with
    ``waiting_for_answer`` instead of handing the join's ``INCOMPLETE_TASKS`` to a builder.
    """
    escalated = list(drained.get("failed") or [])
    deadlocked = list(drained.get("deadlocked") or [])
    completed = list(drained.get("completed") or [])
    waiting = list(drained.get("waiting") or [])
    merged: dict = {
        "cost_usd": cost_usd,
        "session_id": None,
        "outcome": "failed" if (escalated or deadlocked or waiting) else "success",
        "result": {
            "fan_out": True,
            "completed": completed,
            "failed": escalated,
            "blocked": list(drained.get("blocked") or []),
            "deadlocked": deadlocked,
            "waiting": waiting,
        },
    }
    if waiting:
        merged["error"] = (
            f"waiting_for_answer: {len(waiting)} task(s) wait for an answer to a question "
            f"({len(completed)} completed)"
        )
    elif escalated or deadlocked:
        merged["error"] = (
            f"fan-out drained with {len(escalated)} escalated and "
            f"{len(deadlocked)} deadlocked task(s) "
            f"({len(completed)} completed) — require_tasks_done will block the transition"
        )
    return merged


_DRAIN_KEYS = ("completed", "failed", "blocked", "deadlocked", "waiting")


def _concat_drains(first: dict, second: dict) -> dict:
    """The two drains' lists concatenated, each id once (a task can wait in both)."""
    out = dict(first)
    for key in _DRAIN_KEYS:
        ids = list(first.get(key) or [])
        out[key] = ids + [t for t in (second.get(key) or []) if t not in ids]
    return out


def _still_waiting(task_ids: list) -> list:
    """``task_waits.still_waiting``: a task released and run again is no longer a wait (an
    unreadable row keeps the list)."""
    if not task_ids:
        return []
    try:
        from sky_tower_orchestrator.db.connection import get_db
        from sky_tower_orchestrator.db.queries.task_waits import still_waiting

        return still_waiting(get_db(), list(task_ids))
    except Exception:
        logger.warning("re-reading waiting tasks %s failed", task_ids, exc_info=True)
        return list(task_ids)


def _restore_freed(drained: dict, waited: list, board: str, scope: str) -> list:
    """``task_waits.restore_freed_waits`` on a drain's deadlocked tasks, dropped from its lists."""
    try:
        from sky_tower_orchestrator.db.connection import get_db
        from sky_tower_orchestrator.db.queries.task_waits import restore_freed_waits

        dead = list(drained.get("deadlocked") or [])
        restored = restore_freed_waits(get_db(), board, scope, list(waited), dead)
    except Exception:
        logger.warning("restoring freed waiting tasks failed", exc_info=True)
        return []
    for key in ("deadlocked", "blocked"):
        drained[key] = [t for t in drained.get(key) or [] if t not in restored]
    return restored


def _drain(
    state,
    config: dict,
    state_name: str,
    broadcast_fn: Optional[Callable],
    autonomy: bool,
) -> dict:
    """Drain this state's ready tasks through ``scheduler_loop`` and merge the result.

    When the drain ends with tasks parked on a question whose consult is still pending, it waits
    for the consults (``consult_wait``) and drains again while that releases tasks; the results
    are concatenated, the cost is the one tracker's total, and ``waiting`` keeps only the tasks
    that still wait (``task_waits.still_waiting``).
    """
    import sky_tower_orchestrator.supervisor as _sup
    from sky_tower_orchestrator.supervisor import consult_wait
    from sky_tower_orchestrator.supervisor.drain import drain_frontier
    from sky_tower_orchestrator.supervisor.task_wait_outcome import note_run_waits

    goal_id = getattr(state, "goal_id", "") or None
    board = _goal_board(goal_id)
    scope = _frontier_scope(state)

    def _spawn(task_state, instructions, adapter, model, task_run_id, task_broadcast):
        # session=None: see _merge_drain_result. autonomy is threaded from the FSM stage so
        # a fan-out worker gets the same permission posture as the single spawn it replaces.
        return _sup._run_stage_via_terminal(
            task_state,
            instructions,
            adapter,
            model,
            task_run_id,
            task_broadcast,
            session=None,
            autonomy=autonomy,
        )

    def _abort_check() -> bool:
        # ONLY the FSM's own abort — drain_frontier folds the cost cap in, so neither
        # caller can forget it.
        return bool(getattr(state, "_abort_flag", False))

    def _drain_once(tracker=None):
        return drain_frontier(
            state,
            board,
            scope,
            isolation=_resolve_isolation(config, state_name, board, scope, goal_id),
            spawn_fn=_spawn,
            abort_check=_abort_check,
            broadcast_fn=broadcast_fn,
            # Per-task task_claimed/task_done COMMS_UPDATEs. `executor: loop` handed these to
            # scheduler_loop directly; now the FSM owns the drain, so the run carries the
            # broadcaster (supervisor/ may not import http_server/ to fetch one itself).
            event_broadcast_fn=getattr(state, "_comms_broadcast_fn", None),
            goal_id=goal_id,
            # The same tracker on a drain after a consult wait: one cost cap, one total.
            tracker=tracker,
        )

    drained, tracker = _drain_once()
    # A task freed by an answer during the drain's deadlock check is pending, not deadlocked.
    restored = _restore_freed(drained, drained.get("waiting") or [], board, scope)
    while (drained.get("waiting") or restored) and not tracker.exceeded():
        if _abort_check():
            break
        released = restored or consult_wait.wait_for_consults(
            _still_waiting(drained["waiting"]),
            lambda: _abort_check() or bool(tracker.exceeded()),
            consult_wait.WAIT_TIMEOUT,
        )
        if not released or _abort_check() or tracker.exceeded():
            break
        more, tracker = _drain_once(tracker)
        if not any(more.get(k) for k in _DRAIN_KEYS):
            break  # the released tasks were not claimed: do not spin
        waited = list(drained.get("waiting") or []) + list(more.get("waiting") or [])
        restored = _restore_freed(more, waited, board, scope)
        drained = _concat_drains(drained, more)
    drained["waiting"] = _still_waiting(drained.get("waiting") or [])
    merged = _merge_drain_result(drained, tracker.total)
    note_run_waits(state, merged["result"]["waiting"])
    tracker.report(merged)  # stamps error/cost_cap_exceeded when the cap was breached
    return merged


def run_stage(
    state,
    flow_config: dict,
    state_name: str,
    instructions: str,
    adapter: str,
    model: str,
    run_id: str,
    broadcast_fn: Optional[Callable],
    *,
    session: Optional[str] = None,
    autonomy: bool = True,
) -> dict:
    """ONE call site for executing an FSM stage.

    No ``parallel_states`` entry -> delegates to ``_run_stage_via_terminal`` with the
    identical arguments, so the single-spawn path is byte-for-byte what it was. That spawn
    goes through ``spawn_window.observe`` with the flow's ``role_map`` role for the state,
    which records a ``SPAWN_WINDOW`` when the flow has a gate that reads one.
    Entry present -> drains the state's ready tasks and returns a merged result in the
    SAME shape, so ``_loop``'s downstream handling is untouched.

    Gates are NOT run here — ``_loop`` already runs them at the transition, and that is
    the join.
    """
    import sky_tower_orchestrator.supervisor as _sup
    from sky_tower_orchestrator.supervisor.spawn_window import observe

    config = parallel_config(flow_config, state_name)
    if config is None:
        role = ((flow_config or {}).get("role_map") or {}).get(state_name) or ""
        return observe(
            state,
            flow_config,
            role,
            run_id,
            lambda: _sup._run_stage_via_terminal(
                state,
                instructions,
                adapter,
                model,
                run_id,
                broadcast_fn,
                session=session,
                autonomy=autonomy,
            ),
        )
    return _drain(state, config, state_name, broadcast_fn, autonomy)
