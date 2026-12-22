"""`lanes.setup` runs once in each new lane worktree and in the integration worktree before
anything runs there (parallel-lanes, Story 10).

A real temporary git repo, the real drain with `MixedIsolation` (helpers from
`test_lane_merge`) and a fake spawn that records what it finds in its folder. The setup command is
a script outside the project that logs the folder it ran in and writes a git-ignored marker.
"""

from __future__ import annotations

import json
import os
import subprocess
import uuid
from pathlib import Path

import pytest
from _paths import PYTHON
from task_proof_support import row, set_app_setting
from test_lane_merge import (
    RUN,
    SCOPE,
    Agent,
    _drain,
    _git,
    _merges,
    _state,
    _task,
    _wait_merged,
    _writes,
)

from sky_tower_orchestrator.supervisor import lane_registry

SETUP = """\
import os, pathlib, sys
log, mode = sys.argv[1], sys.argv[2]
with open(log, "a", encoding="utf-8") as fh:
    fh.write(os.path.realpath(os.getcwd()) + "\\n")
folder = os.path.basename(os.getcwd())
in_lanes = ".sky-tower" in os.getcwd()
if (
    mode == "fail"
    or (mode == "fail-task" and in_lanes and folder != "integrate")
    or (mode == "fail-build" and not in_lanes)
):
    print("setup broke")
    sys.exit(1)
pathlib.Path("marker.ok").write_text("ok\\n", encoding="utf-8")
if mode == "stray":
    pathlib.Path("stray.txt").write_text("left\\n", encoding="utf-8")
"""

NEEDS_MARKER = (
    "import pathlib, sys; sys.exit(0 if pathlib.Path('marker.ok').exists() else 9)"
)


@pytest.fixture(autouse=True)
def _quiet(_isolate_db, monkeypatch):
    import sky_tower_orchestrator.runner.embeddings as _emb_mod
    from sky_tower_orchestrator.supervisor import lane_cleanup

    monkeypatch.setattr(_emb_mod, "embed_async", lambda *a, **k: None)
    monkeypatch.setattr(_emb_mod, "embed", lambda *a, **k: None)
    monkeypatch.setattr(lane_cleanup, "finish_run", lambda *a, **k: [])
    set_app_setting("code_context.backend", "off")
    yield
    lane_registry.take_park(RUN)


@pytest.fixture
def goal() -> str:
    return "%s-0000-4000-8000-000000000018" % uuid.uuid4().hex[:8]


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "src" / "shared.py").write_text("s = 1\n", encoding="utf-8")
    (root / ".gitignore").write_text("tower/\nmarker.ok\n", encoding="utf-8")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "first")
    return root


def _setup(tmp_path: Path, mode: str = "ok") -> Path:
    script, log = tmp_path / "setup.py", tmp_path / "setup.log"
    script.write_text(SETUP, encoding="utf-8")
    set_app_setting("lanes.setup", json.dumps([PYTHON, str(script), str(log), mode]))
    return log


def _ran(log: Path) -> list[str]:
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def _lane(root: Path, goal: str, name: str) -> str:
    folder = name if name == "integrate" else name[:8]
    return os.path.realpath(root / ".sky-tower" / "lanes" / goal[:8] / folder)


def _resolve(state, root: Path) -> None:
    from sky_tower_orchestrator.supervisor.orchestrator_stage import (
        _resolve_stage_supervised,
    )

    assert (
        _resolve_stage_supervised(state, "goal-loop", SCOPE, str(root), "m", None, None)
        is None
    )


def _escalations() -> list[str]:
    from sky_tower_orchestrator.db.connection import get_db

    rows = get_db().execute(
        "SELECT text FROM comms_messages WHERE to_agent='human' AND type='escalation'"
    )
    return [r[0] for r in rows.fetchall()]


def _overlapping(goal: str) -> tuple[str, str]:
    return (
        _task(goal, "C", ["src/shared.py", "src/c.py"]),
        _task(goal, "D", ["src/shared.py", "src/d.py"]),
    )


