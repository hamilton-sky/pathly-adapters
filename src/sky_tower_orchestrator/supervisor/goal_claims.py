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
"""

from __future__ import annotations

from typing import Callable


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
        file_claims.release(goal_id)

    return None, release
