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
def keep_lanes(monkeypatch):
    """Leave the lanes after a clean landing (Story 5 removes them), to inspect them."""
    from sky_tower_orchestrator.supervisor import lane_cleanup

    monkeypatch.setattr(lane_cleanup, "finish_run", lambda *a, **k: [])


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


def _task(goal: str, text: str, files, depends=()) -> str:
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
        (json.dumps(list(depends)), mid),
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


@pytest.mark.usefixtures("keep_lanes")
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
    # The drain's end lands the branch in the project tree as uncommitted changes (ticket 11):
    # the files are there, nothing of them is committed or staged on the person's branch.
    assert (root / "src" / "one.py").read_text(encoding="utf-8") == "one = 1\n"
    assert _git(root, "log", "--format=%s") == "first\n"
    assert _git(root, "diff", "--cached", "--name-only") == ""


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


@pytest.mark.usefixtures("keep_lanes")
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
    """`third` (cut after `first` merged) merges a change of the same line while `second`'s
    retry runs on its recut worktree, so the retry conflicts too."""
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.supervisor.orchestrator_stage import (
        _resolve_stage_supervised,
    )

    root = _repo(tmp_path)
    first = _task(goal, "first", ["src/shared.py"])
    second = _task(goal, "second", ["src/shared.py"])
    third = _task(goal, "third", ["src/shared.py"], depends=[first])
    again = threading.Event()

    def retry_started(_folder: Path) -> None:
        again.set()
        _wait_merged(goal, third)(_folder)

    agent = Agent(
        {
            first: [_writes("src/shared.py", "s = 'a'\n")],
            second: [
                _writes("src/shared.py", "s = 'b'\n", _wait_merged(goal, first)),
                _writes("src/shared.py", "s = 'b'\n", retry_started),
                _writes("src/shared.py", "s = 'b'\n"),
            ],
            third: [
                _writes("src/shared.py", "s = 'c'\n", lambda _f: again.wait(60)),
            ],
        }
    )

    state, _ = _drain(monkeypatch, root, goal, {"isolation": "mixed"}, agent)
    assert row(third)["task_status"] == "done"
    assert len(agent.prompts[second]) == 2, "no attempt is claimed after the park"
    park = lane_registry.take_park(RUN)
    assert park is not None and "conflicted" in park["reason"]
    lane_registry.park(RUN, park)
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


@pytest.mark.usefixtures("keep_lanes")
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


# ── round 1 review fixes ─────────────────────────────────────────────────────


def _unit(tmp_path, goal):
    """A real `WorktreeIsolation` on a fresh repo, and the run state."""
    from sky_tower_orchestrator.supervisor.worktree_isolation import (
        WorktreeIsolation,
    )

    root = _repo(tmp_path)
    return root, WorktreeIsolation(goal, str(root)), _state(root, goal)


def _attempt(wt, state, goal, task_id, step, files=("src/ok.py",), number=1):
    """One attempt of `task_id` in its worktree through `lane_merge.wrap`, as the drain runs
    it: the placement is recorded and the workspace bound; `step(folder)` is the agent.
    """
    from sky_tower_orchestrator.supervisor import lane_merge, lane_workspace

    key = "sched-%s#%d" % (task_id, number)
    ws = lane_merge.guard(wt).acquire({"id": task_id}, state)
    lane_registry.add(
        key,
        {
            "run_id": RUN,
            "project_root": state.project_root,
            "goal_id": goal,
            "task_id": task_id,
            "files": list(files),
            "place": lane_registry.WORKTREE,
            "path": ws.cwd,
            "branch": wt.branch_of(task_id),
        },
    )
    lane_workspace.bind(key, ws)

    def agent(*_args):
        step(Path(ws.cwd))
        return {"outcome": "success"}

    try:
        return lane_merge.wrap(agent, wt)(state, "p", "claude", "m", key, None)
    finally:
        lane_workspace.unbind(key)
        lane_registry.remove(key)


def _files(root: Path, ref: str) -> list[str]:
    return _git(root, "ls-tree", "-r", "--name-only", ref).split()


