"""`isolation: mixed` — the shared tree or an own worktree per task (parallel-lanes, Story 2).

A real temporary git repo, the real `fan_out.run_stage` -> `scheduler_loop` -> terminal spawn,
and a spawn host stand-in (the `broadcast_fn`) that holds each task for a while before it reports
the result, so tasks that run at once are seen at once. A task whose `files` are disjoint from
every other ready or running task spawns in the project root; one that overlaps, declares no
`files`, says `Isolation: worktree`, or depends on a worktree task spawns in
`<root>/.sky-tower/lanes/<goal>/<task>`.
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
from pathlib import Path

import pytest

from sky_tower_orchestrator.supervisor import fan_out, lane_registry
from sky_tower_orchestrator.supervisor.registry import get_run
from sky_tower_orchestrator.supervisor.state import RunnerState

GOAL = "abcd1234-0000-4000-8000-000000000001"
SCOPE = "feat-mixed"
HOLD = 1.5


@pytest.fixture(autouse=True)
def _no_async_embed(monkeypatch):
    import sky_tower_orchestrator.runner.embeddings as _emb_mod

    monkeypatch.setattr(_emb_mod, "embed_async", lambda *a, **k: None)
    # No model download in a test: a prompt's semantic context degrades as with no model.
    monkeypatch.setattr(_emb_mod, "embed", lambda *a, **k: None)


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def _repo(tmp_path: Path, git: bool = True) -> Path:
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "studio").mkdir()
    (root / "src" / "shared.py").write_text("s = 1\n", encoding="utf-8")
    if git:
        _git(root, "init", "-q", "-b", "main")
        _git(root, "add", "-A")
        _git(root, "commit", "-q", "-m", "first")
    return root


def _state(root: Path) -> RunnerState:
    storage = root / "tower" / "features" / SCOPE
    storage.mkdir(parents=True, exist_ok=True)
    state = RunnerState(
        topic=SCOPE,
        flow="goal-loop",
        project_root=str(root),
        model="claude-sonnet-4-6",
        timeout=60,
        run_id="run-mixed",
        current_state="DRAINING",
    )
    state.storage_path = str(storage)
    state.goal_id = GOAL
    state.board_scope = SCOPE
    return state


def _task(text: str, files, depends_on=None) -> str:
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.comms import post_message

    conn = get_db()
    mid = post_message(
        conn,
        board="feature",
        scope=SCOPE,
        from_agent="planner",
        type="task",
        text=text,
        files=files,
        goal_id=GOAL,
    )
    conn.execute(
        "UPDATE comms_messages SET task_status='pending', depends_on=? WHERE id=?",
        (json.dumps(depends_on or []), mid),
    )
    conn.commit()
    return mid


@pytest.fixture
def keep_lanes(monkeypatch):
    """Leave the lanes after a clean landing (Story 5 removes them), to inspect them."""
    from sky_tower_orchestrator.supervisor import lane_cleanup

    monkeypatch.setattr(lane_cleanup, "finish_run", lambda *a, **k: [])


def _drain(root: Path, config: dict, hold: float = HOLD) -> dict:
    """Run the drain; return {task_id: {"cwd", "project_root", "start", "end"}}."""
    seen: dict = {}
    lock = threading.Lock()

    def host(_topic, payload):
        if payload.get("type") != "TERMINAL_SPAWN":
            return
        task_id = payload["run_id"][len("sched-") :].split("#", 1)[0]
        with lock:
            seen[task_id] = {
                "cwd": payload["cwd"],
                "project_root": payload["project_root"],
                "start": time.monotonic(),
            }
        time.sleep(hold)
        with lock:
            seen[task_id]["end"] = time.monotonic()
        run = get_run(payload["run_id"])
        run.mark_started()
        run.mark_pty_result({"result": {}, "exit_code": 0})

    fan_out.run_stage(
        _state(root),
        {"states": ["DRAINING", "DONE"], "parallel_states": {"DRAINING": config}},
        "DRAINING",
        "x",
        "claude",
        "m",
        "run-mixed",
        host,
    )
    return seen


def _peak(seen: dict) -> int:
    events = sorted(
        [(r["start"], 1) for r in seen.values()]
        + [(r["end"], -1) for r in seen.values()]
    )
    peak = running = 0
    for _, delta in events:
        running += delta
        peak = max(peak, running)
    return peak


def _overlap(a: dict, b: dict) -> bool:
    return a["start"] < b["end"] and b["start"] < a["end"]


def _lane(root: Path, task_id: str) -> str:
    return str(root / ".sky-tower" / "lanes" / GOAL[:8] / task_id[:8])


@pytest.mark.usefixtures("keep_lanes")
def test_disjoint_tasks_share_the_tree_and_an_overlapping_pair_get_worktrees(
    tmp_path: Path,
):
    root = _repo(tmp_path)
    backend = _task("backend", ["src/api.py"])
    frontend = _task("frontend", ["studio/app.tsx"])
    one = _task("pair one", ["src/shared.py"])
    two = _task("pair two", ["src/shared.py"])

    seen = _drain(root, {"isolation": "mixed"})

    assert set(seen) == {backend, frontend, one, two}
    assert _peak(seen) == 4, "all four builders must run at once"
    assert seen[backend]["cwd"] == str(root)
    assert seen[frontend]["cwd"] == str(root)
    assert seen[one]["cwd"] == _lane(root, one)
    assert seen[two]["cwd"] == _lane(root, two)
    assert all(r["project_root"] == str(root) for r in seen.values())
    branches = _git(root, "branch", "--list", f"tower/{GOAL[:8]}/*")
    assert f"tower/{GOAL[:8]}/{one[:8]}" in branches
    assert lane_registry.shared_running(str(root)) == []


def test_max_workers_caps_the_peak(tmp_path: Path):
    root = _repo(tmp_path)
    for n in range(4):
        _task(f"task {n}", [f"src/mod_{n}.py"])

    seen = _drain(root, {"isolation": "mixed", "max_workers": 2}, hold=0.6)

    assert len(seen) == 4
    assert _peak(seen) == 2


def test_no_files_and_an_isolation_line_get_worktrees(tmp_path: Path):
    root = _repo(tmp_path)
    undeclared = _task("no files here", None)
    marked = _task("do it alone\nIsolation: worktree", ["studio/app.tsx"])

    seen = _drain(root, {"isolation": "mixed"}, hold=0.3)

    assert seen[undeclared]["cwd"] == _lane(root, undeclared)
    assert seen[marked]["cwd"] == _lane(root, marked)


def test_a_task_that_depends_on_a_worktree_task_gets_a_worktree(tmp_path: Path):
    root = _repo(tmp_path)
    first = _task("isolated\nIsolation: worktree", ["src/a.py"])
    after = _task("after it", ["src/b.py"], depends_on=[first])

    seen = _drain(root, {"isolation": "mixed"}, hold=0.2)

    assert seen[first]["cwd"] == _lane(root, first)
    assert seen[after]["cwd"] == _lane(root, after)


def test_on_a_folder_without_git_the_pair_runs_one_after_the_other(tmp_path: Path):
    root = _repo(tmp_path, git=False)
    backend = _task("backend", ["src/api.py"])
    one = _task("pair one", ["src/shared.py"])
    two = _task("pair two", ["src/shared.py"])

    seen = _drain(root, {"isolation": "mixed"}, hold=0.4)

    assert set(seen) == {backend, one, two}, "every task completes"
    assert all(r["cwd"] == str(root) for r in seen.values())
    assert not _overlap(seen[one], seen[two])
    assert _overlap(seen[backend], seen[one]) or _overlap(seen[backend], seen[two])
    assert not (root / ".sky-tower").exists()


def test_when_worktrees_fail_at_runtime_an_overlapping_pair_still_waits(
    tmp_path: Path, monkeypatch
):
    from sky_tower_orchestrator.supervisor import worktree_isolation as wt

    def unavailable(self, task, state):
        raise wt.WorktreeUnavailable("git worktree add failed")

    monkeypatch.setattr(wt.WorktreeIsolation, "acquire", unavailable)
    root = _repo(tmp_path)  # a usable repo: the failure shows up only in acquire
    one = _task("pair one", ["src/shared.py"])
    two = _task("pair two", ["src/shared.py"])

    seen = _drain(root, {"isolation": "mixed"}, hold=0.4)

    assert set(seen) == {one, two}, "every task completes"
    assert all(r["cwd"] == str(root) for r in seen.values())
    assert not _overlap(seen[one], seen[two])


def test_two_goals_never_both_place_overlapping_tasks_in_the_shared_tree(
    tmp_path: Path, monkeypatch
):
    from sky_tower_orchestrator.supervisor import mixed_isolation as mixed

    root = _repo(tmp_path)
    state = _state(root)
    decide = mixed.MixedIsolation._worktree_reason

    def slow_decision(self, task, root):
        reason = decide(self, task, root)
        time.sleep(0.3)  # both goals decide before either records its placement
        return reason

    monkeypatch.setattr(mixed.MixedIsolation, "_worktree_reason", slow_decision)
    gate = threading.Barrier(2)
    places: list = []

    def run(goal: str, task_id: str) -> None:
        iso = mixed.MixedIsolation("feature", SCOPE, goal)
        task = {"id": task_id, "text": "t", "files": ["src/shared.py"]}
        iso.assign_lanes([task], [])
        gate.wait()
        places.append((iso, iso.acquire(task, state)))

    threads = [
        threading.Thread(target=run, args=(g, t))
        for g, t in (("goalaaaa-1", "taskaaaa-1"), ("goalbbbb-2", "taskbbbb-2"))
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    cwds = [ws.cwd for _, ws in places]
    shared = len(lane_registry.shared_running(str(root)))
    for iso, ws in places:
        iso.release(ws, success=True)
    assert len(cwds) == 2
    assert cwds.count(str(root)) == 1, cwds
    assert shared == 1


def test_an_aborted_drain_leaves_no_placement_behind(tmp_path: Path):
    from sky_tower_orchestrator.supervisor import mixed_isolation as mixed
    from sky_tower_orchestrator.supervisor.scheduler import scheduler_loop

    root = _repo(tmp_path, git=False)
    held = _task("held", ["src/shared.py"])
    _task("quick", ["src/api.py"])
    hold, aborted, workers = threading.Event(), threading.Event(), []

    def spawn(_state, _instr, _adapter, _model, run_id, _bcast):
        workers.append(threading.current_thread())
        if held in run_id:
            hold.wait(10)
        else:
            aborted.set()  # the run is stopped while ``held`` still runs
        return {}

    iso = mixed.MixedIsolation("feature", SCOPE, GOAL, project_root=str(root))
    scheduler_loop(
        _state(root),
        "feature",
        SCOPE,
        isolation=iso,
        spawn_fn=spawn,
        abort_check=aborted.is_set,
        goal_id=GOAL,
    )
    leaked = lane_registry.shared_running(str(root))
    hold.set()
    for t in workers:
        t.join(5)

    assert leaked == [], "an aborted drain releases the leases still in flight"
    later = mixed.MixedIsolation("feature", SCOPE, "goal2222", project_root=str(root))
    task = {"id": "later-1", "text": "t", "files": ["src/shared.py"]}
    later.assign_lanes([task], [])
    ws = later.acquire(task, _state(root))
    try:
        assert later.wait_turn(ws, stop=lambda: True), "nothing left to wait for"
    finally:
        later.release(ws, success=True)


def test_a_task_waiting_its_turn_never_spawns_after_an_abort(tmp_path: Path):
    from sky_tower_orchestrator.supervisor import mixed_isolation as mixed
    from sky_tower_orchestrator.supervisor.scheduler import scheduler_loop

    root = _repo(tmp_path, git=False)
    # Another goal's task already runs in the shared tree on src/shared.py.
    lane_registry.claim_shared(
        "other#0",
        {
            "project_root": str(root),
            "goal_id": "goal3333",
            "task_id": "other",
            "files": ["src/shared.py"],
            "place": "shared",
        },
    )
    waiter = _task("waiter", ["src/shared.py"])
    _task("quick", ["src/api.py"])
    aborted, spawned = threading.Event(), []

    def spawn(_state, _instr, _adapter, _model, run_id, _bcast):
        spawned.append(run_id)
        if waiter not in run_id:
            time.sleep(0.3)
            aborted.set()  # the run is stopped while ``waiter`` waits its turn
        return {}

    iso = mixed.MixedIsolation("feature", SCOPE, GOAL, project_root=str(root))
    try:
        scheduler_loop(
            _state(root),
            "feature",
            SCOPE,
            isolation=iso,
            spawn_fn=spawn,
            abort_check=aborted.is_set,
            goal_id=GOAL,
        )
        time.sleep(1.0)  # the waiter's thread wakes after the abort release
    finally:
        lane_registry.remove("other#0")
    time.sleep(1.0)  # and again once the other goal's task is gone

    assert [r for r in spawned if waiter in r] == [], spawned
