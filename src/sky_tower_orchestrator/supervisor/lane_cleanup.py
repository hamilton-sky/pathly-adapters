"""Remove a goal's lane worktrees and branches when it ends (parallel-lanes, Story 5).

``end_goal`` removes, for one goal: every worktree git lists under
``<root>/.sky-tower/lanes/<goal>/`` (unlocked first, then ``remove --force``), the branches
``tower/<goal>/*`` and the ref ``refs/tower/<goal>/base``, then the folder when it is empty. It
never runs ``git worktree prune``, which would also drop the person's own records of worktrees
whose folder is missing. ``keep_integration`` leaves ``tower/<goal>/integration`` and the base ref (its worktree
is still removed), so a resume refreshes from the same pair.
Nothing outside that folder and those names is touched: not the main worktree, not another
goal's lanes, not a folder moved aside as ``<path>.stale-<n>``.

``finish_run`` is what a run's end calls (``fan_out._drain`` after a clean landing, the release
of ``goal_claims.claim`` for ``done``, ``error``, ``aborted`` and a ``lane_landing`` park): it
also keeps an integration branch this process never merged into, which an earlier run may have
left for the person. ``sweep_lanes`` runs at server start. Every git command goes through
``lane_git``; none of the three raises.
"""

from __future__ import annotations

import logging
import os
import re

from . import lane_git, lane_land, lane_registry
from .worktree_isolation import WorktreeIsolation, short

logger = logging.getLogger("tower.lane_cleanup")

# A goal's short name is one path and ref component.
_NAME = re.compile(r"^[A-Za-z0-9_-]+$")


def _lanes_dir(root: str) -> str:
    return os.path.join(root, ".sky-tower", "lanes")


def _has_lanes(root: str, goal: str) -> bool:
    return os.path.isdir(os.path.join(_lanes_dir(root), goal)) or bool(
        lane_git.lines(lane_git.goal_branches(root, goal))
    )


def _ok(done, what: str) -> bool:
    if done is not None and done.returncode == 0:
        return True
    text = b"" if done is None else (done.stderr or b"")
    logger.warning(
        "lane_cleanup: %s failed: %s", what, text.decode("utf-8", "replace").strip()
    )
    return False


def _remove(root: str, goal: str, keep_integration: bool) -> list[str]:
    goal_dir = os.path.join(_lanes_dir(os.path.realpath(root)), goal)
    removed: list[str] = []
    for path in lane_git.worktree_paths(root):
        if not path.startswith(goal_dir + os.sep):
            continue
        lane_git.worktree_unlock(root, path)  # fails on an unlocked one: fine
        # Also drops the record of a folder that is gone, and only that record.
        if _ok(lane_git.worktree_remove(root, path), f"removing {path}"):
            removed.append(path)
    keep = f"tower/{goal}/integration" if keep_integration else None
    for branch in lane_git.lines(lane_git.goal_branches(root, goal)):
        if branch != keep and branch.startswith(f"tower/{goal}/"):
            if _ok(lane_git.branch_delete(root, branch), f"deleting {branch}"):
                removed.append(branch)
    ref = f"refs/tower/{goal}/base"
    # A kept integration branch keeps its base too: a resume refreshes from that pair.
    if not keep_integration and lane_git.out(lane_git.rev_parse(root, ref)):
        if _ok(lane_git.delete_ref(root, ref), f"deleting {ref}"):
            removed.append(ref)
    if os.path.isdir(goal_dir) and not os.path.islink(goal_dir):
        if not os.listdir(goal_dir):
            os.rmdir(goal_dir)
    return removed


def end_goal(
    project_root: str, goal_id: str, keep_integration: bool = False
) -> list[str]:
    """Remove ``goal_id``'s lanes in ``project_root``; return what was removed."""
    goal = short(goal_id) if goal_id else ""
    root = str(project_root or "")
    if not root or not _NAME.match(goal):
        return []
    try:
        if not _has_lanes(root, goal):
            return []
        removed = _remove(root, goal, keep_integration)
    except Exception:
        logger.warning(
            "lane_cleanup: ending goal %s in %s failed", goal, root, exc_info=True
        )
        return []
    if removed:
        logger.info("lane_cleanup: goal %s in %s: removed %s", goal, root, removed)
    return removed


def finish_run(
    project_root: str, goal_id: str, keep_integration: bool = False
) -> list[str]:
    """``end_goal`` for a run that ended, keeping an integration branch this process never
    merged into (``lane_registry.vouched``)."""
    if not project_root or not goal_id:
        return []
    integrate = WorktreeIsolation(goal_id, project_root).integrate_dir
    keep = keep_integration or lane_registry.vouched(integrate) is None
    if not keep:
        lane_registry.landed(str(goal_id))
        lane_land.forget(integrate)
    return end_goal(project_root, goal_id, keep_integration=keep)


def _live_goals() -> set[str]:
    """The short names of the goals with a live run in this process."""
    from . import registry

    with registry._lock:
        return {
            short(state.goal_id)
            for state in registry._registry.values()
            if state.goal_id and state.status in registry.ACTIVE_STATUSES
        }


def _parked_goals(root: str) -> set[str]:
    """The short names of the goals whose run in ``root`` is parked in the DB (``runner_state``).

    A parked run keeps every lane through a restart: a ``lane_merge`` escalation sends the
    person to the task branches, and a resume continues from them.
    """
    import json

    from sky_tower_orchestrator.db.connection import get_db

    rows = get_db().execute(
        "SELECT runner_json FROM runner_state WHERE project_root=?", (root,)
    )
    goals: set[str] = set()
    for row in rows.fetchall():
        try:
            runner = json.loads(row[0] or "{}")
        except ValueError:
            continue
        if runner.get("status") == "parked" and runner.get("goal_id"):
            goals.add(short(runner["goal_id"]))
    return goals


def sweep_lanes() -> list[str]:
    """Remove the lanes of every goal without a live or parked run, in every project with an
    FSM state row, keeping the integration branches. Return what was removed."""
    removed: list[str] = []
    try:
        from sky_tower_orchestrator.db.connection import get_db

        rows = get_db().execute("SELECT DISTINCT project_root FROM fsm_state")
        roots = [str(row[0]) for row in rows.fetchall() if row[0]]
    except Exception:
        logger.warning("lane_cleanup: reading project roots failed", exc_info=True)
        return removed
    for root in roots:
        try:
            lanes = _lanes_dir(root)
            if not os.path.isabs(root) or not os.path.isdir(lanes):
                continue
            parked = _parked_goals(root)
            for goal in sorted(os.listdir(lanes)):
                if goal in parked:
                    continue
                if goal not in _live_goals() and os.path.isdir(
                    os.path.join(lanes, goal)
                ):
                    removed += end_goal(root, goal, keep_integration=True)
        except Exception:
            logger.warning("lane_cleanup: sweeping %s failed", root, exc_info=True)
    return removed