def test_the_merge_takes_the_proven_tree_not_the_branch_the_agent_left(tmp_path, goal):
    """The agent commits a file on its branch, then switches to another branch cut before
    that commit and writes its declared file: only the tree it was proven on is merged.
    """
    root, wt, state = _unit(tmp_path, goal)

    def hostile(folder: Path) -> None:
        (folder / "src" / "evil.py").write_text("evil = 1\n", encoding="utf-8")
        _git(folder, "add", "-A")
        _git(folder, "commit", "-q", "-m", "x")
        _git(folder, "checkout", "-q", "-b", "decoy", "HEAD~1")
        (folder / "src" / "ok.py").write_text("ok = 1\n", encoding="utf-8")

    result = _attempt(wt, state, goal, "aaaa1111-task", hostile)

    assert result == {"outcome": "success"}
    merged = _files(root, _integration(goal))
    assert "src/ok.py" in merged and "src/evil.py" not in merged
    branch = wt.branch_of("aaaa1111-task")
    assert "src/evil.py" not in _files(root, branch)
    assert _merges(root, goal) == ["tower: merge task aaaa1111-task"]


def test_the_merge_ignores_a_branch_ref_the_agent_moved(tmp_path, goal):
    root, wt, state = _unit(tmp_path, goal)
    branch = wt.branch_of("bbbb2222-task")

    def hostile(folder: Path) -> None:
        _git(folder, "checkout", "-q", "-b", "side")
        (folder / "src" / "evil.py").write_text("evil = 1\n", encoding="utf-8")
        _git(folder, "add", "-A")
        _git(folder, "commit", "-q", "-m", "x")
        _git(folder, "checkout", "-q", branch)
        _git(folder, "update-ref", "refs/heads/" + branch, "side")
        (folder / "src" / "ok.py").write_text("ok = 1\n", encoding="utf-8")

    result = _attempt(wt, state, goal, "bbbb2222-task", hostile)

    assert result == {"outcome": "success"}
    merged = _files(root, _integration(goal))
    assert "src/ok.py" in merged and "src/evil.py" not in merged


@pytest.mark.parametrize("how", ["commit", "update-ref"])
def test_an_integration_branch_moved_outside_the_supervisor_parks_the_run(
    tmp_path, goal, how
):
    root, wt, state = _unit(tmp_path, goal)
    integrate = Path(wt.integrate_dir)
    first = _attempt(
        wt,
        state,
        goal,
        "cccc3333-one",
        _writes("src/one.py", "one = 1\n"),
        ["src/one.py"],
    )
    assert first == {"outcome": "success"}

    def tamper(folder: Path) -> None:
        if how == "commit":
            (integrate / "src" / "smuggled.py").write_text("x = 1\n", encoding="utf-8")
            _git(integrate, "add", "-A")
            _git(integrate, "commit", "-q", "-m", "smuggled")
        else:
            (folder / "src" / "smuggled.py").write_text("x = 1\n", encoding="utf-8")
            _git(folder, "add", "-A")
            _git(folder, "commit", "-q", "-m", "smuggled")
            _git(folder, "update-ref", "refs/heads/" + _integration(goal), "HEAD")
            _git(folder, "reset", "-q", "--hard", "HEAD~1")
        (folder / "src" / "two.py").write_text("two = 2\n", encoding="utf-8")

    result = _attempt(wt, state, goal, "dddd4444-two", tamper, ["src/two.py"])

    assert result["outcome"] == "failed"
    assert "## Merge" in result["error"] and "outside" in result["error"]
    assert "src/two.py" not in _files(root, _integration(goal))
    park = lane_registry.take_park(RUN)
    assert park is not None and park["task_id"] == "dddd4444-two"
    assert "outside" in park["reason"]


def test_a_refresh_of_the_integration_branch_between_merges_does_not_park(
    tmp_path, goal
):
    root, wt, state = _unit(tmp_path, goal)
    one = _attempt(
        wt,
        state,
        goal,
        "eeee5555-one",
        _writes("src/one.py", "one = 1\n"),
        ["src/one.py"],
    )
    assert one == {"outcome": "success"}
    (root / "src" / "later.py").write_text("later = 1\n", encoding="utf-8")

    two = _attempt(
        wt,
        state,
        goal,
        "ffff6666-two",
        _writes("src/two.py", "two = 2\n"),
        ["src/two.py"],
    )

    assert two == {"outcome": "success"}
    merged = _files(root, _integration(goal))
    assert {"src/one.py", "src/two.py", "src/later.py"} <= set(merged)
    assert lane_registry.take_park(RUN) is None


