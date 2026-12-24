"""Which run ``/comms/goals/stop`` stops for a goal: its own, never just the board lock's holder.

A board's lock may be held by another goal's ``single`` run while this goal's ``loop`` run goes
on beside it (``goal_claims``), so the holder alone does not say whose run it is.
"""

from __future__ import annotations

from . import board_lock, goal_claims, registry


def own_run(goal_id: str, board: str, scope: str) -> tuple[str, str]:
    """``("board_run", run_id)``, ``("fsm", topic)``, or ``("", "")`` when nothing of the goal
    runs. In order: the goal's ``single`` run; its FSM run; a board run that is no recorded
    goal's (its decompose); an FSM run registered under the bare scope with no goal.
    """
    holder = board_lock.holder(board, scope)
    owner = goal_claims.goal_of_board_run(holder) if holder else ""
    if holder and owner == goal_id:
        return "board_run", holder
    topic, state = registry.find_active_run_for_goal(goal_id, scope)
    live = state is not None and state.status in registry.ACTIVE_STATUSES
    if live and state.goal_id == goal_id:
        return "fsm", topic
    if holder and not owner:
        return "board_run", holder
    if live and not state.goal_id:
        return "fsm", topic
    return "", ""
