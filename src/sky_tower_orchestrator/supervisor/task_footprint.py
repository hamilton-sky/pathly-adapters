"""A loop task's footprint: the paths an attempt changed outside its declared ``files``.

``task_proof`` calls :func:`outside` with the snapshots it took around the spawn. A path is
charged to the task unless it is covered by the task's own ``files`` (a directory covers its
subtree, as ``fsm/gates/scope.py::_covered`` decides), by the ``files`` of a task whose window
overlapped this one, lies under the run's board home, or is something the builder stage may
always write (its feedback files, the server's exports, ``*.tsbuildinfo``), as the floor scan
leaves those out.

A task that declares no ``files`` is not checked (``[]``). When git cannot diff the two
snapshots the answer is ``None``: the proof fails open, like the rest of it.

Each attempt starts from a fresh before snapshot, so :func:`carry` keeps what a lone attempt
(no other window overlapped it) was charged with, against the tree before that attempt: the
next attempt is charged with each such path until it is back as it was, unless another task
has since taken it over. A path charged while another window was open is not carried: a shared
tree cannot tell which agent wrote it, so it costs each overlapping task one retry. An attempt
that reports its own failure is not proven, but :func:`remember` still records what it was
charged with. The record lives in this process only and keeps at most ``_MAX_TASKS`` tasks.
"""

from __future__ import annotations

import logging
import re
import threading
from typing import Any, Optional

from sky_tower_orchestrator.proof import tree

# The Footprint section names at most this many paths, then a count of the rest.
_MAX_NAMED = 20

# Control characters in a path name, escaped before the name reaches a prompt or an event.
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

logger = logging.getLogger("tower.task_footprint")

# The carry record and the open marks keep at most this many tasks, dropping the oldest (a task
# that escalates never comes back to clear its entry).
_MAX_TASKS = 1000

_LOCK = threading.Lock()
# (project root, task id) -> {charged path: (the tree before the attempt charged with it,
# the tree that attempt left, that attempt's open mark)}.
_CARRIED: dict[tuple[str, str], dict[str, tuple[str, str, Optional[int]]]] = {}
# project root -> how many task windows have opened in it.
_OPENS: dict[str, int] = {}
# (project root, task id) -> the open mark of the task's attempt in flight.
_MARKS: dict[tuple[str, str], int] = {}


def _bound(record: dict) -> None:
    """Drop the oldest entries past ``_MAX_TASKS``; the caller holds ``_LOCK``."""
    while len(record) > _MAX_TASKS:
        record.pop(next(iter(record)))


def opened(root: str, task_id: str) -> None:
    """Note that an attempt of ``task_id`` opened its window in ``root``. :func:`carry` reads
    the marks to tell whether another task's window opened between two attempts."""
    with _LOCK:
        mark = _OPENS[root] = _OPENS.get(root, 0) + 1
        _MARKS.pop((root, task_id), None)
        _MARKS[(root, task_id)] = mark
        _bound(_MARKS)


def outside(
    root: str,
    before: Optional[str],
    after: Optional[str],
    declared: set[str],
    others: set[str],
    storage: str,
) -> Optional[list[str]]:
    """The changed paths no declaration explains, sorted; ``[]`` when ``declared`` is empty,
    ``None`` when git cannot diff ``before`` and ``after``."""
    if not declared:
        return []
    from sky_tower_orchestrator.fsm.gates._proof import board_home, stage_writes
    from sky_tower_orchestrator.fsm.gates.scope import _covered

    changed = tree.changes_or_none(root, before or "", after or "")
    if changed is None:
        return None
    home = board_home(storage)
    may_write = stage_writes(storage, "builder")
    covering = set(declared) | set(others)
    stray = {
        path
        for _, path in changed
        if not _covered(path, covering)
        and not (home and path.startswith(home))
        and not may_write(path)
    }
    return sorted(stray)