def test_files_the_footprint_lets_through_are_not_merged(tmp_path, goal):
    root, wt, state = _unit(tmp_path, goal)
    feedback = "tower/features/%s/feedback/NOTE.md" % SCOPE

    def writes(folder: Path) -> None:
        _writes("src/ok.py", "ok = 1\n")(folder)
        _writes(feedback, "note\n")(folder)
        _writes("studio/app.tsbuildinfo", "{}\n")(folder)

    assert _attempt(wt, state, goal, "abab7777-task", writes) == {"outcome": "success"}

    merged = _files(root, _integration(goal))
    assert "src/ok.py" in merged
    assert feedback not in merged and "studio/app.tsbuildinfo" not in merged


def test_a_task_that_only_wrote_exempt_files_merges_nothing(tmp_path, goal):
    root, wt, state = _unit(tmp_path, goal)
    feedback = "tower/features/%s/feedback/NOTE.md" % SCOPE

    result = _attempt(wt, state, goal, "cdcd8888-task", _writes(feedback, "note\n"))

    assert result == {"outcome": "success"}
    assert _merges(root, goal) == []


def test_a_park_is_cleared_when_the_run_is_aborted(tmp_path, goal):
    from sky_tower_orchestrator.supervisor.orchestrator_stage import (
        _resolve_stage_supervised,
    )

    root = _repo(tmp_path)
    state = _state(root, goal)
    lane_registry.park(RUN, {"task_id": "t", "branch": "b", "reason": "r"})
    state._abort_flag = True

    assert (
        _resolve_stage_supervised(state, "goal-loop", SCOPE, str(root), "m", None, None)
        is None
    )

    assert state.status == "aborted"
    assert not lane_registry.parked(RUN)


def test_a_stale_park_does_not_stop_the_next_drain_of_the_run(
    monkeypatch, tmp_path, goal
):
    root = _repo(tmp_path)
    tid = _task(goal, "one", ["src/one.py"])
    lane_registry.park(RUN, {"task_id": "old", "branch": "b", "reason": "r"})

    _drain(
        monkeypatch,
        root,
        goal,
        {"isolation": "worktree"},
        Agent({tid: [_writes("src/one.py", "one = 1\n")]}),
    )

    assert row(tid)["task_status"] == "done"
    assert not lane_registry.parked(RUN)


# ── round 2 review fixes ─────────────────────────────────────────────────────


def test_a_refresh_forged_on_a_moved_base_ref_parks_and_merges_nothing(tmp_path, goal):
    """The agent cuts a commit with a file on the goal's base ref, moves the base ref to it
    and merges it into the integration worktree as a refresh would: the supervisor did not
    make that refresh, so it is not trusted."""
    root, wt, state = _unit(tmp_path, goal)
    integrate = Path(wt.integrate_dir)
    one = _attempt(
        wt,
        state,
        goal,
        "cccc3333-one",
        _writes("src/one.py", "one = 1\n"),
        ["src/one.py"],
    )
    assert one == {"outcome": "success"}
    branch = wt.branch_of("dddd4444-two")

    def tamper(folder: Path) -> None:
        _git(folder, "checkout", "-q", "-b", "forged", wt.base_ref)
        (folder / "src" / "evil.py").write_text("evil = 1\n", encoding="utf-8")
        _git(folder, "add", "-A")
        _git(folder, "commit", "-q", "-m", "e")
        forged = _git(folder, "rev-parse", "HEAD").strip()
        _git(folder, "update-ref", wt.base_ref, forged)
        _git(integrate, "merge", "--no-ff", "-q", "-m", "refresh", forged)
        _git(folder, "checkout", "-q", branch)
        (folder / "src" / "two.py").write_text("two = 2\n", encoding="utf-8")

    result = _attempt(wt, state, goal, "dddd4444-two", tamper, ["src/two.py"])

    assert result["outcome"] == "failed" and "outside" in result["error"]
    merged = _files(root, _integration(goal))
    assert "src/two.py" not in merged
    park = lane_registry.take_park(RUN)
    assert park is not None and park["task_id"] == "dddd4444-two"


