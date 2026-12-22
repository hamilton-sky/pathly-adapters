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

``lane_merge`` keeps each goal's merge queue here: a task joins it ``waiting``, takes the goal's
merge lock ``merging`` and leaves it ``merged``, ``failed`` (``merge_history`` keeps the order,
bounded), with the count of failed merges per task; and the park of an FSM run whose task failed
its merge twice, which ``fan_out``'s abort predicate reads and ``orchestrator_stage`` takes;
the integration head and base the supervisor last vouched for, per integration worktree (``look``
after each acquire, ``head_moved`` before each merge); the tree each worktree task
was proven on (``task_proof`` records it, ``lane_merge`` merges it); and the latest shared
placements, so ``lane_merge`` knows every shared task that ran during a worktree task's attempt.
"""

from __future__ import annotations

import os
import threading
from collections import deque
from typing import Callable, Optional

from . import file_claims, lane_git

_lock = threading.Lock()
_turn = threading.Condition(_lock)  # notified whenever a placement is added or removed
_placements: dict[str, dict] = {}
workers: dict[str, int] = {}  # FSM run -> its drain's max_workers
_seq = [0]
_refused: dict[str, dict] = {}
_unlanded: dict[str, set[str]] = {}
_merge_locks: dict[str, threading.Lock] = {}
_queue: dict[str, dict[str, str]] = (
    {}
)  # goal -> {task: "waiting"|"merging"}, in line order
_history: dict[str, deque[tuple[str, str]]] = {}
_merge_fails: dict[tuple[str, str], int] = {}
_parks: dict[str, dict] = {}
# Parks have a lock of their own: ``parked`` is read by an abort predicate, which ``wait_turn``
# calls while it holds ``_lock``.
_park_lock = threading.Lock()
_vouched: dict[str, tuple[str, str]] = {}
_made: dict[str, tuple[str, str]] = {}
_proven: dict[str, str] = {}
# (seq, project_root, files) of the latest shared placements.
_shared_log: deque[tuple[int, str, list]] = deque(maxlen=1000)

# How many merge steps ``merge_history`` keeps per goal.
_HISTORY_LIMIT = 1000

SHARED = "shared"
WORKTREE = "worktree"


def _store(key: str, placement: dict) -> None:
    """Record ``placement`` (``_lock`` held), stamped with its place in line (``seq``)."""
    _seq[0] += 1
    _placements[key] = {**placement, "key": key, "seq": _seq[0]}
    if placement.get("place") == SHARED:
        _shared_log.append(
            (
                _seq[0],
                str(placement.get("project_root")),
                list(placement.get("files") or []),
            )
        )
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


def set_max_workers(run_id: str, n: int) -> None:
    """Record the worker cap of the FSM run ``run_id``'s drain."""
    workers[run_id] = n


def held(key: str) -> bool:
    """True when ``key``'s task is placed but not running: refused, or waiting its turn."""
    with _lock:
        p = _placements.get(key) or {}
        waits = p.get("place") == SHARED and _shared_overlaps(p, before=p["seq"])
        return key in _refused or waits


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
        _proven.pop(key, None)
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


def refuse(key: str, reason: str, kind: str = "lane_merge", **detail: str) -> None:
    """Mark the lease ``key`` refused: its attempt must fail without spawning."""
    with _lock:
        _refused[key] = {**detail, "kind": kind, "reason": reason}


def refused(key: str) -> dict | None:
    """``{kind, reason, ...}`` of ``key``'s refused lease, or None."""
    with _lock:
        found = _refused.get(key)
        return dict(found) if found else None


def unlanded(goal_id: str) -> set[str]:
    """The task ids of ``goal_id`` that ran in a worktree and have not landed."""
    with _lock:
        return set(_unlanded.get(goal_id, set()))


def landed(goal_id: str) -> None:
    """The goal's integration branch landed: none of its worktree tasks is pending any more."""
    with _lock:
        _unlanded.pop(goal_id, None)


def placement(key: str) -> dict | None:
    """A copy of ``key``'s placement, or None."""
    with _lock:
        found = _placements.get(key)
        return dict(found) if found is not None else None


def shared_mark() -> int:
    """A mark for :func:`shared_since`: the latest placement's place in line."""
    with _lock:
        return _seq[0]


def shared_since(project_root: str, mark: int) -> list[list[str]] | None:
    """The ``files`` of each task placed in ``project_root``'s shared tree after ``mark`` or
    running there now; None when the record no longer reaches back to ``mark``."""
    with _lock:
        if len(_shared_log) == _shared_log.maxlen and _shared_log[0][0] > mark + 1:
            return None
        found = [
            files
            for seq, root, files in _shared_log
            if seq > mark and root == project_root
        ]
        return found + [
            list(p.get("files") or [])
            for p in _placements.values()
            if p.get("place") == SHARED and p.get("project_root") == project_root
        ]


def prove(key: str, tree_id: str | None) -> None:
    """Record the tree ``key``'s worktree task was proven on (other placements are ignored)."""
    with _lock:
        found = _placements.get(key)
        if tree_id and found is not None and found.get("place") == WORKTREE:
            _proven[key] = tree_id


def take_proven(key: str) -> str | None:
    """The tree ``key``'s attempt was proven on, cleared once read; None when none was."""
    with _lock:
        return _proven.pop(key, None)


def vouch(integrate: str, head: str, base: str) -> None:
    """The supervisor left the integration worktree ``integrate`` at ``head``, with the goal's
    base commit ``base`` (replaces what was vouched for there before)."""
    with _lock:
        _vouched[os.path.realpath(integrate)] = (head, base)


