"""Merges and proofs are sealed end to end (parallel-lanes, cleanup 22).

The integration refresh merge and `verify.build`'s checkout run nothing an agent planted and
follow no link out of the checkout; noise in the integration folder does not stop a merge; the
drain's isolation is used through its public methods; and a restart or a finished goal leaves
no silent record behind.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from task_proof_support import set_app_setting
from test_lane_merge import (
    RUN,
    _attempt,
    _files,
    _git,
    _integration,
    _repo,
    _state,
    _unit,
    _writes,
    goal,  # noqa: F401  (fixture)
)

from sky_tower_orchestrator.supervisor import lane_registry


@pytest.fixture(autouse=True)
def _quiet(_isolate_db):
    set_app_setting("code_context.backend", "off")
    yield
    lane_registry.take_park(RUN)


def _first_merge(wt, state, goal_id):
    done = _attempt(
        wt,
        state,
        goal_id,
        "aaaa1111-one",
        _writes("src/one.py", "one = 1\n"),
        ["src/one.py"],
    )
    assert done == {"outcome": "success"}


def _second(wt, state, goal_id, path="src/two.py"):
    return _attempt(
        wt, state, goal_id, "bbbb2222-two", _writes(path, "two = 2\n"), [path]
    )


# ── the refresh merge is sealed ──────────────────────────────────────────────


def test_the_refresh_merge_runs_no_merge_driver_an_agent_configured(tmp_path, goal):
    root, wt, state = _unit(tmp_path, goal)
    shared = root / "src" / "shared.py"
    shared.write_text("".join(f"v{n} = {n}\n" for n in range(20)), encoding="utf-8")
    _git(root, "commit", "-q", "-am", "lines")
    text = shared.read_text(encoding="utf-8")
    one = _attempt(
        wt,
        state,
        goal,
        "aaaa1111-one",
        _writes("src/shared.py", text.replace("v1 = 1\n", "v1 = 'one'\n")),
        ["src/shared.py"],
    )
    assert one == {"outcome": "success"}
    marker = tmp_path / "driver-ran"
    _git(root, "config", "merge.evil.driver", f"touch {marker}; exit 0")
    (root / ".git" / "info").mkdir(exist_ok=True)
    (root / ".git" / "info" / "attributes").write_text(
        "*.py merge=evil\n", encoding="utf-8"
    )
    # The project tree moved on the same file: the next acquire merges it in.
    shared.write_text(text.replace("v18 = 18\n", "v18 = 'you'\n"), encoding="utf-8")

    assert _second(wt, state, goal) == {"outcome": "success"}

    assert not marker.exists()
    merged = _git(root, "show", f"{_integration(goal)}:src/shared.py")
    assert "v1 = 'one'" in merged and "v18 = 'you'" in merged


# ── noise in the integration folder ──────────────────────────────────────────


@pytest.mark.parametrize("noise", ["file", "folder", "parent"])
def test_untracked_noise_in_the_integration_folder_does_not_stop_a_merge(
    tmp_path, goal, noise
):
    root, wt, state = _unit(tmp_path, goal)
    _first_merge(wt, state, goal)
    integrate = Path(wt.integrate_dir)
    path = "pkg/two.py"
    planted = {
        "file": integrate / path,
        "folder": integrate / path / "junk.txt",
        "parent": integrate / "pkg",
    }[noise]
    planted.parent.mkdir(parents=True, exist_ok=True)
    planted.write_text("noise\n", encoding="utf-8")

    assert _second(wt, state, goal, path) == {"outcome": "success"}

    assert path in _files(root, _integration(goal))
    assert (integrate / path).read_text(encoding="utf-8") == "two = 2\n"
    kept = [p for p in integrate.parent.glob("integrate.stale-*/**/*") if p.is_file()]
    assert [p.read_text(encoding="utf-8") for p in kept] == ["noise\n"]


def test_untracked_noise_does_not_stop_the_refresh(tmp_path, goal):
    root, wt, state = _unit(tmp_path, goal)
    _first_merge(wt, state, goal)
    (Path(wt.integrate_dir) / "src" / "later.py").write_text("noise\n")
    (root / "src" / "later.py").write_text("later = 1\n", encoding="utf-8")

    assert _second(wt, state, goal) == {"outcome": "success"}
    assert _git(root, "show", f"{_integration(goal)}:src/later.py") == "later = 1\n"


def test_a_tracked_file_rewritten_unchanged_does_not_stop_the_refresh(tmp_path, goal):
    """Review round 1: a setup or generator that re-writes a committed file with the same bytes
    (new mtime) is not a conflict: the sealed switch refreshes the index first, as merge did.
    """
    root, wt, state = _unit(tmp_path, goal)
    _first_merge(wt, state, goal)
    shared = Path(wt.integrate_dir) / "src" / "shared.py"
    shared.write_bytes(shared.read_bytes())
    later = shared.stat().st_mtime + 5
    os.utime(shared, (later, later))
    project = root / "src" / "shared.py"
    project.write_text(project.read_text(encoding="utf-8") + "# project edit\n")

    assert _second(wt, state, goal) == {"outcome": "success"}
    assert "# project edit" in _git(root, "show", f"{_integration(goal)}:src/shared.py")


# ── verify.build's checkout ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    "target, outside",
    [("/etc/hostname", True), ("../../escape", True), ("shared.py", False)],
)
def test_verify_build_refuses_a_link_that_points_outside_its_checkout(
    tmp_path, target, outside
):
    from sky_tower_orchestrator.supervisor import lane_build

    root = _repo(tmp_path)
    os.symlink(target, root / "src" / "link.py")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "link")
    set_app_setting("verify.build", "true")

    why = lane_build.build(str(root), _git(root, "rev-parse", "HEAD^{tree}").strip())

    if outside:
        assert why and "src/link.py" in why and "outside" in why
    else:
        assert why is None


# ── public methods only ──────────────────────────────────────────────────────


class _Public:
    """Offers only the public names of the object it wraps."""

    def __init__(self, inner, *names):
        self._hidden = inner
        self._names = names

    def __getattr__(self, name):
        if name.startswith("_") or name not in self._names:
            raise AttributeError(name)
        return getattr(self._hidden, name)


def test_the_guarded_drain_uses_only_public_isolation_methods(tmp_path, goal):
    from sky_tower_orchestrator.supervisor import lane_merge

    root, wt, state = _unit(tmp_path, goal)
    worktree = _Public(
        wt,
        "lock",
        "integrate_dir",
        "integration_branch",
        "base_ref",
        "path_of",
        "cuts_on_acquire",
        "has_worktree",
    )
    mixed = SimpleNamespace(goal_id=goal, worktree=worktree, acquire=wt.acquire)

    guarded = lane_merge.guard(mixed)
    assert guarded is not mixed
    guarded.acquire({"id": "cccc3333-pub"}, state)

    assert lane_registry.vouched(wt.integrate_dir) is not None


def test_mixed_isolation_names_its_goal_and_worktrees():
    from sky_tower_orchestrator.supervisor.mixed_isolation import MixedIsolation

    mixed = MixedIsolation("feature", "scope", "goal-1")
    assert mixed.goal_id == "goal-1" and mixed.worktree is None


# ── a shared task writing during a cutting acquire ───────────────────────────


def test_a_shared_write_during_a_cutting_acquire_does_not_park(tmp_path, goal):
    from sky_tower_orchestrator.supervisor import lane_merge

    root, wt, state = _unit(tmp_path, goal)
    _first_merge(wt, state, goal)
    (root / "src" / "before.py").write_text("b = 1\n", encoding="utf-8")
    original = wt.acquire

    def racing(task, st):
        ws = original(task, st)
        (root / "src" / "during.py").write_text("d = 1\n", encoding="utf-8")
        return ws

    wt.acquire = racing
    try:
        lane_merge.guard(wt).acquire({"id": "eeee5555-new"}, state)
    finally:
        del wt.acquire

    assert _second(wt, state, goal) == {"outcome": "success"}
    assert lane_registry.take_park(RUN) is None


# ── a restart, and a goal that ended ─────────────────────────────────────────


def _restarted(monkeypatch):
    from sky_tower_orchestrator.supervisor import lane_land

    monkeypatch.setattr(lane_registry, "_vouched", {})
    monkeypatch.setattr(lane_land, "_landed", {})


def test_a_restart_parks_unlanded_work_with_a_clear_reason(tmp_path, goal, monkeypatch):
    from sky_tower_orchestrator.supervisor import lane_land

    root, wt, state = _unit(tmp_path, goal)
    _first_merge(wt, state, goal)
    _restarted(monkeypatch)

    assert lane_land.pending(str(root), goal)
    landing = lane_land.land(state, goal)

    assert not landing["landed"] and landing["paths"] == ["src/one.py"]
    assert "restart" in landing["reason"]
    assert not (root / "src" / "one.py").exists()
    lane_land.park(state, goal, landing)
    record = lane_registry.take_park(RUN)
    text = lane_land.park_text(state, record)
    assert "git apply --3way" in text and "resume-parked" in text
    assert "abort this run" not in text

    # Applied by hand: the next landing sees it in the tree and goes on.
    (root / "src" / "one.py").write_text("one = 1\n", encoding="utf-8")
    assert not lane_land.pending(str(root), goal)
    assert lane_land.land(state, goal)["landed"]


def test_the_landed_record_is_dropped_when_the_goal_ends(tmp_path, goal):
    from sky_tower_orchestrator.supervisor import lane_cleanup, lane_land

    root, wt, state = _unit(tmp_path, goal)
    _first_merge(wt, state, goal)
    assert lane_land.land(state, goal)["landed"]
    key = os.path.realpath(wt.integrate_dir)
    assert key in lane_land._landed

    lane_cleanup.finish_run(str(root), goal)

    assert key not in lane_land._landed
