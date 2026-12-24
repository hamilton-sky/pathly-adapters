"""A parallel state whose tasks are all parked or blocked has nothing ready: it drains, and
starts no builder over them (parallel-lanes, fan_out_frontier.nothing_to_drain)."""

from __future__ import annotations

import pytest

from sky_tower_orchestrator.supervisor import fan_out
from sky_tower_orchestrator.supervisor.task_wait_outcome import take_run_waits

SCOPE = "feat-blocked"


class _State:
    project_root = "/repo"
    db_path = ""
    fsm_port = 8765
    current_adapter = "claude"
    model = "m"
    goal_id = ""
    run_id = "run-blocked"
    topic = SCOPE
    _abort_flag = False


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    import sky_tower_orchestrator.runner.embeddings as emb

    monkeypatch.setattr(emb, "embed_async", lambda *a, **k: None)
    monkeypatch.setattr(emb, "embed", lambda *a, **k: None)


@pytest.fixture
def spawns(monkeypatch):
    import sky_tower_orchestrator.supervisor as _sup

    seen: list = []
    monkeypatch.setattr(
        _sup,
        "_run_stage_via_terminal",
        lambda *a, **k: seen.append(a) or {"outcome": "success", "cost_usd": 0.0},
    )
    return seen


def _task(status: str, reason: str = "", depends: str = "[]") -> str:
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.comms import post_message

    conn = get_db()
    mid = post_message(
        conn, board="feature", scope=SCOPE, from_agent="p", type="task", text="t"
    )
    conn.execute(
        "UPDATE comms_messages SET task_status=?, fail_reason=?, depends_on=? WHERE id=?",
        (status, reason or None, depends, mid),
    )
    conn.commit()
    return mid


def _run(state) -> dict:
    return fan_out.run_stage(
        state,
        {"states": ["BUILDING", "DONE"], "parallel_states": {"BUILDING": {}}},
        "BUILDING",
        "x",
        "claude",
        "m",
        state.run_id,
        None,
    )


def test_a_task_waiting_on_a_question_starts_no_builder(spawns):
    parked = _task("blocked", "waiting_for_answer:q1")
    state = _State()

    result = _run(state)

    assert spawns == []
    assert result["result"]["waiting"] == [parked]
    assert result["error"].startswith("waiting_for_answer")
    assert take_run_waits(state) == [parked]


def test_a_blocked_task_starts_no_builder(spawns):
    _task("blocked", "upstream task failed")

    result = _run(_State())

    assert spawns == []
    assert result["result"]["fan_out"] is True


def test_a_task_held_behind_a_failed_dependency_starts_no_builder(spawns):
    failed = _task("failed")
    _task("pending", depends='["%s"]' % failed)

    result = _run(_State())

    assert spawns == []
    assert result["result"]["deadlocked"]


@pytest.mark.parametrize("flow, built", [("goal-loop", 0), ("team-build", 1)])
def test_an_empty_frontier_spawns_one_agent_except_in_goal_loop(spawns, flow, built):
    """``goal-loop``'s DRAINING has no agent of its own; team-build's BUILDING does."""
    state = _State()
    state.flow = flow

    _run(state)

    assert len(spawns) == built