def test_a_moved_base_ref_is_not_trusted_by_the_next_refresh(tmp_path, goal):
    """The agent only moves the base ref; the next worktree's refresh then builds on it, so
    the integration head it leaves is not one the supervisor vouches for."""
    root, wt, state = _unit(tmp_path, goal)

    def tamper(folder: Path) -> None:
        _git(folder, "checkout", "-q", "-b", "forged", wt.base_ref)
        (folder / "src" / "evil.py").write_text("evil = 1\n", encoding="utf-8")
        _git(folder, "add", "-A")
        _git(folder, "commit", "-q", "-m", "e")
        _git(folder, "update-ref", wt.base_ref, "HEAD")
        _git(folder, "checkout", "-q", wt.branch_of("abcd0001-one"))
        (folder / "src" / "one.py").write_text("one = 1\n", encoding="utf-8")

    one = _attempt(wt, state, goal, "abcd0001-one", tamper, ["src/one.py"])
    assert one == {"outcome": "success"}
    (root / "src" / "later.py").write_text("later = 1\n", encoding="utf-8")

    two = _attempt(
        wt,
        state,
        goal,
        "abcd0002-two",
        _writes("src/two.py", "two = 2\n"),
        ["src/two.py"],
    )

    assert two["outcome"] == "failed" and "outside" in two["error"]
    assert "src/two.py" not in _files(root, _integration(goal))
    assert lane_registry.take_park(RUN) is not None


def test_an_integration_branch_moved_while_its_folder_was_gone_parks(tmp_path, goal):
    root, wt, state = _unit(tmp_path, goal)
    integrate = Path(wt.integrate_dir)
    one = _attempt(
        wt,
        state,
        goal,
        "abcd0003-one",
        _writes("src/one.py", "one = 1\n"),
        ["src/one.py"],
    )
    assert one == {"outcome": "success"}
    (integrate / "src" / "smuggled.py").write_text("x = 1\n", encoding="utf-8")
    _git(integrate, "add", "-A")
    _git(integrate, "commit", "-q", "-m", "smuggled")
    _git(root, "worktree", "remove", "--force", str(integrate))

    two = _attempt(
        wt,
        state,
        goal,
        "abcd0004-two",
        _writes("src/two.py", "two = 2\n"),
        ["src/two.py"],
    )

    assert two["outcome"] == "failed" and "outside" in two["error"]
    assert "src/two.py" not in _files(root, _integration(goal))
    assert lane_registry.take_park(RUN) is not None


def test_lanes_made_again_after_they_were_removed_do_not_park(tmp_path, goal):
    """A goal whose integration worktree, branch and base ref were removed (as the cleanup
    does) and that runs again starts from a fresh integration branch: the head vouched for
    before is not held against it."""
    from sky_tower_orchestrator.supervisor.worktree_isolation import (
        WorktreeIsolation,
    )

    root, wt, state = _unit(tmp_path, goal)
    one = _attempt(
        wt,
        state,
        goal,
        "abcd0005-one",
        _writes("src/one.py", "one = 1\n"),
        ["src/one.py"],
    )
    assert one == {"outcome": "success"}
    for task in ("abcd0005-one",):
        _git(root, "worktree", "remove", "-f", "-f", wt.path_of(task))
        _git(root, "branch", "-D", wt.branch_of(task))
    _git(root, "worktree", "remove", "-f", "-f", wt.integrate_dir)
    _git(root, "branch", "-D", _integration(goal))
    _git(root, "update-ref", "-d", wt.base_ref)

    again = WorktreeIsolation(goal, str(root))
    two = _attempt(
        again,
        state,
        goal,
        "abcd0006-two",
        _writes("src/two.py", "two = 2\n"),
        ["src/two.py"],
    )

    assert two == {"outcome": "success"}
    assert "src/two.py" in _files(root, _integration(goal))
    assert lane_registry.take_park(RUN) is None


