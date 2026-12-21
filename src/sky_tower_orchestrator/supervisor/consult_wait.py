"""A loop drain waits for the consults its parked tasks wait on (chief-autopilot-round-two 06).

A loop task whose attempt asked a role is parked (``task_waits.asked_questions_by_run``). When
the drain ends with such a task and its question's consult is still ``queued`` or ``running``
(``consult_routes.pending_routes``), ``fan_out._drain`` calls ``wait_for_consults``: it polls until
no question those tasks wait on has a pending route, the abort flag is set, or the timeout passes,
and returns the tasks now ``pending`` (an answer's ``release_on_answer`` freed them), which the
drain runs again. A question handed to the person has no pending route, so nothing waits on it.

A consult's delivery ends the route ``answered`` just before it posts the answer row, and
``post_message`` commits that row before its ``release_on_answer`` frees the task, so a route
``answered`` whose task is still ``blocked`` on it is waited on too, for ``ANSWERED_GRACE`` seconds
at most (a delivery that crashed in either gap never frees it).

Limits: ``CONSULT_SPAWN_TIMEOUT`` is a copy of the ``timeout=600`` literal in
``consult_run._default_spawn`` (consult_run.py holds no constant to import), so the two can drift
if that literal changes. And the timeout counts from the wait's start, not the consult's: a
consult queued behind the spawn host's headless cap can still be ``queued`` or ``running`` when
the wait gives up, and the run ends ``waiting_for_answer``; the answer that lands later frees the
task outside the run (``pending``, for the next run).
"""

from __future__ import annotations

import logging
import time
from typing import Callable, Optional

logger = logging.getLogger("tower.consult_wait")

# The consult spawn's timeout: the ``timeout=600`` of ``consult_run._default_spawn``'s RunnerState.
CONSULT_SPAWN_TIMEOUT = 600.0
# How long a drain waits for its consults: the spawn's timeout plus 90 seconds. Read at call time
# by ``fan_out._drain``, so a test can lower it.
WAIT_TIMEOUT = CONSULT_SPAWN_TIMEOUT + 90.0
POLL_INTERVAL = 1.0
# How long a route ``answered`` with no answer row is waited on.
ANSWERED_GRACE = 5.0


def _waited_questions(conn, task_ids: list[str]) -> tuple[list[str], list[str]]:
    """(the ids with a ``queued`` or ``running`` route, the ids whose route is ``answered`` while
    a task is still ``blocked`` on them), among the questions the parked ``task_ids`` wait on.
    """
    from sky_tower_orchestrator.db.queries.consult_routes import (
        pending_routes,
        routes_for_questions,
    )
    from sky_tower_orchestrator.db.queries.task_waits import waiting_question_ids

    qids: list[str] = []
    for tid in task_ids:
        row = conn.execute(
            "SELECT task_status, fail_reason FROM comms_messages "
            "WHERE id=? AND deleted_at IS NULL",
            (tid,),
        ).fetchone()
        if row is not None and row["task_status"] == "blocked":
            qids.extend(
                q for q in waiting_question_ids(row["fail_reason"]) if q not in qids
            )
    if not qids:
        return [], []
    pending = pending_routes(conn, qids)
    gaps: list[str] = []
    for route in routes_for_questions(conn, qids):
        qid = route["question_id"]
        # qids come only from tasks still blocked on them: an answered route here has no
        # answer row yet, or its answer's release has not committed yet.
        if route["status"] == "answered" and qid not in pending + gaps:
            gaps.append(qid)
    return pending, gaps


def wait_for_consults(
    task_ids: list[str],
    abort_check: Optional[Callable[[], bool]],
    timeout: float,
) -> list[str]:
    """Wait until no question ``task_ids`` wait on has a ``queued`` or ``running`` route, the
    abort flag is set, or ``timeout`` seconds pass; returns the ``task_ids`` now ``pending``.

    Best-effort: a read that fails is logged and releases nothing (the tasks stay waits).
    """
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.task_waits import task_status

    if not task_ids:
        return []
    conn = get_db()
    deadline = time.monotonic() + max(0.0, float(timeout))
    gap_seen: dict[str, float] = (
        {}
    )  # question id -> when its answered-but-no-row gap was seen
    try:
        while True:
            pending, gaps = _waited_questions(conn, task_ids)
            now = time.monotonic()
            waited = pending + [
                q for q in gaps if now - gap_seen.setdefault(q, now) < ANSWERED_GRACE
            ]
            if not waited:
                break
            if abort_check is not None and abort_check():
                logger.info("consult wait for %s aborted", task_ids)
                break
            if time.monotonic() >= deadline:
                logger.info(
                    "consult wait for %s timed out after %gs on %s",
                    task_ids,
                    timeout,
                    waited,
                )
                break
            time.sleep(POLL_INTERVAL)
        return [t for t in task_ids if task_status(conn, t) == "pending"]
    except Exception:
        logger.warning("waiting for the consults of %s failed", task_ids, exc_info=True)
        return []
