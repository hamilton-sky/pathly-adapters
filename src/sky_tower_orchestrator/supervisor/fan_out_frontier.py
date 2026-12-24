"""Which ready tasks a fan-out stage drains, and whether it has any (``fan_out``).

``fan_out._drain`` drains the board and scope :func:`_goal_board` and :func:`_frontier_scope`
give; ``fan_out.run_stage`` asks :func:`nothing_to_drain` first, over the same pair.
"""

from __future__ import annotations

import logging

logger = logging.getLogger("tower.fan_out")

# Its DRAINING state has no agent of its own: an empty drain goes on to the join.
_DRAIN_ONLY_FLOW = "goal-loop"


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


def _tasks(state, status: str) -> list[dict]:
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.comms_tasks import get_tasks

    goal_id = getattr(state, "goal_id", "") or None
    return get_tasks(
        get_db(),
        _goal_board(goal_id),
        _frontier_scope(state),
        task_status=status,
        goal_id=goal_id,
    )


def parked_waits(state) -> list[str]:
    """The ids of the stage's tasks already parked on a question; [] when it cannot tell. A drain
    parks only what it ran, so without these an earlier park reads as unfinished work and the
    join hands it to a builder."""
    try:
        from sky_tower_orchestrator.db.queries.task_waits import waiting_question_ids

        return [
            t["id"]
            for t in _tasks(state, "blocked")
            if waiting_question_ids(t.get("fail_reason"))
        ]
    except Exception:
        logger.warning("fan_out: waiting tasks could not be read", exc_info=True)
        return []


def nothing_to_drain(state) -> bool:
    """True when a drain starting now would find no task to claim and nothing to land, so the
    stage runs its one agent instead: a team-build ``BUILDING`` entered again after a failed
    review. False while a task is ``blocked`` (waiting on a question, or behind a failure) or
    still ``pending`` behind one: no agent is started over them, the drain reports them. Always False for ``goal-loop``. Orphaned claims are reclaimed first, as the
    scheduler does, and merged work still waiting to land (a resumed ``lane_landing`` park)
    goes through the drain. A failed lookup answers False: the drain runs as before.
    """
    if getattr(state, "flow", "") == _DRAIN_ONLY_FLOW:
        return False
    try:
        from sky_tower_orchestrator.db.connection import get_db
        from sky_tower_orchestrator.db.queries.comms_tasks import (
            get_ready_tasks,
            reclaim_stale_claims,
        )

        from . import lane_land

        goal_id = getattr(state, "goal_id", "") or None
        board, scope = _goal_board(goal_id), _frontier_scope(state)
        conn = get_db()
        reclaim_stale_claims(conn, board, scope)
        if get_ready_tasks(conn, [board], [scope], goal_id=goal_id):
            return False
        if _tasks(state, "blocked") or _tasks(state, "pending"):
            return False
        return not lane_land.pending(state.project_root, goal_id)
    except Exception:
        logger.warning("fan_out: frontier check failed", exc_info=True)
        return False
