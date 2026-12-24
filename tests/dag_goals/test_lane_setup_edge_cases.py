"""`lanes.setup` edge cases (parallel-lanes cleanup 23): it runs outside the worktree lock and
off the scheduler thread, so a slow one blocks no claim, merge or abort; and a later drain does
not set up a worktree again.
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
from pathlib import Path

import pytest
from _paths import PYTHON
from task_proof_support import row, set_app_setting
from test_lane_merge import SCOPE, Agent, _drain, _state, _task, _writes
from test_lane_setup import _lane, _quiet, _ran, _setup, goal, project

# pytest finds these fixtures by name in this module.
__all__ = ["_quiet", "goal", "project"]

from sky_tower_orchestrator.supervisor import lane_registry
from sky_tower_orchestrator.supervisor.mixed_isolation import MixedIsolation

# Logs its folder, then in the folder named by argv[3] waits for the file argv[2].
BLOCKING = """\
import os, pathlib, sys, time
log, go, slow = sys.argv[1], sys.argv[2], sys.argv[3]
with open(log, "a", encoding="utf-8") as fh:
    fh.write(os.path.realpath(os.getcwd()) + "\\n")
if os.path.basename(os.getcwd()) == slow:
    deadline = time.monotonic() + 40
    while not os.path.exists(go):
        if time.monotonic() > deadline:
            sys.exit(3)
        time.sleep(0.05)
"""


def _blocking(tmp_path: Path, slow: str) -> tuple[Path, Path]:
    script, log, go = tmp_path / "block.py", tmp_path / "block.log", tmp_path / "go"
    script.write_text(BLOCKING, encoding="utf-8")
    set_app_setting(
        "lanes.setup",
        json.dumps([PYTHON, str(script), str(log), str(go), slow]),
    )
    return log, go


def _until(found, seconds: float = 30) -> None:
    deadline = time.monotonic() + seconds
    while not found():
        assert time.monotonic() < deadline, "timed out waiting"
        time.sleep(0.05)


def test_a_slow_setup_leaves_the_worktree_lock_free(tmp_path, project, goal):
    log, go = _blocking(tmp_path, "aaaaaaaa")
    state = _state(project, goal)
    iso = MixedIsolation("feature", SCOPE, goal, all_worktree=True)
    done: list = []

    def acquire() -> None:
        ws = iso.acquire({"id": "aaaaaaaa-1", "files": ["a"], "attempts": 0}, state)
        done.append(iso.wait_turn(ws))

    thread = threading.Thread(target=acquire)
    thread.start()
    try:
        _until(lambda: _lane(project, goal, "aaaaaaaa") in _ran(log))
        assert iso.worktree.lock.acquire(timeout=5), "setup holds the worktree lock"
        iso.worktree.lock.release()
    finally:
        go.touch()
        thread.join(60)
        lane_registry.remove("sched-aaaaaaaa-1#0")

    assert done == [True]


def test_a_slow_setup_does_not_block_the_next_claim(
    monkeypatch, tmp_path, project, goal
):
    first = _task(goal, "first", ["src/one.py"])
    second = _task(goal, "second", ["src/two.py"])
    log, go = _blocking(tmp_path, first[:8])
    agent = Agent(
        {
            first: [_writes("src/one.py", "one = 1\n")],
            second: [_writes("src/two.py", "two = 2\n", lambda _f: go.touch())],
        }
    )

    _drain(monkeypatch, project, goal, {"isolation": "worktree"}, agent)

    assert [row(t)["task_status"] for t in (first, second)] == ["done", "done"]


def test_an_abort_stops_a_drain_waiting_on_a_slow_setup(
    monkeypatch, tmp_path, project, goal
):
    import sky_tower_orchestrator.supervisor as _sup
    from sky_tower_orchestrator.supervisor import fan_out

    tid = _task(goal, "one", ["src/one.py"])
    log, go = _blocking(tmp_path, tid[:8])
    agent = Agent({})
    monkeypatch.setattr(_sup, "_run_stage_via_terminal", agent)
    state = _state(project, goal)

    def abort() -> None:
        _until(lambda: _lane(project, goal, tid) in _ran(log))
        state._abort_flag = True

    aborter = threading.Thread(target=abort)
    aborter.start()
    started = time.monotonic()
    try:
        fan_out.run_stage(
            state,
            {
                "states": ["DRAINING", "DONE"],
                "parallel_states": {"DRAINING": {"isolation": "worktree"}},
            },
            "DRAINING",
            "x",
            "claude",
            "m",
            state.run_id,
            lambda *_a, **_k: None,
        )
        took = time.monotonic() - started
    finally:
        go.touch()
        aborter.join(30)

    assert agent.folders == {}
    assert took < 25, took


def test_a_later_drain_does_not_set_up_a_worktree_again(tmp_path, project, goal):
    log = _setup(tmp_path)
    state = _state(project, goal)
    task = {"id": "aaaaaaaa-1", "files": ["a"], "attempts": 0}

    for _ in range(2):  # a new drain makes a new isolation, as a resumed run does
        iso = MixedIsolation("feature", SCOPE, goal, all_worktree=True)
        ws = iso.acquire(task, state)
        assert iso.wait_turn(ws)
        iso.release(ws, success=False)

    assert _ran(log).count(_lane(project, goal, "aaaaaaaa")) == 1, _ran(log)
    assert _ran(log).count(_lane(project, goal, "integrate")) == 1, _ran(log)


def test_a_changed_setup_command_runs_again(tmp_path, project, goal):
    log = _setup(tmp_path)
    state = _state(project, goal)
    task = {"id": "aaaaaaaa-1", "files": ["a"], "attempts": 0}

    for mode in ("ok", "stray-free"):
        set_app_setting(
            "lanes.setup",
            json.dumps([PYTHON, str(tmp_path / "setup.py"), str(log), mode]),
        )
        iso = MixedIsolation("feature", SCOPE, goal, all_worktree=True)
        ws = iso.acquire(task, state)
        assert iso.wait_turn(ws)
        iso.release(ws, success=False)

    assert _ran(log).count(_lane(project, goal, "aaaaaaaa")) == 2, _ran(log)


def test_what_a_stopped_setup_left_is_refused_by_the_next_run(tmp_path, project, goal):
    from sky_tower_orchestrator.supervisor import lane_setup

    folder = tmp_path / "stopped-lane"
    subprocess.run(
        ["git", "worktree", "add", "-q", "--detach", str(folder)],
        cwd=project,
        check=True,
        capture_output=True,
    )
    junk = folder / "junk.txt"
    script = tmp_path / "half.py"
    script.write_text(
        "import pathlib, time\n"
        "junk = pathlib.Path('junk.txt')\n"
        "if not junk.exists():\n"
        "    junk.write_text('half')\n"
        "    time.sleep(60)\n",
        encoding="utf-8",
    )
    set_app_setting("lanes.setup", json.dumps([PYTHON, str(script)]))

    assert lane_setup.run_setup(str(folder), stop=junk.exists) is False
    with pytest.raises(lane_setup.LaneSetupFailed) as refused:
        lane_setup.run_setup(str(folder))

    assert "junk.txt" in refused.value.output
