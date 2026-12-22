"""Merge a proven worktree task into its goal's integration branch (parallel-lanes, Story 3).

``drain.drain_frontier`` wraps the proof with :func:`wrap`
(``tracker.wrap(lane_merge.wrap(task_proof.wrap(spawn_fn), isolation))``). For a run id whose
``lane_registry`` placement is a worktree, once the inner spawn returns success (the task is
proven) the supervisor, not an agent:

1. fails the attempt with a ``## Footprint`` section when the project tree changed during it at
   paths no task running in that shared tree declared (the agent wrote outside its worktree);
2. builds the task's commit itself, never trusting the agent's refs: the tree the task was
   proven on (``lane_registry.take_proven``, from ``task_proof``; else a snapshot of the
   worktree), less the board home and the builder's own writes it does not declare, with the
   integration commit the worktree was cut from as parent, and points the branch
   ``tower/<goal>/<task>`` at it (nothing changed: nothing to merge, the task succeeds);
3. joins the goal's merge queue (``waiting``) and takes the goal's merge lock (``merging``), so
   one task of a goal merges at a time;
4. checks that the integration head is the one it vouched for after its last merge, or moved
   from it only by refreshes from the project tree; else the run parks at once;
5. in the integration worktree runs ``git merge --no-ff --no-commit <that commit>``, then
   ``verify.build`` when it is set; clean and green (or unset): commits
   ``tower: merge task <task id>`` and vouches for the new head.

A conflict or a red build aborts the merge (``git merge --abort``: the integration worktree is as
it was) and fails the attempt with an ``error`` holding a ``## Merge`` section (the conflicting
paths, or the clipped build output). The first time for a task its worktree is recut from the new
integration head for the next attempt (``WorktreeIsolation.recut``); the second time the FSM run
is parked (``lane_registry.park``): ``fan_out``'s abort predicate stops claiming tasks and
``orchestrator_stage`` parks the run ``lane_merge`` with a human escalation (:func:`park_text`).
A lease ``lane_registry`` marks refused (the integration refresh conflicted) fails at once without
spawning and parks the same way. Every git command goes through ``lane_git``.
"""

from __future__ import annotations

import json
import logging
import os
from contextlib import nullcontext
from typing import Any, Callable, Optional

from sky_tower_orchestrator.proof.command import clip_to

from sky_tower_orchestrator.proof import tree

from . import lane_git, lane_registry, lane_workspace
from .file_claims import WILDCARD
from .scheduler import _outcome_is_failure
from .spawn_window import _storage_path
from .task_footprint import _named, unexplained
from .worktree_isolation import short

logger = logging.getLogger("tower.lane_merge")

# The ``## Merge`` section's length (task_retry keeps 4000 characters of an error).
_MERGE_LIMIT = 3000
# How many refresh commits a moved integration head may be ahead of the vouched one.
_REFRESH_LIMIT = 1000

MOVED = "moved outside the supervisor"


def _stderr(done) -> str:
    if done is None:
        return "git could not run"
    text = (done.stdout or b"") + b"\n" + (done.stderr or b"")
    return text.decode("utf-8", "surrogateescape").strip()


def _branch(goal_id: str, task_id: str) -> str:
    return f"tower/{short(goal_id)}/{short(task_id)}"


def _failed(outcome: Any, body: str) -> dict:
    failed = dict(outcome) if isinstance(outcome, dict) else {}
    failed["outcome"] = "failed"
    failed["error"] = "## Merge\n" + clip_to(body, _MERGE_LIMIT)
    return failed


def _worktree_of(isolation: Any) -> Any:
    """The drain's ``WorktreeIsolation`` (a ``MixedIsolation`` keeps it in ``_worktree``)."""
    if isolation is not None and hasattr(isolation, "recut"):
        return isolation
    return getattr(isolation, "_worktree", None)


def _run_id_of(state: Any, placement: dict) -> str:
    return str(getattr(state, "run_id", "") or placement.get("run_id") or "")


