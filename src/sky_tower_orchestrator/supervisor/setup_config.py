"""The git config that ``lanes.setup`` writes, so a footprint check does not charge it.

A setup in a lane worktree can write the repository's shared config (husky sets
``core.hooksPath``) while another task's window is open. :func:`running` wraps each setup run and
records the settings it changed; :func:`wrote` says whether a drifted setting is setup's. A
setting that hides files from a snapshot (:data:`_HIDES`) is never setup's. Known gap: a change
an agent makes while a setup runs reads as setup's. In memory, for this process.
"""

from __future__ import annotations

import itertools
import os
import subprocess
import threading
from contextlib import contextmanager
from typing import Iterator, Optional

from sky_tower_orchestrator.proof import git_config

# Settings that can hide an edit or a new file: charged whoever wrote them.
_HIDES = frozenset(
    git_config.NAME + key
    for key in (
        "core.excludesfile",
        "core.sparsecheckout",
        "core.sparsecheckoutcone",
        "core.worktree",
    )
)

_lock = threading.Lock()
_ids = itertools.count()
# repository (its common git dir, "" outside one) -> {setting: digest setup left, None if unset}
_left: dict[str, dict[str, Optional[str]]] = {}
# runs in flight: id -> (repository, the settings before it)
_running: dict[int, tuple[str, dict[str, str]]] = {}


def _git(folder: str, *args: str) -> Optional[bytes]:
    try:
        done = subprocess.run(
            ["git", *args], cwd=folder, capture_output=True, timeout=60
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def _repository(folder: str) -> str:
    found = _git(folder, "rev-parse", "--git-common-dir")
    if not found:
        return ""
    name = found.decode("utf-8", "surrogateescape").rstrip("\r\n")
    return os.path.realpath(os.path.join(folder, name))


def _settings(folder: str) -> Optional[dict[str, str]]:
    listed = _git(folder, "config", "--list", "-z")
    return None if listed is None else git_config.digests(listed)


@contextmanager
def running(folder: str) -> Iterator[None]:
    """Around one setup run in ``folder``."""
    repository, before = _repository(folder), _settings(folder)
    if before is None:
        yield
        return
    with _lock:
        mine = next(_ids)
        _running[mine] = (repository, before)
    try:
        yield
    finally:
        after = _settings(folder)
        with _lock:
            _running.pop(mine, None)
            if after is not None:
                _left.setdefault(repository, {}).update(
                    (name, after.get(name))
                    for name in set(before) | set(after)
                    if before.get(name) != after.get(name)
                )


def wrote(root: str, name: str, now: Optional[str]) -> bool:
    """True when setup left ``name`` (a ``tree.guard`` name) at the digest ``now`` in the
    repository of ``root``, or a setup still running there changed it."""
    if not name.startswith(git_config.NAME) or name in _HIDES:
        return False
    repositories = {_repository(root), ""}
    with _lock:
        for repository in repositories:
            left = _left.get(repository, {})
            if name in left and left[name] == now:
                return True
        return any(
            repository in repositories and before.get(name) != now
            for repository, before in _running.values()
        )
