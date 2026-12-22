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
that declares it has since taken it over. A path charged while another window was open is not
carried: a shared tree cannot tell which agent wrote it, so it costs each overlapping task one
retry. An attempt that is not proven (it reports its own failure, is parked on a question, or
its spawn raises) still has what it was charged with recorded, by :func:`remember`. The record
lives in this process only and keeps at most ``_MAX_TASKS`` tasks.

An agent can also hide a change by changing git's own state outside the tree (an exclude rule
that hides a new file, a sparse checkout that hides a deletion): ``tree.guard`` reads that
state when a declaring task's window opens, and :func:`charge` charges each part that differs
at the end, by name. A lone attempt keeps that base for the task's next attempt, so a retry is
compared with the state before the attempt that changed it, until it is put back.

An attempt that leaves git unable to compare the tree with the before snapshot (a broken index,
a pruned snapshot) after its window opened on a tree it could snapshot is charged with
:data:`UNREADABLE`, not let through: a lone attempt keeps its before snapshot, so a retry that
starts from a tree git cannot snapshot is diffed from that one.
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
from collections import deque
from typing import Any, Optional

from sky_tower_orchestrator.proof import tree

# The Footprint section names at most this many paths, then a count of the rest.
_MAX_NAMED = 20

# Control characters in a path name, escaped before the name reaches a prompt or an event.
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

# Tool cache folders, and digests of the self-ignoring ``.gitignore`` tools write into theirs.
_CACHES = frozenset(
    ".mypy_cache .pytest_cache .ruff_cache .tox .nox .hypothesis .import_linter_cache"
    " __pycache__ .venv venv".split()
)
_BODIES = {
    hashlib.sha256(b"# %s\n*\n" % mark).hexdigest()
    for mark in (b"Automatically created by mypy", b"Automatically created by ruff.")
    + (b"Created by pytest automatically.", b"created by virtualenv automatically")
}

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
# project root -> (open mark, task id, its declared files) of the last ``_MAX_TASKS`` opens.
_HISTORY: dict[str, deque[tuple[int, str, frozenset[str]]]] = {}
# (project root, task id) -> ``tree.guard`` before the task's attempt (see :func:`charge`).
_BASES: dict[tuple[str, str], dict[str, str]] = {}
# (project root, task id) -> the before snapshot of a lone attempt that left the tree
# unreadable to git (see :func:`charge`).
_BROKEN: dict[tuple[str, str], str] = {}

# What an attempt is charged with when git could snapshot the tree before it and cannot
# compare the tree after it with that snapshot.
UNREADABLE = (
    "the working tree (git could not snapshot it after this attempt or compare it with the "
    "one before; put the repository back, for example its index or its objects)"
)


def _declared(task: dict) -> set[str]:
    """The task's ``files`` as repo-relative POSIX entries; a directory covers its subtree."""
    from sky_tower_orchestrator.fsm.gates._scope_tasks import _task_files

    entries = set()
    for entry in _task_files(task):
        path = entry.replace("\\", "/")
        while path.startswith("./"):
            path = path[2:]
        path = path.rstrip("/")
        if path:
            entries.add(path)
    return entries


def _bound(record: dict) -> None:
    """Drop the oldest entries past ``_MAX_TASKS``; the caller holds ``_LOCK``."""
    while len(record) > _MAX_TASKS:
        record.pop(next(iter(record)))


def opened(root: str, task_id: str, files: set[str]) -> None:
    """Note that an attempt of ``task_id``, declaring ``files``, opened its window in ``root``.
    :func:`carry` reads the marks and the history to tell which tasks' windows opened between
    two attempts, and what they declared."""
    with _LOCK:
        mark = _OPENS[root] = _OPENS.get(root, 0) + 1
        _MARKS.pop((root, task_id), None)
        _MARKS[(root, task_id)] = mark
        _bound(_MARKS)
        history = _HISTORY.setdefault(root, deque(maxlen=_MAX_TASKS))
        history.append((mark, task_id, frozenset(files)))
        if not files or (root, task_id) in _BASES:
            return
    base = tree.guard(root)
    if base is not None:
        with _LOCK:
            _BASES.setdefault((root, task_id), base)
            _bound(_BASES)


