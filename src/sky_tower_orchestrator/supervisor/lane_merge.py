"""Merge a proven worktree task into its goal's integration branch (parallel-lanes, Story 3).

``drain.drain_frontier`` wraps the proof with :func:`wrap`. For a run id whose ``lane_registry``
placement is a worktree, once the inner spawn returns success (the task is proven) the
supervisor, not an agent:

1. fails the attempt with a ``## Footprint`` section when the project tree changed during it at
   paths no task running in that shared tree declared (the agent wrote outside its worktree);
2. builds the task's commit itself, never trusting the agent's refs: the tree the task was
   proven on (``lane_registry.take_proven``, from ``task_proof``; else a snapshot of the
   worktree), less the board home and the builder's own writes it does not declare, with the
   integration commit the worktree was cut from as parent, and points the branch
   ``tower/<goal>/<task>`` at it (nothing changed: nothing to merge, the task succeeds);
3. joins the goal's merge queue (``waiting``) and takes the goal's merge lock (``merging``), so
   one task of a goal merges at a time;
4. checks, under the drain's worktree lock, that the integration head is the one it last
   vouched for (``lane_registry.head_moved``; else the run parks at once);
5. merges with plumbing (``lane_git.sealed``: no hook or merge driver an agent planted runs):
   ``merge-tree`` of the head and that commit, then ``verify.build`` (when set) without the
   lock, in a fresh checkout of that tree made from git objects; green (or unset), under the
   lock: ``commit-tree`` ``tower: merge task <task id>``, the integration worktree switched to
   it, the branch moved from the vouched head, the new head vouched (when an acquire refreshed
   the head during the build, it merges again on that head).

A conflict or a red build leaves the branch and the integration worktree as they were and fails
the attempt with a ``## Merge`` section (the conflicting paths, or the clipped build output). The
first time for a task its worktree is recut from the new integration head
(``WorktreeIsolation.recut``); the second time, or on a refused lease, the FSM run is parked
(``lane_registry.park``; ``fan_out`` stops claiming and ``orchestrator_stage`` parks the run
``lane_merge`` with a human escalation, :func:`park_text`). Every git command goes through
``lane_git``.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from contextlib import nullcontext
from typing import Any, Callable, Optional

from sky_tower_orchestrator.proof.command import clip_to

from sky_tower_orchestrator.proof import tree

from . import lane_git, lane_registry, lane_workspace
from .file_claims import WILDCARD
from .scheduler import _outcome_is_failure
from .spawn_window import _storage_path
from .task_footprint import _named, unexplained
from .worktree_isolation import WorktreeIsolation, short

logger = logging.getLogger("tower.lane_merge")

# The ``## Merge`` section's length (task_retry keeps 4000 characters of an error).
_MERGE_LIMIT = 3000

MOVED = (
    "The goal's integration branch moved outside the supervisor: %s. Nothing was merged; "
    "the run is parked for a person to look at it."
)
_TRIES = 3  # merges redone on a head an acquire refreshed during ``verify.build``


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
    isolation = getattr(isolation, "_inner", isolation)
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


def _build(integrate: str, merged: str) -> Optional[str]:
    """None when ``verify.build`` is unset or exits 0 in a fresh checkout of the tree
    ``merged``, made from git objects (nothing left in the integration worktree counts, and
    nothing the build writes stays there); else its report."""
    from sky_tower_orchestrator.fsm.gates.command import _get_setting, _resolve_timeout
    from sky_tower_orchestrator.proof.command import run_command

    command = _get_setting("verify.build")
    if not command:
        return None
    timeout = _resolve_timeout({})
    with tempfile.TemporaryDirectory(
        prefix="tower-build-", ignore_cleanup_errors=True
    ) as scratch:
        made = lane_git.checkout_tree(integrate, merged, scratch)
        if made is None or made.returncode != 0:
            return f"Checking out the merge for `verify.build` failed:\n{_stderr(made)}"
        result = run_command(
            command, scratch, timeout, extra_env={"SKY_TOWER_VERIFY_GATE": "1"}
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


def _merged(integrate: str, head: str, commit: str, branch: str) -> tuple:
    """``(tree, None)``: the tree merging ``commit`` onto ``head`` makes; ``(None, why)``."""
    merged, paths, done = lane_git.merge_trees(integrate, head, commit)
    if merged is not None:
        return merged, None
    if paths:
        return None, (
            f"Merging `{branch}` into the goal's integration branch conflicted on:\n"
            + "\n".join(paths)
            + "\nAnother task of this goal changed the same lines first; the merge was "
            "undone. Redo your change on top of that task's work."
        )
    return None, f"Merging `{branch}` failed, so it was undone:\n{_stderr(done)}"


def _land(
    integrate: str, target: str, head: str, merged: str, commit: str, task_id: str
) -> tuple[Optional[str], Optional[str]]:
    """Commit ``merged`` on ``head`` and ``commit``, check it out, move ``target`` from ``head``:
    ``(new head, None)``, or ``(None, why)`` with both as they were."""
    made = lane_git.commit_tree(
        integrate, merged, [head, commit], f"tower: merge task {task_id}"
    )
    new = lane_git.out(made)
    done = lane_git.switch_tree(integrate, head, new) if new else made
    if not new or done is None or done.returncode != 0:
        return None, f"Committing the merge failed:\n{_stderr(done)}"
    moved = lane_git.move_branch(integrate, target, new, head)
    if moved is not None and moved.returncode == 0:
        return new, None
    why = f"Committing the merge failed:\n{_stderr(moved)}"
    back = lane_git.switch_tree(integrate, new, head)
    if back is None or back.returncode != 0:
        why += f"\nPutting the integration worktree back failed:\n{_stderr(back)}"
    return None, why


def _into(integrate, target, base_ref, lock, commit, branch, task):
    """Merge ``commit`` into ``target`` (module docstring, steps 4-5), the worktree ``lock``
    held for the head check and the commit but not the build: ``(why, moved)``, ``why`` None
    when it merged, ``moved`` True when the branch moved outside the supervisor."""
    for _ in range(_TRIES):
        with lock:
            moved = lane_registry.head_moved(integrate, target, base_ref)
            known = lane_registry.vouched(integrate)
        if moved or known is None:
            return MOVED % moved, True
        merged, why = _merged(integrate, known[0], commit, branch)
        why = why or _build(integrate, merged)
        if why:
            return why, False
        with lock:
            if lane_registry.vouched(integrate) != known:
                continue  # an acquire refreshed the branch during the build: again on it
            moved = lane_registry.head_moved(integrate, target, base_ref)
            if moved:
                return MOVED % moved, True
            new, why = _land(integrate, target, known[0], merged, commit, task)
            if new:
                lane_registry.vouch(integrate, new, known[1])
        return why, False
    return "The goal's integration branch kept moving during `verify.build`.", False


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
    cut = lane_git.cut_of(folder, integrate) or ""
    commit, why = _task_commit(state, run_id, placement, cut, branch)
    if commit is None and why is None:
        return outcome
    moved = False
    target = str(getattr(worktree, "integration_branch", "") or "") or (
        f"tower/{short(goal_id)}/integration"
    )
    base_ref = str(
        getattr(worktree, "base_ref", "") or f"refs/tower/{short(goal_id)}/base"
    )
    if commit is not None:
        why = "the merge did not finish"
        # The drain's worktree lock also guards the integration worktree's refresh.
        lock = getattr(worktree, "_lock", None) or nullcontext()
        with lane_registry.join_merge_queue(goal_id, task_id):
            lane_registry.merging(goal_id, task_id)
            try:
                why, moved = _into(
                    integrate, target, base_ref, lock, commit, branch, task_id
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
        watch = _Watch(placement)
        outcome = spawn_fn(state, instructions, adapter, model, run_id, broadcast_fn)
        if _outcome_is_failure(outcome):
            return outcome
        stray = watch.stray(state)
        if stray:
            return _footprint(outcome, stray)
        return _merge(state, run_id, placement, outcome, isolation)

    return _spawn


class _Guarded:
    """The drain's isolation, each ``acquire`` checked by ``lane_registry.look`` (:func:`guard`)."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def acquire(self, task: dict, state: Any) -> Any:
        worktree = _worktree_of(self._inner)
        names = worktree or WorktreeIsolation(
            getattr(self._inner, "_goal_id", "") or getattr(state, "goal_id", ""),
            str(state.project_root),
        )
        root, task_id = str(state.project_root), str(task["id"])
        path = names.path_of(task_id)
        with getattr(worktree, "_lock", None) or nullcontext():
            before = tuple(
                lane_git.out(lane_git.rev_parse(root, ref)) or ""
                for ref in (f"refs/heads/{names.integration_branch}", names.base_ref)
            ) + (root,)
            recut = getattr(worktree, "_recut", ())
            cuts = task_id in recut or not names._is_worktree(path)
            ws = self._inner.acquire(task, state)
            names = _worktree_of(self._inner) or names
            cut = cuts and os.path.realpath(ws.cwd or "") == os.path.realpath(path)
            with getattr(names, "_lock", None) or nullcontext():
                if os.path.isdir(names.integrate_dir):
                    lane_registry.look(names.integrate_dir, names.base_ref, before, cut)
        return ws


def guard(isolation: Any) -> Any:
    """``isolation`` with each ``acquire`` watched, the worktree lock held throughout, so a
    refresh is vouched for only when the supervisor's own acquire made it (``drain`` hands it
    to the scheduler and :func:`wrap`); one that makes no worktree is returned as it is.
    """
    makes = hasattr(isolation, "recut") or hasattr(isolation, "_worktree")
    if makes and not isinstance(isolation, _Guarded):
        return _Guarded(isolation)
    return isolation


def park_text(state: Any, park: dict) -> str:
    """The human escalation of a run parked by a lane merge."""
    resume = "POST /runner/resume-parked " + json.dumps({"topic": state.topic})
    return (
        f"Task {park.get('task_id')} could not be merged into its goal's integration "
        f"branch, so the run is parked.\n\nBranch: `{park.get('branch')}` (its worktree is "
        f"kept)\n\nReason:\n{clip_to(str(park.get('reason') or ''), _MERGE_LIMIT)}\n\n"
        f"Merge or fix the branch by hand, then resume this run: `{resume}`."
    )
