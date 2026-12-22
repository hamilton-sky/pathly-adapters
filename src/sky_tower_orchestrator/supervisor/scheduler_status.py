"""The loop scheduler's board posts and task-state events (moved out of ``scheduler.py``).

``scheduler.py`` imports both back under the same names, so ``scheduler._post_task_status`` and
``scheduler._broadcast`` keep working for every caller and test.
"""

from __future__ import annotations

import logging
from typing import Callable, Optional

logger = logging.getLogger("tower.scheduler")


def _post_task_status(conn, board: str, scope: str, text: str) -> None:
    """Post a GUARANTEED per-task progress status to the board from the SUPERVISOR.

    The loop supervisor owns claim/complete, so it — not the per-task agent — is the reliable source
    of started/done progress; there is no agent-side progress fragment (it would only duplicate this).
    The single executor gets the equivalent via the /comms/tasks handlers (_helpers.post_task_status).
    Best-effort: never raises, never blocks the drain."""
    try:
        from sky_tower_orchestrator.db.queries.comms import post_message
        from sky_tower_orchestrator.runner.provenance import system_stamp

        post_message(
            conn,
            board=board,
            scope=scope,
            from_agent="supervisor",
            type="status",
            text=text,
            **system_stamp(),
        )
    except Exception:
        logger.debug("scheduler: _post_task_status failed", exc_info=True)


def _broadcast(
    broadcast_fn: Optional[Callable], scope: str, event: str, payload: dict
) -> None:
    """Emit a scheduler task-state event on the COMMS stream, best-effort.

    Wraps the payload as a COMMS_UPDATE so Studio's board (which already listens
    for task_unblocked/task_failed) picks up task_claimed/task_done/task_failed
    with no new event channel. Signature mirrors the comms broadcast helpers:
    broadcast_fn(scope, payload). Never raises."""
    if broadcast_fn is None:
        return
    try:
        broadcast_fn(scope, {"type": "COMMS_UPDATE", "event": event, **payload})
    except Exception:
        logger.debug("scheduler: _broadcast of %s failed", event, exc_info=True)
