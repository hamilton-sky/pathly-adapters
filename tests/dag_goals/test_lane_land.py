"""The goal lands in the person's tree when the drain ends (parallel-lanes, Story 4).

A real `goal-loop` run in process on a temporary git repo (chief-autopilot learnings 12): the
FSM is called in process, and a fake terminal spawn writes into the folder its run id is bound
to (`lane_workspace.folder`), as an agent started there would. `goal-loop` drains through
`isolation: mixed`, so two disjoint tasks run in the project tree and two overlapping ones in
their own worktrees; `supervisor/lane_land.land` applies the integration branch's changes since
its vouched base to the project tree (`git apply`, never a commit) before the join gates run.
When the person's tree moved so the patch does not apply, nothing is applied, the integration
branch is kept and the run parks `lane_landing`.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest

TOPIC = "feat-lane-land"
A_LINE = "A_DONE = True\n"
B_LINE = "export const B_DONE = true;\n"
C_VALUE = "'C'"
D_VALUE = "'D'"

ALL_LANDED = """\
import pathlib, sys
api = pathlib.Path("src/api.py").read_text(encoding="utf-8")
app = pathlib.Path("studio/src/app.tsx").read_text(encoding="utf-8")
shared = pathlib.Path("src/shared.py").read_text(encoding="utf-8")
ok = "A_DONE" in api and "B_DONE" in app and "v02 = 'C'" in shared and "v18 = 'D'" in shared
print("ALL-LANDED" if ok else "MISSING-WORK")
sys.exit(0 if ok else 1)
"""


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    import sky_tower_orchestrator.runner.embeddings as _emb

    monkeypatch.setattr(_emb, "embed_async", lambda *a, **k: None)
    monkeypatch.setattr(_emb, "embed", lambda *a, **k: None)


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
    (root / "studio" / "src" / "app.tsx").write_text("export {};\n", encoding="utf-8")
    shared = "".join(f"v{n:02d} = {n}\n" for n in range(1, 21))
    (root / "src" / "shared.py").write_text(shared, encoding="utf-8")
    (root / ".gitignore").write_text("tower/**/BOARD.json\nEVENTS.jsonl\n")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "test")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "initial")
    (root / "tower" / "features" / TOPIC).mkdir(parents=True)
    return root


def _goal() -> str:
    from sky_tower_orchestrator.db.queries.comms import post_message

    return post_message(
        _conn(),
        board="feature",
        scope=TOPIC,
        from_agent="architect",
        type="goal",
        text="Goal: ship the parser",
    )


def _task(goal: str, text: str, files: list[str]) -> str:
    from sky_tower_orchestrator.db.queries.comms import post_message

    conn = _conn()
    tid = post_message(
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
        "UPDATE comms_messages SET task_status='pending', depends_on='[]' WHERE id=?",
        (tid,),
    )
    conn.commit()
    return tid


def _set_line(folder: Path, n: int, value: str) -> None:
    path = folder / "src" / "shared.py"
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    lines[n - 1] = f"v{n:02d} = {value}\n"
    path.write_text("".join(lines), encoding="utf-8")


def _append(folder: Path, rel: str, text: str) -> None:
    path = folder / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(text)


def _row(tid: str) -> dict:
    found = _conn().execute("SELECT * FROM comms_messages WHERE id=?", (tid,))
    return dict(found.fetchone())


def _run(root: Path, goal: str, steps: dict, monkeypatch) -> tuple:
    """Run `goal-loop` on ``goal``; ``steps[task_id](folder)`` is that task's agent. Returns
    ``(state, on_done result, {task_id: [folder, ...]})``."""
    from sky_tower_orchestrator import fsm_http_client as fhc
    from sky_tower_orchestrator import supervisor
    from sky_tower_orchestrator.db.queries.app_settings import set_setting
    from sky_tower_orchestrator.fsm_ops import next_action
    from sky_tower_orchestrator.fsm_ops_complete import complete_stage
    from sky_tower_orchestrator.supervisor import lane_workspace

    set_setting(_conn(), "code_context.backend", "off")
    monkeypatch.setattr(fhc, "next_action", next_action)
    monkeypatch.setattr(fhc, "complete_stage", complete_stage)
    folders: dict[str, list[str]] = {}
    lock = threading.Lock()

    def fake_spawn(state, instructions, adapter, model, run_id, broadcast_fn, **_):
        if not run_id.startswith("sched-"):
            with lock:
                folders.setdefault("(stage)", []).append(run_id)
            return {"cost_usd": 0.0, "session_id": None}
        task_id = run_id[len("sched-") :].partition("#")[0]
        folder = lane_workspace.folder(run_id, state.project_root)
        with lock:
            folders.setdefault(task_id, []).append(folder)
        step = steps.get(task_id)
        if step is not None:
            step(Path(folder))
        return {"cost_usd": 0.0, "session_id": None, "outcome": "success"}

    monkeypatch.setattr(supervisor, "_run_stage_via_terminal", fake_spawn)
    finished = threading.Event()
    results: dict = {}

    def on_done(run_id, result):
        results.update(result)
        finished.set()

    state = supervisor.start_run(
        topic=TOPIC,
        flow="goal-loop",
        project_root=str(root),
        max_iterations=10,
        max_cost_usd=10.0,
        interactive=False,
        goal_id=goal,
        broadcast_fn=lambda t, p: None,
        on_done=on_done,
    )
    try:
        assert finished.wait(180), f"run did not finish: {state.status} {folders}"
    finally:
        if not finished.is_set():
            supervisor.abort_run(TOPIC)
            finished.wait(30)
        with supervisor._lock:
            supervisor._registry.pop(TOPIC, None)
    return state, results, folders


def _lane(root: Path, goal: str, task: str) -> str:
    return str(root / ".sky-tower" / "lanes" / goal[:8] / task[:8])


def _four(goal: str) -> tuple[dict, dict]:
    ids = {
        "A": _task(goal, "A: add the parser endpoint", ["src/api.py"]),
        "B": _task(goal, "B: show the parser page", ["studio/src/app.tsx"]),
        "C": _task(goal, "C: set the first limit", ["src/shared.py"]),
        "D": _task(goal, "D: set the last limit", ["src/shared.py"]),
    }
    steps = {
        ids["A"]: lambda f: _append(f, "src/api.py", A_LINE),
        ids["B"]: lambda f: _append(f, "studio/src/app.tsx", B_LINE),
        ids["C"]: lambda f: _set_line(f, 2, C_VALUE),
        ids["D"]: lambda f: _set_line(f, 18, D_VALUE),
    }
    return ids, steps


def _landed_everything(root: Path) -> bool:
    shared = (root / "src" / "shared.py").read_text(encoding="utf-8")
    return (
        A_LINE in (root / "src" / "api.py").read_text(encoding="utf-8")
        and B_LINE in (root / "studio" / "src" / "app.tsx").read_text(encoding="utf-8")
        and f"v02 = {C_VALUE}\n" in shared
        and f"v18 = {D_VALUE}\n" in shared
    )


def test_every_task_lands_as_uncommitted_changes_and_the_run_reaches_done(
    tmp_path, monkeypatch
):
    from sky_tower_orchestrator.db.queries.app_settings import set_setting

    root = _project(tmp_path)
    head = _git(root, "rev-parse", "HEAD").strip()
    script = tmp_path / "all_landed.py"
    script.write_text(ALL_LANDED, encoding="utf-8")
    set_setting(_conn(), "verify.test", json.dumps([sys.executable, str(script)]))
    goal = _goal()
    ids, steps = _four(goal)

    state, result, folders = _run(root, goal, steps, monkeypatch)

    assert folders[ids["A"]] == [str(root)]
    assert folders[ids["B"]] == [str(root)]
    assert folders[ids["C"]] == [_lane(root, goal, ids["C"])]
    assert folders[ids["D"]] == [_lane(root, goal, ids["D"])]
    assert state.status == "done", (state.status, state.error_kind, result)
    assert result["status"] == "done", result
    # verify.test passed at the join: no builder was sent TEST_FAILURES.
    assert "(stage)" not in folders, folders
    assert all(_row(t)["task_status"] == "done" for t in ids.values())
    assert _landed_everything(root)
    assert _git(root, "rev-parse", "HEAD").strip() == head
    assert _git(root, "branch", "--show-current").strip() == "main"
    assert _git(root, "diff", "--cached", "--name-only").strip() == ""
    status = _git(root, "status", "--porcelain")
    assert " M src/shared.py" in status and " M src/api.py" in status


def test_a_landing_that_does_not_apply_changes_nothing_and_parks_the_run(
    tmp_path, monkeypatch
):
    from sky_tower_orchestrator.supervisor import lane_land

    root = _project(tmp_path)
    goal = _goal()
    c = _task(goal, "C: set the first limit", ["src/shared.py", "src/c_new.py"])
    d = _task(goal, "D: set the last limit", ["src/shared.py"])
    steps = {
        c: lambda f: (_set_line(f, 2, C_VALUE), _append(f, "src/c_new.py", "N = 1\n")),
        d: lambda f: _set_line(f, 18, D_VALUE),
    }
    real_land = lane_land.land

    def person_edits_first(state, goal_id):
        # The person changed a landed line in their own tree meanwhile.
        _set_line(root, 2, "'PERSON'")
        return real_land(state, goal_id)

    monkeypatch.setattr(lane_land, "land", person_edits_first)

    state, result, folders = _run(root, goal, steps, monkeypatch)

    assert folders[c] == [_lane(root, goal, c)]
    assert state.status == "parked", (state.status, state.error_kind, result)
    assert state.error_kind == "lane_landing"
    assert result["status"] == "parked" and result["error"] == "lane_landing"
    shared = (root / "src" / "shared.py").read_text(encoding="utf-8")
    assert "v02 = 'PERSON'\n" in shared
    assert f"v18 = {D_VALUE}" not in shared
    assert not (root / "src" / "c_new.py").exists()
    # Only the person's edit: the board home (tower/) is the run's own, untracked.
    assert _git(root, "status", "--porcelain", "--", "src", "studio").strip() == (
        "M src/shared.py"
    )
    branch = f"tower/{goal[:8]}/integration"
    assert branch in _git(root, "branch", "--list", branch)
    texts = [
        r["text"] or ""
        for r in _conn()
        .execute("SELECT text FROM comms_messages WHERE type='escalation'")
        .fetchall()
    ]
    assert any(branch in t and "src/shared.py" in t for t in texts), texts


def test_land_with_no_integration_branch_lands_nothing(tmp_path):
    from sky_tower_orchestrator.supervisor import lane_land
    from sky_tower_orchestrator.supervisor.state import RunnerState

    root = _project(tmp_path)
    state = RunnerState(
        topic=TOPIC,
        flow="goal-loop",
        project_root=str(root),
        model="claude-sonnet-4-6",
        timeout=60,
        run_id="run-land-none",
    )
    out = lane_land.land(state, "0123abcd-0000-4000-8000-000000000000")
    assert out["landed"] is True and out["paths"] == []
    assert _git(root, "status", "--porcelain").strip() == ""


def test_the_landing_escalation_never_offers_a_resume_after_a_hand_apply():
    """A hand-applied landing must not be resumed (the resume lands the same work again and
    parks again), so the escalation pairs the hand apply with an abort, not a resume."""
    from types import SimpleNamespace

    from sky_tower_orchestrator.supervisor import lane_land

    record = {
        "branch": "tower/g/integration",
        "paths": ["src/shared.py"],
        "base": "b" * 40,
        "head": "h" * 40,
        "reason": "patch failed",
    }
    text = lane_land.park_text(SimpleNamespace(topic="feat"), record)
    hand = text.index("git apply --3way")
    assert "abort this run" in text[hand:]
    assert "resume-parked" in text[:hand]
    assert "src/shared.py" in text and "tower/g/integration" in text
