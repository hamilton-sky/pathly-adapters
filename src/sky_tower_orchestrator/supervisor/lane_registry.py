"""The process-wide record of running lane placements (parallel-lanes, Story 2).

``MixedIsolation`` records each task it places, keyed by the task's run id
(``sched-<task>#<n>``): ``{run_id (the FSM run), project_root, goal_id, task_id, text, files,
place: "shared"|"worktree", path, branch}``. ``shared_running`` gives the footprints that run in
a project's shared tree right now, across goals, so a task of another goal that overlaps one goes
to a worktree. A lease whose worktree could not be made ready (the integration refresh conflicted)
is marked refused with its reason. Also kept: the worktree tasks of each goal that have not landed
yet, so a task that depends on one is put in a worktree too. Thread-safe, in memory, cleared on
restart like ``file_claims``.
"""

from __future__ import annotations

import threading

_lock = threading.Lock()
_placements: dict[str, dict] = {}
_refused: dict[str, str] = {}
_unlanded: dict[str, set[str]] = {}

SHARED = "shared"
WORKTREE = "worktree"


def add(key: str, placement: dict) -> None:
    """Record ``placement`` under the task's run id ``key`` (a second add replaces it)."""
    with _lock:
        _placements[key] = dict(placement)
        if placement.get("place") == WORKTREE and placement.get("goal_id"):
            _unlanded.setdefault(str(placement["goal_id"]), set()).add(
                str(placement.get("task_id") or "")
            )


def remove(key: str) -> dict | None:
    """Drop ``key``'s placement and refusal; return the placement (None when absent)."""
    with _lock:
        _refused.pop(key, None)
        return _placements.pop(key, None)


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
