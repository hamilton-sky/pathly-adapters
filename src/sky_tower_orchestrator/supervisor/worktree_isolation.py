"""``WorktreeIsolation``: a git worktree per task, cut from the goal's integration head.

parallel-lanes Story 2 (spec Design, Decisions "Integration head"). The DB and the FSM server stay
shared: a worktree task gets the run's DB path and port, as ``LaneIsolation`` gives them.

Names (``<goal>``/``<task>`` = the first 8 characters of the ids):

* the integration worktree ``<root>/.sky-tower/lanes/<goal>/integrate`` on branch
  ``tower/<goal>/integration``, whose latest base commit is kept in ``refs/tower/<goal>/base``;
* a task's worktree ``<root>/.sky-tower/lanes/<goal>/<task>`` on branch ``tower/<goal>/<task>``.

The integration base is a commit of the project's working tree (``proof.tree.snapshot`` +
``commit-tree -p HEAD``), so a worktree sees uncommitted and untracked work. Before each later new
worktree the base is refreshed: a new snapshot commit whose parent is the previous base is merged
(a two-parent commit, ``lane_refresh``: no merge
driver or config runs) into the integration worktree, so a worktree task sees the project tree's work done
since. A refresh that conflicts is aborted and raises :class:`LaneMergeConflict`. An integration
branch that exists is never reset: when its folder is gone it is checked out again as it is, so
merged work that has not landed survives. A folder at a lane path that git does not list as a
worktree is moved aside (``<path>.stale-<n>``), never handed back or deleted. The project's
``HEAD``, index and branch are never touched. Every git command goes through ``lane_git``.
``lanes.setup`` (``lane_setup``) runs once per isolation in the integration worktree and in each
task worktree, before ``acquire`` returns; a recut one, or one whose setup failed, runs it again.
"""

from __future__ import annotations

import logging
import os
import threading

from sky_tower_orchestrator.proof import tree

from . import lane_git, lane_refresh, lane_registry, lane_setup
from .isolation import TaskWorkspace

logger = logging.getLogger("tower.worktree_isolation")


class WorktreeUnavailable(RuntimeError):
    """The project cannot have worktrees (not the top of a git work tree with a commit), or git
    failed to make one."""


class LaneMergeConflict(RuntimeError):
    """Refreshing the integration worktree with the project tree conflicted (merge aborted)."""

    def __init__(self, message: str, paths: list[str] | None = None) -> None:
        super().__init__(message)
        self.paths = list(paths or [])


def usable(root: str) -> bool:
    """True when ``root`` is the top of a git work tree whose ``HEAD`` is a commit."""
    return tree.head(root) is not None


def short(any_id: str) -> str:
    """The 8-character name of a goal or task id in lane paths and branches."""
    return (str(any_id or "") or "nogoal")[:8]


def _stderr(done) -> str:
    if done is None:
        return "git could not run"
    return (done.stderr or b"").decode("utf-8", "surrogateescape").strip()[-500:]


