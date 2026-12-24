"""The goal file-claim gate — goals that would edit the same files never build at once.

Its release is also the goal run's end hook: given the run's result it removes the goal's
lane worktrees and branches (``lane_cleanup``).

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
import time
from typing import Callable

# goal id -> the board run (run id) holding its board's lock for it (a running ``single`` goal).
_board_runs: dict[str, str] = {}
_board_runs_lock = threading.Lock()


def _noop(*_done) -> None:
    return None


def _serializing(conn) -> bool:
    from sky_tower_orchestrator.db.queries.app_settings import get_setting

    value = get_setting(conn, "serialize_feature_builds", "true") or "true"
    return value.strip().lower() not in ("false", "0", "off", "no")


def _end_lanes(goal_id: str, project_root: str, executor: str, done: tuple) -> None:
    """Remove the goal's lanes by how its run ended (``done`` is ``on_done``'s ``(run_id,
    result)``; empty when no run ended). A ``lane_landing`` park keeps the integration branch;
    any other park keeps everything, for the person to inspect and resume. A ``single`` goal
    cuts no lanes.
    """
    from sky_tower_orchestrator.supervisor import lane_cleanup

    result = done[1] if len(done) > 1 and isinstance(done[1], dict) else {}
    landing = result.get("status") == "parked" and result.get("error") == "lane_landing"
    if executor == "single" or not (
        landing or result.get("status") in ("done", "error", "aborted")
    ):
        return
    lane_cleanup.finish_run(project_root, goal_id, keep_integration=landing)


def lanes_on_done(
    goal_id: str, project_root: str, then: Callable | None = None
) -> Callable | None:
    """``on_done`` for a run of the goal that ``start_goal_run`` did not start (a resume or a
    retry, which hold no claim): remove its lanes by how the run ended (``_end_lanes``), then
    call ``then``. ``then`` as it is when the run has no goal."""
    if not goal_id:
        return then

    def on_done(run_id: str, result: dict) -> None:
        _end_lanes(goal_id, project_root, "loop", (run_id, result))
        if then is not None:
            then(run_id, result)

    return on_done


def _already_running(goal_id: str) -> dict:
    return {
        "ok": False,
        "reason": "board_busy",
        "error": f"goal {goal_id!r} is already running",
    }


def _claim_outlives_its_run(goal_id: str, timeout: float = 30.0) -> bool:
    """A run's status shows its end before its ``on_done`` has released the claim. For a goal
    whose run ended, wait (at most ``timeout`` seconds) for that release; True once it is gone.
    """
    from sky_tower_orchestrator.supervisor import file_claims, registry

    with _board_runs_lock:
        single = goal_id in _board_runs  # a running single goal: its claim is live
    if single or not registry.goal_run_ended(goal_id):
        return False
    deadline = time.monotonic() + timeout
    while goal_id in file_claims.active():
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)
    return True


def claim(
    conn, goal_id: str, scope: str, project_root: str, executor: str = "single"
) -> tuple[dict | None, Callable[..., None]]:
    """Claim ``goal_id``'s files; return ``(refusal or None, release)``.

    ``executor`` ``loop`` registers the claim without the overlap check (never refused);
    ``single`` and ``team`` have no lanes, so they are refused on overlap.

    The refusal is the dict ``start_goal_run`` returns as is: ``project_busy`` on overlap,
    ``board_busy`` when the goal already holds a claim (it is running: a second run would have
    no claim of its own). On a refusal nothing is claimed and ``release`` does nothing. ``release`` drops only this goal's claim
    (idempotent). Called with the run's ``on_done`` arguments it first removes the goal's
    lanes (``_end_lanes``), while the claim is still held; this happens with the gate off too.
    """
    from sky_tower_orchestrator.db.queries.comms_tasks import feature_task_files
    from sky_tower_orchestrator.supervisor import file_claims

    def end(*done) -> None:
        _end_lanes(goal_id, project_root, executor, done)

    if not _serializing(conn):
        return None, end
    if goal_id in file_claims.active() and not _claim_outlives_its_run(goal_id):
        # The goal is already running (a duplicate start): its claim belongs to that run.
        return _already_running(goal_id), _noop
    files = feature_task_files(conn, scope, goal_id) if scope else set()
    claimed, holder = file_claims.claim_if_absent(
        goal_id, files, check_overlap=executor != "loop"
    )
    if not claimed and holder is None:
        return _already_running(goal_id), _noop  # another start claimed in between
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

    def release(*done) -> None:
        try:
            end(*done)
        finally:  # a failing cleanup never leaves the goal claimed until a restart
            with _board_runs_lock:
                _board_runs.pop(goal_id, None)
            file_claims.release(goal_id)

    return None, release


def record_board_run(goal_id: str, run_id: str) -> None:
    """Record that ``run_id`` holds the board lock for the running goal ``goal_id``."""
    with _board_runs_lock:
        _board_runs[goal_id] = run_id


def goal_of_board_run(run_id: str) -> str:
    """The goal whose ``single`` board run ``run_id`` is; "" when it is no goal's."""
    with _board_runs_lock:
        return next((g for g, r in _board_runs.items() if r == run_id), "")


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