def _park(state: Any, placement: dict, branch: str, reason: str) -> None:
    lane_registry.park(
        _run_id_of(state, placement),
        {"task_id": placement.get("task_id"), "branch": branch, "reason": reason},
    )


def _build(folder: str) -> Optional[str]:
    """None when ``verify.build`` is unset or exits 0 in ``folder``; else its report."""
    from sky_tower_orchestrator.fsm.gates.command import _get_setting, _resolve_timeout
    from sky_tower_orchestrator.proof.command import run_command

    command = _get_setting("verify.build")
    if not command:
        return None
    timeout = _resolve_timeout({})
    result = run_command(
        command, folder, timeout, extra_env={"SKY_TOWER_VERIFY_GATE": "1"}
    )
    if result.code == 0:
        return None
    if result.timed_out:
        how = f"timed out after {timeout}s"
    elif result.code is None:
        how = f"could not run ({result.error})"
    else:
        how = f"exited {result.code}"
    return (
        f"`verify.build` (`{command}`) {how} on the integration branch with this task "
        f"merged, so the merge was undone. Its output:\n{result.output or '(no output)'}"
    )


def _merge_into(
    integrate: str, commit: str, branch: str, task_id: str
) -> Optional[str]:
    """Merge ``commit`` (``branch``'s tip) in ``integrate``; None when it committed, else why
    it was undone."""
    merged = lane_git.merge(
        integrate, commit, f"tower: merge task {task_id}", commit=False
    )
    if merged is None or merged.returncode != 0:
        paths = lane_git.lines(lane_git.conflicts(integrate))
        lane_git.merge_abort(integrate)
        if paths:
            return (
                f"Merging `{branch}` into the goal's integration branch conflicted on:\n"
                + "\n".join(paths)
                + "\nAnother task of this goal changed the same lines first; the merge was "
                "undone. Redo your change on top of that task's work."
            )
        return f"Merging `{branch}` failed, so it was undone:\n{_stderr(merged)}"
    red = _build(integrate)
    if red is None:
        done = lane_git.commit_merge(integrate, f"tower: merge task {task_id}")
        if done is not None and done.returncode == 0:
            return None
        red = f"Committing the merge of `{branch}` failed:\n{_stderr(done)}"
    lane_git.merge_abort(integrate)
    return red


def _refreshed(integrate: str, commit: str, base_ref: str) -> bool:
    """True when ``commit`` is a refresh from the project tree: a merge whose second parent
    is on the goal's base chain and whose tree is what merging its two parents makes."""
    parents = lane_git.parents(integrate, commit)
    if len(parents) != 2 or not lane_git.is_ancestor(integrate, parents[1], base_ref):
        return False
    merged = lane_git.merge_tree(integrate, parents[0], parents[1])
    return merged is not None and merged == lane_git.tree_of(integrate, commit)


def _moved(integrate: str, worktree: Any) -> Optional[str]:
    """None when the integration head is the vouched one or ahead of it only by refreshes
    (it is vouched for now; the first look vouches for it); else what moved it."""
    branch = str(getattr(worktree, "integration_branch", "") or "")
    head = lane_git.out(lane_git.rev_parse(integrate, "HEAD"))
    tip = lane_git.out(lane_git.rev_parse(integrate, f"refs/heads/{branch}"))
    staged = lane_git.run(integrate, "diff", "--cached", "--quiet")
    if not head or (branch and head != tip):
        return f"its integration worktree is not on `{branch}` any more"
    if staged is None or staged.returncode != 0:
        return "its integration worktree has staged changes nobody committed"
    vouched = lane_registry.vouched(integrate) or head
    at, base_ref = head, str(getattr(worktree, "base_ref", "") or "")
    for _ in range(_REFRESH_LIMIT):
        if at == vouched:
            lane_registry.vouch(integrate, head)
            return None
        if not base_ref or not _refreshed(integrate, at, base_ref):
            break
        at = lane_git.parents(integrate, at)[0]
    return f"`{branch}` is at {head[:12]}, not at {vouched[:12]} where the last merge left it"


