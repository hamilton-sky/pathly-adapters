"""The process-wide record of running lane placements (parallel-lanes, Story 2).

``MixedIsolation`` records each task it places, keyed by the task's run id
(``sched-<task>#<n>``): ``{run_id (the FSM run), project_root, goal_id, task_id, text, files,
place: "shared"|"worktree", path, branch}``. ``shared_running`` gives the footprints that run in
a project's shared tree right now, across goals, so a task of another goal that overlaps one goes
to a worktree; ``claim_shared`` checks and records a shared placement in one step, so two goals'
schedulers cannot both put overlapping tasks there. A shared placement that had to go there anyway
(no worktrees) waits in ``wait_turn`` until every overlapping one placed before it is removed. A lease whose worktree could not be made ready (the integration refresh conflicted)
is marked refused with its reason. Also kept: the worktree tasks of each goal that have not landed
yet, so a task that depends on one is put in a worktree too. Thread-safe, in memory, cleared on
restart like ``file_claims``.
"""

from __future__ import annotations

import threading
from typing import Callable, Optional

from . import file_claims

_lock = threading.Lock()
_turn = threading.Condition(_lock)  # notified whenever a placement is added or removed
_placements: dict[str, dict] = {}
_seq = [0]
_refused: dict[str, str] = {}
_unlanded: dict[str, set[str]] = {}

SHARED = "shared"
WORKTREE = "worktree"


def _store(key: str, placement: dict) -> None:
    """Record ``placement`` (``_lock`` held), stamped with its place in line (``seq``)."""
    _seq[0] += 1
    _placements[key] = {**placement, "seq": _seq[0]}
    if placement.get("place") == WORKTREE and placement.get("goal_id"):
        _unlanded.setdefault(str(placement["goal_id"]), set()).add(
            str(placement.get("task_id") or "")
        )
    _turn.notify_all()


def _shared_overlaps(placement: dict, before: Optional[int] = None) -> bool:
    """True when a shared placement of the same project (another task, placed before
    ``before`` when given) overlaps ``placement``'s files (``_lock`` held)."""
    files = list(placement.get("files") or [])
    return any(
        p.get("place") == SHARED
        and p.get("project_root") == placement.get("project_root")
        and p.get("task_id") != placement.get("task_id")
        and (before is None or p["seq"] < before)
        and file_claims.overlaps(files, list(p.get("files") or []))
        for p in _placements.values()
    )


def add(key: str, placement: dict) -> None:
    """Record ``placement`` under the task's run id ``key`` (a second add replaces it). A shared
    placement added this way may overlap an earlier one: it runs after it (``wait_turn``).
    """
    with _lock:
        _store(key, placement)


def claim_shared(key: str, placement: dict) -> bool:
    """Record the shared placement ``placement`` under ``key`` only when no task placed in the
    same project's shared tree overlaps it; check and record are one step under the lock, so
    two goals can never both place overlapping tasks there. False = not recorded."""
    with _lock:
        if _shared_overlaps(placement):
            return False
        _store(key, {**placement, "place": SHARED})
        return True


def wait_turn(
    key: str, stop: Optional[Callable[[], bool]] = None, poll: float = 0.5
) -> bool:
    """Block until no shared placement placed before ``key``'s overlaps it. True when it may
    run (also when ``key`` is unknown or not shared on entry), False when ``stop()`` said to
    stop or ``key``'s placement was removed while it waited (its lease was released, e.g. by
    an abort): a task woken that way must not spawn.
    """
    waited = False
    with _turn:
        while True:
            mine = _placements.get(key)
            if waited and (mine is None or (stop is not None and stop())):
                return False
            if not mine or mine.get("place") != SHARED:
                return True
            if not _shared_overlaps(mine, before=mine["seq"]):
                return True
            if stop is not None and stop():
                return False
            _turn.wait(poll)
            waited = True


def remove(key: str) -> dict | None:
    """Drop ``key``'s placement and refusal; return the placement (None when absent)."""
    with _lock:
        _refused.pop(key, None)
        placement = _placements.pop(key, None)
        _turn.notify_all()
        return placement


def shared_running(project_root: str, exclude_task: str = "") -> list[list[str]]:
    """The ``files`` of every task running in ``project_root``'s shared tree."""
    with _lock:
        return [
            list(p.get("files") or [])
            for p in _placements.values()
            if p.get("place") == SHARED
            and p.get("project_root") == project_root
            and p.get("task_id") != exclude_task
        ]


def worktree_running(goal_id: str, exclude_task: str = "") -> list[list[str]]:
    """The ``files`` of every running worktree task of ``goal_id``."""
    with _lock:
        return [
            list(p.get("files") or [])
            for p in _placements.values()
            if p.get("place") == WORKTREE
            and p.get("goal_id") == goal_id
            and p.get("task_id") != exclude_task
        ]


def running(run_id: str) -> list[dict]:
    """The placements of the FSM run ``run_id`` (copies)."""
    with _lock:
        return [dict(p) for p in _placements.values() if p.get("run_id") == run_id]


def refuse(key: str, reason: str) -> None:
    """Mark the lease ``key`` refused: its attempt must fail without spawning."""
    with _lock:
        _refused[key] = reason


def refused(key: str) -> str | None:
    """The reason ``key``'s lease was refused, or None."""
    with _lock:
        return _refused.get(key)


def unlanded(goal_id: str) -> set[str]:
    """The task ids of ``goal_id`` that ran in a worktree and have not landed."""
    with _lock:
        return set(_unlanded.get(goal_id, set()))


def landed(goal_id: str) -> None:
    """The goal's integration branch landed: none of its worktree tasks is pending any more."""
    with _lock:
        _unlanded.pop(goal_id, None)