class WorktreeIsolation:
    """The ``Isolation`` protocol with a git worktree per task (see the module docstring)."""

    def __init__(self, goal_id: str, project_root: str, max_workers: int = 4) -> None:
        self._goal = short(goal_id)
        self._root = str(project_root)
        self._max_workers = max_workers if (max_workers or 0) > 0 else 4
        self._lock = threading.RLock()
        self._recut: set[str] = set()
        self._set_up: set[str] = set()  # worktrees ``lanes.setup`` succeeded in
        self.lanes_dir = os.path.join(self._root, ".sky-tower", "lanes", self._goal)
        self.integrate_dir = os.path.join(self.lanes_dir, "integrate")
        self.integration_branch = f"tower/{self._goal}/integration"
        self.base_ref = f"refs/tower/{self._goal}/base"

    # ── names ────────────────────────────────────────────────────────────────

    def path_of(self, task_id: str) -> str:
        return os.path.join(self.lanes_dir, short(task_id))

    def branch_of(self, task_id: str) -> str:
        return f"tower/{self._goal}/{short(task_id)}"

    # ── what ``lane_merge`` reads ────────────────────────────────────────────

    @property
    def lock(self) -> threading.RLock:
        """Held around each acquire and each change of the integration worktree."""
        return self._lock

    def has_worktree(self, task_id: str) -> bool:
        return self._is_worktree(self.path_of(task_id))

    def cuts_on_acquire(self, task_id: str) -> bool:
        """True when the next ``acquire`` of ``task_id`` cuts its worktree."""
        return str(task_id) in self._recut or not self.has_worktree(task_id)

    # ── the integration worktree ─────────────────────────────────────────────

    def _git_ok(self, done, what: str) -> str:
        if done is None or done.returncode != 0:
            raise WorktreeUnavailable(f"{what} failed: {_stderr(done)}")
        return (done.stdout or b"").decode("utf-8", "surrogateescape").strip()

    def _is_worktree(self, path: str) -> bool:
        """True when ``path`` is a folder git lists as one of the repo's worktrees (a symlink
        never is: it could point at another worktree)."""
        if os.path.islink(path):
            return False
        real = os.path.realpath(path)
        return os.path.isdir(path) and real in lane_git.worktree_paths(self._root)

    def _clear_leftover(self, path: str) -> None:
        """Move a folder at ``path`` that is not a worktree aside (``<path>.stale-<n>``), so a
        worktree can be added there; its files are kept, never deleted."""
        if not os.path.lexists(path):
            return
        n = 1
        while os.path.lexists(f"{path}.stale-{n}"):
            n += 1
        logger.warning("worktree_isolation: %s is not a worktree; moved aside", path)
        os.replace(path, f"{path}.stale-{n}")

    def _added(self, path: str) -> None:
        """A worktree was just added at ``path``: it is not set up."""
        self._set_up.discard(path)
        lane_setup.forget(path)

    def _ensure_set_up(self, path: str) -> None:
        if path not in self._set_up:
            lane_setup.run_setup(path)
            self._set_up.add(path)

    def _snapshot_commit(self, parent: str, message: str) -> str:
        snap = tree.snapshot(self._root)
        if snap is None:
            raise WorktreeUnavailable("could not snapshot the project tree")
        made = lane_git.commit_tree(self._root, snap, [parent], message)
        return self._git_ok(made, "git commit-tree")

    def _create_integration(self) -> None:
        self._clear_leftover(self.integrate_dir)
        head = tree.head(self._root)
        if head is None:
            raise WorktreeUnavailable(f"{self._root} has no commit")
        base = self._snapshot_commit(head, f"tower: base of {self._goal}")
        self._git_ok(
            lane_git.worktree_add(
                self._root, self.integrate_dir, self.integration_branch, base
            ),
            "git worktree add (integration)",
        )
        self._added(self.integrate_dir)
        self._git_ok(
            lane_git.update_ref(self._root, self.base_ref, base), "git update-ref"
        )

    def _refresh_integration(self, previous: str) -> None:
        snap = tree.snapshot(self._root)
        if snap is None:
            raise WorktreeUnavailable("could not snapshot the project tree")
        old_tree = lane_git.out(
            lane_git.run(self._root, "rev-parse", f"{previous}^{{tree}}")
        )
        if old_tree == snap:
            return  # the project tree did not move since the base
        made = lane_git.commit_tree(
            self._root, snap, [previous], f"tower: refresh of {self._goal}"
        )
        new = self._git_ok(made, "git commit-tree")
        merged, paths = lane_refresh.refresh(
            self.integrate_dir,
            self.integration_branch,
            new,
            f"tower: refresh {self._goal} from the project tree",
        )
        if merged is None:
            raise LaneMergeConflict(
                f"refreshing {self.integration_branch} from the project tree conflicted"
                f" on {', '.join(paths) or 'an unknown path'}",
                paths,
            )
        self._git_ok(
            lane_git.update_ref(self._root, self.base_ref, new), "git update-ref"
        )
        lane_registry.made(self.integrate_dir, merged, new)

    def _integration_head(self) -> str:
        """Create or refresh the integration worktree; return its ``HEAD``."""
        if not usable(self._root):
            raise WorktreeUnavailable(
                f"{self._root} is not the top of a git work tree with a commit"
            )
        lane_git.ensure_excluded(self._root)
        previous = lane_git.out(lane_git.rev_parse(self._root, self.base_ref))
        branch = f"refs/heads/{self.integration_branch}"
        has_branch = bool(lane_git.out(lane_git.rev_parse(self._root, branch)))
        if not self._is_worktree(self.integrate_dir) and has_branch:
            # The folder is gone but the branch may hold merged work that has not landed:
            # check the branch out again as it is (never reset it), then refresh it.
            self._clear_leftover(self.integrate_dir)
            # The lane's own stale record only: prune would drop the person's too.
            lane_git.worktree_remove(self._root, self.integrate_dir)
            self._git_ok(
                lane_git.worktree_checkout(
                    self._root, self.integrate_dir, self.integration_branch
                ),
                "git worktree add (integration)",
            )
            self._added(self.integrate_dir)
        if self._is_worktree(self.integrate_dir):
            # Before the refresh, so a failed setup leaves no merge the guard must vouch for.
            self._ensure_set_up(self.integrate_dir)
            self._refresh_integration(previous or str(tree.head(self._root)))
        else:
            self._create_integration()
            self._ensure_set_up(self.integrate_dir)
        return self._git_ok(
            lane_git.rev_parse(self.integrate_dir, "HEAD"), "git rev-parse"
        )

    def integration_changes(self) -> list[str]:
        """The paths the integration branch changed since its base (not landed yet)."""
        base = lane_git.out(lane_git.rev_parse(self._root, self.base_ref))
        if not base or not os.path.isdir(self.integrate_dir):
            return []
        return lane_git.lines(
            lane_git.diff_names(self._root, base, self.integration_branch)
        )

    # ── the Isolation protocol ───────────────────────────────────────────────

    def acquire(self, task: dict, state) -> TaskWorkspace:
        task_id = str(task["id"])
        path = self.path_of(task_id)
        with self._lock:
            recut = task_id in self._recut
            exists = self._is_worktree(path)
            if not exists or recut:
                head = self._integration_head()
                if not exists:
                    self._clear_leftover(path)
                    lane_git.worktree_unlock(
                        self._root, path
                    )  # a missing, locked record
                    lane_git.worktree_remove(self._root, path)
                elif recut:
                    lane_git.worktree_unlock(self._root, path)
                    self._git_ok(
                        lane_git.worktree_remove(self._root, path),
                        "git worktree remove",
                    )
                self._git_ok(
                    lane_git.worktree_add(
                        self._root, path, self.branch_of(task_id), head
                    ),
                    "git worktree add",
                )
                self._added(path)
                self._recut.discard(task_id)
            lane_git.worktree_lock(self._root, path)
            try:
                self._ensure_set_up(path)
            except lane_setup.LaneSetupFailed:
                lane_git.worktree_unlock(self._root, path)  # no agent runs in it
                raise
        return TaskWorkspace(
            cwd=path,
            env={
                "SKY_TOWER_DB_PATH": getattr(state, "db_path", "") or "",
                "SKY_TOWER_FSM_HTTP_PORT": str(getattr(state, "fsm_port", "") or ""),
            },
            lease_id=task_id,
        )

    def recut(self, task_id: str) -> None:
        """Mark ``task_id`` so its next ``acquire`` cuts its worktree again from the current
        integration head. A task with no worktree is a no-op."""
        with self._lock:
            if self._is_worktree(self.path_of(task_id)):
                self._recut.add(str(task_id))

    def release(self, ws: TaskWorkspace, *, success: bool) -> None:
        """Unlock the task's worktree; it stays on disk (merged or removed by later steps, kept
        for inspection on failure)."""
        cwd = os.path.realpath(ws.cwd or "")
        lanes = os.path.realpath(self.lanes_dir)
        if os.path.dirname(cwd) != lanes or not os.path.isdir(cwd):
            return None
        done = lane_git.worktree_unlock(self._root, cwd)
        if done is None or done.returncode != 0:
            logger.debug("worktree_isolation: unlock of %s: %s", cwd, _stderr(done))
        return None

    def max_concurrency(self, ready_lanes: set[str]) -> int:
        return self._max_workers