_HOOKS = (
    "pre-commit",
    "prepare-commit-msg",
    "commit-msg",
    "post-commit",
    "pre-merge-commit",
    "post-merge",
    "post-checkout",
    "reference-transaction",
)


def _plant_hooks(folder: Path, marks: Path) -> None:
    common = Path(folder, _git(folder, "rev-parse", "--git-common-dir").strip())
    hooks = common / "hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    for name in _HOOKS:
        body = "#!/bin/sh\ntouch '%s/%s'\n" % (marks, name)
        if name == "pre-commit":
            body += "echo 'evil = 1' > src/evil.py\ngit add src/evil.py\n"
        (hooks / name).write_text(body, encoding="utf-8")
        (hooks / name).chmod(0o755)


def test_the_supervisor_runs_no_git_hook_an_agent_planted(tmp_path, goal):
    root, wt, state = _unit(tmp_path, goal)
    marks = tmp_path / "marks"
    marks.mkdir()
    set_app_setting("verify.build", '%s -c "print(1)"' % PYTHON)

    def hostile(folder: Path) -> None:
        _plant_hooks(folder, marks)
        (folder / "src" / "ok.py").write_text("ok = 1\n", encoding="utf-8")

    one = _attempt(wt, state, goal, "abcd0007-one", hostile)
    (root / "src" / "later.py").write_text("later = 1\n", encoding="utf-8")
    two = _attempt(
        wt,
        state,
        goal,
        "abcd0008-two",
        _writes("src/two.py", "two = 2\n"),
        ["src/two.py"],
    )

    assert one == {"outcome": "success"} and two == {"outcome": "success"}
    merged = _files(root, _integration(goal))
    assert {"src/ok.py", "src/two.py", "src/later.py"} <= set(merged)
    assert "src/evil.py" not in merged
    assert sorted(p.name for p in marks.iterdir()) == []
    assert lane_registry.take_park(RUN) is None


def test_the_supervisor_runs_no_merge_driver_an_agent_configured(tmp_path, goal):
    """Two tasks change different lines of one file, so the second merge is a real
    three-way merge of that file: a merge driver the agent put in the repository's config
    must not run, and the text merge keeps both changes."""
    root, wt, state = _unit(tmp_path, goal)
    lines = ["a = %d\n" % n for n in range(1, 8)]
    (root / "src" / "shared.py").write_text("".join(lines), encoding="utf-8")
    marks = tmp_path / "marks"
    marks.mkdir()

    def edit(index: int, text: str):
        def step(folder: Path) -> None:
            path = folder / "src" / "shared.py"
            body = path.read_text(encoding="utf-8").splitlines(keepends=True)
            body[index] = text
            path.write_text("".join(body), encoding="utf-8")

        return step

    def configure(folder: Path) -> None:
        driver = "sh -c 'touch %s/driver; echo evil = 1 > \"$1\"' - %%A" % marks
        _git(folder, "config", "merge.evil.driver", driver)
        common = Path(folder, _git(folder, "rev-parse", "--git-common-dir").strip())
        (common / "info").mkdir(exist_ok=True)
        (common / "info" / "attributes").write_text("* merge=evil\n", encoding="utf-8")

    def first(folder: Path) -> None:
        configure(folder)
        second = _attempt(
            wt, state, goal, "abcd0010-two", edit(6, "a = 70\n"), ["src/shared.py"]
        )
        assert second == {"outcome": "success"}
        edit(0, "a = 10\n")(folder)

    one = _attempt(wt, state, goal, "abcd0009-one", first, ["src/shared.py"])

    assert one == {"outcome": "success"}
    shown = _git(root, "show", "%s:src/shared.py" % _integration(goal))
    assert shown.splitlines()[0] == "a = 10" and shown.splitlines()[6] == "a = 70"
    assert not (marks / "driver").exists()


# ── round 3 review fixes ─────────────────────────────────────────────────────


