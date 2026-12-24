"""What an aborted run may still do: nothing new (parallel-lanes cleanup 20).

``scheduler_loop`` releases a run's leases as soon as it sees the abort, and ``lane_cleanup``
then removes the lanes, but a worker thread can be past its own ``abort_check`` by then. So:

* :func:`claim_tab` is the last step before a spawn (``terminal``). It refuses once the run is
  aborted, under the registry lock ``api.abort_run`` sets the flag under. Known gap: an abort
  that lands after the claim but before the tab's ``TERMINAL_SPAWN`` is broadcast signals a tab
  the spawn host does not know yet, so that agent runs unsignalled to its end.
* :func:`dropped` says whether a task that returned after the abort ran in a lane worktree. Its
  folder is being removed, so ``lane_merge`` fails it instead of merging, and :func:`wrap`
  fails it before ``task_proof`` runs anything in it. A shared-tree task's work stays in the
  project tree, so it is left as it is.
"""

from __future__ import annotations

import os
from typing import Any, Callable

from . import lane_workspace
from .registry import _lock
from .terminal_identity import _settle_spawn_identity

REASON = "The run was aborted."


def aborted(state: Any) -> bool:
    return bool(getattr(state, "_abort_flag", False))


def claim_tab(state: Any, run_id: str, tab_id: str, identity: Any) -> None:
    """Make ``tab_id`` the run's active tab, or raise ``RuntimeError`` when it was aborted
    (settling ``identity``, the spawn's row, which no PTY will)."""
    with _lock:
        if not aborted(state):
            state.active_tab_id = tab_id
            return
    try:
        raise RuntimeError(f"run_aborted: {tab_id} was not spawned")
    except RuntimeError:
        # Settle while unwinding, so the row reads error and its tasks are freed.
        _settle_spawn_identity(state, run_id, identity)
        raise


def dropped(state: Any, run_id: str) -> bool:
    """True when the run is aborted and ``run_id``'s task works outside the project tree."""
    if not aborted(state):
        return False
    root = str(getattr(state, "project_root", "") or "")
    return os.path.realpath(lane_workspace.folder(run_id, root)) != os.path.realpath(
        root
    )


def failed(outcome: Any) -> dict:
    """``outcome`` as a failed attempt of an aborted run."""
    kept = dict(outcome) if isinstance(outcome, dict) else {}
    return {**kept, "outcome": "failed", "error": REASON}


def wrap(spawn_fn: Callable) -> Callable:
    """A spawn function with ``scheduler._worker``'s signature that fails a :func:`dropped`
    task as it returns."""

    def _spawn(state, instructions, adapter, model, run_id, broadcast_fn):
        outcome = spawn_fn(state, instructions, adapter, model, run_id, broadcast_fn)
        return failed(outcome) if dropped(state, run_id) else outcome

    return _spawn
