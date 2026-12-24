"""What ``GET /runs/<run_id>`` shows of a run's lanes (parallel-lanes, Story 8).

A read-only view over ``lane_registry``, the live in-memory record: the tasks that run now and
where, and the goal's merge queue. It is not in ``lane_registry`` itself, which is at the
400-line limit.
"""

from __future__ import annotations

import os

from . import lane_registry
from .lane_merge import queue_key

_TEXT_LIMIT = 80


def _title(placement: dict) -> str:
    lines = str(placement.get("text") or "").strip().splitlines()
    return lines[0][:_TEXT_LIMIT] if lines else ""


def _entry(placement: dict) -> dict:
    root = os.path.realpath(str(placement.get("project_root") or ""))
    path = os.path.realpath(str(placement.get("path") or root))
    return {
        "task_id": placement.get("task_id"),
        "text": _title(placement),
        "place": placement.get("place"),
        "path": os.path.relpath(path, root).replace(os.sep, "/"),
        "branch": placement.get("branch") or None,
    }


def view(run_id: str) -> dict | None:
    """``{max_workers, running, merge_queue}`` of the FSM run ``run_id``; None when it has no
    live placement (a task is in a merge queue only while it has one). A task in the merge
    queue is listed there, not under ``running``; nor is one waiting its turn or refused.
    """
    if not run_id:
        return None
    placements = sorted(lane_registry.running(run_id), key=lambda p: p["seq"])
    if not placements:
        return None
    # A queue is keyed by goal (by run without one): show only this run's tasks (a goal's
    # queue may hold another run's; a queued task keeps its placement while it merges).
    mine = {p.get("task_id"): _title(p) for p in placements}
    queue = [
        {
            "task_id": entry["task_id"],
            "text": mine[entry["task_id"]],
            "state": entry["step"],
        }
        for goal_id in dict.fromkeys(str(p.get("goal_id") or "") for p in placements)
        for entry in lane_registry.merge_queue(queue_key(goal_id, run_id))
        if entry["task_id"] in mine
    ]
    queued = {entry["task_id"] for entry in queue}
    return {
        "max_workers": lane_registry.workers.get(run_id, len(placements)),
        "running": [
            _entry(p)
            for p in placements
            if p.get("task_id") not in queued and not lane_registry.held(p["key"])
        ],
        "merge_queue": queue,
    }
