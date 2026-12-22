"""A task spawns in its workspace's folder, with the main project root beside it (parallel-lanes).

`scheduler._worker` binds the task's run id to the `TaskWorkspace` its isolation returned
(`lane_workspace.bind`), and `terminal._run_stage_via_terminal` reads it: the `TERMINAL_SPAWN`
payload's `cwd` is the workspace's folder, `project_root` is always the state's, and a prompt for a
folder other than the project root ends with a `## Your working folder` section.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sky_tower_orchestrator.supervisor import lane_workspace
from sky_tower_orchestrator.supervisor.isolation import LaneIsolation, TaskWorkspace
from sky_tower_orchestrator.supervisor.registry import get_run
from sky_tower_orchestrator.supervisor.scheduler import scheduler_loop
from sky_tower_orchestrator.supervisor.state import RunnerState


@pytest.fixture(autouse=True)
def _no_async_embed(monkeypatch):
    import sky_tower_orchestrator.runner.embeddings as _emb_mod

    monkeypatch.setattr(_emb_mod, "embed_async", lambda *a, **k: None)
    # No model download in a test: a prompt's semantic context degrades as with no model.
    monkeypatch.setattr(_emb_mod, "embed", lambda *a, **k: None)


def _state(root: Path) -> RunnerState:
    storage = root / "tower" / "features" / "feat-ws"
    storage.mkdir(parents=True, exist_ok=True)
    state = RunnerState(
        topic="feat-ws",
        flow="goal-loop",
        project_root=str(root),
        model="claude-sonnet-4-6",
        timeout=60,
        run_id="parent-ws",
        current_state="DRAINING",
    )
    state.storage_path = str(storage)
    return state


def _task(scope: str) -> str:
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.comms import post_message

    conn = get_db()
    mid = post_message(
        conn,
        board="feature",
        scope=scope,
        from_agent="planner",
        type="task",
        text="write the thing",
        files=["src/thing.py"],
    )
    conn.execute("UPDATE comms_messages SET task_status='pending' WHERE id=?", (mid,))
    conn.commit()
    return mid


class _ElsewhereIsolation(LaneIsolation):
    """LaneIsolation whose workspace is another folder (a stand-in for a worktree)."""

    def __init__(self, folder: str) -> None:
        super().__init__()
        self._folder = folder

    def acquire(self, task: dict, state) -> TaskWorkspace:
        return TaskWorkspace(cwd=self._folder, env={}, lease_id=task["id"])


def _drain(state: RunnerState, isolation) -> list[dict]:
    """Drain one task through the real terminal spawn; return the TERMINAL_SPAWN payloads."""
    payloads: list[dict] = []

    def broadcast(_topic, payload):
        if payload.get("type") != "TERMINAL_SPAWN":
            return
        payloads.append(payload)
        run = get_run(payload["run_id"])
        assert run is not None
        run.mark_started()
        run.mark_pty_result({"result": {}, "exit_code": 0})

    scheduler_loop(
        state, "feature", "feat-ws", isolation=isolation, broadcast_fn=broadcast
    )
    return payloads


def test_a_task_in_another_folder_spawns_there_with_the_project_root_beside_it(
    tmp_path: Path,
):
    root = tmp_path / "project"
    other = tmp_path / "lanes" / "t1"
    other.mkdir(parents=True)
    _task("feat-ws")

    payloads = _drain(_state(root), _ElsewhereIsolation(str(other)))

    assert len(payloads) == 1
    payload = payloads[0]
    assert payload["cwd"] == str(other)
    assert payload["project_root"] == str(root)
    prompt = payload["prompt"]
    section = prompt[prompt.rindex("## Your working folder") :]
    assert str(other) in section
    assert str(root) in section
    assert lane_workspace.folder(payload["run_id"], str(root)) == str(root)


def test_a_shared_tree_task_spawns_in_the_project_root_with_no_folder_note(
    tmp_path: Path,
):
    root = tmp_path / "project"
    _task("feat-ws")

    payloads = _drain(_state(root), LaneIsolation())

    assert len(payloads) == 1
    assert payloads[0]["cwd"] == str(root)
    assert payloads[0]["project_root"] == str(root)
    assert "## Your working folder" not in payloads[0]["prompt"]


def _bound_during(tmp_path: Path, raise_in_spawn: bool) -> tuple[list, str]:
    root = tmp_path / "project"
    root.mkdir()
    other = str(tmp_path / "elsewhere")
    _task("feat-ws")
    seen: list = []
    run_ids: list = []

    def spawn(state, instructions, adapter, model, run_id, broadcast_fn):
        run_ids.append(run_id)
        seen.append(lane_workspace.folder(run_id, str(root)))
        if raise_in_spawn:
            raise RuntimeError("spawn broke")
        return {"ok": True}

    scheduler_loop(
        _state(root),
        "feature",
        "feat-ws",
        isolation=_ElsewhereIsolation(other),
        spawn_fn=spawn,
    )
    assert seen and seen[0] == other
    return run_ids, str(root)


@pytest.mark.parametrize("raise_in_spawn", [False, True])
def test_the_binding_is_gone_after_the_spawn(tmp_path: Path, raise_in_spawn: bool):
    run_ids, root = _bound_during(tmp_path, raise_in_spawn)

    for run_id in run_ids:
        assert lane_workspace.folder(run_id, root) == root


def test_place_leaves_a_project_root_spawn_alone(tmp_path: Path):
    state = _state(tmp_path)
    assert lane_workspace.place(state, "r-none", "do it") == (str(tmp_path), "do it")


def test_place_names_a_bound_folder(tmp_path: Path):
    state = _state(tmp_path / "p")
    ws = TaskWorkspace(cwd=str(tmp_path / "w"), env={}, lease_id="t")
    lane_workspace.bind("r-bound", ws)
    try:
        folder, text = lane_workspace.place(state, "r-bound", "do it")
    finally:
        lane_workspace.unbind("r-bound")
    assert folder == str(tmp_path / "w")
    assert text.startswith("do it")
    assert "## Your working folder" in text
    assert lane_workspace.folder("r-bound", "/x") == "/x"