def _taken(
    root: str, task_id: str, then: Optional[int], mark: Optional[int]
) -> Optional[set[str]]:
    """The ``files`` declared by the other tasks whose windows opened in ``root`` after the
    attempt marked ``then`` and before the one marked ``mark``; ``None`` when that is unknown
    (no mark was noted, or the history no longer reaches back that far)."""
    if then is None or mark is None:
        return None
    with _LOCK:
        opens = [o for o in _HISTORY.get(root, ()) if then < o[0] < mark]
    if len(opens) < mark - then - 1:
        return None
    return {path for _, other, files in opens if other != task_id for path in files}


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
    changed between the charged attempt's end and this attempt's start while the window of
    another task that declares it opened in between: that task has taken it over, and only this
    attempt's own change of it is charged. A change between attempts by anything else (a
    process the agent left behind, a task that does not declare the path) does not drop it.
    When the opens in between are unknown, any change drops it (fails open). Remembers the
    result for the next attempt; ``None`` (git could not diff) is returned as it is and keeps
    the record.
    """
    if stray is None:
        return None
    key = (root, task_id)
    with _LOCK:
        earlier = _CARRIED.pop(key, {})
        mark = _MARKS.pop(key, None)
    try:
        return _carry(
            root, task_id, before, after, stray, covering, alone, earlier, mark
        )
    except Exception:
        # Put the record back, so an error here fails open for this attempt only.
        with _LOCK:
            if earlier:
                _CARRIED.setdefault(key, earlier)
            if mark is not None:
                _MARKS.setdefault(key, mark)
        raise


def _carry(
    root: str,
    task_id: str,
    before: Optional[str],
    after: Optional[str],
    stray: list[str],
    covering: set[str],
    alone: bool,
    earlier: dict[str, tuple[str, str, Optional[int]]],
    mark: Optional[int],
) -> list[str]:
    """:func:`carry` once the record is taken out."""
    from sky_tower_orchestrator.fsm.gates.scope import _covered

    key = (root, task_id)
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
        takers = _taken(root, task_id, then, mark)
        gone = {p for _, p in moved if takers is None or _covered(p, takers)}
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
    """What this attempt is charged with: :func:`outside`, then :func:`carry`, then each part
    of ``tree.guard`` that differs from the base taken when the window opened (a lone attempt
    keeps that base for the next attempt while a part differs), even when git cannot diff.
    A declaring attempt that has a before snapshot but cannot be diffed from it (the after
    snapshot failed, or the diff did) is charged with :data:`UNREADABLE`; a lone one keeps that
    before snapshot as the next attempt's when the next one cannot take its own. ``None`` only
    when there was no before snapshot either."""
    key = (root, task_id)
    with _LOCK:
        base = _BASES.pop(key, None)
        broken = _BROKEN.pop(key, None)
    if declared and before is None:
        before = broken
    stray = outside(root, before, after, declared, others, storage)
    charged = carry(root, task_id, before, after, stray, declared | others, alone)
    if not declared:
        return charged
    lost = before is not None and stray is None
    covering = declared | others
    drift = [] if base is None else _drift(base, tree.guard(root), covering)
    if alone and (lost or drift):
        with _LOCK:
            if lost and before is not None:
                _BROKEN[key] = before
                _bound(_BROKEN)
            if drift and base is not None:
                _BASES.setdefault(key, base)
                _bound(_BASES)
    found = set(charged or []) | set(drift) | ({UNREADABLE} if lost else set())
    if charged is None and not found:
        return None
    return sorted(found)


def _drift(
    base: dict[str, str], now: Optional[dict[str, str]], covering: set[str]
) -> list[str]:
    """The ``tree.guard`` parts that differ, less those that hide nothing new: an entry no
    longer hidden, and an ignored ``.gitignore`` that is gone, that ``covering`` covers, or that
    a tool wrote into its cache (in a :data:`_CACHES` folder at any depth, or one of
    :data:`_BODIES`). ``[]`` when ``now`` is unknown (fails open)."""
    from sky_tower_orchestrator.fsm.gates.scope import _covered

    if now is None:
        return []
    return sorted(
        name
        for name in set(base) | set(now)
        if base.get(name) != now.get(name)
        and not (
            (name.endswith(tree.HIDDEN) or name.startswith(tree.IGNORED))
            and name not in now
        )
        and not (
            name.startswith(tree.IGNORED)
            and (
                _covered(name[len(tree.IGNORED) :], covering)
                or now.get(name) in _BODIES
                or not _CACHES.isdisjoint(name[len(tree.IGNORED) :].split("/")[:-1])
            )
        )
    )


def remember(
    state: Any,
    task: dict,
    before: Optional[str],
    after: Optional[str],
    window: Any,
    outcome: Any,
) -> Any:
    """``outcome`` unchanged, for an attempt that is not proven: it reported its own failure,
    was parked on a question, or its spawn raised (``outcome`` is then ``None``). What it
    changed outside its files is still recorded (lone attempts only, as :func:`carry` does), so
    the next attempt cannot start from a tree that already holds it and pass. Never raises.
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
