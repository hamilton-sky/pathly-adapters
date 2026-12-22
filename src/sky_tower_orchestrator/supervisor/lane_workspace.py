"""Where a task's spawn runs: a ``run_id`` -> ``TaskWorkspace`` binding (parallel-lanes, Story 2).

``scheduler._worker`` binds the task's run id to the workspace its isolation returned before it
calls the spawn function and unbinds it afterwards; ``terminal._run_stage_via_terminal`` asks
:func:`place` for the folder to put in the ``TERMINAL_SPAWN`` payload's ``cwd``. Binding by run id
(not a new ``spawn_fn`` argument) keeps every spawn function's signature as it is.

A shared-tree workspace's folder is the project root, so nothing changes for it. A worktree task's
prompt gains a ``## Your working folder`` section: its files are in the worktree, while the
board, the server and every ``<project_root>`` value stay with the main project root.
"""

from __future__ import annotations

import os
import threading
from typing import Any

_lock = threading.Lock()
_bound: dict[str, Any] = {}


def bind(run_id: str, ws: Any) -> None:
    """Remember ``ws`` (a ``TaskWorkspace``) as the workspace of ``run_id``'s spawn."""
    if not run_id or ws is None:
        return
    with _lock:
        _bound[run_id] = ws


def unbind(run_id: str) -> None:
    """Forget ``run_id``'s workspace (idempotent)."""
    with _lock:
        _bound.pop(run_id, None)


def folder(run_id: str, project_root: str) -> str:
    """The bound workspace's ``cwd``, else ``project_root``."""
    with _lock:
        ws = _bound.get(run_id or "")
    cwd = getattr(ws, "cwd", "") if ws is not None else ""
    return str(cwd) if isinstance(cwd, str) and cwd else str(project_root)


def _same(a: str, b: str) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(
        os.path.realpath(b)
    )


def working_folder_note(folder_path: str, project_root: str) -> str:
    """The ``## Your working folder`` section of a prompt for a task outside the project root."""
    return (
        "\n\n## Your working folder\n\n"
        f"Your working folder is `{folder_path}`, a separate git worktree of the project. "
        "Read and change files only there. The board, the Sky Tower server and every "
        f"`<project_root>` value in this prompt stay with the main project root, "
        f"`{project_root}`: use that root for every board and server call."
    )


def place(state: Any, run_id: str, instructions: str) -> tuple[str, str]:
    """``(folder, instructions)`` for ``run_id``'s spawn.

    The folder is the bound workspace's ``cwd``, else ``state.project_root``. When it differs
    from the project root, the instructions end with the ``## Your working folder`` section.
    """
    root = str(state.project_root)
    where = folder(run_id, root)
    if _same(where, root):
        return root, instructions
    return where, (instructions or "") + working_folder_note(where, root)
