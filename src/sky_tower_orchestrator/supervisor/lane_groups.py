"""Lanes derived on the server from the tasks' declared files (parallel-lanes, Story 2).

``scheduler_loop`` runs at most one task per lane. A client-chosen ``lane`` cannot be trusted to
keep two tasks that write the same file apart, so the lanes are derived here every scheduling
round, from the ready and the running tasks:

* two tasks are in one group when their ``files`` overlap (``file_claims.overlaps``: a task with
  no ``files`` is the wildcard and overlaps every task, a directory covers the files below it) or
  when they carry the same client ``lane`` (a planner's "run these one at a time" is kept);
* groups are the connected components over ready and running tasks;
* a group that holds a running task is named by that task's lane (the lane it runs under,
  ``run_lane``, else its client lane, else its id), so ``scheduler_loop``'s ``in_flight_lanes``
  keeps the group's ready tasks waiting; any other group is named by its smallest task id.

A ready task that overlaps two running tasks of different lanes gets one of their names; it is
named again next round, so it waits until neither runs.
"""

from __future__ import annotations

import json
from typing import Any, Iterable

from . import file_claims


def files_of(task: Any) -> list[str]:
    """The task's declared ``files`` (a list, or the JSON text the DB stores), [] when none."""
    try:
        raw = task.get("files") if isinstance(task, dict) else task["files"]
    except (KeyError, IndexError, TypeError):
        return []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "[]")
        except (json.JSONDecodeError, TypeError):
            return []
    if not isinstance(raw, list):
        return []
    return [str(f).strip() for f in raw if str(f).strip()]


def _running_name(task: dict) -> str:
    return str(task.get("run_lane") or task.get("lane") or task["id"])


def derive(ready: Iterable[dict], running: Iterable[dict] = ()) -> dict[str, str]:
    """``{task_id: lane}`` for every ready and running task."""
    run_rows = [t for t in running if t and t.get("id")]
    ready_rows = [t for t in ready if t and t.get("id")]
    rows = run_rows + [
        t for t in ready_rows if t["id"] not in {r["id"] for r in run_rows}
    ]
    parent = list(range(len(rows)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    files = [files_of(t) for t in rows]
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            same_lane = bool(rows[i].get("lane")) and rows[i].get("lane") == rows[
                j
            ].get("lane")
            if same_lane or file_claims.overlaps(files[i], files[j]):
                parent[find(i)] = find(j)

    groups: dict[int, list[int]] = {}
    for i in range(len(rows)):
        groups.setdefault(find(i), []).append(i)
    lanes: dict[str, str] = {}
    running_count = len(run_rows)
    for members in groups.values():
        holders = sorted(
            (rows[i] for i in members if i < running_count), key=lambda t: t["id"]
        )
        name = (
            _running_name(holders[0])
            if holders
            else min(str(rows[i]["id"]) for i in members)
        )
        for i in members:
            lanes[rows[i]["id"]] = _running_name(rows[i]) if i < running_count else name
    return lanes


def derive_exclusive(
    ready: Iterable[dict], running: Iterable[dict] = ()
) -> dict[str, str]:
    """:func:`derive` for a shared tree where a task with no ``files`` runs alone, without
    joining the tasks it waits for into one group.

    The tasks that declare files are grouped among themselves. A task with none is held back
    by giving it the lane of a running task, else of the first ready task; when it is itself
    that first task and nothing runs, every ready task gets its lane, so only it starts. While
    it runs, every ready task gets its lane.
    """
    run_rows = [t for t in running if t and t.get("id")]
    ready_rows = [t for t in ready if t and t.get("id")]
    declared = [t for t in ready_rows if files_of(t)]
    lanes = derive(declared, [t for t in run_rows if files_of(t)])
    lanes.update({t["id"]: _running_name(t) for t in run_rows})
    alone = next((t for t in run_rows if not files_of(t)), None)
    if alone is None and ready_rows and not run_rows:
        head = ready_rows[0]
        if not files_of(head):
            alone = head
    if alone is not None:
        name = lanes.get(alone["id"], str(alone["id"]))
        lanes.update({t["id"]: name for t in ready_rows})
    elif len(declared) < len(ready_rows):
        first = run_rows[0] if run_rows else ready_rows[0]
        held = lanes[first["id"]]
        lanes.update({t["id"]: held for t in ready_rows if not files_of(t)})
    return lanes


def assign(isolation, ready: list[dict], running: list[dict]) -> dict[str, str]:
    """The isolation's ``assign_lanes`` when it has one, else each task's ``lane or id``."""
    pick = getattr(isolation, "assign_lanes", None)
    lanes = dict(pick(ready, running) or {}) if callable(pick) else {}
    for task in ready:
        lanes.setdefault(task["id"], task.get("lane") or task["id"])
    return lanes


def schedulable(
    ready: list[dict], lanes: dict[str, str], busy: set, capacity: int
) -> list[dict]:
    """At most ``capacity`` ready tasks, one per lane, none in a ``busy`` lane."""
    taken = set(busy)
    picked: list[dict] = []
    for task in ready:
        if len(picked) >= capacity:
            break
        lane = lanes[task["id"]]
        if lane not in taken:
            taken.add(lane)
            picked.append(task)
    return picked
