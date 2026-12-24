"""A goal's lane worktrees and branches are removed when it ends (parallel-lanes, Story 5).

Real `goal-loop` runs in process on a temporary git repo (the recipe of ``test_lane_land``), and
hand-made lanes from the real ``WorktreeIsolation``. ``lane_cleanup.end_goal`` runs after a clean
landing (``fan_out._drain``) and from the release ``goal_claims.claim`` returns, which the goal
executor calls with the run's ``on_done``; ``sweep_lanes`` runs at server start.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_lane_land import (
    C_VALUE,
    D_VALUE,
    TOPIC,
    _conn,
    _four,
    _git,
    _goal,
    _lane,
    _landed_everything,
    _project,
    _quiet,
    _run,
    _set_line,
    _task,
)

__all__ = ["_quiet"]


def _worktrees(root: Path) -> list[str]:
    out = _git(root, "worktree", "list", "--porcelain")
    return [
        os.path.realpath(line.split(" ", 1)[1])
        for line in out.splitlines()
        if line.startswith("worktree ")
    ]


def _branches(root: Path) -> list[str]:
    out = _git(root, "branch", "--list", "tower/*", "--format=%(refname:short)")
    return out.split()


def _refs(root: Path) -> list[str]:
    return _git(root, "for-each-ref", "--format=%(refname)", "refs/tower/").split()


def _goal_dir(root: Path, goal: str) -> Path:
    return root / ".sky-tower" / "lanes" / goal[:8]


def _assert_gone(root: Path, goal: str) -> None:
    assert _worktrees(root) == [os.path.realpath(root)]
    assert _branches(root) == []
    assert _refs(root) == []
    assert not _goal_dir(root, goal).exists()


def _cut(root: Path, goal: str, task: str = "task-one-0001") -> None:
    """An integration worktree and one locked task worktree, as a drain leaves them."""
    from sky_tower_orchestrator.supervisor.worktree_isolation import WorktreeIsolation

    WorktreeIsolation(goal, str(root)).acquire({"id": task}, SimpleNamespace())


def _start_goal(root: Path, goal: str, steps: dict, monkeypatch, on_spawn=None):
    """Run ``goal`` as a `loop` goal through ``start_goal_run``; returns ``(result, topic)``."""
    from sky_tower_orchestrator import fsm_http_client as fhc
    from sky_tower_orchestrator import supervisor
    from sky_tower_orchestrator.db.queries.app_settings import set_setting
    from sky_tower_orchestrator.fsm_ops import next_action
    from sky_tower_orchestrator.fsm_ops_complete import complete_stage
    from sky_tower_orchestrator.supervisor import lane_workspace
    from sky_tower_orchestrator.supervisor.goal_executor import start_goal_run

    set_setting(_conn(), "code_context.backend", "off")
    monkeypatch.setattr(fhc, "next_action", next_action)
    monkeypatch.setattr(fhc, "complete_stage", complete_stage)

    def fake_spawn(state, instructions, adapter, model, run_id, broadcast_fn, **_):
        if not run_id.startswith("sched-"):
            return {"cost_usd": 0.0, "session_id": None}
        task_id = run_id[len("sched-") :].partition("#")[0]
        folder = Path(lane_workspace.folder(run_id, state.project_root))
        out = {"cost_usd": 0.0, "session_id": None, "outcome": "success"}
        step = steps.get(task_id)
        if step is not None:
            out.update(step(folder) or {})
        return out

    monkeypatch.setattr(supervisor, "_run_stage_via_terminal", fake_spawn)
    finished = threading.Event()
    results: dict = {}

    def on_done(run_id, result):
        results.update(result)
        finished.set()

    started = start_goal_run(
        goal,
        executor_override="loop",
        project_root=str(root),
        broadcast_fn=lambda t, p: None,
        on_done=on_done,
    )
    assert started["ok"], started
    assert finished.wait(180), "run did not finish"
    with supervisor._lock:
        topics = [t for t, s in supervisor._registry.items() if s.goal_id == goal]
    return results, topics


@pytest.fixture(autouse=True)
def _clear_registry():
    yield
    from sky_tower_orchestrator import supervisor

    with supervisor._lock:
        supervisor._registry.clear()


def test_a_done_run_leaves_no_worktree_branch_or_folder(tmp_path, monkeypatch):
    root = _project(tmp_path)
    goal = _goal()
    ids, steps = _four(goal)

    state, result, folders = _run(root, goal, steps, monkeypatch)

    assert folders[ids["C"]] == [_lane(root, goal, ids["C"])]
    assert folders[ids["D"]] == [_lane(root, goal, ids["D"])]
    assert state.status == "done", (state.status, state.error_kind, result)
    assert _landed_everything(root)
    _assert_gone(root, goal)


def test_an_aborted_run_is_cleaned_the_same_way(tmp_path, monkeypatch):
    from sky_tower_orchestrator import supervisor
    from sky_tower_orchestrator.supervisor.registry import find_active_run_for_goal

    root = _project(tmp_path)
    goal = _goal()
    c = _task(goal, "C: set the first limit", ["src/shared.py"])
    d = _task(goal, "D: set the last limit", ["src/shared.py"])
    seen: list[list[str]] = []

    def abort(folder):
        topic, _ = find_active_run_for_goal(goal)
        seen.append(_worktrees(root))
        supervisor.abort_run(topic)

    result, _ = _start_goal(root, goal, {c: abort, d: abort}, monkeypatch)

    assert seen and len(seen[0]) > 1, seen
    assert result["status"] == "aborted", result
    _assert_gone(root, goal)


def test_a_failed_tasks_worktree_stays_while_the_run_drains(tmp_path, monkeypatch):
    from sky_tower_orchestrator.db.queries.app_settings import set_setting

    set_setting(_conn(), "goal.task_max_attempts", "1")
    root = _project(tmp_path)
    goal = _goal()
    c = _task(goal, "C: set the first limit", ["src/shared.py"])
    d = _task(goal, "D: set the last limit", ["src/shared.py"])
    seen: dict = {}

    def fail(folder):
        return {"outcome": "failed", "error": "could not"}

    def look(folder):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            row = _conn().execute(
                "SELECT task_status FROM comms_messages WHERE id=?", (c,)
            )
            if row.fetchone()["task_status"] == "failed":
                break
            time.sleep(0.05)
        seen["c"] = Path(_lane(root, goal, c)).is_dir()
        _set_line(folder, 18, D_VALUE)

    _start_goal(root, goal, {c: fail, d: look}, monkeypatch)

    assert seen == {"c": True}
    assert not Path(_lane(root, goal, c)).exists()


def test_a_lane_landing_park_keeps_only_the_integration_branch_and_a_resume_lands(
    tmp_path, monkeypatch
):
    from sky_tower_orchestrator import supervisor
    from sky_tower_orchestrator.supervisor import lane_land

    root = _project(tmp_path)
    goal = _goal()
    c = _task(goal, "C: set the first limit", ["src/shared.py"])
    d = _task(goal, "D: set the last limit", ["src/shared.py"])
    original = (root / "src" / "shared.py").read_text(encoding="utf-8")
    real_land = lane_land.land
    edit = [True]

    def person_edits_first(state, goal_id):
        if edit:
            edit.clear()
            _set_line(root, 2, "'PERSON'")
        return real_land(state, goal_id)

    monkeypatch.setattr(lane_land, "land", person_edits_first)
    steps = {
        c: lambda f: _set_line(f, 2, C_VALUE),
        d: lambda f: _set_line(f, 18, D_VALUE),
    }

    result, topics = _start_goal(root, goal, steps, monkeypatch)

    assert result["error"] == "lane_landing", result
    assert _worktrees(root) == [os.path.realpath(root)]
    assert _branches(root) == [f"tower/{goal[:8]}/integration"]
    assert _refs(root) == [
        f"refs/tower/{goal[:8]}/base"
    ]  # kept with the branch for a resume
    assert not _goal_dir(root, goal).exists()

    # The person puts the path back and resumes: the kept branch lands, then goes.
    (root / "src" / "shared.py").write_text(original, encoding="utf-8")
    finished = threading.Event()
    state = supervisor.resume_parked_run(topics[0], on_done=lambda *_: finished.set())
    assert finished.wait(120), state.status
    assert state.status == "done", (state.status, state.error_kind)
    shared = (root / "src" / "shared.py").read_text(encoding="utf-8")
    assert f"v02 = {C_VALUE}\n" in shared and f"v18 = {D_VALUE}\n" in shared
    _assert_gone(root, goal)


def test_a_resume_after_a_lane_landing_park_runs_new_worktree_tasks_and_lands_them(
    tmp_path, monkeypatch
):
    """Review round 1: the park keeps the base ref with the integration branch.

    Without it the resume's refresh is not vouched, so the next worktree merge parked
    ``lane_merge`` and every later resume parked again.
    """
    from sky_tower_orchestrator import supervisor
    from sky_tower_orchestrator.supervisor import lane_land

    root = _project(tmp_path)
    goal = _goal()
    c = _task(goal, "C: set the first limit", ["src/shared.py"])
    d = _task(goal, "D: set the last limit", ["src/shared.py"])
    original = (root / "src" / "shared.py").read_text(encoding="utf-8")
    real_land = lane_land.land
    edit = [True]

    def person_edits_first(state, goal_id):
        if edit:
            edit.clear()
            _set_line(root, 2, "'PERSON'")
        return real_land(state, goal_id)

    monkeypatch.setattr(lane_land, "land", person_edits_first)
    steps = {
        c: lambda f: _set_line(f, 2, C_VALUE),
        d: lambda f: _set_line(f, 18, D_VALUE),
    }
    result, topics = _start_goal(root, goal, steps, monkeypatch)
    assert result["error"] == "lane_landing", result

    (root / "src" / "shared.py").write_text(original, encoding="utf-8")
    e = _task(goal, "E: set a middle limit", ["src/shared.py"])
    f = _task(goal, "F: set another middle limit", ["src/shared.py"])
    steps[e] = lambda w: _set_line(w, 8, "'E'")
    steps[f] = lambda w: _set_line(w, 12, "'F'")
    finished = threading.Event()
    state = supervisor.resume_parked_run(topics[0], on_done=lambda *_: finished.set())
    assert finished.wait(150), state.status
    assert state.status == "done", (state.status, state.error_kind)
    shared = (root / "src" / "shared.py").read_text(encoding="utf-8")
    for line in (
        f"v02 = {C_VALUE}\n",
        "v08 = 'E'\n",
        "v12 = 'F'\n",
        f"v18 = {D_VALUE}\n",
    ):
        assert line in shared, (line, shared)
    _assert_gone(root, goal)


@pytest.mark.parametrize(
    "result, executor, kept",
    [
        ({"status": "done"}, "loop", []),
        ({"status": "error", "error": "boom"}, "loop", []),
        ({"status": "aborted", "error": "aborted"}, "team", []),
        ({"status": "parked", "error": "lane_landing"}, "loop", ["integration"]),
        (
            {"status": "parked", "error": "lane_merge"},
            "loop",
            ["integration", "task-one"],
        ),
        (
            {"status": "parked", "error": "base_red"},
            "loop",
            ["integration", "task-one"],
        ),
        ({"status": "done"}, "single", ["integration", "task-one"]),
    ],
)
@pytest.mark.parametrize("serialize", ["true", "false"])
def test_the_goal_runs_release_ends_the_goal_by_how_the_run_ended(
    tmp_path, serialize, result, executor, kept
):
    from sky_tower_orchestrator.db.queries.app_settings import set_setting
    from sky_tower_orchestrator.supervisor import goal_claims, lane_registry

    set_setting(_conn(), "serialize_feature_builds", serialize)
    root = _project(tmp_path)
    goal = _goal()
    refusal, release = goal_claims.claim(_conn(), goal, TOPIC, str(root), executor)
    assert refusal is None
    _cut(root, goal)
    integrate = _goal_dir(root, goal) / "integrate"
    lane_registry.vouch(
        str(integrate), _git(integrate, "rev-parse", "HEAD").strip(), "base"
    )

    release()  # without a run's result (a refused dispatch): the lanes are not touched
    assert len(_branches(root)) == 2
    release("run-1", result)

    assert sorted(b.rsplit("/", 1)[1] for b in _branches(root)) == kept
    if "task-one" not in kept:
        assert _worktrees(root) == [os.path.realpath(root)]
        assert not _goal_dir(root, goal).exists()


def test_end_goal_touches_only_this_goals_lanes(tmp_path):
    from sky_tower_orchestrator.supervisor import lane_cleanup

    root = _project(tmp_path)
    goal, other = "aaaaaaaa-goal", "bbbbbbbb-goal"
    _cut(root, goal)
    _cut(root, other)
    person = tmp_path / "person-wt"
    _git(root, "worktree", "add", "-q", "-b", "mine", str(person))
    main_head = _git(root, "rev-parse", "main")
    # A base ref an agent turned into a symref must not take its target with it.
    _git(root, "symbolic-ref", "refs/tower/aaaaaaaa/base", "refs/heads/main")

    lane_cleanup.end_goal(str(root), goal)

    assert not _goal_dir(root, goal).exists()
    assert sorted(_branches(root)) == [
        "tower/bbbbbbbb/integration",
        "tower/bbbbbbbb/task-one",
    ]
    assert _refs(root) == ["refs/tower/bbbbbbbb/base"]
    assert os.path.realpath(person) in _worktrees(root)
    assert len(_worktrees(root)) == 4  # main, the person's, the other goal's two
    assert _git(root, "rev-parse", "main") == main_head


def test_a_branch_left_by_an_earlier_server_is_not_deleted_by_a_later_run(tmp_path):
    from sky_tower_orchestrator.supervisor import lane_cleanup

    root = _project(tmp_path)
    _cut(root, "cccccccc-goal")

    # Nothing here was vouched: this process never merged into that integration branch.
    lane_cleanup.finish_run(str(root), "cccccccc-goal")

    assert _branches(root) == ["tower/cccccccc/integration"]
    assert _worktrees(root) == [os.path.realpath(root)]


def test_sweep_removes_dead_goals_lanes_and_leaves_a_live_runs_alone(tmp_path):
    from sky_tower_orchestrator import eventlog, supervisor
    from sky_tower_orchestrator.supervisor import lane_cleanup
    from sky_tower_orchestrator.supervisor.state import RunnerState

    dead = _project(tmp_path / "one")
    live = _project(tmp_path / "two")
    _cut(dead, "dddddddd-goal")
    _cut(live, "eeeeeeee-goal")
    for root in (dead, live):
        feature = root / "tower" / "features" / TOPIC
        eventlog._write_state_db(feature, TOPIC, {"current": "DRAINING"})
    with supervisor._lock:
        supervisor._registry["live"] = RunnerState(
            topic="live",
            flow="goal-loop",
            project_root=str(live),
            model="m",
            timeout=1,
            run_id="r",
            goal_id="eeeeeeee-goal",
            status="running",
        )
    locked = _git(dead, "worktree", "list", "--porcelain")
    assert "locked" in locked

    lane_cleanup.sweep_lanes()

    assert _worktrees(dead) == [os.path.realpath(dead)]
    assert _branches(dead) == ["tower/dddddddd/integration"]
    assert not _goal_dir(dead, "dddddddd-goal").exists()
    assert len(_worktrees(live)) == 3
    assert len(_branches(live)) == 2


def test_sweep_keeps_every_lane_of_a_run_parked_in_the_db(tmp_path):
    """A parked run (e.g. on a merge conflict) keeps its task branches through a restart: the
    escalation sends the person to them, and a resume continues from them."""
    from sky_tower_orchestrator import eventlog
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.runner_state import write_runner_state
    from sky_tower_orchestrator.supervisor import lane_cleanup

    root = _project(tmp_path / "one")
    _cut(root, "ffffffff-goal")
    feature = root / "tower" / "features" / TOPIC
    eventlog._write_state_db(feature, TOPIC, {"current": "DRAINING"})
    before = (_worktrees(root), _branches(root))
    parked = {
        "status": "parked",
        "goal_id": "ffffffff-goal",
        "error_kind": "lane_merge",
    }
    write_runner_state(get_db(), str(root), TOPIC, parked)

    lane_cleanup.sweep_lanes()

    assert (_worktrees(root), _branches(root)) == before
    assert _goal_dir(root, "ffffffff-goal").exists()


def test_the_persisted_runner_state_names_its_goal():
    """The sweep reads a parked run's goal from runner_state, so the row must carry it."""
    from sky_tower_orchestrator.supervisor.state import RunnerState

    state = RunnerState(
        topic="t",
        flow="goal-loop",
        project_root="/p",
        model="m",
        timeout=1,
        run_id="r",
        goal_id="ffffffff-goal",
        status="parked",
    )
    assert state.public_dict()["goal_id"] == "ffffffff-goal"


