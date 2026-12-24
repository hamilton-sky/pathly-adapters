"""A run that ends or is aborted leaves nothing running or behind (parallel-lanes cleanup 20).

A resumed parked run that ends ``error``/``aborted`` removes its goal's lanes; a worker that
passed ``abort_check`` just before the abort never spawns; a worktree task that returns after
the abort is neither proven nor merged; no task is claimed after the abort; and the run's
``lane_registry.workers`` entry is dropped when it ends.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from sky_tower_orchestrator.supervisor import lane_registry
from sky_tower_orchestrator.supervisor.isolation import LaneIsolation, TaskWorkspace
from sky_tower_orchestrator.supervisor.registry import get_run
from sky_tower_orchestrator.supervisor.scheduler import scheduler_loop
from sky_tower_orchestrator.supervisor.state import RunnerState

GOAL = "goal-cleanup-20"


@pytest.fixture(autouse=True)
def _no_async_embed(monkeypatch):
    import sky_tower_orchestrator.runner.embeddings as emb

    monkeypatch.setattr(emb, "embed_async", lambda *a, **k: None)
    monkeypatch.setattr(emb, "embed", lambda *a, **k: None)


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def _repo(root: Path) -> Path:
    root.mkdir(parents=True)
    _git(root, "init", "-q")
    (root / "a.txt").write_text("a\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    return root


def _state(root: Path, topic: str = "feat-end") -> RunnerState:
    storage = root / "tower" / "features" / topic
    storage.mkdir(parents=True, exist_ok=True)
    state = RunnerState(
        topic=topic,
        flow="goal-loop",
        project_root=str(root),
        model="claude-sonnet-4-6",
        timeout=60,
        run_id=f"parent-{topic}",
        current_state="DRAINING",
    )
    state.storage_path = str(storage)
    return state


def _task(scope: str, text: str = "write the thing") -> str:
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.comms import post_message

    conn = get_db()
    mid = post_message(
        conn,
        board="feature",
        scope=scope,
        from_agent="planner",
        type="task",
        text=text,
        files=["src/thing.py"],
    )
    conn.execute("UPDATE comms_messages SET task_status='pending' WHERE id=?", (mid,))
    conn.commit()
    return mid


def _status(task_id: str) -> str:
    from sky_tower_orchestrator.db.connection import get_db

    row = (
        get_db()
        .execute("SELECT task_status FROM comms_messages WHERE id=?", (task_id,))
        .fetchone()
    )
    return row["task_status"]


def _broadcaster(payloads: list):
    def broadcast(_topic, payload):
        if payload.get("type") != "TERMINAL_SPAWN":
            return
        payloads.append(payload)
        run = get_run(payload["run_id"])
        assert run is not None
        run.mark_started()
        run.mark_pty_result({"result": {}, "exit_code": 0})

    return broadcast


# ── resume ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("ending", ["error", "aborted"])
def test_a_resumed_run_that_ends_badly_removes_its_lanes(
    tmp_path: Path, monkeypatch, ending
):
    from sky_tower_orchestrator.supervisor import orchestrator
    from sky_tower_orchestrator.supervisor.api import resume_parked_run
    from sky_tower_orchestrator.supervisor.registry import _lock, _registry
    from sky_tower_orchestrator.supervisor.worktree_isolation import WorktreeIsolation

    root = _repo(tmp_path / "project")
    isolation = WorktreeIsolation(GOAL, str(root))
    ws = isolation.acquire({"id": "task-one-0001"}, SimpleNamespace())
    topic = f"resume-ends-{ending}"
    prior = _state(root, topic)
    prior.status, prior.goal_id = "parked", GOAL
    with _lock:
        _registry[topic] = prior

    def fake_loop(state, broadcast_fn):
        lane_registry.set_max_workers(state.run_id, 3)
        state.status = ending

    monkeypatch.setattr(orchestrator, "_loop", fake_loop)
    try:
        state = resume_parked_run(topic)
        _join(topic)

        assert not Path(ws.cwd).exists()
        assert _git(root, "branch", "--list", "tower/*/task-one*") == ""
        assert state.run_id not in lane_registry.workers
    finally:
        with _lock:
            _registry.pop(topic, None)


def _join(topic: str) -> None:
    import threading

    for thread in threading.enumerate():
        if thread.name == f"supervisor-{topic}":
            thread.join(20)
            assert not thread.is_alive()


def test_the_workers_entry_of_a_finished_run_is_dropped(tmp_path: Path, monkeypatch):
    from sky_tower_orchestrator.supervisor import orchestrator
    from sky_tower_orchestrator.supervisor.api import start_run
    from sky_tower_orchestrator.supervisor.registry import _lock, _registry

    topic = "workers-dropped"

    def fake_loop(state, broadcast_fn):
        lane_registry.set_max_workers(state.run_id, 2)
        state.status = "done"

    monkeypatch.setattr(orchestrator, "_loop", fake_loop)
    try:
        state = start_run(topic, "goal-loop", str(tmp_path), smoke_base=False)
        _join(topic)

        assert state.run_id not in lane_registry.workers
    finally:
        with _lock:
            _registry.pop(topic, None)


# ── abort ───────────────────────────────────────────────────────────────────


def test_a_worker_that_passed_abort_check_never_spawns_an_aborted_run(tmp_path: Path):
    from sky_tower_orchestrator.supervisor.terminal import _run_stage_via_terminal

    state = _state(tmp_path / "project", "feat-gate")
    task = _task("feat-gate")
    payloads: list = []

    def late_abort(*args):
        state._abort_flag = True  # after the worker's own abort_check
        return _run_stage_via_terminal(*args)

    scheduler_loop(
        state,
        "feature",
        "feat-gate",
        isolation=LaneIsolation(),
        broadcast_fn=_broadcaster(payloads),
        spawn_fn=late_abort,
        abort_check=lambda: state._abort_flag,
    )

    assert payloads == []
    assert _status(task) != "done"


def test_no_task_is_claimed_or_given_a_workspace_after_the_abort(tmp_path: Path):
    state = _state(tmp_path / "project", "feat-claim")
    first = _task("feat-claim", "first")
    second = _task("feat-claim", "second")
    acquired: list[str] = []

    class Aborting(LaneIsolation):
        def acquire(self, task: dict, state):
            acquired.append(task["id"])
            state._abort_flag = True
            return super().acquire(task, state)

        def assign_lanes(self, ready, running):
            return {t["id"]: t["id"] for t in ready}

        def max_concurrency(self, ready_lanes):
            return 4

    scheduler_loop(
        state,
        "feature",
        "feat-claim",
        isolation=Aborting(),
        spawn_fn=lambda *a: {},
        abort_check=lambda: state._abort_flag,
    )

    assert len(acquired) == 1
    other = second if acquired == [first] else first
    assert _status(other) == "pending"


class _Elsewhere(LaneIsolation):
    def __init__(self, folder: str) -> None:
        super().__init__()
        self._folder = folder

    def acquire(self, task: dict, state) -> TaskWorkspace:
        return TaskWorkspace(cwd=self._folder, env={}, lease_id=task["id"])


def test_a_worktree_task_that_returns_after_the_abort_is_not_done(tmp_path: Path):
    from sky_tower_orchestrator.supervisor.drain import drain_frontier

    root = _repo(tmp_path / "project")
    other = tmp_path / "lanes" / "t"
    other.mkdir(parents=True)
    state = _state(root, "feat-late")
    task = _task("feat-late")

    def aborted_agent(*args):
        state._abort_flag = True
        return {"result": "done"}

    drained, _tracker = drain_frontier(
        state,
        "feature",
        "feat-late",
        isolation=_Elsewhere(str(other)),
        spawn_fn=aborted_agent,
        abort_check=lambda: state._abort_flag,
    )

    assert drained["completed"] == []
    assert _status(task) != "done"


def test_a_worktree_task_is_not_merged_once_the_run_is_aborted(tmp_path: Path):
    from sky_tower_orchestrator.supervisor import lane_merge

    state = _state(tmp_path / "project", "feat-merge")
    key = "sched-late-merge#0"
    lane_registry.add(
        key,
        {
            "place": lane_registry.WORKTREE,
            "goal_id": GOAL,
            "task_id": "late-merge0",
            "path": str(tmp_path / "nowhere"),
            "project_root": str(tmp_path / "project"),
            "files": [],
        },
    )

    def proven_then_aborted(*args):
        state._abort_flag = True  # the abort lands during the proof
        return {"result": "ok"}

    try:
        outcome = lane_merge.wrap(proven_then_aborted)(
            state, "", "claude", "m", key, None
        )
    finally:
        lane_registry.remove(key)

    assert outcome.get("outcome") == "failed"
    assert "run was aborted" in outcome["error"]
    assert lane_registry.merge_history(GOAL) == []


def test_an_aborted_run_whose_spawn_was_refused_ends_aborted(
    tmp_path: Path, monkeypatch
):
    from sky_tower_orchestrator.supervisor import orchestrator
    from sky_tower_orchestrator.supervisor.api import start_run
    from sky_tower_orchestrator.supervisor.registry import _lock, _registry

    topic = "refused-ends-aborted"
    seen: list = []

    def fake_loop(state, broadcast_fn):
        state._abort_flag = True
        state.status, state.error_kind = "error", "spawn_failed"

    monkeypatch.setattr(orchestrator, "_loop", fake_loop)
    try:
        state = start_run(
            topic,
            "goal-loop",
            str(tmp_path),
            smoke_base=False,
            on_done=lambda _run_id, result: seen.append(result),
        )
        _join(topic)

        assert state.status == "aborted"
        assert seen[0]["status"] == "aborted"
    finally:
        with _lock:
            _registry.pop(topic, None)


def test_an_abort_before_the_first_claim_deadlocks_nothing(tmp_path: Path):
    """Review round 1: an abort that lands between the loop's top check and the first claim
    ends the loop as aborted; it never runs deadlock detection, which would block the
    goal's pending tasks."""
    state = _state(tmp_path / "project", "feat-early")
    first = _task("feat-early", "first")
    second = _task("feat-early", "second")
    calls = {"n": 0}

    def abort_check() -> bool:
        calls["n"] += 1
        if calls["n"] > 1:  # false at the top of the loop, true at the first claim
            state._abort_flag = True
        return state._abort_flag

    result = scheduler_loop(
        state,
        "feature",
        "feat-early",
        isolation=LaneIsolation(),
        spawn_fn=lambda *a: {},
        abort_check=abort_check,
    )

    assert not result.get("deadlocked"), result
    assert {_status(first), _status(second)} == {"pending"}


def test_a_spawn_refused_by_the_abort_settles_its_row_as_error(tmp_path: Path):
    """Review round 1: the refused spawn's run_history row is not left reading done."""
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.run_history import upsert_run
    from sky_tower_orchestrator.supervisor import abort_gate

    state = _state(tmp_path / "project", "feat-row")
    state._abort_flag = True
    run_id = "sched-row#1"
    upsert_run(get_db(), state.project_root, "feat-row", run_id, "running")

    with pytest.raises(RuntimeError):
        abort_gate.claim_tab(state, run_id, "tab-row", ("feature", "feat-row"))

    row = (
        get_db()
        .execute("SELECT status FROM run_history WHERE run_id=?", (run_id,))
        .fetchone()
    )
    assert row is not None and row[0] == "error", row and tuple(row)
