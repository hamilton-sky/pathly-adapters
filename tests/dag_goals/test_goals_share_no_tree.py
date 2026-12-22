"""Goals of one feature never share files in the shared tree (parallel-lanes Story 6, Part B).

Real ``goal-loop`` runs in process on a temporary git repo (the FSM is called in process); a fake
terminal spawn records the folder its run id is bound to (``lane_workspace.folder``, the
``TERMINAL_SPAWN`` ``cwd``) and holds until the test releases it. A ``single`` goal's drain agent
is the ``spawn_fn`` ``start_goal_run`` takes, held the same way.

A ``loop`` goal is never refused for overlap: it registers its claim, a later overlapping
``single`` goal is refused ``project_busy`` with the loop goal's id, and a loop task that overlaps
another goal's claim or running task builds in its own worktree.
"""

from __future__ import annotations

import os
import subprocess
import threading
from pathlib import Path

import pytest

from sky_tower_orchestrator.supervisor import file_claims

TOPIC = "feat-goals-share-no-tree"
WAIT = 60.0


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    import sky_tower_orchestrator.runner.embeddings as _emb

    monkeypatch.setattr(_emb, "embed_async", lambda *a, **k: None)
    monkeypatch.setattr(_emb, "embed", lambda *a, **k: None)
    file_claims._claims.clear()
    yield
    file_claims._claims.clear()


def _conn():
    from sky_tower_orchestrator.db.connection import get_db

    return get_db()


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, text=True
    ).stdout


def _project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "studio" / "src").mkdir(parents=True)
    (root / "src" / "api.py").write_text("API = 1\n", encoding="utf-8")
    (root / "src" / "shared.py").write_text("SHARED = 1\n", encoding="utf-8")
    (root / "studio" / "src" / "app.tsx").write_text("export {};\n", encoding="utf-8")
    (root / ".gitignore").write_text("tower/\n.sky-tower/\n", encoding="utf-8")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "test")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "initial")
    (root / "tower" / "features" / TOPIC).mkdir(parents=True)
    return root


def _goal(text: str) -> str:
    from sky_tower_orchestrator.db.queries.comms import post_message

    return post_message(
        _conn(),
        board="feature",
        scope=TOPIC,
        from_agent="architect",
        type="goal",
        text=text,
    )


def _task(goal: str, text: str, files: list[str], depends_on=None) -> str:
    from sky_tower_orchestrator.db.queries.comms import post_message

    return post_message(
        _conn(),
        board="feature",
        scope=TOPIC,
        from_agent="planner",
        type="task",
        text=text,
        files=files,
        goal_id=goal,
        depends_on=depends_on,
    )


def _real(path) -> str:
    return os.path.normcase(os.path.realpath(str(path)))


class Agents:
    """The fake spawn host: records each task's folder and holds it until released."""

    def __init__(self) -> None:
        self.folders: dict[str, str] = {}
        self.started: dict[str, threading.Event] = {}
        self.release = threading.Event()
        self._lock = threading.Lock()

    def _event(self, task_id: str) -> threading.Event:
        with self._lock:
            return self.started.setdefault(task_id, threading.Event())

    def spawn(self, state, instructions, adapter, model, run_id, broadcast_fn, **_):
        from sky_tower_orchestrator.supervisor import lane_workspace

        if not run_id.startswith("sched-"):
            return {"cost_usd": 0.0, "session_id": None}
        task_id = run_id[len("sched-") :].partition("#")[0]
        with self._lock:
            self.folders[task_id] = lane_workspace.folder(run_id, state.project_root)
        self._event(task_id).set()
        self.release.wait(WAIT)
        return {"cost_usd": 0.0, "session_id": None, "outcome": "success"}

    def wait_started(self, task_id: str) -> str:
        assert self._event(task_id).wait(WAIT), f"task {task_id} never spawned"
        with self._lock:
            return self.folders[task_id]


class Loops:
    """Starts loop goals through ``start_goal_run`` and waits for every one to end."""

    def __init__(self, root: Path, agents: Agents) -> None:
        self.root = root
        self.agents = agents
        self.done: list[threading.Event] = []

    def start(self, goal: str) -> dict:
        from sky_tower_orchestrator.supervisor.goal_executor import start_goal_run

        done = threading.Event()
        out = start_goal_run(
            goal,
            executor_override="loop",
            project_root=str(self.root),
            broadcast_fn=lambda t, p: None,
            on_done=lambda *a: done.set(),
        )
        if out.get("ok"):
            self.done.append(done)
        return out

    def finish(self) -> None:
        self.agents.release.set()
        for done in self.done:
            assert done.wait(180), "a loop goal did not end"


