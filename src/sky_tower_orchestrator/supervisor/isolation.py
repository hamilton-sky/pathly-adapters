"""Isolation seam for the DAG task scheduler.

Provides a pluggable workspace abstraction so the scheduler can spawn tasks
without knowing whether a task builds in the shared project tree or in its own
git worktree. The DB and the FSM server are shared by every isolation: a
workspace carries the run's DB path and port, never a private one.

``WorktreeIsolation`` (``worktree_isolation.py``) and ``MixedIsolation``
(``mixed_isolation.py``) live in their own modules and are resolved lazily by
this module's ``__getattr__``, so ``isolation.<Name>Isolation`` names every
strategy without a circular import.

See: tower/features/parallel-lanes/spec.md (Design, Interfaces)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class TaskWorkspace:
    """Everything a worker needs to run a task in isolation."""

    cwd: str
    env: dict[str, str] = field(default_factory=dict)
    #   env carries SKY_TOWER_DB_PATH + SKY_TOWER_FSM_HTTP_PORT: the shared
    #   run's values (one DB and port), for a worktree task too.
    lease_id: str = ""  # opaque handle returned to release()


class Isolation(Protocol):
    """Give me a workspace (a folder, the shared DB and port) for this task, then take it back.

    An isolation may also offer ``assign_lanes(ready, running) -> {task_id: lane}``;
    ``scheduler_loop`` uses it when present, else each task's ``lane or id``."""

    def acquire(self, task: dict, state) -> TaskWorkspace:
        """Reserve resources for `task`. `task` is a comms_messages row dict
        (id, lane, text, depends_on, ...). May block briefly to allocate a port
        or create a worktree. MUST be idempotent w.r.t. lease_id on retry."""
        ...

    def release(self, ws: TaskWorkspace, *, success: bool) -> None:
        """Release the workspace. success=False may keep the workspace around
        for inspection (worktree impl) or be a no-op (lane impl)."""
        ...

    def max_concurrency(self, ready_lanes: set[str]) -> int:
        """Upper bound on simultaneous workers given the current ready lanes.
        LaneIsolation -> len(ready_lanes). WorktreeIsolation -> a fixed pool size."""
        ...


class LaneIsolation:
    """Same worktree, no merge. Concurrency safety comes from the scheduler's
    <=1-worker-per-lane rule (disjoint file sets per lane), NOT from per-task
    workspaces. Every task gets the SHARED run cwd/db/port.

    That rule is only a SAFETY rule while the "disjoint file sets per lane" premise
    holds — it is a scheduling detail otherwise. Nothing here can check the premise
    (this class sees lane NAMES, not footprints); ``lane_partition.AuditedLaneIsolation``
    is the wrapper that does, and is what production should instantiate.

    ``max_workers`` caps concurrency below the lane count — a flow's declared ceiling
    (``parallel_states.<STATE>.max_workers``). None = uncapped, i.e. one worker per
    active lane, which is what every pre-existing caller gets.
    """

    def __init__(self, max_workers: int | None = None) -> None:
        self._max_workers = max_workers if (max_workers or 0) > 0 else None

    def acquire(self, task: dict, state) -> TaskWorkspace:
        return TaskWorkspace(
            cwd=state.project_root,
            env={
                "SKY_TOWER_DB_PATH": state.db_path,
                "SKY_TOWER_FSM_HTTP_PORT": str(state.fsm_port),
            },
            lease_id=task["id"],
        )

    def release(self, ws: TaskWorkspace, *, success: bool) -> None:
        return  # nothing to free; lane is freed by the scheduler, not here

    def max_concurrency(self, ready_lanes: set[str]) -> int:
        lanes = max(1, len(ready_lanes))  # one worker per active lane
        return min(lanes, self._max_workers) if self._max_workers else lanes


class SerialIsolation:
    """Lane isolation pinned to ONE worker at a time — the Phase-1 "ship serial"
    executor. Delegates workspace acquire/release to an inner LaneIsolation but
    forces max_concurrency to 1 regardless of how many lanes are ready, so the
    frontier drains one task at a time. Flipping to parallel (P3) is just swapping
    this back to LaneIsolation (across-goal) or WorktreeIsolation (within-goal)."""

    def __init__(self) -> None:
        self._inner = LaneIsolation()

    def acquire(self, task: dict, state) -> TaskWorkspace:
        return self._inner.acquire(task, state)

    def release(self, ws: TaskWorkspace, *, success: bool) -> None:
        self._inner.release(ws, success=success)

    def max_concurrency(self, ready_lanes: set[str]) -> int:
        return 1


_LAZY = {
    "WorktreeIsolation": "worktree_isolation",
    "MixedIsolation": "mixed_isolation",
}


def __getattr__(name: str):
    """Resolve ``WorktreeIsolation``/``MixedIsolation`` on first use: both modules import
    ``TaskWorkspace``/``LaneIsolation`` from this one, so importing them here eagerly would
    make whichever module is imported first fail on a circular import."""
    module = _LAZY.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from importlib import import_module

    return getattr(import_module(f".{module}", __package__), name)


__all__ = [
    "TaskWorkspace",
    "Isolation",
    "LaneIsolation",
    "SerialIsolation",
    "WorktreeIsolation",
    "MixedIsolation",
]
