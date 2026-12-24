"""The sealed changes of the integration worktree's files (parallel-lanes, cleanup 22).

``WorktreeIsolation``'s refresh merge and ``lane_merge``'s task merge both move the integration
worktree with :func:`switch`. Neither runs ``git merge``: the tree is computed with
``merge-tree`` and committed with ``commit-tree``, both ``lane_git.sealed``, so no merge driver,
filter or config an agent wrote in the repository runs. The folder belongs to the supervisor, so
an untracked file there is noise: one that stands where the new tree puts a file is moved aside
to ``<folder>.stale-<n>/`` (never deleted) instead of stopping the merge.
"""

from __future__ import annotations

import logging
import os
from typing import Optional

from . import lane_git

logger = logging.getLogger("tower.lane_refresh")


def _names(done) -> list[str]:
    """The NUL-separated names a successful run printed."""
    if done is None or done.returncode != 0:
        return []
    text = done.stdout.decode("utf-8", "surrogateescape")
    return [name for name in text.split("\0") if name]


def _in_the_way(folder: str, old: str, new: str) -> list[str]:
    """The untracked paths of ``folder`` standing where ``new`` adds a file or its folders."""
    index = lane_git.git_path(folder, "index")

    def ask(*args: str) -> list[str]:
        return _names(lane_git.sealed(folder, *args, index=index, work_tree=folder))

    added = ask(
        "diff", "--name-only", "--no-renames", "--diff-filter=A", "-z", old, new
    )
    if not added:
        return []
    tracked = set(ask("ls-files", "-z"))
    found: set[str] = set()
    for path in added:
        parts = path.split("/")
        for n in range(1, len(parts) + 1):
            part = "/".join(parts[:n])
            full = os.path.join(folder, part)
            if not os.path.lexists(full):
                break
            if os.path.isdir(full) and not os.path.islink(full):
                if n == len(parts):
                    spec = ":(literal)" + part
                    found.update(ask("ls-files", "-o", "-z", "--", spec))
                continue
            if part not in tracked:
                found.add(part)
            break
    return sorted(name.rstrip("/") for name in found)


def _move_aside(folder: str, paths: list[str]) -> None:
    n = 1
    while os.path.lexists(f"{folder}.stale-{n}"):
        n += 1
    aside = f"{folder}.stale-{n}"
    for path in paths:
        dest = os.path.join(aside, path)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        os.replace(os.path.join(folder, path), dest)
    logger.warning("lane_refresh: moved untracked %s to %s", paths, aside)


def switch(folder: str, old: str, new: str) -> lane_git.Done:
    """``lane_git.switch_tree`` with the untracked files in its way moved aside."""
    try:
        noise = _in_the_way(folder, old, new)
        if noise:
            _move_aside(folder, noise)
    except OSError:
        logger.warning(
            "lane_refresh: clearing noise in %s failed", folder, exc_info=True
        )
    return lane_git.switch_tree(folder, old, new)


def refresh(
    folder: str, branch: str, new: str, message: str
) -> tuple[Optional[str], list[str]]:
    """Merge the commit ``new`` into ``branch``, which the worktree ``folder`` has checked out
    at its ``HEAD``: ``(merge commit, [])``, or ``(None, conflicting paths)`` with the branch
    and the files as they were (``[]`` when git failed otherwise)."""
    head = lane_git.out(lane_git.rev_parse(folder, "HEAD"))
    if not head:
        return None, []
    tree_id, paths, _done = lane_git.merge_trees(folder, head, new)
    if tree_id is None:
        return None, paths
    made = lane_git.out(lane_git.commit_tree(folder, tree_id, [head, new], message))
    switched = switch(folder, head, made) if made else None
    if not made or switched is None or switched.returncode != 0:
        return None, []
    moved = lane_git.move_branch(folder, branch, made, head)
    if moved is None or moved.returncode != 0:
        switch(folder, made, head)
        return None, []
    return made, []
