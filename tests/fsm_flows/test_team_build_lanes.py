"""team-build's `BUILDING` drains in lanes when the project's flow opts in (parallel-lanes 16).

Real `team` goal runs on a temporary git repo, the FSM in process and a fake terminal spawn that
writes into the folder its run id is bound to (`lane_workspace.folder`). The opt-in is a
project-scoped `team-build` flow definition stored with `upsert_flow_definition` (spec
Interfaces), never a flow dict handed to `run_stage`.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest
import yaml

from tests._paths import SRC

TOPIC = "feat-team-lanes"
A_LINE = "A_DONE = True\n"
B_LINE = "export const B_DONE = true;\n"
C_LINE = "C_DONE = True\n"

# verify.build: records where it ran and which of the three tasks' work it saw there.
SEEN = """\
import os, sys
def has(path, mark):
    return mark in open(path, encoding="utf-8").read()
seen = "".join(
    name for name, path, mark in (
        ("A", "src/api.py", "A_DONE"),
        ("B", "studio/src/app.tsx", "B_DONE"),
        ("C", "src/other.py", "C_DONE"),
    ) if has(path, mark)
)
with open(sys.argv[1], "a", encoding="utf-8") as fh:
    fh.write(os.path.realpath(os.getcwd()) + "\\t" + seen + "\\n")
"""


@pytest.fixture(autouse=True)
def _in_process(monkeypatch):
    import sky_tower_orchestrator.runner.embeddings as emb
    from sky_tower_orchestrator import fsm_http_client as fhc
    from sky_tower_orchestrator.db.queries.app_settings import set_setting
    from sky_tower_orchestrator.fsm_ops import next_action
    from sky_tower_orchestrator.fsm_ops_complete import complete_stage

    monkeypatch.setattr(emb, "embed_async", lambda *a, **k: None)
    monkeypatch.setattr(emb, "embed", lambda *a, **k: None)
    monkeypatch.setattr(fhc, "next_action", next_action)
    monkeypatch.setattr(fhc, "complete_stage", complete_stage)
    set_setting(_conn(), "code_context.backend", "off")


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
    (root / "src" / "other.py").write_text("OTHER = 1\n", encoding="utf-8")
    (root / "studio" / "src" / "app.tsx").write_text("export {};\n", encoding="utf-8")
    (root / ".gitignore").write_text("tower/**/BOARD.json\nEVENTS.jsonl\n")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "test")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "initial")
    (root / "tower" / "features" / TOPIC).mkdir(parents=True)
    return root


def _opt_in(root: Path) -> None:
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.flow_defs import upsert_flow_definition

    packaged = SRC / "sky_tower_data" / "core" / "flows" / "team-build.flow.yaml"
    flow = yaml.safe_load(packaged.read_text(encoding="utf-8"))
    flow["parallel_states"] = {"BUILDING": {"isolation": "mixed"}}
    upsert_flow_definition(
        get_db(str(root)),
        str(root),
        "team-build",
        "",
        yaml.safe_dump(flow, sort_keys=False),
    )


def _goal_with_three_tasks() -> tuple[str, dict]:
    from sky_tower_orchestrator.db.queries.comms import post_message

    conn = _conn()
    goal = post_message(
        conn,
        board="feature",
        scope=TOPIC,
        from_agent="architect",
        type="goal",
        text="Goal: ship the parser",
    )
    ids = {}
    for name, text, files in (
        ("A", "A: add the parser endpoint", ["src/api.py"]),
        ("B", "B: show the parser page", ["studio/src/app.tsx"]),
        ("C", "C: move the constants\nIsolation: worktree", ["src/other.py"]),
    ):
        ids[name] = post_message(
            conn,
            board="feature",
            scope=TOPIC,
            from_agent="planner",
            type="task",
            text=text,
            files=files,
            goal_id=goal,
        )
    conn.execute(
        "UPDATE comms_messages SET task_status='pending', depends_on='[]' WHERE type='task'"
    )
    conn.commit()
    return goal, ids


def _append(folder: str, rel: str, text: str) -> None:
    with (Path(folder) / rel).open("a", encoding="utf-8") as fh:
        fh.write(text)


class _Agents:
    """The fake spawn host: task agents write their line, ``stage(state, agents)`` handles a
    stage spawn. ``log`` holds ``(kind, folder, state)`` in spawn order."""

    def __init__(self, ids: dict, stage) -> None:
        self.by_id = {tid: name for name, tid in ids.items()}
        self.stage = stage
        self.log: list[tuple[str, str, str]] = []
        self.peak = 0
        self.running = 0
        self.together = threading.Barrier(3)
        self.lock = threading.Lock()

    def __call__(self, state, instructions, adapter, model, run_id, broadcast, **_):
        from sky_tower_orchestrator.supervisor import lane_workspace

        folder = lane_workspace.folder(run_id, state.project_root)
        name = None
        if run_id.startswith("sched-"):
            name = self.by_id[run_id[len("sched-") :].partition("#")[0]]
        where = state.current_state
        with self.lock:
            self.log.append((name or where, folder, instructions))
            self.running += 1
            self.peak = max(self.peak, self.running)
        try:
            if name is None:
                self.stage(state, self)
            else:
                try:
                    self.together.wait(30)
                except threading.BrokenBarrierError:
                    pass  # the peak assertion reports it
                rel = {
                    "A": "src/api.py",
                    "B": "studio/src/app.tsx",
                    "C": "src/other.py",
                }[name]
                _append(folder, rel, {"A": A_LINE, "B": B_LINE, "C": C_LINE}[name])
        finally:
            with self.lock:
                self.running -= 1
        return {"cost_usd": 0.0, "session_id": None, "outcome": "success"}

    def kinds(self) -> list[str]:
        with self.lock:
            return [kind for kind, _, _ in self.log]


def _stop(state) -> None:
    from sky_tower_orchestrator import supervisor

    supervisor.abort_run(state.topic)


def _run_goal(root: Path, goal: str, agents: _Agents, monkeypatch):
    """Run the goal to its end; the ended run's ``RunnerState``."""
    from sky_tower_orchestrator import supervisor
    from sky_tower_orchestrator.supervisor.goal_executor import start_goal_run

    monkeypatch.setattr(supervisor, "_run_stage_via_terminal", agents)
    finished = threading.Event()
    out = start_goal_run(
        goal,
        executor_override="team",
        project_root=str(root),
        broadcast_fn=lambda t, p: None,
        on_done=lambda *a: finished.set(),
    )
    assert out.get("ok"), out
    try:
        assert finished.wait(180), f"run did not finish: {agents.kinds()}"
    finally:
        if not finished.is_set():
            with supervisor._lock:
                topics = list(supervisor._registry)
            for topic in topics:
                supervisor.abort_run(topic)
            finished.wait(30)
        with supervisor._lock:
            states = list(supervisor._registry.values())
            supervisor._registry.clear()
    return states[0]


