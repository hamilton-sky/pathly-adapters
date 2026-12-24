"""``verify.build`` on a merge ``lane_merge`` is about to commit (parallel-lanes, Story 3).

Run in a fresh checkout of the merged tree made from git objects: nothing left in the
integration worktree counts, and nothing the build writes stays there. The checkout is readied
with ``lanes.setup`` first (Story 10), or a build that needs installed dependencies goes red.
"""

from __future__ import annotations

import os
import tempfile
from typing import Optional

from . import lane_git, lane_setup


def stderr(done) -> str:
    """What a failed git call printed."""
    if done is None:
        return "git could not run"
    text = (done.stdout or b"") + b"\n" + (done.stderr or b"")
    return text.decode("utf-8", "surrogateescape").strip()


def _links_out(folder: str) -> list[str]:
    """The symlinks under ``folder`` that resolve outside it, relative to it."""
    top = os.path.realpath(folder)
    found = []
    for parent, dirs, files in os.walk(folder):
        for name in dirs + files:
            path = os.path.join(parent, name)
            if not os.path.islink(path):
                continue
            real = os.path.realpath(path)
            if real != top and not real.startswith(top + os.sep):
                found.append(os.path.relpath(path, folder))
    return sorted(found)


def build(integrate: str, merged: str) -> Optional[str]:
    """None when ``verify.build`` is unset or exits 0 in a checkout of the tree ``merged``;
    else its report. A checkout holding a
    symlink that points outside it is not built: a report names the links. Raises ``lane_setup.LaneSetupFailed`` when the checkout's setup fails.
    """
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
            return f"Checking out the merge for `verify.build` failed:\n{stderr(made)}"
        links = _links_out(scratch)
        if links:
            return (
                "`verify.build` was not run and the merge was undone: the merged tree holds "
                "symlinks that point outside its checkout. A link the project already had is "
                "for a person to decide on; do not delete it to pass:\n"
                + "\n".join(links[:20])
            )
        setup = lane_setup.command()
        if setup:
            lane_setup.execute(scratch, setup)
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
