"""``isolation: mixed`` — the shared tree or an own worktree, decided per task (parallel-lanes).

Each time a task is acquired, :class:`MixedIsolation` decides where it builds (spec Decisions,
"Which tasks get a worktree in `mixed`"). It gets its own worktree (``WorktreeIsolation``) when
``all_worktree`` is set (``isolation: worktree``), or it declares no ``files``, or its text has a
line ``Isolation: worktree``, or its ``files`` overlap another ready task's, a task running in the
project's shared tree (any goal, ``lane_registry.shared_running``), a running worktree task of
this goal, another goal's active file claim (``file_claims.active``), or a path the goal's
integration branch changed and has not landed, or it depends on a task of this goal that ran in a
worktree and has not landed. Else it builds in the shared tree
(``LaneIsolation``). Every placement is recorded in ``lane_registry``.

Worktrees let overlapping tasks run at once, so :meth:`assign_lanes` gives every task its own lane.
When the project cannot have worktrees (not a git repo with a commit, or git failing to make one:
``WorktreeUnavailable``), the reason is logged once and the overlap groups of ``lane_groups`` take
over for the rest of the drain (``derive_exclusive``: a task with no ``files`` runs alone), so tasks
that would have needed a worktree run in the shared tree one group at a time; a task already placed
in the shared tree beside an overlapping one (the round the failure showed up, or another goal's
task) waits in :meth:`wait_turn` until that one is done. There, a task that overlaps the file claim
of a goal that claimed before this one (``file_claims.ahead_of``) is not placed at all until that
claim is released; :meth:`wait_turn` waits for that first.
The shared-tree decision is recorded atomically (``lane_registry.claim_shared``), so two goals'
schedulers never both place overlapping tasks there.
When the integration refresh conflicts (``LaneMergeConflict``), ``acquire`` does not raise into
``scheduler_loop``: it returns the project-root workspace and marks the lease refused in
``lane_registry`` with the reason. ``lanes.setup`` runs in :meth:`wait_turn` (off the scheduler
thread); a failure (``LaneSetupFailed``) marks the lease refused the same way.
"""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, Optional

from . import file_claims, lane_groups, lane_registry, lane_setup
from .isolation import LaneIsolation, TaskWorkspace
from .task_wait_outcome import sched_run_id
from .worktree_isolation import (
    LaneMergeConflict,
    WorktreeIsolation,
    WorktreeUnavailable,
    usable,
)

logger = logging.getLogger("tower.mixed_isolation")

_WORKTREE_LINE = re.compile(r"(?mi)^\s*isolation:\s*worktree\s*$")


def _depends_on(task: dict) -> list[str]:
    raw: Any = task.get("depends_on")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "[]")
        except (json.JSONDecodeError, TypeError):
            return []
    return [str(d) for d in raw] if isinstance(raw, list) else []