def _storage(state, root: Path) -> Path:
    stored = getattr(state, "storage_path", "")
    return Path(stored) if stored else root / "tower" / state.topic


def test_an_opted_in_goal_builds_in_lanes_and_a_failed_review_gets_one_fix_builder(
    tmp_path, monkeypatch
):
    from sky_tower_orchestrator.db.queries.app_settings import set_setting

    root = _project(tmp_path)
    _opt_in(root)
    log = tmp_path / "build.log"
    script = tmp_path / "seen.py"
    script.write_text(SEEN, encoding="utf-8")
    set_setting(
        _conn(), "verify.build", json.dumps([sys.executable, str(script), str(log)])
    )
    goal, ids = _goal_with_three_tasks()
    seen: dict = {}

    def stage(state, agents):
        storage = _storage(state, root)
        feedback = storage / "feedback" / "REVIEW_FAILURES.md"
        spawned = agents.kinds()[3:]
        if len(spawned) == 1:  # the first review: it fails
            seen["first"] = [
                (root / rel).read_text(encoding="utf-8")
                for rel in ("src/api.py", "studio/src/app.tsx", "src/other.py")
            ]
            seen["gates"] = log.read_text(encoding="utf-8")
            feedback.parent.mkdir(parents=True, exist_ok=True)
            feedback.write_text("RESULT: FAIL\n\n- rename it\n", encoding="utf-8")
        elif len(spawned) == 2:  # the builder resolving the review
            seen["fix_prompt"] = agents.log[-1][2]
            feedback.unlink()
        else:
            _stop(state)

    agents = _Agents(ids, stage)
    _run_goal(root, goal, agents, monkeypatch)

    kinds = agents.kinds()
    # Three tasks at once, then one reviewer; the failed review gets one builder spawn and
    # the reviewer again.
    assert sorted(kinds[:3]) == ["A", "B", "C"], kinds
    assert agents.peak == 3
    assert kinds[3:] == ["REVIEWING", "REVIEWING", "REVIEWING"], kinds
    folders = {kind: folder for kind, folder, _ in agents.log[:3]}
    assert folders["A"] == folders["B"] == str(root)
    assert folders["C"] == str(root / ".sky-tower" / "lanes" / goal[:8] / ids["C"][:8])
    # Landed before the reviewer, and before the BUILDING->REVIEWING build gate ran.
    api, app, other = seen["first"]
    assert A_LINE in api and B_LINE in app and C_LINE in other
    assert f"{root.resolve()}\tABC" in seen["gates"].splitlines(), seen["gates"]
    assert "builder role" in seen["fix_prompt"]
    assert "REVIEW_FAILURES" in seen["fix_prompt"]