def carry(
    root: str,
    task_id: str,
    before: Optional[str],
    after: Optional[str],
    stray: Optional[list[str]],
    covering: set[str],
    alone: bool,
) -> Optional[list[str]]:
    """``stray`` plus each path an earlier lone attempt of this task was charged with that still
    differs from the tree before that attempt, sorted. A carried path back as it was is the fix,
    so its change is not charged. A carried path is dropped once ``covering`` (the task's own
    ``files`` and those of the tasks whose windows overlapped this one) covers it, or once it
    changed between the charged attempt's end and this attempt's start while another task's
    window opened in between: that task has taken it over, and only this attempt's own change
    of it is charged. A change between attempts with no other window (a process the agent left
    behind) does not drop it. Remembers the result for the next attempt; ``None`` (git could
    not diff) is returned as it is and keeps the record.
    """
    if stray is None:
        return None
    from sky_tower_orchestrator.fsm.gates.scope import _covered

    key = (root, task_id)
    with _LOCK:
        earlier = _CARRIED.pop(key, {})
        mark = _MARKS.pop(key, None)
    kept: dict[str, tuple[str, str, Optional[int]]] = {}
    charged = set(stray)
    for base, left, then in set(earlier.values()):
        paths = sorted(p for p, v in earlier.items() if v == (base, left, then))
        specs = [":(literal)" + p for p in paths]
        moved = tree.changes_or_none(root, left, before or "", specs)
        changed = tree.changes_or_none(root, base, after or "", specs)
        if moved is None or changed is None:
            kept.update(dict.fromkeys(paths, (base, left, then)))
            continue
        # Unknown marks (no window was noted) keep the old reading: any change is a takeover.
        others_ran = mark is None or then is None or mark - then > 1
        gone = {p for _, p in moved} if others_ran else set()
        gone |= {p for p in paths if _covered(p, covering)}
        rest = set(paths) - gone
        still = {p for _, p in changed} & rest
        charged = (charged - rest) | still
        kept.update(dict.fromkeys(still, (base, after or left, mark)))
    if alone and before and after:
        kept.update({p: (before, after, mark) for p in stray if p not in kept})
    if kept:
        with _LOCK:
            _CARRIED[key] = kept
            _bound(_CARRIED)
    return sorted(charged)


def charge(
    root: str,
    task_id: str,
    before: Optional[str],
    after: Optional[str],
    declared: set[str],
    others: set[str],
    storage: str,
    alone: bool,
) -> Optional[list[str]]:
    """What this attempt is charged with: :func:`outside`, then :func:`carry`."""
    stray = outside(root, before, after, declared, others, storage)
    return carry(root, task_id, before, after, stray, declared | others, alone)


def remember(
    state: Any,
    task: dict,
    before: Optional[str],
    after: Optional[str],
    window: Any,
    outcome: Any,
) -> Any:
    """``outcome`` unchanged, for an attempt that reported its own failure. It is not proven,
    but what it changed outside its files is recorded (lone attempts only, as :func:`carry`
    does), so the next attempt cannot start from a tree that already holds it and pass.
    """
    from .spawn_window import _storage_path

    try:
        root = str(state.project_root)
        storage = _storage_path(state)
        charge(
            root,
            task["id"],
            before,
            after,
            window.files,
            window.others,
            storage,
            window.alone,
        )
    except Exception:
        logger.warning(
            "task_footprint: could not record %s's footprint",
            task.get("id"),
            exc_info=True,
        )
    return outcome


def _named(stray: list[str]) -> list[str]:
    """At most 20 paths, each with its control characters escaped (a name cannot start a new
    line of the report), then a count of the rest."""
    shown = [_CONTROL.sub(lambda m: "\\x%02x" % ord(m.group()), p) for p in stray]
    if len(shown) > _MAX_NAMED:
        shown = shown[:_MAX_NAMED] + ["... and %d more" % (len(shown) - _MAX_NAMED)]
    return shown


def footprint_note(stray: Optional[list[str]]) -> str:
    """The footprint result recorded in ``TASK_PROOF.warnings``: ``footprint: clean``,
    ``footprint: off`` (git could not diff) or ``footprint: failed: <path>, <path>``."""
    if stray is None:
        return "footprint: off"
    return (
        "footprint: failed: %s" % ", ".join(_named(stray))
        if stray
        else "footprint: clean"
    )


def footprint_body(stray: list[str]) -> str:
    """The ``## Footprint`` section's text: what to do, then each path (at most 20 named)."""
    return (
        "This attempt's window saw paths change outside the task's files. Undo each of "
        "those changes that you made, or ask for the task to be widened to cover it. "
        "Another task may have been running in the same tree: leave alone any path you "
        "did not change, and say so in your report.\n" + "\n".join(_named(stray))
    )
