"""Proven worktree tasks merge into the goal's integration branch one at a time, behind
`verify.build` (parallel-lanes, Story 3).

A real temporary git repo, the real `fan_out.run_stage` -> `scheduler_loop` -> `drain_frontier`
with `MixedIsolation`, and a fake terminal spawn that writes into the folder its run id is bound
to (`lane_workspace.folder`), as an agent started there would. `supervisor/lane_merge.wrap` commits
a proven worktree task on its branch and merges it with `git merge --no-ff --no-commit` in the
integration worktree; a conflict or a red `verify.build` aborts the merge and fails the attempt
with a `## Merge` section, recuts the task's worktree the first time and parks the run the second.
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
import uuid
from pathlib import Path

import pytest
from _paths import PYTHON
from task_proof_support import row, set_app_setting

from sky_tower_orchestrator.supervisor import fan_out, lane_registry
from sky_tower_orchestrator.supervisor.state import RunnerState

SCOPE = "feat-merge"
RUN = "run-merge"


@pytest.fixture(autouse=True)
def _quiet(_isolate_db, monkeypatch):
    import sky_tower_orchestrator.runner.embeddings as _emb_mod

    monkeypatch.setattr(_emb_mod, "embed_async", lambda *a, **k: None)
    monkeypatch.setattr(_emb_mod, "embed", lambda *a, **k: None)
    set_app_setting("code_context.backend", "off")
    yield
    lane_registry.take_park(RUN)


@pytest.fixture
def goal() -> str:
    return "%s-0000-4000-8000-000000000010" % uuid.uuid4().hex[:8]


def _git(folder, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=str(folder),
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "src" / "shared.py").write_text("s = 1\n", encoding="utf-8")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "first")
    return root


def _state(root: Path, goal: str) -> RunnerState:
    storage = root / "tower" / "features" / SCOPE
    storage.mkdir(parents=True, exist_ok=True)
    state = RunnerState(
        topic=SCOPE,
        flow="goal-loop",
        project_root=str(root),
        model="claude-sonnet-4-6",
        timeout=60,
        run_id=RUN,
        current_state="DRAINING",
    )
    state.storage_path = str(storage)
    state.goal_id = goal
    state.board_scope = SCOPE
    return state


def _task(goal: str, text: str, files) -> str:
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
        goal_id=goal,
    )
    conn.execute(
        "UPDATE comms_messages SET task_status='pending', depends_on=? WHERE id=?",
        (json.dumps([]), mid),
    )
    conn.commit()
    return mid


class Agent:
    """A fake terminal spawn: `steps[task_id][n - 1](folder)` runs on attempt `n`."""

    def __init__(self, steps: dict) -> None:
        self.steps = steps
        self.prompts: dict[str, list[str]] = {}
        self.folders: dict[str, list[str]] = {}

    def __call__(self, state, instructions, adapter, model, run_id, broadcast_fn, **kw):
        from sky_tower_orchestrator.supervisor import lane_workspace

        task_id, _, number = run_id[len("sched-") :].partition("#")
        folder = lane_workspace.folder(run_id, state.project_root)
        self.prompts.setdefault(task_id, []).append(instructions)
        self.folders.setdefault(task_id, []).append(folder)
        steps = self.steps.get(task_id, [])
        if int(number) <= len(steps):
            steps[int(number) - 1](Path(folder))
        return {"outcome": "success", "cost_usd": 0.0}


def _writes(path: str, text: str, before=None):
    def step(folder: Path) -> None:
        if before is not None:
            before(folder)
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    return step


def _drain(monkeypatch, root: Path, goal: str, config: dict, agent: Agent):
    import sky_tower_orchestrator.supervisor as _sup

    monkeypatch.setattr(_sup, "_run_stage_via_terminal", agent)
    state = _state(root, goal)
    result = fan_out.run_stage(
        state,
        {"states": ["DRAINING", "DONE"], "parallel_states": {"DRAINING": config}},
        "DRAINING",
        "x",
        "claude",
        "m",
        RUN,
        lambda *_a, **_k: None,
    )
    return state, result


def _integration(goal: str) -> str:
    return "tower/%s/integration" % goal[:8]


def _merges(root: Path, goal: str) -> list[str]:
    log = _git(root, "log", "--format=%s", _integration(goal))
    return [line for line in log.splitlines() if line.startswith("tower: merge task")]


def _wait_merged(goal: str, task_id: str):
    """A step's `before`: wait until `task_id`'s merge committed."""

    def wait(_folder: Path) -> None:
        deadline = time.monotonic() + 60
        while (task_id, "merged") not in lane_registry.merge_history(goal):
            assert time.monotonic() < deadline, "the first task never merged"
            time.sleep(0.05)

    return wait


def test_two_worktree_tasks_merge_one_at_a_time_and_both_reach_the_integration_branch(
    monkeypatch, tmp_path, goal
):
    root = _repo(tmp_path)
    set_app_setting("verify.build", '%s -c "import time; time.sleep(0.5)"' % PYTHON)
    one = _task(goal, "one", ["src/one.py"])
    two = _task(goal, "two", ["src/two.py"])
    barrier = threading.Barrier(2)
    agent = Agent(
        {
            one: [_writes("src/one.py", "one = 1\n", lambda _f: barrier.wait(30))],
            two: [_writes("src/two.py", "two = 2\n", lambda _f: barrier.wait(30))],
        }
    )

    _drain(monkeypatch, root, goal, {"isolation": "worktree"}, agent)

    assert row(one)["task_status"] == "done" and row(two)["task_status"] == "done"
    steps = [
        (task, step)
        for task, step in lane_registry.merge_history(goal)
        if step in ("merging", "merged")
    ]
    assert len(steps) == 4
    first, second = steps[0][0], steps[2][0]
    assert {first, second} == {one, two}
    assert steps == [
        (first, "merging"),
        (first, "merged"),
        (second, "merging"),
        (second, "merged"),
    ]
    assert {(one, "waiting"), (two, "waiting")} <= set(
        lane_registry.merge_history(goal)
    )
    assert lane_registry.merge_queue(goal) == []
    branch = _integration(goal)
    assert _git(root, "show", f"{branch}:src/one.py") == "one = 1\n"
    assert _git(root, "show", f"{branch}:src/two.py") == "two = 2\n"
    assert sorted(_merges(root, goal)) == sorted(
        [f"tower: merge task {one}", f"tower: merge task {two}"]
    )
    assert not (root / "src" / "one.py").exists()


def test_a_red_verify_build_leaves_the_integration_head_and_fails_with_a_merge_section(
    monkeypatch, tmp_path, goal
):
    root = _repo(tmp_path)
    set_app_setting(
        "verify.build",
        "%s -c \"import sys; print('build-red-marker'); sys.exit(7)\"" % PYTHON,
    )
    tid = _task(goal, "one", ["src/one.py"])
    agent = Agent({tid: [_writes("src/one.py", "one = 1\n")] * 3})

    _drain(monkeypatch, root, goal, {"isolation": "worktree"}, agent)

    assert _merges(root, goal) == []
    shown = subprocess.run(
        ["git", "show", f"{_integration(goal)}:src/one.py"],
        cwd=str(root),
        capture_output=True,
    )
    assert shown.returncode != 0
    reason = row(tid)["fail_reason"]
    assert "## Merge" in reason and "build-red-marker" in reason
    integrate = root / ".sky-tower" / "lanes" / goal[:8] / "integrate"
    assert _git(integrate, "status", "--porcelain", "--untracked-files=no") == ""


def test_a_conflict_fails_the_first_attempt_and_the_retry_runs_on_the_new_head(
    monkeypatch, tmp_path, goal
):
    root = _repo(tmp_path)
    first = _task(goal, "first", ["src/shared.py"])
    second = _task(goal, "second", ["src/shared.py"])
    seen: list[str] = []

    def remember(folder: Path) -> None:
        seen.append((folder / "src" / "shared.py").read_text(encoding="utf-8"))

    agent = Agent(
        {
            first: [_writes("src/shared.py", "s = 'a'\n")],
            second: [
                _writes("src/shared.py", "s = 'b'\n", _wait_merged(goal, first)),
                _writes("src/shared.py", "s = 'b'\n", remember),
            ],
        }
    )

    state, _ = _drain(monkeypatch, root, goal, {"isolation": "mixed"}, agent)

    assert row(first)["task_status"] == "done"
    assert row(second)["task_status"] == "done"
    assert len(agent.prompts[second]) == 2
    assert "## Merge" in agent.prompts[second][1]
    assert "src/shared.py" in agent.prompts[second][1]
    assert seen == ["s = 'a'\n"], "the retry's worktree is cut from the new head"
    assert _git(root, "show", f"{_integration(goal)}:src/shared.py") == "s = 'b'\n"
    assert state.status != "parked"
    assert lane_registry.take_park(RUN) is None


def test_a_second_conflict_of_the_same_task_parks_the_run_for_a_human(
    monkeypatch, tmp_path, goal
):
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.supervisor.orchestrator_stage import (
        _resolve_stage_supervised,
    )

    root = _repo(tmp_path)
    first = _task(goal, "first", ["src/shared.py"])
    second = _task(goal, "second", ["src/shared.py"])
    integrate = root / ".sky-tower" / "lanes" / goal[:8] / "integrate"

    def plant(_folder: Path) -> None:
        (integrate / "src" / "shared.py").write_text("s = 'z'\n", encoding="utf-8")
        _git(integrate, "commit", "-q", "-am", "someone else")

    agent = Agent(
        {
            first: [_writes("src/shared.py", "s = 'a'\n")],
            second: [
                _writes("src/shared.py", "s = 'b'\n", _wait_merged(goal, first)),
                _writes("src/shared.py", "s = 'b'\n", plant),
                _writes("src/shared.py", "s = 'b'\n"),
            ],
        }
    )

    state, _ = _drain(monkeypatch, root, goal, {"isolation": "mixed"}, agent)
    assert len(agent.prompts[second]) == 2, "no attempt is claimed after the park"
    assert (
        _resolve_stage_supervised(state, "goal-loop", SCOPE, str(root), "m", None, None)
        is None
    )

    assert state.status == "parked"
    assert state.error_kind == "lane_merge"
    branch = "tower/%s/%s" % (goal[:8], second[:8])
    escalations = (
        get_db()
        .execute(
            "SELECT text FROM comms_messages WHERE to_agent='human' AND type='escalation'"
        )
        .fetchall()
    )
    assert len(escalations) == 1
    assert branch in escalations[0][0] and second in escalations[0][0]
    assert Path(agent.folders[second][1]).is_dir(), "the worktree is kept"
    assert lane_registry.take_park(RUN) is None


def test_a_worktree_task_that_changed_nothing_completes_without_a_merge_commit(
    monkeypatch, tmp_path, goal
):
    root = _repo(tmp_path)
    tid = _task(goal, "nothing to do", ["src/one.py"])

    _drain(monkeypatch, root, goal, {"isolation": "worktree"}, Agent({}))

    assert row(tid)["task_status"] == "done"
    assert _merges(root, goal) == []
    assert (tid, "merging") not in lane_registry.merge_history(goal)


def test_a_refused_lease_fails_without_spawning_and_parks(tmp_path, goal):
    from sky_tower_orchestrator.supervisor import lane_merge

    root = _repo(tmp_path)
    state = _state(root, goal)
    task_id = "deadbeef-1111"
    key = "sched-%s#1" % task_id
    lane_registry.add(
        key,
        {
            "run_id": RUN,
            "project_root": str(root),
            "goal_id": goal,
            "task_id": task_id,
            "files": ["src/shared.py"],
            "place": lane_registry.SHARED,
            "path": str(root),
            "branch": "",
        },
    )
    lane_registry.refuse(key, "refreshing the integration branch conflicted")
    called = []
    try:
        result = lane_merge.wrap(lambda *a, **k: called.append(a))(
            state, "p", "claude", "m", key, None
        )
    finally:
        lane_registry.remove(key)

    assert called == []
    assert result["outcome"] == "failed" and "## Merge" in result["error"]
    parked = lane_registry.take_park(RUN)
    assert parked["task_id"] == task_id
    assert parked["branch"] == "tower/%s/%s" % (goal[:8], task_id[:8])
    assert "conflicted" in parked["reason"]


def test_lane_git_commits_a_stopped_merge(tmp_path):
    from sky_tower_orchestrator.supervisor import lane_git

    root = _repo(tmp_path)
    _git(root, "checkout", "-q", "-b", "side")
    (root / "src" / "side.py").write_text("x = 1\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "side")
    _git(root, "checkout", "-q", "main")

    merged = lane_git.merge(str(root), "side", "m", commit=False)
    assert merged is not None and merged.returncode == 0
    done = lane_git.commit_merge(str(root), "tower: merge task side")

    assert done is not None and done.returncode == 0
    assert _git(root, "log", "-1", "--format=%s %p").startswith(
        "tower: merge task side "
    )
    assert len(_git(root, "log", "-1", "--format=%p").split()) == 2