def test_every_new_worktree_is_set_up_before_its_agent_and_verify_build(
    monkeypatch, tmp_path, project, goal
):
    log = _setup(tmp_path)
    set_app_setting("verify.build", json.dumps([PYTHON, "-c", NEEDS_MARKER]))
    alone = _task(goal, "A", ["src/a.py"])
    c, d = _overlapping(goal)
    saw: dict[str, bool] = {}

    def look(name):
        return lambda folder: saw.__setitem__(name, (folder / "marker.ok").exists())

    agent = Agent(
        {
            alone: [_writes("src/a.py", "a = 1\n", look("a"))],
            c: [_writes("src/c.py", "c = 1\n", look("c"))],
            d: [_writes("src/d.py", "d = 1\n", look("d"))],
        }
    )

    _drain(monkeypatch, project, goal, {"isolation": "mixed"}, agent)

    assert [row(t)["task_status"] for t in (alone, c, d)] == ["done"] * 3
    assert saw == {"a": False, "c": True, "d": True}
    ran = _ran(log)
    for name in ("integrate", c, d):
        assert ran.count(_lane(project, goal, name)) == 1, ran
    assert os.path.realpath(project) not in ran
    assert agent.folders[alone] == [str(project)]
    assert len(_merges(project, goal)) == 2, "verify.build stayed green"


def test_a_retried_worktree_is_set_up_once_and_a_recut_one_twice(
    monkeypatch, tmp_path, project, goal
):
    log = _setup(tmp_path)
    first = _task(goal, "first", ["src/shared.py"])
    second = _task(goal, "second", ["src/shared.py"])
    calls: list[int] = []

    def fail_once(_folder: Path) -> None:
        calls.append(1)

    agent = Agent(
        {
            first: [_writes("src/shared.py", "s = 'a'\n", fail_once)],
            second: [
                _writes("src/shared.py", "s = 'b'\n", _wait_merged(goal, first)),
                _writes("src/shared.py", "s = 'b'\n"),
            ],
        }
    )
    _drain(monkeypatch, project, goal, {"isolation": "mixed"}, agent)

    assert row(second)["task_status"] == "done"
    assert len(agent.prompts[second]) == 2
    ran = _ran(log)
    assert ran.count(_lane(project, goal, first)) == 1, ran
    assert ran.count(_lane(project, goal, second)) == 2, ran


def test_a_retry_that_reuses_its_worktree_does_not_set_it_up_again(
    monkeypatch, tmp_path, project, goal
):
    log = _setup(tmp_path)
    tid = _task(goal, "one", ["src/one.py"])

    class FailsFirst(Agent):
        def __call__(self, state, instructions, adapter, model, run_id, fn, **kw):
            out = super().__call__(
                state, instructions, adapter, model, run_id, fn, **kw
            )
            if run_id.endswith("#1"):
                return {"outcome": "failed", "error": "not yet"}
            return out

    agent = FailsFirst({tid: [_writes("src/one.py", "one = 1\n")] * 2})

    _drain(monkeypatch, project, goal, {"isolation": "worktree"}, agent)

    assert len(agent.prompts[tid]) == 2
    assert _ran(log).count(_lane(project, goal, tid)) == 1, _ran(log)


@pytest.mark.parametrize("value", [None, "   "])
def test_unset_or_blank_setup_runs_nothing(monkeypatch, tmp_path, project, goal, value):
    from sky_tower_orchestrator.supervisor import lane_setup

    if value is not None:
        set_app_setting("lanes.setup", value)
    ran: list = []
    monkeypatch.setattr(lane_setup, "run_command", lambda *a, **k: ran.append(a))
    c, d = _overlapping(goal)
    agent = Agent(
        {c: [_writes("src/c.py", "c = 1\n")], d: [_writes("src/d.py", "d = 1\n")]}
    )

    _drain(monkeypatch, project, goal, {"isolation": "mixed"}, agent)

    assert ran == []
    assert row(c)["task_status"] == "done" and row(d)["task_status"] == "done"


@pytest.mark.parametrize("mode", ["fail", "fail-task"])
def test_a_failing_setup_spawns_no_agent_and_parks_the_run(
    monkeypatch, tmp_path, project, goal, mode
):
    _setup(tmp_path, mode)
    c, d = _overlapping(goal)
    agent = Agent({})

    state, _ = _drain(monkeypatch, project, goal, {"isolation": "worktree"}, agent)
    _resolve(state, project)

    assert agent.folders == {}
    assert state.status == "parked" and state.error_kind == "lane_setup"
    (text,) = _escalations()
    assert "setup broke" in text and "setup.py" in text
    folders = [_lane(project, goal, n) for n in ("integrate", c, d)]
    kept = [f for f in folders if f in text]
    assert kept and Path(kept[0]).is_dir(), text


