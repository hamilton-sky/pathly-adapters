"""Tests for supervisor/isolation.py — LaneIsolation workspace seam."""

from __future__ import annotations

import pytest

from sky_tower_orchestrator.supervisor.isolation import (
    LaneIsolation,
    TaskWorkspace,
    WorktreeIsolation,
)


class _FakeState:
    """Minimal stand-in for RunnerState with the fields isolation.py reads."""

    def __init__(
        self,
        project_root: str = "/repo",
        db_path: str = "/db/tower.db",
        fsm_port: int = 8765,
    ):
        self.project_root = project_root
        self.db_path = db_path
        self.fsm_port = fsm_port


class TestTaskWorkspace:
    def test_frozen(self):
        ws = TaskWorkspace(cwd="/repo")
        with pytest.raises((AttributeError, TypeError)):
            ws.cwd = "/other"  # type: ignore[misc]

    def test_defaults(self):
        ws = TaskWorkspace(cwd="/repo")
        assert ws.env == {}
        assert ws.lease_id == ""


class TestLaneIsolation:
    def test_acquire_builds_correct_workspace(self):
        iso = LaneIsolation()
        state = _FakeState(
            project_root="/my/repo",
            db_path="/home/user/.sky-tower/tower.db",
            fsm_port=8765,
        )
        task = {"id": "task-abc-123", "lane": "backend"}

        ws = iso.acquire(task, state)

        assert isinstance(ws, TaskWorkspace)
        assert ws.cwd == "/my/repo"
        assert ws.env["SKY_TOWER_DB_PATH"] == "/home/user/.sky-tower/tower.db"
        assert ws.env["SKY_TOWER_FSM_HTTP_PORT"] == "8765"
        assert ws.lease_id == "task-abc-123"

    def test_acquire_port_is_stringified(self):
        iso = LaneIsolation()
        state = _FakeState(fsm_port=9999)
        ws = iso.acquire({"id": "t1"}, state)
        assert ws.env["SKY_TOWER_FSM_HTTP_PORT"] == "9999"

    def test_release_is_noop(self):
        iso = LaneIsolation()
        ws = TaskWorkspace(cwd="/repo", lease_id="t1")
        # Must not raise for either outcome.
        iso.release(ws, success=True)
        iso.release(ws, success=False)

    def test_max_concurrency_returns_lane_count(self):
        iso = LaneIsolation()
        assert iso.max_concurrency({"a", "b"}) == 2
        assert iso.max_concurrency({"backend", "frontend", "tests"}) == 3

    def test_max_concurrency_minimum_one(self):
        iso = LaneIsolation()
        assert iso.max_concurrency(set()) == 1

    def test_max_concurrency_single_lane(self):
        iso = LaneIsolation()
        assert iso.max_concurrency({"backend"}) == 1


class TestWorktreeIsolation:
    def test_acquire_raises_not_implemented(self, tmp_path):
        """No stub any more: outside a git repo with a commit, acquire says why it cannot."""
        from sky_tower_orchestrator.supervisor.worktree_isolation import (
            WorktreeUnavailable,
        )

        iso = WorktreeIsolation("goal-1", str(tmp_path))
        with pytest.raises(WorktreeUnavailable):
            iso.acquire({"id": "t1"}, _FakeState(project_root=str(tmp_path)))

    def test_release_raises_not_implemented(self, tmp_path):
        """Releasing a workspace that is not a lane worktree is a quiet no-op."""
        iso = WorktreeIsolation("goal-1", str(tmp_path))
        ws = TaskWorkspace(cwd=str(tmp_path / "wt" / "t1"))
        assert iso.release(ws, success=True) is None
        assert iso.release(ws, success=False) is None

    def test_max_concurrency_raises_not_implemented(self, tmp_path):
        """The pool size: 4 by default, else the configured max_workers."""
        assert WorktreeIsolation("goal-1", str(tmp_path)).max_concurrency({"a"}) == 4
        iso = WorktreeIsolation("goal-1", str(tmp_path), max_workers=3)
        assert iso.max_concurrency({"a", "b"}) == 3