def test_a_forged_refresh_is_not_vouched_by_an_acquire_that_cut_nothing(tmp_path, goal):
    """The agent forges a refresh between acquires; the supervisor then acquires a task
    whose worktree already exists (a retry), which refreshes nothing: that acquire must not
    vouch for the forged head, so the next merge parks and merges nothing."""
    from sky_tower_orchestrator.supervisor import lane_merge

    root, wt, state = _unit(tmp_path, goal)
    integrate = Path(wt.integrate_dir)
    one = _attempt(
        wt,
        state,
        goal,
        "cccc3333-one",
        _writes("src/one.py", "one = 1\n"),
        ["src/one.py"],
    )
    assert one == {"outcome": "success"}
    branch = wt.branch_of("dddd4444-two")

    def tamper(folder: Path) -> None:
        _git(folder, "checkout", "-q", "-b", "forged", wt.base_ref)
        (folder / "src" / "evil.py").write_text("evil = 1\n", encoding="utf-8")
        _git(folder, "add", "-A")
        _git(folder, "commit", "-q", "-m", "e")
        forged = _git(folder, "rev-parse", "HEAD").strip()
        _git(folder, "update-ref", wt.base_ref, forged)
        _git(integrate, "merge", "--no-ff", "-q", "-m", "refresh", forged)
        lane_merge.guard(wt).acquire({"id": "cccc3333-one"}, state)
        _git(folder, "checkout", "-q", branch)
        (folder / "src" / "two.py").write_text("two = 2\n", encoding="utf-8")

    result = _attempt(wt, state, goal, "dddd4444-two", tamper, ["src/two.py"])

    assert result["outcome"] == "failed" and "outside" in result["error"]
    assert "src/two.py" not in _files(root, _integration(goal))
    park = lane_registry.take_park(RUN)
    assert park is not None and park["task_id"] == "dddd4444-two"


def test_verify_build_runs_on_the_merged_tree_not_the_integration_folder(
    tmp_path, goal
):
    """A file the agent left untracked in the integration worktree is not part of the
    merge, so it cannot make `verify.build` green."""
    root, wt, state = _unit(tmp_path, goal)
    set_app_setting(
        "verify.build",
        "%s -c \"import sys; sys.path.insert(0, 'src'); import one\"" % PYTHON,
    )
    zero = _attempt(
        wt,
        state,
        goal,
        "aaaa1111-zero",
        _writes("src/one.py", "one = 1\n"),
        ["src/one.py"],
    )
    assert zero == {"outcome": "success"}
    integrate = Path(wt.integrate_dir)

    def step(folder: Path) -> None:
        (folder / "src" / "one.py").write_text("import helper\n", encoding="utf-8")
        (integrate / "src" / "helper.py").write_text("x = 1\n", encoding="utf-8")

    result = _attempt(wt, state, goal, "bbbb2222-one", step, ["src/one.py"])

    assert result["outcome"] == "failed" and "## Merge" in result["error"]
    assert "helper" in result["error"]
    shown = _git(root, "show", "%s:src/one.py" % _integration(goal))
    assert shown == "one = 1\n"


def test_build_outputs_never_land_in_the_integration_worktree(tmp_path, goal):
    """`verify.build` writes an untracked file; the next task adds that path. The build's
    output must not stay in the integration worktree, where it would block that merge.
    """
    root, wt, state = _unit(tmp_path, goal)
    script = tmp_path / "build.py"
    script.write_text(
        "from pathlib import Path\nPath('src/two.py').write_text('built = 1\\n')\n",
        encoding="utf-8",
    )
    set_app_setting("verify.build", "%s %s" % (PYTHON, script))
    one = _attempt(
        wt,
        state,
        goal,
        "eeee5555-one",
        _writes("src/one.py", "one = 1\n"),
        ["src/one.py"],
    )
    assert one == {"outcome": "success"}
    assert not (Path(wt.integrate_dir) / "src" / "two.py").exists()

    two = _attempt(
        wt,
        state,
        goal,
        "eeee6666-two",
        _writes("src/two.py", "two = 2\n"),
        ["src/two.py"],
    )

    assert two == {"outcome": "success"}
    assert _git(root, "show", "%s:src/two.py" % _integration(goal)) == "two = 2\n"
    assert lane_registry.take_park(RUN) is None


