"""The isolation a fan-out state drains with (moved out of ``fan_out.py``; parallel-lanes).

``fan_out`` re-exports :func:`_resolve_isolation` under the same name, so a test that patches or
imports ``fan_out._resolve_isolation`` keeps working.
"""

from __future__ import annotations

from typing import Optional

# The worker pool of ``mixed`` and ``worktree`` when the flow's entry names none.
DEFAULT_WORKTREE_WORKERS = 4


def _resolve_isolation(
    config: dict,
    state_name: str,
    board: str,
    scope: str,
    goal_id: Optional[str],
    project_root: Optional[str] = None,
):
    """The isolation ``state_name`` drains with, from its ``parallel_states`` entry.

    * ``serial`` is obeyed literally (``SerialIsolation``).
    * ``lane`` — the default — returns ``AuditedLaneIsolation``: the shared tree, with lanes
      derived on the server from the tasks' files, so only overlapping tasks wait.
    * ``mixed`` returns ``MixedIsolation``: per task, the shared tree or its own git worktree.
    * ``worktree`` returns ``MixedIsolation(all_worktree=True)``: every task in its own worktree.

    ``max_workers`` comes from the entry; ``mixed`` and ``worktree`` default to 4, ``lane`` to
    one worker per lane.
    """
    from sky_tower_orchestrator.supervisor.isolation import SerialIsolation

    requested = config.get("isolation") or "lane"
    max_workers = config.get("max_workers")
    workers = max_workers if isinstance(max_workers, int) else None
    if requested == "serial":
        return SerialIsolation()
    if requested in ("mixed", "worktree"):
        from sky_tower_orchestrator.supervisor.mixed_isolation import MixedIsolation

        return MixedIsolation(
            board,
            scope,
            goal_id,
            max_workers=workers or DEFAULT_WORKTREE_WORKERS,
            all_worktree=requested == "worktree",
            project_root=project_root,
        )

    from sky_tower_orchestrator.supervisor.lane_partition import AuditedLaneIsolation

    return AuditedLaneIsolation(board, scope, goal_id, max_workers=workers)