def made(integrate: str, head: str, base: str) -> None:
    """``WorktreeIsolation`` itself refreshed ``integrate`` to ``head`` on base ``base``."""
    with _lock:
        _made[os.path.realpath(integrate)] = (head, base)


def vouched(integrate: str) -> tuple[str, str] | None:
    """``(head, base)`` the supervisor last vouched for in ``integrate``, or None."""
    with _lock:
        return _vouched.get(os.path.realpath(integrate))


def look(integrate: str, base_ref: str, before: tuple[str, ...], cut: bool) -> None:
    """After an acquire (the drain's worktree lock held from before it), vouch for the
    integration head and base it left only when the supervisor made them: ``before`` (the
    branch tip and base read before the acquire) has no tip (the acquire made the branch);
    nothing is vouched yet (the first look); or the acquire ``cut`` a worktree, ``before`` is
    the vouched pair and the pair now is unchanged or the refresh ``WorktreeIsolation``
    recorded making (``made``; a pair an agent forged during the cut was never recorded).
    Anything else keeps the vouch, so the next merge parks."""
    head = lane_git.out(lane_git.rev_parse(integrate, "HEAD"))
    base = lane_git.out(lane_git.rev_parse(integrate, base_ref)) or ""
    known = vouched(integrate)
    with _lock:
        mine = _made.pop(os.path.realpath(integrate), None)
    fresh = cut and before == known and (head, base) in (known, mine)
    if head and (not before[0] or known is None or fresh):
        vouch(integrate, head, base)


def head_moved(integrate: str, target: str, base_ref: str) -> str | None:
    """None when the integration worktree is on ``target``, at the head the supervisor last
    vouched for, with nothing staged (the first look vouches for it); else what moved it.
    """
    head = lane_git.out(lane_git.rev_parse(integrate, "HEAD"))
    tip = lane_git.out(lane_git.rev_parse(integrate, f"refs/heads/{target}"))
    if not head or head != tip:
        return f"its integration worktree is not on `{target}` any more"
    if lane_git.index_tree(integrate) != lane_git.tree_of(integrate, head):
        return "its integration worktree has staged changes nobody committed"
    known = vouched(integrate)
    if known is None:
        vouch(
            integrate, head, lane_git.out(lane_git.rev_parse(integrate, base_ref)) or ""
        )
        return None
    if head == known[0]:
        return None
    return f"`{target}` is at {head[:12]}, not at {known[0][:12]} where the supervisor left it"


# ── the merge queue ──────────────────────────────────────────────────────────


def _step(goal_id: str, task_id: str, step: str) -> None:
    """Record ``task_id``'s merge step (``_lock`` held)."""
    _history.setdefault(goal_id, deque(maxlen=_HISTORY_LIMIT)).append((task_id, step))
    if step in ("waiting", "merging"):
        _queue.setdefault(goal_id, {})[task_id] = step
    else:
        _queue.get(goal_id, {}).pop(task_id, None)


def join_merge_queue(goal_id: str, task_id: str) -> threading.Lock:
    """Put ``task_id`` in its goal's merge queue (``waiting``); return the goal's merge lock."""
    with _lock:
        _step(goal_id, task_id, "waiting")
        return _merge_locks.setdefault(goal_id, threading.Lock())


def merging(goal_id: str, task_id: str) -> None:
    """``task_id`` holds its goal's merge lock."""
    with _lock:
        _step(goal_id, task_id, "merging")


def leave_merge_queue(goal_id: str, task_id: str, result: str) -> None:
    """``task_id`` left the queue with ``result`` (``merged`` or ``failed``)."""
    with _lock:
        _step(goal_id, task_id, result)


def merge_queue(goal_id: str) -> list[dict]:
    """The tasks in the goal's merge queue now, in line order: ``{task_id, step}``."""
    with _lock:
        queued = _queue.get(goal_id, {})
        return [{"task_id": t, "step": step} for t, step in queued.items()]


def merge_history(goal_id: str) -> list[tuple[str, str]]:
    """The goal's merge steps ``(task_id, step)``, oldest first."""
    with _lock:
        return list(_history.get(goal_id, ()))


def merge_failed(goal_id: str, task_id: str) -> int:
    """Count a failed merge of ``task_id``; how many it has had now."""
    with _lock:
        key = (goal_id, task_id)
        _merge_fails[key] = _merge_fails.get(key, 0) + 1
        return _merge_fails[key]


def merge_passed(goal_id: str, task_id: str) -> None:
    """Forget ``task_id``'s failed merges (it merged, or its run parked on them)."""
    with _lock:
        _merge_fails.pop((goal_id, task_id), None)


# ── parks ────────────────────────────────────────────────────────────────────


def park(run_id: str, record: dict) -> None:
    """Park the FSM run ``run_id`` on ``record`` (``branch``, ``reason``, ``kind``: the run's
    ``error_kind``, ``lane_merge`` when absent); the first park of a run is kept."""
    with _park_lock:
        _parks.setdefault(str(run_id), dict(record))


def parked(run_id: str) -> bool:
    """True when the FSM run ``run_id`` has a park nobody took yet."""
    with _park_lock:
        return str(run_id or "") in _parks


def take_park(run_id: str) -> dict | None:
    """The FSM run's park, cleared once read; None when it has none."""
    with _park_lock:
        return _parks.pop(str(run_id or ""), None)
