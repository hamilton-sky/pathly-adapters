"""``lanes.setup``: the project's command that readies a new lane worktree (parallel-lanes,
Story 10).

The app setting ``lanes.setup`` (``PUT /db/settings/lanes.setup``; unset or blank = skip) runs
with the runner and timeout of ``command_gate``. ``WorktreeIsolation.wait_turn`` calls
:func:`run_setup` in each new task worktree and in the integration worktree, on the task's worker
thread and without the worktree lock; ``lane_build`` runs it in the checkout ``verify.build``
judges. A worktree that was set up keeps a marker in its git dir naming the command, so a later
drain does not run it there again (a changed command does). The config it writes is recorded
(``setup_config``). Its output must be git-ignored: a change git would commit fails the
setup, so nothing it made rides into a merge or the landing. A failure parks the run
(``error_kind`` ``lane_setup``).
"""

from __future__ import annotations

import json
import os
import threading
from contextlib import nullcontext
from typing import Any, Callable, Optional

from sky_tower_orchestrator.proof import tree
from sky_tower_orchestrator.proof.command import clip, run_command

from . import lane_git, lane_registry, setup_config
from .footprint_text import _named

SETTING = "lanes.setup"
KIND = "lane_setup"

# A folder whose setup left changes: the tree before that run and the paths it left. A later run
# there still fails while one of them differs from that tree. Cleared by :func:`forget`.
_left: dict[str, tuple[str, list[str]]] = {}
# folder -> held while its setup runs, so two workers never run it there at once.
_running: dict[str, threading.Lock] = {}
# The marker of a set-up worktree, in that worktree's own git dir (gone with the worktree).
_MARKER = "tower-lanes-setup"


class LaneSetupFailed(Exception):
    """``lanes.setup`` failed in ``folder``. ``exit_code`` is None when it did not exit (timed
    out, could not start) or exited 0 and left changes; ``output`` is clipped."""

    def __init__(
        self, folder: str, exit_code: int | None, output: str, command: str = ""
    ) -> None:
        super().__init__(f"{SETTING} failed in {folder}")
        self.folder = folder
        self.exit_code = exit_code
        self.output = clip(output)
        self.command = command


def command() -> str | None:
    """The configured command, or None when unset or blank."""
    from sky_tower_orchestrator.fsm.gates.command import _get_setting

    return _get_setting(SETTING)


def execute(folder: str, cmd: str, stop: Optional[Callable[[], bool]] = None) -> None:
    """Run ``cmd`` in ``folder``; raise :class:`LaneSetupFailed` unless it exits 0. ``stop``
    returning True kills it."""
    from sky_tower_orchestrator.fsm.gates.command import _resolve_timeout

    timeout = _resolve_timeout({})
    with setup_config.running(folder):
        result = run_command(cmd, folder, timeout, stop=stop)
    if result.code == 0:
        return
    if result.timed_out:
        how = f"timed out after {timeout}s"
    elif result.code is None:
        how = f"could not run ({result.error})"
    else:
        how = f"exited {result.code}"
    output = f"The command {how}. Its output:\n{result.output or '(no output)'}"
    raise LaneSetupFailed(folder, result.code, output, cmd)


def forget(folder: str) -> None:
    """``folder`` is a newly added worktree: nothing an earlier one left applies to it."""
    _left.pop(os.path.realpath(folder), None)


def _marker(folder: str) -> Optional[str]:
    found = lane_git.out(lane_git.run(folder, "rev-parse", "--absolute-git-dir"))
    return os.path.join(found, _MARKER) if found else None


def _done(marker: Optional[str], cmd: str) -> bool:
    try:
        with open(marker or "", encoding="utf-8", errors="surrogateescape") as handle:
            return handle.read() == cmd
    except OSError:
        return False


def _mark(marker: Optional[str], cmd: str) -> None:
    try:
        with open(
            marker or "", "w", encoding="utf-8", errors="surrogateescape"
        ) as handle:
            handle.write(cmd)
    except OSError:
        pass  # it runs again next time