def _cut(folder: str, integrate: str) -> Optional[str]:
    """The integration commit the worktree ``folder`` builds on: its ``HEAD`` when that is on
    the integration branch, else where the two meet."""
    head = lane_git.out(lane_git.rev_parse(folder, "HEAD"))
    target = lane_git.out(lane_git.rev_parse(integrate, "HEAD"))
    if not head or not target or lane_git.is_ancestor(folder, head, target):
        return head
    return lane_git.merge_base(folder, head, target)


def _task_commit(
    state: Any, key: str, placement: dict, cut: str, branch: str
) -> tuple[Optional[str], Optional[str]]:
    """``(commit, None)``: the task's commit, built from its proven tree on ``cut`` and
    pointed at by ``branch``; ``(None, None)`` when it changed nothing; ``(None, why)``.
    """
    folder = str(placement.get("path") or "")
    proven = lane_registry.take_proven(key) or tree.snapshot(folder)
    base = lane_git.tree_of(folder, cut)
    changed = tree.changes_or_none(folder, base or "", proven or "")
    if not proven or not base or changed is None:
        return None, f"The tree of `{branch}` could not be read, so nothing was merged."
    keep = set(placement.get("files") or [])
    meant = unexplained(folder, base, proven, keep, _storage_path(state)) or []
    exempt = sorted(
        {path for _, path in changed} - set(meant) - _covered(changed, keep)
    )
    built = lane_git.tree_without(folder, proven, cut, exempt)
    if built == base:
        return None, None
    task_id = placement.get("task_id")
    made = lane_git.commit_tree(folder, built or "", [cut], f"tower: task {task_id}")
    commit = lane_git.out(made) if built else None
    pointed = lane_git.point_branch(folder, branch, commit) if commit else made
    if commit and pointed is not None and pointed.returncode == 0:
        return commit, None
    return None, f"Committing the worktree on `{branch}` failed:\n{_stderr(pointed)}"


def _covered(changed: list, keep: set) -> set:
    from sky_tower_orchestrator.fsm.gates.scope import _covered as covers

    return {path for _, path in changed if covers(path, keep)}


def _merge(state: Any, run_id: str, placement: dict, outcome: Any, isolation) -> Any:
    goal_id = str(placement.get("goal_id") or "")
    task_id = str(placement.get("task_id") or "")
    folder = lane_workspace.folder(run_id, str(placement.get("path") or ""))
    placement = {**placement, "path": folder}
    branch = str(placement.get("branch") or _branch(goal_id, task_id))
    worktree = _worktree_of(isolation)
    integrate = getattr(worktree, "integrate_dir", "") or os.path.join(
        os.path.dirname(folder), "integrate"
    )
    cut = _cut(folder, integrate) or ""
    commit, why = _task_commit(state, run_id, placement, cut, branch)
    if commit is None and why is None:
        return outcome
    moved: Optional[str] = None
    if commit is not None:
        why = "the merge did not finish"
        # The drain's worktree lock also guards the integration worktree's refresh.
        guard = getattr(worktree, "_lock", None) or nullcontext()
        with lane_registry.join_merge_queue(goal_id, task_id):
            lane_registry.merging(goal_id, task_id)
            try:
                with guard:
                    moved = _moved(integrate, worktree)
                    why = (
                        f"The goal's integration branch {MOVED}: {moved}. Nothing was "
                        "merged; the run is parked for a person to look at it."
                        if moved
                        else _merge_into(integrate, commit, branch, task_id)
                    )
                    if why is None:
                        lane_registry.vouch(
                            integrate,
                            lane_git.out(lane_git.rev_parse(integrate, "HEAD")) or "",
                        )
            finally:
                result = "merged" if why is None else "failed"
                lane_registry.leave_merge_queue(goal_id, task_id, result)
    if why is None:
        lane_registry.merge_passed(goal_id, task_id)
        return outcome
    logger.info("lane_merge: %s did not merge: %s", run_id, why.splitlines()[0])
    if not moved and lane_registry.merge_failed(goal_id, task_id) < 2 and worktree:
        worktree.recut(task_id)
    else:
        lane_registry.merge_passed(goal_id, task_id)
        _park(state, placement, branch, why)
    return _failed(outcome, why)


