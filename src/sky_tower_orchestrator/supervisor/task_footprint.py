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
tree cannot tell which agent wrote it, so it costs each overlapping task one retry. The record
lives in this process only.
"""

from __future__ import annotations

import re
import threading
from typing import Optional

from sky_tower_orchestrator.proof import tree

# The Footprint section names at most this many paths, then a count of the rest.
_MAX_NAMED = 20

# Control characters in a path name, escaped before the name reaches a prompt or an event.
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

_LOCK = threading.Lock()
# (project root, task id) -> {charged path: (the tree before the attempt charged with it,
# the tree that attempt left)}.
_CARRIED: dict[tuple[str, str], dict[str, tuple[str, str]]] = {}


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
    changed between the charged attempt's end and this attempt's start: another task has taken
    it over, and only this attempt's own change of it is charged. Remembers the result for the
    next attempt; ``None`` (git could not diff) is returned as it is and keeps the record.
    """
    if stray is None:
        return None
    from sky_tower_orchestrator.fsm.gates.scope import _covered

    key = (root, task_id)
    with _LOCK:
        earlier = _CARRIED.pop(key, {})
    kept: dict[str, tuple[str, str]] = {}
    charged = set(stray)
    for base, left in set(earlier.values()):
        paths = sorted(p for p, v in earlier.items() if v == (base, left))
        specs = [":(literal)" + p for p in paths]
        moved = tree.changes_or_none(root, left, before or "", specs)
        changed = tree.changes_or_none(root, base, after or "", specs)
        if moved is None or changed is None:
            kept.update(dict.fromkeys(paths, (base, left)))
            continue
        gone = {p for _, p in moved} | {p for p in paths if _covered(p, covering)}
        rest = set(paths) - gone
        still = {p for _, p in changed} & rest
        charged = (charged - rest) | still
        kept.update(dict.fromkeys(still, (base, after or left)))
    if alone and before and after:
        kept.update({p: (before, after) for p in stray if p not in kept})
    if kept:
        with _LOCK:
            _CARRIED[key] = kept
    return sorted(charged)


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