class MixedIsolation:
    """The ``Isolation`` protocol plus ``assign_lanes`` (see the module docstring)."""

    def __init__(
        self,
        board: str,
        scope: str,
        goal_id: Optional[str],
        max_workers: int = 4,
        all_worktree: bool = False,
        project_root: Optional[str] = None,
    ) -> None:
        self._board = board
        self._scope = scope
        self._goal_id = str(goal_id or "")
        self._max_workers = max_workers if (max_workers or 0) > 0 else 4
        self._all_worktree = all_worktree
        self._root = project_root
        self._shared = LaneIsolation()
        self._worktree: Optional[WorktreeIsolation] = None
        self._unavailable: Optional[str] = None
        self._ready: list[dict] = []
        self._running: list[dict] = []
        self._leases: dict[str, tuple[str, str]] = (
            {}
        )  # task id -> (registry key, place)
        # registry key -> the shared placement not yet recorded: it waits for a claim
        self._claimed_away: dict[str, dict] = {}

    @property
    def goal_id(self) -> str:
        return self._goal_id

    @property
    def worktree(self) -> Optional[WorktreeIsolation]:
        """The goal's ``WorktreeIsolation``; None until the first acquire."""
        return self._worktree

    # ── lanes and concurrency ────────────────────────────────────────────────

    def _note_unavailable(self, reason: str) -> None:
        if self._unavailable is None:
            self._unavailable = reason or "worktrees are unavailable"
            logger.warning(
                "mixed lanes: %s/%s has no worktrees (%s) — overlapping tasks run in the"
                " shared tree one group at a time",
                self._board,
                self._scope,
                self._unavailable,
            )

    def assign_lanes(self, ready: list, running: list) -> dict:
        self._ready = list(ready)
        self._running = list(running)
        if self._unavailable is None and self._root and not usable(self._root):
            self._note_unavailable(
                f"{self._root} is not a git repository with a commit"
            )
        if self._unavailable is not None:
            return lane_groups.derive_exclusive(ready, running)
        lanes = {t["id"]: t["id"] for t in ready}
        for task in running:
            lanes[task["id"]] = str(task.get("run_lane") or task["id"])
        return lanes

    def max_concurrency(self, ready_lanes: set) -> int:
        ids = {t["id"] for t in self._ready} | {t["id"] for t in self._running}
        return max(1, min(self._max_workers, len(ids)))

    # ── placement ────────────────────────────────────────────────────────────

    def _overlaps_running(self, task_id: str, files: list[str], root: str) -> bool:
        footprints = lane_registry.shared_running(root, exclude_task=task_id)
        footprints += lane_registry.worktree_running(
            self._goal_id, exclude_task=task_id
        )
        # Every other goal's active claim is a running footprint in the shared tree (Story 6).
        footprints += list(file_claims.active(exclude_key=self._goal_id).values())
        return any(file_claims.overlaps(files, other) for other in footprints)

    def _claim_blocks(self, files: list[str]) -> bool:
        ahead = file_claims.ahead_of(self._goal_id)
        return any(file_claims.overlaps(files, other) for other in ahead)

    def _worktree_reason(self, task: dict, root: str) -> str:
        """Why ``task`` needs its own worktree, or "" for the shared tree."""
        task_id = task["id"]
        files = lane_groups.files_of(task)
        if self._all_worktree:
            return "isolation: worktree"
        if not files:
            return "declares no files"
        if _WORKTREE_LINE.search(str(task.get("text") or "")):
            return "Isolation: worktree"
        for other in self._ready:
            if other["id"] != task_id and file_claims.overlaps(
                files, lane_groups.files_of(other)
            ):
                return "overlaps a ready task"
        if self._overlaps_running(task_id, files, root):
            return "overlaps a running task"
        changed = self._worktree.integration_changes() if self._worktree else []
        if changed and file_claims.overlaps(files, changed):
            return "overlaps the goal's integration branch"
        if set(_depends_on(task)) & lane_registry.unlanded(self._goal_id):
            return "depends on a worktree task"
        return ""

    def acquire(self, task: dict, state) -> TaskWorkspace:
        root = str(state.project_root)
        self._root = self._root or root
        task_id = str(task["id"])
        run_id = getattr(state, "run_id", "") or ""
        if run_id:
            lane_registry.set_max_workers(run_id, self._max_workers)
        key = sched_run_id(task_id, int(task.get("attempts") or 0))
        if self._worktree is None:
            self._worktree = WorktreeIsolation(self._goal_id, root, self._max_workers)
        placement: dict[str, Any] = {
            "run_id": run_id,
            "project_root": root,
            "goal_id": self._goal_id,
            "task_id": task_id,
            "text": str(task.get("text") or "")[:200],
            "files": lane_groups.files_of(task),
            "place": lane_registry.SHARED,
            "path": root,
            "branch": "",
        }
        reason = "" if self._unavailable else self._worktree_reason(task, root)
        # Deciding "the shared tree" and recording it is one atomic step in the registry, so
        # another goal's scheduler cannot place an overlapping task there in between.
        blocked = self._unavailable is not None and self._claim_blocks(
            placement["files"]
        )
        if not reason and not blocked and lane_registry.claim_shared(key, placement):
            return self._lease(task_id, key, lane_registry.SHARED, task, state)
        if self._unavailable is None:
            try:
                ws = self._worktree.acquire(task, state)
            except WorktreeUnavailable as exc:
                self._note_unavailable(str(exc))
            except LaneMergeConflict as exc:
                lane_registry.refuse(key, str(exc))
            else:
                branch = self._worktree.branch_of(task_id)
                placed = {**placement, "place": lane_registry.WORKTREE}
                lane_registry.add(key, {**placed, "path": ws.cwd, "branch": branch})
                self._leases[task_id] = (key, lane_registry.WORKTREE)
                return ws
        # The shared tree without a worktree to fall back on: the task waits in ``wait_turn``
        # (on its worker thread) until every overlapping task placed there before it is done.
        # One that another goal's claim blocks is recorded only once that claim is gone, so
        # that goal's own tasks never wait on it.
        if self._unavailable is not None and self._claim_blocks(placement["files"]):
            self._claimed_away[key] = placement
        else:
            lane_registry.add(key, placement)
        return self._lease(task_id, key, lane_registry.SHARED, task, state)

    def _lease(
        self, task_id: str, key: str, place: str, task: dict, state
    ) -> TaskWorkspace:
        self._leases[task_id] = (key, place)
        return self._shared.acquire(task, state)

    def wait_turn(self, ws: TaskWorkspace, stop=None) -> bool:
        """Called on the task's worker thread before the spawn: wait while an earlier goal's
        claim overlaps it, then while an overlapping task placed in the shared tree before it
        runs; a worktree task then has ``lanes.setup`` run. False when ``stop()`` asked to stop
        or the lease was released meanwhile.
        """
        key, place = self._leases.get(ws.lease_id, ("", ""))
        if key in self._claimed_away and not self._wait_claims(ws.lease_id, key, stop):
            return False
        if key and not lane_registry.wait_turn(key, stop):
            return False
        if place != lane_registry.WORKTREE or self._worktree is None:
            return True
        return self._set_up(ws, key, stop)

    def _set_up(self, ws: TaskWorkspace, key: str, stop) -> bool:
        def gone() -> bool:
            released = self._leases.get(ws.lease_id, ("", ""))[0] != key
            return released or bool(stop and stop())

        try:
            return self._worktree.wait_turn(ws, gone)
        except lane_setup.LaneSetupFailed as exc:
            if gone():
                return False
            lane_registry.refuse(key, **lane_setup.refusal(exc))
            return True

    def _wait_claims(self, task_id: str, key: str, stop, poll: float = 0.5) -> bool:
        """Wait until no earlier claim overlaps the task, then record its placement."""
        placement = self._claimed_away.get(key)
        if placement is not None and self._claim_blocks(placement["files"]):
            logger.info(
                "mixed lanes: task %s waits for an earlier goal's claim", task_id
            )
        while placement is not None:
            if stop is not None and stop():
                return False
            if self._leases.get(task_id, ("", ""))[0] != key:
                return False
            if not self._claim_blocks(placement["files"]):
                break
            time.sleep(poll)
        if placement is None:
            return False
        lane_registry.add(key, placement)
        # A release between the check above and the add would leave the placement behind.
        if self._leases.get(task_id, ("", ""))[0] != key:
            lane_registry.remove(key)
            return False
        return True

    def release(self, ws: TaskWorkspace, *, success: bool) -> None:
        key, place = self._leases.pop(ws.lease_id, ("", lane_registry.SHARED))
        self._claimed_away.pop(key, None)
        if key:
            lane_registry.remove(key)
        if place == lane_registry.WORKTREE and self._worktree is not None:
            self._worktree.release(ws, success=success)
        else:
            self._shared.release(ws, success=success)