def _persons_record(root: Path, tmp_path: Path) -> str:
    """The person's own worktree whose folder is missing (unmounted, say); its record."""
    mine = tmp_path / "mine"
    _git(root, "worktree", "add", "-q", "-b", "mine", str(mine))
    os.rename(mine, tmp_path / "mine-unmounted")
    return os.path.realpath(mine)


def test_ending_a_goal_keeps_the_persons_record_of_a_missing_worktree(tmp_path: Path):
    from sky_tower_orchestrator.supervisor.lane_cleanup import end_goal

    root = _project(tmp_path)
    goal = "goal-prune-0001"
    _cut(root, goal)
    mine = _persons_record(root, tmp_path)

    end_goal(str(root), goal)

    assert _worktrees(root) == [os.path.realpath(root), mine]
    assert _branches(root) == []


def test_cutting_over_missing_lane_folders_keeps_the_persons_record(tmp_path: Path):
    import shutil

    from sky_tower_orchestrator.supervisor.worktree_isolation import WorktreeIsolation

    root = _project(tmp_path)
    goal = "goal-prune-0002"
    _cut(root, goal)
    mine = _persons_record(root, tmp_path)
    shutil.rmtree(_goal_dir(root, goal))

    _cut(root, goal)

    assert mine in _worktrees(root)
    assert WorktreeIsolation(goal, str(root))._is_worktree(
        WorktreeIsolation(goal, str(root)).path_of("task-one-0001")
    )