@pytest.fixture()
def loops(tmp_path, monkeypatch):
    import sky_tower_orchestrator.supervisor as supervisor
    from sky_tower_orchestrator import fsm_http_client as fhc
    from sky_tower_orchestrator.db.queries.app_settings import set_setting
    from sky_tower_orchestrator.fsm_ops import next_action
    from sky_tower_orchestrator.fsm_ops_complete import complete_stage

    set_setting(_conn(), "code_context.backend", "off")
    monkeypatch.setattr(fhc, "next_action", next_action)
    monkeypatch.setattr(fhc, "complete_stage", complete_stage)
    agents = Agents()
    monkeypatch.setattr(supervisor, "_run_stage_via_terminal", agents.spawn)
    harness = Loops(_project(tmp_path), agents)
    try:
        yield harness
    finally:
        agents.release.set()
        for done in harness.done:
            done.wait(180)
        with supervisor._lock:
            for topic in [t for t in supervisor._registry if TOPIC in t]:
                supervisor._registry.pop(topic, None)


class HeldSingle:
    """A ``single`` goal whose drain agent runs until ``end()``."""

    def __init__(self, goal: str, root: Path) -> None:
        from sky_tower_orchestrator.supervisor.goal_executor import start_goal_run

        self.spawned = threading.Event()
        self.release = threading.Event()
        self.done = threading.Event()

        def spawn(*a, **k):
            self.spawned.set()
            self.release.wait(WAIT)
            return {"cost_usd": 0.0, "session_id": None}

        self.out = start_goal_run(
            goal,
            executor_override="single",
            project_root=str(root),
            spawn_fn=spawn,
            on_done=lambda *a: self.done.set(),
        )
        if self.out.get("ok"):
            assert self.spawned.wait(WAIT), "the drain agent never started"

    def end(self) -> None:
        self.release.set()
        if self.out.get("ok"):
            assert self.done.wait(WAIT), "the drain never ended"


def test_two_overlapping_loop_goals_both_start_and_the_second_builds_in_a_worktree(
    loops,
):
    first = _goal("Goal: rename the helpers")
    one = _task(first, "Rename the helpers", ["src/shared.py"])
    second = _goal("Goal: move the constants")
    two = _task(second, "Move the constants", ["src/shared.py"])

    assert loops.start(first).get("ok")
    assert _real(loops.agents.wait_started(one)) == _real(loops.root)
    out = loops.start(second)
    assert out.get("ok"), out
    folder = loops.agents.wait_started(two)
    assert _real(folder) != _real(loops.root)
    assert _real(folder).startswith(_real(loops.root / ".sky-tower" / "lanes"))
    loops.finish()


def test_a_loop_task_overlapping_another_loop_goals_claim_builds_in_a_worktree(loops):
    """The first goal's overlapping task is not running yet: only its claim overlaps."""
    first = _goal("Goal: api first, then the helpers")
    api = _task(first, "Add the endpoint", ["src/api.py"])
    _task(first, "Then rename the helpers", ["src/shared.py"], depends_on=[api])
    second = _goal("Goal: move the constants")
    two = _task(second, "Move the constants", ["src/shared.py"])

    assert loops.start(first).get("ok")
    assert _real(loops.agents.wait_started(api)) == _real(loops.root)
    assert loops.start(second).get("ok")
    assert _real(loops.agents.wait_started(two)) != _real(loops.root)
    loops.finish()


def test_two_disjoint_loop_goals_both_run_in_the_project_root(loops):
    first = _goal("Goal: the api")
    one = _task(first, "Add the endpoint", ["src/api.py"])
    second = _goal("Goal: the page")
    two = _task(second, "Show the page", ["studio/src/app.tsx"])

    assert loops.start(first).get("ok")
    assert loops.start(second).get("ok")
    assert _real(loops.agents.wait_started(one)) == _real(loops.root)
    assert _real(loops.agents.wait_started(two)) == _real(loops.root)
    assert not loops.agents.release.is_set()  # both are running at once
    loops.finish()


def test_a_single_goal_overlapping_a_running_loop_goal_is_refused(loops):
    loop = _goal("Goal: rename the helpers")
    one = _task(loop, "Rename the helpers", ["src/shared.py"])
    single = _goal("Goal: move the constants")
    _task(single, "Move the constants", ["src/shared.py"])

    assert loops.start(loop).get("ok")
    loops.agents.wait_started(one)
    held = HeldSingle(single, loops.root)
    held.end()
    assert held.out.get("ok") is False, held.out
    assert held.out.get("reason") == "project_busy", held.out
    assert held.out.get("holder") == loop, held.out
    loops.finish()
    assert loop not in file_claims.active()


def test_a_loop_goal_started_beside_an_overlapping_single_goal_builds_in_a_worktree(
    loops,
):
    single = _goal("Goal: rename the helpers")
    _task(single, "Rename the helpers", ["src/shared.py"])
    loop = _goal("Goal: move the constants")
    two = _task(loop, "Move the constants", ["src/shared.py"])

    held = HeldSingle(single, loops.root)
    try:
        assert held.out.get("ok"), held.out
        out = loops.start(loop)
        assert out.get("ok"), out
        assert _real(loops.agents.wait_started(two)) != _real(loops.root)
        assert single in file_claims.active()
    finally:
        held.end()
    loops.finish()