class _Watch:
    """The project tree around a worktree task's attempt: what changed there that no task
    running in that shared tree declared (the agent wrote outside its worktree)."""

    def __init__(self, placement: dict) -> None:
        self.root = str(placement.get("project_root") or "")
        self.mark = lane_registry.shared_mark()
        self.running = lane_registry.shared_running(self.root)
        self.before = tree.snapshot(self.root) if self.root else None

    def stray(self, state: Any) -> list[str]:
        """The paths charged ([] when none, or when it cannot tell: fails open)."""
        since = lane_registry.shared_since(self.root, self.mark)
        if since is None or not self.before:
            return []
        declared = self.running + since
        if any(not files or WILDCARD in files for files in declared):
            return []
        covering = {path for files in declared for path in files}
        after = tree.snapshot(self.root)
        found = unexplained(
            self.root, self.before, after, covering, _storage_path(state)
        )
        return found or []


def _footprint(outcome: Any, stray: list[str]) -> dict:
    failed = dict(outcome) if isinstance(outcome, dict) else {}
    failed["outcome"] = "failed"
    failed["error"] = "## Footprint\n" + clip_to(
        "This attempt changed the project tree, not only its own worktree, at paths no task "
        "running there declared. Put each one back as it was and make the change in your "
        "worktree:\n" + "\n".join(_named(stray)),
        _MERGE_LIMIT,
    )
    return failed


def wrap(spawn_fn: Callable, isolation: Any = None) -> Callable:
    """A spawn function with ``scheduler._worker``'s signature that merges a proven worktree
    task (see the module docstring). ``isolation`` is the drain's, for the recut; a run id
    with no worktree placement passes straight through."""

    def _spawn(state, instructions, adapter, model, run_id, broadcast_fn):
        refused = lane_registry.refused(run_id) if run_id else None
        if refused:
            placement = lane_registry.placement(run_id) or {}
            goal_id = str(placement.get("goal_id") or getattr(state, "goal_id", ""))
            branch = _branch(goal_id, str(placement.get("task_id") or ""))
            _park(state, placement, branch, refused)
            return _failed({}, f"This task's worktree could not be made: {refused}")
        placement = lane_registry.placement(run_id) if run_id else None
        if not placement or placement.get("place") != lane_registry.WORKTREE:
            return spawn_fn(state, instructions, adapter, model, run_id, broadcast_fn)
        worktree = _worktree_of(isolation)
        integrate = str(getattr(worktree, "integrate_dir", "") or "")
        if integrate and lane_registry.vouched(integrate) is None:
            with getattr(worktree, "_lock", None) or nullcontext():
                _moved(integrate, worktree)  # the first look vouches for the head
        watch = _Watch(placement)
        outcome = spawn_fn(state, instructions, adapter, model, run_id, broadcast_fn)
        if _outcome_is_failure(outcome):
            return outcome
        stray = watch.stray(state)
        if stray:
            return _footprint(outcome, stray)
        return _merge(state, run_id, placement, outcome, isolation)

    return _spawn


def park_text(state: Any, park: dict) -> str:
    """The human escalation of a run parked by a lane merge."""
    resume = "POST /runner/resume-parked " + json.dumps({"topic": state.topic})
    return (
        f"Task {park.get('task_id')} could not be merged into its goal's integration "
        f"branch, so the run is parked.\n\nBranch: `{park.get('branch')}` (its worktree is "
        f"kept)\n\nReason:\n{clip_to(str(park.get('reason') or ''), _MERGE_LIMIT)}\n\n"
        f"Merge or fix the branch by hand, then resume this run: `{resume}`."
    )