def test_building_with_no_ready_task_runs_one_builder(tmp_path, monkeypatch):
    """A `BUILDING` entered with the goal's tasks already done (a fix round): the one builder,
    not a drain of nothing that hands the unchanged tree to the reviewer."""
    root = _project(tmp_path)
    _opt_in(root)
    goal, ids = _goal_with_three_tasks()
    conn = _conn()
    conn.execute("UPDATE comms_messages SET task_status='done' WHERE type='task'")
    conn.commit()

    def stage(state, agents):
        if state.current_state == "REVIEWING":
            _stop(state)

    agents = _Agents(ids, stage)
    _run_goal(root, goal, agents, monkeypatch)

    assert agents.kinds() == ["BUILDING", "REVIEWING"], agents.kinds()
    assert agents.log[0][1] == str(root)


def test_the_packaged_team_build_runs_one_builder_for_building(tmp_path, monkeypatch):
    root = _project(tmp_path)
    goal, ids = _goal_with_three_tasks()

    def stage(state, agents):
        if state.current_state == "REVIEWING":
            _stop(state)

    agents = _Agents(ids, stage)
    _run_goal(root, goal, agents, monkeypatch)

    assert agents.kinds() == ["BUILDING", "REVIEWING"]
    assert agents.log[0][1] == str(root)


def test_a_resume_with_unlanded_work_lands_it_instead_of_spawning_a_builder(
    tmp_path, monkeypatch
):
    """A landing that parked leaves no ready task; the resumed run must still land."""
    from sky_tower_orchestrator import supervisor
    from sky_tower_orchestrator.supervisor import lane_land

    root = _project(tmp_path)
    _opt_in(root)
    goal, ids = _goal_with_three_tasks()
    other = root / "src" / "other.py"
    real_land = lane_land.land

    def person_edits_first(state, goal_id):
        monkeypatch.setattr(lane_land, "land", real_land)
        other.write_text("OTHER = 'PERSON'\n", encoding="utf-8")
        return real_land(state, goal_id)

    monkeypatch.setattr(lane_land, "land", person_edits_first)
    parked: dict = {}

    def stage(state, agents):
        if state.current_state == "REVIEWING":
            parked["landed"] = other.read_text(encoding="utf-8")
            _stop(state)

    agents = _Agents(ids, stage)
    finished = threading.Event()
    state = _run_goal(root, goal, agents, monkeypatch)
    assert state.status == "parked" and state.error_kind == "lane_landing"
    assert "REVIEWING" not in agents.kinds()

    other.write_text("OTHER = 1\n", encoding="utf-8")
    with supervisor._lock:
        supervisor._registry[state.topic] = state
    supervisor.resume_parked_run(
        state.topic,
        broadcast_fn=lambda t, p: None,
        on_done=lambda *a: finished.set(),
    )
    try:
        assert finished.wait(180), agents.kinds()
    finally:
        with supervisor._lock:
            supervisor._registry.clear()

    assert sorted(agents.kinds()[:3]) == ["A", "B", "C"]
    assert agents.kinds()[3:] == ["REVIEWING"], agents.kinds()
    assert C_LINE in parked["landed"]