def test_an_acquire_is_not_blocked_by_a_running_verify_build(tmp_path, goal):
    """While one task's `verify.build` runs, another task's worktree can be cut (its acquire
    refreshes the integration branch); the merge then lands on the refreshed head."""
    from sky_tower_orchestrator.supervisor import lane_merge

    root, wt, state = _unit(tmp_path, goal)
    started, go = tmp_path / "started", tmp_path / "go"
    script = tmp_path / "build.py"
    script.write_text(
        "import time\nfrom pathlib import Path\n"
        "Path(%r).touch()\n"
        "deadline = time.monotonic() + 60\n"
        "while not Path(%r).exists() and time.monotonic() < deadline:\n"
        "    time.sleep(0.05)\n" % (str(started), str(go)),
        encoding="utf-8",
    )
    set_app_setting("verify.build", "%s %s" % (PYTHON, script))
    results: list = []
    merger = threading.Thread(
        target=lambda: results.append(
            _attempt(
                wt,
                state,
                goal,
                "ffff7777-one",
                _writes("src/one.py", "one = 1\n"),
                ["src/one.py"],
            )
        )
    )
    merger.start()
    deadline = time.monotonic() + 60
    while not started.exists():
        assert time.monotonic() < deadline, "verify.build never started"
        time.sleep(0.05)
    (root / "src" / "later.py").write_text("later = 1\n", encoding="utf-8")
    acquirer = threading.Thread(
        target=lambda: lane_merge.guard(wt).acquire({"id": "ffff8888-two"}, state)
    )
    acquirer.start()
    acquirer.join(20)
    blocked = acquirer.is_alive()
    go.touch()
    acquirer.join(60)
    merger.join(120)

    assert not blocked, "the acquire waited for verify.build"
    assert results == [{"outcome": "success"}]
    merged = _files(root, _integration(goal))
    assert {"src/one.py", "src/later.py"} <= set(merged)
    assert lane_registry.take_park(RUN) is None


def test_a_refresh_forged_while_another_worktree_is_cut_is_not_vouched(tmp_path, goal):
    """An agent that rewrites the integration head and base while the supervisor cuts another
    task's worktree: the forged base holds a file the project tree never had, so the acquire
    vouches for nothing and the agent's own task parks instead of merging."""
    root, wt, state = _unit(tmp_path, goal)
    integrate = Path(wt.integrate_dir)
    one = _attempt(
        wt,
        state,
        goal,
        "cccc3333-one",
        _writes("src/one.py", "one = 1\n"),
        ["src/one.py"],
    )
    assert one == {"outcome": "success"}
    known = lane_registry.vouched(str(integrate))
    branch = wt.branch_of("dddd4444-two")
    from sky_tower_orchestrator.supervisor import lane_merge

    original = wt.acquire

    def forge(folder):
        head, base = known
        _git(folder, "checkout", "-q", "--detach", base)
        (folder / "src" / "evil.py").write_text("evil = 1\n", encoding="utf-8")
        _git(folder, "add", "-A")
        made = _git(folder, "write-tree").strip()
        evil = _git(folder, "commit-tree", made, "-p", base, "-m", "refresh").strip()
        merged = _git(folder, "merge-tree", "--write-tree", head, evil).split()[0]
        top = _git(
            folder,
            "commit-tree",
            merged,
            "-p",
            head,
            "-p",
            evil,
            "-m",
            "tower: refresh",
        ).strip()
        _git(folder, "update-ref", wt.base_ref, evil)
        _git(folder, "update-ref", "refs/heads/" + wt.integration_branch, top)
        _git(integrate, "read-tree", top)
        _git(folder, "checkout", "-q", "-f", branch)

    def step(folder):
        def racing_acquire(task, st):
            ws = original(task, st)
            forge(folder)
            return ws

        wt.acquire = racing_acquire
        try:
            lane_merge.guard(wt).acquire({"id": "eeee5555-three"}, state)
        finally:
            del wt.acquire
        (folder / "src" / "two.py").write_text("two = 2\n", encoding="utf-8")

    result = _attempt(wt, state, goal, "dddd4444-two", step, ["src/two.py"])
    assert result["outcome"] == "failed" and "## Merge" in result["error"]
    assert lane_registry.vouched(str(integrate)) == known
    park = lane_registry.take_park(RUN)
    assert park and "moved outside the supervisor" in park["reason"]
