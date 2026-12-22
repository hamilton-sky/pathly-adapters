"""The goal file-claim gate — goals that would edit the same files never build at once.

Moved out of ``goal_executor.start_goal_run`` (parallel-lanes Story 6). A goal claims the
``files`` its open (pending/in_progress) tasks declare, under the goal's own id, so two goals
of one feature check each other, and the end of one never drops the other's claim. A goal whose
files overlap another running goal's claim is refused ``project_busy`` with ``holder`` set to
that claim's key (a goal id). A goal that declared no files claims ``file_claims.WILDCARD``,
which overlaps everything. Setting ``serialize_feature_builds`` to false turns the gate off.

A ``loop`` goal (the ``goal-loop`` flow, whose ``DRAINING`` is ``isolation: mixed``) is never
refused for overlap: its claim is registered without the check (``file_claims.register``), so a
later overlapping ``single`` or ``team`` goal is still refused, and ``MixedIsolation`` sends the
loop's tasks that overlap another goal's claim to their own worktrees.

A running ``single`` goal holds its board's run-lock. It records that board run here
(``record_board_run``), so a ``loop`` goal of the same board may start beside it
(``is_claimed_goal_run``): the single goal's file claim keeps the loop's overlapping tasks out of
the shared tree. Any other lock holder (a board run that is no goal) claims no files, so a loop
goal beside it is still refused ``board_busy``.
"""

from __future__ import annotations

import threading
from typing import Callable

# goal id -> the board run (run id) holding its board's lock for it (a running ``single`` goal).
_board_runs: dict[str, str] = {}
_board_runs_lock = threading.Lock()


def _noop() -> None:
    return None


def _serializing(conn) -> bool:
    from sky_tower_orchestrator.db.queries.app_settings import get_setting

    value = get_setting(conn, "serialize_feature_builds", "true") or "true"
    return value.strip().lower() not in ("false", "0", "off", "no")


def claim(
    conn, goal_id: str, scope: str, project_root: str, executor: str = "single"
) -> tuple[dict | None, Callable[[], None]]:
    """Claim ``goal_id``'s files; return ``(refusal or None, release)``.

    ``executor`` ``loop`` registers the claim without the overlap check (never refused);
    ``single`` and ``team`` have no lanes, so they are refused on overlap.

    The refusal is the ``project_busy`` dict ``start_goal_run`` returns as is; on a refusal
    nothing is claimed and ``release`` does nothing. ``release`` drops only this goal's claim
    (idempotent).
    """
    from sky_tower_orchestrator.db.queries.comms_tasks import feature_task_files
    from sky_tower_orchestrator.supervisor import file_claims

    if not _serializing(conn):
        return None, _noop
    if goal_id in file_claims.active():
        # The goal is already running (a duplicate start): its claim belongs to that run.
        return None, _noop
    files = feature_task_files(conn, scope, goal_id) if scope else set()
    if executor == "loop":
        file_claims.register(goal_id, files)
        holder = None
    else:
        holder = file_claims.try_claim(goal_id, files)
    if holder is not None:
        where = f" in {project_root!r}" if project_root else ""
        return {
            "ok": False,
            "reason": "project_busy",
            "error": (
                f"goal {goal_id!r} (feature {scope!r}) overlaps files a running goal "
                f"({holder!r}) is editing{where} — overlapping goals build one at a time"
            ),
            "holder": holder,
        }, _noop

    def release() -> None:
        with _board_runs_lock:
            _board_runs.pop(goal_id, None)
        file_claims.release(goal_id)

    return None, release


def record_board_run(goal_id: str, run_id: str) -> None:
    """Record that ``run_id`` holds the board lock for the running goal ``goal_id``."""
    with _board_runs_lock:
        _board_runs[goal_id] = run_id


def is_claimed_goal_run(run_id: str, other_than: str = "") -> bool:
    """True if ``run_id`` is another goal's board run and that goal's file claim is registered.

    ``other_than`` is the goal asking: its own running board run never counts, so a goal
    running as ``single`` is not started a second time as ``loop``.
    """
    from sky_tower_orchestrator.supervisor import file_claims

    with _board_runs_lock:
        goals = [g for g, r in _board_runs.items() if r == run_id and g != other_than]
    claimed = file_claims.active()
    return any(g in claimed for g in goals)