def run_setup(
    folder: str, lock: Any = None, stop: Optional[Callable[[], bool]] = None
) -> bool:
    """Run ``lanes.setup`` in the worktree ``folder`` (nothing when unset and no earlier run left
    changes there, or when it was already set up with this command); raise
    :class:`LaneSetupFailed` when it fails or leaves changes git would commit.

    ``lock`` guards changes of the folder's ``HEAD`` (the integration worktree's refreshes and
    merges); it is held only while the folder is read, never while the command runs. False when
    ``stop()`` said to stop: the command is killed and nothing is raised, but what it left is
    recorded, so a later run there still fails on it.
    """
    real = os.path.realpath(folder)
    mine = _running.setdefault(real, threading.Lock())
    while not mine.acquire(timeout=0.5):
        if stop and stop():
            return False
    try:
        if stop and stop():
            return False
        return _run_setup(folder, real, lock or nullcontext(), stop)
    finally:
        mine.release()


def _run_setup(
    folder: str, real: str, lock: Any, stop: Optional[Callable[[], bool]]
) -> bool:
    cmd = command()
    earlier = _left.get(real)
    if not cmd and earlier is None:
        return True
    marker = _marker(folder) if cmd else None
    if cmd and earlier is None and _done(marker, cmd):
        return True
    with lock:
        head, before = tree.head(folder), tree.snapshot(folder)
    if before is None:
        raise LaneSetupFailed(
            folder, None, "The worktree could not be read.", cmd or ""
        )
    failure = None
    try:
        if cmd:
            execute(folder, cmd, stop)
    except LaneSetupFailed as exc:
        failure = exc
    stopped = bool(stop and stop())
    with lock:
        moved_to, after = tree.head(folder), tree.snapshot(folder)
        changed = tree.changes_or_none(folder, before, after or "")
        if changed is not None and moved_to != head:
            # A refresh or a merge landed meanwhile: what matches the new HEAD is not setup's.
            off = tree.changes(folder, moved_to or "", after or "")
            changed = [c for c in changed if c[1] in {path for _, path in off}]
    if changed is None:
        if stopped:
            return False
        raise failure or LaneSetupFailed(
            folder, None, "The worktree could not be read.", cmd or ""
        )
    if earlier is not None:
        kept = tree.changes(folder, earlier[0], after or "", earlier[1])
        changed = sorted(set(changed) | set(kept))
    if changed:
        paths = [path for _, path in changed]
        _left[real] = (earlier[0] if earlier else before, paths)
    else:
        _left.pop(real, None)
    if stopped:
        return False
    if failure:
        raise failure
    if changed:
        raise LaneSetupFailed(
            folder,
            None,
            f"`{SETTING}` {_LEFT}; setup output must be git-ignored:\n"
            + "\n".join(_named([path for _, path in changed])),
            cmd or "",
        )
    if cmd:
        _mark(marker, cmd)
    return True


_LEFT = "left changes git would commit"


def refusal(failure: LaneSetupFailed, in_build: bool = False) -> dict:
    """What ``lane_registry.refuse`` records for a task whose setup failed; ``in_build``: it
    failed in the temporary checkout of the merged tree where ``verify.build`` runs."""
    return {
        "kind": KIND,
        "reason": failure.output,
        "folder": failure.folder,
        "command": failure.command,
        "in_build": in_build,
    }


def park(run_id: str, task_id: Any, refused: dict, outcome: Any = None) -> dict:
    """Park the FSM run ``run_id`` on a failed setup (``refused``: :func:`refusal`); return the
    task's failed outcome."""
    lane_registry.park(run_id, {**refused, "task_id": task_id})
    failed = dict(outcome) if isinstance(outcome, dict) else {}
    failed["outcome"] = "failed"
    failed["error"] = f"## Lane setup\n{refused.get('reason')}"
    return failed


def park_text(state: Any, park: dict) -> str:
    """The human escalation of a run parked by ``lanes.setup``."""
    resume = "POST /runner/resume-parked " + json.dumps({"topic": state.topic})
    where = ""
    if park.get("in_build"):
        where = (
            "It failed in the temporary checkout of the merged tree where `verify.build` "
            "runs (now removed), not in the worktree below, so running the command there may "
            "pass; the merged tree has the task's own changes.\n\n"
        )
    fix = f"Fix the command (or the setting `{SETTING}`)"
    if _LEFT in str(park.get("reason") or ""):
        fix = (
            f"Make the command's output git-ignored, and restore or delete the files listed "
            f"above in `{park.get('folder')}` (a later run still finds them there)"
        )
    return (
        f"`{SETTING}` failed for task {park.get('task_id')}, so the run is parked.\n\n"
        f"{where}Worktree: `{park.get('folder')}` (kept)\n"
        f"Command: `{park.get('command')}`\n\n"
        f"Output:\n{park.get('reason')}\n\n"
        f"{fix}, then resume this run: `{resume}`."
    )
