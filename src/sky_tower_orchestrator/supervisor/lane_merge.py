"""Merge a proven worktree task into its goal's integration branch (parallel-lanes, Story 3).

``drain.drain_frontier`` wraps the proof with :func:`wrap`
(``tracker.wrap(lane_merge.wrap(task_proof.wrap(spawn_fn), isolation))``). For a run id whose
``lane_registry`` placement is a worktree, once the inner spawn returns success (the task is
proven) the supervisor, not an agent:

1. commits everything in the worktree on the task's branch ``tower/<goal>/<task>`` (nothing
   changed: nothing to merge, the task succeeds);
2. joins the goal's merge queue (``waiting``) and takes the goal's merge lock (``merging``), so
   one task of a goal merges at a time;
3. in the integration worktree runs ``git merge --no-ff --no-commit <branch>``, then
   ``verify.build`` when it is set; clean and green (or unset): commits
   ``tower: merge task <task id>``.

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

from . import lane_git, lane_registry, lane_workspace
from .scheduler import _outcome_is_failure
from .worktree_isolation import short

logger = logging.getLogger("tower.lane_merge")

# The ``## Merge`` section's length (task_retry keeps 4000 characters of an error).
_MERGE_LIMIT = 3000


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


def _merge_into(integrate: str, branch: str, task_id: str) -> Optional[str]:
    """Merge ``branch`` in ``integrate``; None when it committed, else why it was undone."""
    merged = lane_git.merge(
        integrate, branch, f"tower: merge task {task_id}", commit=False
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


def _merge(state: Any, run_id: str, placement: dict, outcome: Any, isolation) -> Any:
    goal_id = str(placement.get("goal_id") or "")
    task_id = str(placement.get("task_id") or "")
    folder = lane_workspace.folder(run_id, str(placement.get("path") or ""))
    branch = str(placement.get("branch") or _branch(goal_id, task_id))
    committed = lane_git.commit_all(folder, f"tower: task {task_id}")
    if lane_git.nothing_to_commit(committed):
        return outcome
    worktree = _worktree_of(isolation)
    integrate = getattr(worktree, "integrate_dir", "") or os.path.join(
        os.path.dirname(folder), "integrate"
    )
    why: Optional[str] = "the merge did not finish"
    if committed is None or committed.returncode != 0:
        why = f"Committing the worktree on `{branch}` failed:\n{_stderr(committed)}"
    else:
        # The drain's worktree lock also guards the integration worktree's refresh.
        guard = getattr(worktree, "_lock", None) or nullcontext()
        with lane_registry.join_merge_queue(goal_id, task_id):
            lane_registry.merging(goal_id, task_id)
            try:
                with guard:
                    why = _merge_into(integrate, branch, task_id)
            finally:
                result = "merged" if why is None else "failed"
                lane_registry.leave_merge_queue(goal_id, task_id, result)
    if why is None:
        lane_registry.merge_passed(goal_id, task_id)
        return outcome
    logger.info("lane_merge: %s did not merge: %s", run_id, why.splitlines()[0])
    if lane_registry.merge_failed(goal_id, task_id) < 2 and worktree is not None:
        worktree.recut(task_id)
    else:
        lane_registry.merge_passed(goal_id, task_id)
        _park(state, placement, branch, why)
    return _failed(outcome, why)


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
        outcome = spawn_fn(state, instructions, adapter, model, run_id, broadcast_fn)
        if (
            not placement
            or placement.get("place") != lane_registry.WORKTREE
            or _outcome_is_failure(outcome)
        ):
            return outcome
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
