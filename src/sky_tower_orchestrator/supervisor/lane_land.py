"""Land a goal's integration branch in the person's working tree (parallel-lanes, Story 4).

``fan_out._drain`` calls :func:`land` after the last drain of a stage, when no park is recorded
and the run was not aborted. The worktree tasks' work sits on the goal's integration branch
``tower/<goal>/integration``; the join gates read the project tree, so the branch's changes since
its base are applied there first:

    git diff --binary <base> <head>   (lane_git.diff_binary: sealed, no textconv or config)
    git apply --check                 in the project root: would it apply?
    git apply                         plain: the files change, ``HEAD``, the index and the
                                      person's branch do not (spec Decisions, "How the goal lands")

``<head>`` and ``<base>`` are the pair the supervisor last vouched for in the integration worktree
(``lane_registry.vouched``), never ``refs/tower/<goal>/base`` or the branch tip read from disk: an
agent can move a ref, not a vouched commit id. What landed is remembered per integration worktree
(``_landed``, dropped when the
goal ends), so a later landing of the same run (a resumed drain) applies only what was merged
since, and never the same patch twice.

When ``--check`` fails nothing is applied, the branch is kept, and :func:`park` parks the FSM run
through ``lane_registry.park`` with ``kind`` ``lane_landing``; ``orchestrator_stage`` takes the
park, posts :func:`park_text` as a human escalation and parks the run with that ``error_kind``.
Every git command goes through ``lane_git``.

The vouch is memory only. When a restart lost it and the branch holds changes the tree does not,
the landing parks (``lost``) instead of reporting nothing to land.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from typing import Any

from sky_tower_orchestrator.proof.command import clip_to

from . import lane_git, lane_registry
from .worktree_isolation import WorktreeIsolation

logger = logging.getLogger("tower.lane_land")

KIND = "lane_landing"

# The git output kept in a park reason (and so in the escalation).
_REASON_LIMIT = 3000

# ``git apply --check`` names each path it refuses in one of these lines.
_REFUSED = re.compile(
    r"^error: (?:patch failed: (.+):\d+|(.+): (?:patch does not apply|already exists in "
    r"working directory|does not exist in (?:index|working tree)|No such file or directory"
    r"|does not match index|wrong type))$"
)

# The reason of a landing parked because the record of what was merged is gone.
LOST = (
    "The server restarted and no longer knows what it merged into this branch, so it applies "
    "nothing from it on its own."
)

_lock = threading.Lock()
# realpath(integration worktree) -> (head, base) that landed last.
_landed: dict[str, tuple[str, str]] = {}


def _text(done) -> str:
    if done is None:
        return "git could not run"
    raw = (done.stdout or b"") + b"\n" + (done.stderr or b"")
    return raw.decode("utf-8", "surrogateescape").strip()


def _result(landed: bool, paths: list[str], reason: str, **extra: Any) -> dict:
    return {"landed": landed, "paths": list(paths), "reason": reason, **extra}


def _refused_paths(done, patch_paths: list[str]) -> list[str]:
    """The paths ``git apply --check`` refused (all of the patch's when it names none)."""
    found: list[str] = []
    for line in _text(done).splitlines():
        match = _REFUSED.match(line.strip())
        path = (match.group(1) or match.group(2)) if match else None
        if path and path not in found:
            found.append(path)
    return found or list(patch_paths)


def _start(integrate: str, head: str, base: str) -> str:
    """Where this landing's diff starts: the vouched ``base``, or the head that landed last
    when nothing refreshed the base since (its changes are in the project tree already).
    """
    with _lock:
        before = _landed.get(os.path.realpath(integrate))
    if before is not None and before[1] == base:
        return before[0]
    return base


def _unrecorded(root: str, names: WorktreeIsolation) -> tuple[str, str] | None:
    """``(head, base)`` of an integration branch this process has no vouch for (a restart
    forgot it) that holds changes the project tree does not; else None. Read from the refs, so
    nothing here is ever applied: it only parks the run."""
    ref = f"refs/heads/{names.integration_branch}"
    head = lane_git.out(lane_git.rev_parse(root, ref))
    base = lane_git.out(lane_git.rev_parse(root, names.base_ref))
    if not head or not base:
        return None
    if lane_git.tree_of(root, head) == lane_git.tree_of(root, base):
        return None
    made = lane_git.diff_binary(root, base, head)
    if made is not None and made.returncode == 0:
        there = lane_git.run(root, "apply", "--check", "--reverse", stdin=made.stdout)
        if there is not None and there.returncode == 0:
            return None  # applied by hand, or landed before the restart
    return head, base


def _merged(root: str, goal_id: str) -> tuple[str, str, str, str] | None:
    """``(branch, head, base, start)`` of the goal's vouched integration branch, ``start``
    where the next landing's diff begins; None when the supervisor merged nothing into one.
    """
    names = WorktreeIsolation(goal_id, root)
    integrate = names.integrate_dir
    # A park removes the worktree but keeps the branch: a resume still lands it.
    there = os.path.isdir(integrate) or lane_git.out(
        lane_git.rev_parse(root, f"refs/heads/{names.integration_branch}")
    )
    known = lane_registry.vouched(integrate) if there else None
    if known is None and there:
        known = _unrecorded(root, names)
    if known is None or not known[0] or not known[1]:
        return None
    head, base = known
    return names.integration_branch, head, base, _start(integrate, head, base)


def forget(integrate: str) -> None:
    """Drop what landed from ``integrate`` (its goal ended and its branch is gone)."""
    with _lock:
        _landed.pop(os.path.realpath(integrate), None)


def pending(project_root: str, goal_id: str | None) -> bool:
    """True when the goal has merged work that has not landed in the project tree."""
    if not goal_id or not project_root:
        return False
    found = _merged(str(project_root), goal_id)
    return found is not None and found[1] != found[3]


def land(state: Any, goal_id: str | None) -> dict:
    """Apply the goal's integration branch's changes since its base to the project tree.

    ``{"landed": True, "paths": [...], "reason": ...}`` when it applied (no paths: nothing to
    land); ``{"landed": False, "paths": <the paths that did not apply>, "reason": <git's
    output>, "branch": ..., "head": ..., "base": ...}`` when nothing was applied.
    """
    root = str(getattr(state, "project_root", "") or "")
    if not goal_id or not root:
        return _result(True, [], "the run has no goal")
    found = _merged(root, goal_id)
    if found is None:
        return _result(
            True, [], "the supervisor merged nothing into an integration branch"
        )
    branch, head, base, start = found
    integrate = WorktreeIsolation(goal_id, root).integrate_dir
    where = {"branch": branch, "head": head, "base": start}
    if lane_registry.vouched(integrate) is None:
        paths = lane_git.lines(lane_git.diff_names(root, start, head))
        return _result(False, paths, LOST, lost=True, **where)
    if head == start:
        return _result(True, [], "nothing merged since the last landing", **where)
    paths = lane_git.lines(
        lane_git.sealed(root, "diff", "--name-only", "--no-renames", start, head)
    )
    made = lane_git.diff_binary(root, start, head)
    if made is None or made.returncode != 0:
        return _result(False, paths, f"git diff failed:\n{_text(made)}", **where)
    patch = made.stdout or b""
    if patch.strip():
        checked = lane_git.apply_check(root, patch)
        if checked is None or checked.returncode != 0:
            return _result(
                False, _refused_paths(checked, paths), _text(checked), **where
            )
        done = lane_git.apply(root, patch)
        if done is None or done.returncode != 0:
            return _result(False, paths, _text(done), **where)
    with _lock:
        _landed[os.path.realpath(integrate)] = (head, base)
    lane_registry.landed(str(goal_id))
    logger.info("lane_land: %s landed %d path(s) in %s", goal_id, len(paths), root)
    return _result(True, paths if patch.strip() else [], "applied", **where)


def park(state: Any, goal_id: str | None, landing: dict) -> None:
    """Park the FSM run on a landing that did not apply (``kind`` ``lane_landing``)."""
    branch = landing.get("branch") or f"tower/{str(goal_id or '')[:8]}/integration"
    lane_registry.park(
        str(getattr(state, "run_id", "") or ""),
        {
            "kind": KIND,
            "goal_id": goal_id,
            "branch": branch,
            "paths": list(landing.get("paths") or []),
            "head": landing.get("head"),
            "base": landing.get("base"),
            "lost": bool(landing.get("lost")),
            "reason": clip_to(str(landing.get("reason") or ""), _REASON_LIMIT),
        },
    )


def park_text(state: Any, record: dict) -> str:
    """The human escalation of a run parked because its goal did not land."""
    resume = "POST /runner/resume-parked " + json.dumps({"topic": state.topic})
    paths = "\n".join(f"- `{p}`" for p in record.get("paths") or []) or "- (unknown)"
    base, head = record.get("base") or "<base>", record.get("head") or "<head>"
    if record.get("lost"):
        return (
            f"The goal has merged work that has not been applied to the project tree, so "
            f"the run is parked. {record.get('reason') or ''}\n\nBranch: "
            f"`{record.get('branch')}` (kept)\n\nPaths it changes:\n{paths}\n\nCheck the "
            f"branch, apply it by hand (`git diff --binary {base} {head} | git apply --3way`) "
            f"and resume this run (`{resume}`). A resume skips the work only when it is in "
            f"the tree exactly as on the branch; after a 3-way merge or a later edit it parks "
            f"again, so then abort the run and delete the branch and `refs/tower/.../base` "
            f"(that also drops the work if you did not apply it)."
        )
    return (
        f"The goal's work could not be applied to the project tree, so nothing was applied "
        f"and the run is parked.\n\nBranch: `{record.get('branch')}` (kept, with every merged "
        f"task)\n\nPaths that did not apply (the project tree changed them meanwhile):\n"
        f"{paths}\n\nGit said:\n{record.get('reason') or ''}\n\nEither put those paths back "
        f"and resume this run (`{resume}`), which lands it again; or apply the work by hand "
        f"(`git diff --binary {base} {head} | git apply --3way`) and then abort this run instead "
        f"of resuming it (a resume would try to land the same work again and park again)."
    )
