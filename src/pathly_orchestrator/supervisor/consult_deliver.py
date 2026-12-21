"""Delivering a consult's parsed summary to its question (round two, 02 and 25).

``deliver`` is called by ``consult_run`` once the consult's ``AGENT_DONE`` summary was read.
Under the database write lock, in one step, it checks the route is still ``running`` and that
nobody answered the question meanwhile, then moves the route and posts the consult's answer
(through ``post``, the stamped poster ``consult_run`` builds): a person's answer can no longer
land between the check and the post. An answer longer than ``ANSWER_MAX`` characters is cut
there and ends with ``ANSWER_CUT_LINE``.
"""

from __future__ import annotations

import logging
from typing import Callable

logger = logging.getLogger("pathly.supervisor")

# The roles whose DECISION: line becomes a decision row.
DECISION_ROLES = frozenset({"architect", "po", "designer"})
ANSWER_MAX = 4000
ANSWER_CUT_LINE = f"[The consult's answer was cut at {ANSWER_MAX} characters.]"

Post = Callable[[str, str, str], None]


def capped(text: str) -> str:
    """``text`` whole when it fits ``ANSWER_MAX``, else its first ``ANSWER_MAX`` characters
    and a line ``ANSWER_CUT_LINE``."""
    if len(text) <= ANSWER_MAX:
        return text
    return text[:ANSWER_MAX] + "\n" + ANSWER_CUT_LINE


def deliver(
    conn,
    question: dict,
    role: str,
    run_id: str,
    kind: str,
    text: str,
    decision,
    post: Post,
) -> str:
    """Deliver ``kind``/``text``/``decision`` (``consult_run.parse_summary``) for the consult
    ``run_id``; returns the route's status after it."""
    from ..db.connection import _get_write_lock
    from ..db.queries.consult_routes import hand_to_person
    from .consult_run import _fail, _move, _status

    qid = question["id"]
    with _get_write_lock(conn):
        status = _status(conn, qid)
        if status != "running":  # handed to the person (or ended) while the consult ran
            return status
        if conn.execute(
            "SELECT 1 FROM comms_messages WHERE reply_to=? AND type='answer' "
            "AND deleted_at IS NULL LIMIT 1",
            (qid,),
        ).fetchone():
            _move(conn, qid, run_id, "running", "answered", "answered while it ran")
            return _status(conn, qid)
        if kind == "user":
            hand_to_person(conn, qid, text or "no reason given", by=role)
            return "to_person"
        if not _move(conn, qid, run_id, "running", "answered"):
            return _status(conn, qid)
        try:
            post(question.get("from_agent") or "*", "answer", capped(text))
        except Exception as exc:
            logger.warning("consult %s: posting the answer failed: %s", run_id, exc)
            reason = f"delivery failed: {type(exc).__name__}"
            return _fail(conn, qid, role, run_id, reason, frm="answered")
    if decision and role in DECISION_ROLES:
        try:
            post("*", "decision", decision)
        except Exception as exc:  # the answer is out; the decision is advice on top
            logger.warning("consult %s: posting the decision failed: %s", run_id, exc)
    return "answered"