def test_a_setup_that_leaves_a_committable_file_parks_naming_it(
    monkeypatch, tmp_path, project, goal
):
    _setup(tmp_path, "stray")
    _overlapping(goal)
    agent = Agent({})

    state, _ = _drain(monkeypatch, project, goal, {"isolation": "worktree"}, agent)
    _resolve(state, project)

    assert agent.folders == {}
    assert state.error_kind == "lane_setup"
    (text,) = _escalations()
    assert "stray.txt" in text and "git-ignored" in text
    assert not (project / "stray.txt").exists()


def test_a_leftover_of_a_failed_setup_still_fails_the_next_run(tmp_path, project):
    from sky_tower_orchestrator.supervisor import lane_setup

    _setup(tmp_path, "stray")
    for _ in range(2):
        with pytest.raises(lane_setup.LaneSetupFailed) as failed:
            lane_setup.run_setup(str(project))
        assert "stray.txt" in failed.value.output
    (project / "stray.txt").unlink()
    _setup(tmp_path, "ok")
    lane_setup.run_setup(str(project))


def test_a_setup_that_fails_in_the_build_checkout_parks_the_run(
    monkeypatch, tmp_path, project, goal
):
    _setup(tmp_path, "fail-build")
    set_app_setting("verify.build", json.dumps([PYTHON, "-c", "pass"]))
    tid = _task(goal, "one", ["src/one.py"])
    agent = Agent({tid: [_writes("src/one.py", "one = 1\n")] * 2})

    state, _ = _drain(monkeypatch, project, goal, {"isolation": "worktree"}, agent)
    _resolve(state, project)

    assert _merges(project, goal) == []
    assert state.error_kind == "lane_setup"
    (text,) = _escalations()
    assert "setup broke" in text and _lane(project, goal, tid) in text


def test_a_refresh_made_by_an_acquire_refused_for_setup_is_still_vouched_for(
    tmp_path, project, goal
):
    from sky_tower_orchestrator.supervisor import lane_merge
    from sky_tower_orchestrator.supervisor.mixed_isolation import MixedIsolation

    _setup(tmp_path)
    state = _state(project, goal)
    iso = lane_merge.guard(MixedIsolation("feature", SCOPE, goal, all_worktree=True))
    iso.acquire({"id": "aaaaaaaa-1", "files": ["a"], "attempts": 0}, state)
    (project / "src" / "later.py").write_text("x = 1\n", encoding="utf-8")
    _setup(tmp_path, "fail-task")
    iso.acquire({"id": "bbbbbbbb-2", "files": ["b"], "attempts": 0}, state)

    integrate = _lane(project, goal, "integrate")
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=integrate, capture_output=True, text=True
    ).stdout.strip()
    assert lane_registry.vouched(integrate)[0] == head
    for key in ("sched-aaaaaaaa-1#0", "sched-bbbbbbbb-2#0"):
        lane_registry.remove(key)


def test_the_park_text_says_where_setup_failed_and_how_to_clear_leftovers():
    """Review round 1: a build-checkout failure names the temporary checkout, and a leftover
    park tells the person to restore or delete the files (fixing the command is not enough).
    """
    from types import SimpleNamespace

    from sky_tower_orchestrator.supervisor import lane_setup

    state = SimpleNamespace(topic="feat")
    built = lane_setup.LaneSetupFailed("/w/task", 1, "boom", "make deps")
    built_park = {**lane_setup.refusal(built, in_build=True), "task_id": "t1"}
    text = lane_setup.park_text(state, built_park)
    assert "temporary checkout of the merged tree" in text, text

    left = lane_setup.LaneSetupFailed(
        "/w/task",
        None,
        f"`{lane_setup.SETTING}` left changes git would commit; setup output must be "
        "git-ignored:\nsrc/shared.py",
        "make deps",
    )
    text = lane_setup.park_text(state, {**lane_setup.refusal(left), "task_id": "t1"})
    assert "restore or delete" in text, text
    assert "temporary checkout" not in text, text
