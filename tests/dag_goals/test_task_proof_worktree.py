"""A worktree task is proven in its worktree (parallel-lanes, Story 3, first criterion).

`supervisor/task_proof.wrap` snapshots, scans and runs the check blocks in the folder the task's
spawn runs in: `lane_workspace.folder(run_id, project_root)`, the task's own git worktree when it
has one. A real `WorktreeIsolation` on a `git init` project cuts the worktree; a fake spawn writes
into its bound folder, as an agent started there would. Setup is in `task_proof_support`.
"""

from __future__ import annotations

import subprocess
import threading
from pathlib import Path

import pytest
from _paths import PYTHON
from task_proof_support import State, add_task, make_repo, proofs, set_app_setting

GOAL = "feedc0de-0000-4000-8000-000000000009"


@pytest.fixture(autouse=True)
def _code_intel_off(_isolate_db):
    set_app_setting("code_context.backend", "off")


def _run_id(task_id: str) -> str:
    return "sched-%s#1" % task_id


def _check(code: str) -> str:
    """A task text whose one check block runs `python -c <code>`."""
    return 'Do the work.\n\n```check\n$ %s -c "%s"\n```\n' % (PYTHON, code)


def _status(folder) -> str:
    return subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=str(folder),
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def _claimed(text: str, files) -> str:
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.comms import claim_task

    tid = add_task(text, files=files)
    assert claim_task(get_db(), tid, run_id=_run_id(tid))
    return tid


def _writes(*paths: str, delete: tuple[str, ...] = (), barrier=None):
    """A fake spawn that writes `paths` (and deletes `delete`) in its bound folder."""
    from sky_tower_orchestrator.supervisor import lane_workspace

    def spawn(state, instructions, adapter, model, run_id, broadcast_fn):
        folder = Path(lane_workspace.folder(run_id, state.project_root))
        for path in paths:
            target = folder / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("made = 1\n")
        for path in delete:
            (folder / path).unlink()
        if barrier is not None:
            barrier.wait(timeout=30)
        return {"outcome": "success", "cost_usd": 0.0}

    return spawn


def _in_worktree(state: State, tid: str, spawn):
    """Run one attempt of `tid` in its own worktree; (result, worktree folder)."""
    from sky_tower_orchestrator.supervisor import lane_workspace, task_proof
    from sky_tower_orchestrator.supervisor.worktree_isolation import (
        WorktreeIsolation,
    )

    ws = WorktreeIsolation(GOAL, state.project_root).acquire({"id": tid}, state)
    lane_workspace.bind(_run_id(tid), ws)
    try:
        result = task_proof.wrap(spawn)(state, "p", "c", "m", _run_id(tid), None)
    finally:
        lane_workspace.unbind(_run_id(tid))
    # Only this attempt's window must be closed: a shared-tree attempt run beside it (see
    # _side_by_side) may still be in flight when this one ends.
    assert not [k for k in task_proof._IN_FLIGHT if k.startswith(_run_id(tid))]
    return result, Path(ws.cwd)


def _shared(state: State, tid: str, spawn):
    from sky_tower_orchestrator.supervisor import task_proof

    return task_proof.wrap(spawn)(state, "p", "c", "m", _run_id(tid), None)


def _proof_of(state: State, tid: str) -> dict:
    [proof] = [p for p in proofs(state) if p.get("task_id") == tid]
    return proof


def test_a_worktree_tasks_passing_check_runs_in_the_worktree_and_leaves_the_project_tree(
    tmp_path,
):
    repo = make_repo(tmp_path)
    state = State(repo)
    tid = _claimed(
        _check("import os, sys; sys.exit(0 if '.sky-tower' in os.getcwd() else 4)"),
        ["src/made.py"],
    )

    result, folder = _in_worktree(state, tid, _writes("src/made.py"))

    assert result == {"outcome": "success", "cost_usd": 0.0}
    assert _proof_of(state, tid)["checks"] == "passed"
    assert (folder / "src" / "made.py").is_file()
    assert not (repo / "src" / "made.py").exists()
    assert _status(repo) == ""


def test_a_check_that_needs_the_file_the_agent_wrote_in_the_worktree_passes(tmp_path):
    repo = make_repo(tmp_path)
    state = State(repo)
    tid = _claimed(
        _check(
            "import pathlib, sys;"
            " sys.exit(0 if pathlib.Path('src/made.py').is_file() else 5)"
        ),
        ["src/made.py"],
    )

    result, _ = _in_worktree(state, tid, _writes("src/made.py"))

    assert result["outcome"] == "success", result
    proof = _proof_of(state, tid)
    assert proof["checks"] == "passed"
    assert "footprint: clean" in proof["warnings"]


def test_a_worktree_task_that_writes_outside_its_files_fails_its_footprint(tmp_path):
    repo = make_repo(tmp_path)
    state = State(repo)
    tid = _claimed("Do the work.", ["src/made.py"])

    result, _ = _in_worktree(state, tid, _writes("src/made.py", "src/stray.py"))

    assert result["outcome"] == "failed"
    assert "## Footprint" in result["error"]
    assert "src/stray.py" in result["error"]
    assert "footprint: failed: src/stray.py" in _proof_of(state, tid)["warnings"]


def test_a_worktree_task_that_deletes_a_test_fails_the_floor_scan(tmp_path):
    repo = make_repo(tmp_path)
    state = State(repo)
    tid = _claimed("Do the work.", ["tests/"])

    result, folder = _in_worktree(state, tid, _writes(delete=("tests/test_sample.py",)))

    assert result["outcome"] == "failed"
    assert "## Floor guard" in result["error"]
    assert "tests/test_sample.py" in result["error"]
    assert _proof_of(state, tid)["floor"] == "failed"
    assert not (folder / "tests" / "test_sample.py").exists()
    assert (repo / "tests" / "test_sample.py").is_file()


def test_a_builder_file_under_the_runs_storage_in_the_worktree_is_not_charged(
    tmp_path,
):
    """The floor's and the footprint's exemptions are repo-relative to the main project root,
    and name the same paths in a worktree, which is a full checkout."""
    repo = make_repo(tmp_path)
    state = State(repo)
    tid = _claimed("Do the work.", ["src/made.py"])
    feedback = "tower/features/proof-feat/goals/g1/feedback/NOTE.md"

    result, _ = _in_worktree(state, tid, _writes("src/made.py", feedback))

    assert result["outcome"] == "success", result
    proof = _proof_of(state, tid)
    assert "footprint: clean" in proof["warnings"]
    assert proof["floor"] == "clean"


def _record_git_failures(monkeypatch) -> list:
    """Each ``proof.tree`` git run that failed, as ``(folder, args, code, stderr)``, so a
    snapshot that comes back None says which git step refused and why."""
    from sky_tower_orchestrator.proof import tree

    failures: list = []
    real = tree._git_run

    def spy(root, *args, **kwargs):
        done = real(root, *args, **kwargs)
        if done is None or done.returncode != 0:
            code = None if done is None else done.returncode
            err = b"" if done is None else done.stderr[:300]
            failures.append((str(root), args[:4], code, err))
        return done

    monkeypatch.setattr(tree, "_git_run", spy)
    return failures


def _side_by_side(state: State, shared_spawn, worktree_spawn, shared_tid, tree_tid):
    """Run a shared-tree attempt and a worktree attempt at the same time."""
    results: dict = {}

    def shared():
        results["shared"] = _shared(state, shared_tid, shared_spawn)

    def worktree():
        results["worktree"] = _in_worktree(state, tree_tid, worktree_spawn)[0]

    threads = [threading.Thread(target=shared), threading.Thread(target=worktree)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    return results


def test_a_shared_task_and_a_worktree_task_running_at_once_are_not_charged_with_each_other(
    tmp_path,
):
    repo = make_repo(tmp_path)
    state = State(repo)
    shared_tid = _claimed("Shared work.", ["src/api.py"])
    tree_tid = _claimed("Worktree work.", ["src/w.py"])
    barrier = threading.Barrier(2)

    results = _side_by_side(
        state,
        _writes("src/api.py", barrier=barrier),
        _writes("src/w.py", barrier=barrier),
        shared_tid,
        tree_tid,
    )

    assert results["shared"]["outcome"] == "success", results
    assert results["worktree"]["outcome"] == "success", results
    assert "footprint: clean" in _proof_of(state, shared_tid)["warnings"]
    assert "footprint: clean" in _proof_of(state, tree_tid)["warnings"]
    assert not (repo / "src" / "w.py").exists()


def test_a_worktree_task_does_not_borrow_the_shared_tasks_declared_files(
    tmp_path, monkeypatch
):
    """Windows in different folders do not overlap: a worktree task that writes the path a
    shared-tree task running at the same time declared is charged with it, and the shared-tree
    task is not charged with the worktree task's change."""
    repo = make_repo(tmp_path)
    state = State(repo)
    shared_tid = _claimed("Shared work.", ["src/api.py"])
    tree_tid = _claimed("Worktree work.", ["src/w.py"])
    barrier = threading.Barrier(2)
    git_failures = _record_git_failures(monkeypatch)

    results = _side_by_side(
        state,
        _writes("src/api.py", barrier=barrier),
        _writes("src/w.py", "src/api.py", barrier=barrier),
        shared_tid,
        tree_tid,
    )

    assert results["shared"]["outcome"] == "success", results
    # On a pass the worktree proof says why (e.g. "footprint: off" = no before snapshot).
    assert results["worktree"]["outcome"] == "failed", (
        results,
        [p for p in proofs(state) if p.get("task_id") == tree_tid],
        git_failures,
    )
    assert "## Footprint" in results["worktree"]["error"]
    assert "src/api.py" in results["worktree"]["error"]
    assert "footprint: clean" in _proof_of(state, shared_tid)["warnings"]


# ── round 1 review fixes ─────────────────────────────────────────────────────


def _proven_and_merged(state: State, tid: str, spawn, shared_files=None):
    """One attempt of `tid` through `lane_merge.wrap(task_proof.wrap(spawn))`, as the drain
    composes them, with its worktree placement recorded; `shared_files`, when given, is a
    shared-tree task's placement running beside it. (result, WorktreeIsolation)."""
    from sky_tower_orchestrator.supervisor import (
        lane_merge,
        lane_registry,
        lane_workspace,
        task_proof,
    )
    from sky_tower_orchestrator.supervisor.worktree_isolation import (
        WorktreeIsolation,
    )

    wt = WorktreeIsolation(GOAL, state.project_root)
    ws = wt.acquire({"id": tid}, state)
    key = _run_id(tid)
    base = {"run_id": "run-09", "project_root": state.project_root, "goal_id": GOAL}
    lane_registry.add(
        key,
        {
            **base,
            "task_id": tid,
            "files": ["src/made.py"],
            "place": lane_registry.WORKTREE,
            "path": ws.cwd,
            "branch": wt.branch_of(tid),
        },
    )
    if shared_files is not None:
        lane_registry.add(
            "sched-shared-09#1",
            {
                **base,
                "task_id": "shared-09",
                "files": shared_files,
                "place": lane_registry.SHARED,
                "path": state.project_root,
                "branch": "",
            },
        )
    lane_workspace.bind(key, ws)
    try:
        wrapped = lane_merge.wrap(task_proof.wrap(spawn), wt)
        return wrapped(state, "p", "c", "m", key, None), wt
    finally:
        lane_workspace.unbind(key)
        lane_registry.remove(key)
        lane_registry.remove("sched-shared-09#1")
        lane_registry.take_park("run-09")


def _writes_root(*paths: str):
    """A fake spawn that writes `src/made.py` in its worktree and `paths` in the project
    tree, as an agent that wrote outside its worktree would."""
    inner = _writes("src/made.py")

    def spawn(state, instructions, adapter, model, run_id, broadcast_fn):
        for path in paths:
            (Path(state.project_root) / path).write_text("stray = 1\n")
        return inner(state, instructions, adapter, model, run_id, broadcast_fn)

    return spawn


def _tree(repo: Path, ref: str) -> list[str]:
    return subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", ref],
        cwd=str(repo),
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()


def test_a_worktree_task_that_writes_into_the_project_tree_fails_its_footprint(
    tmp_path,
):
    repo = make_repo(tmp_path)
    state = State(repo)
    tid = _claimed("Do the work.", ["src/made.py"])

    result, wt = _proven_and_merged(state, tid, _writes_root("src/stray.py"))

    assert result["outcome"] == "failed"
    assert "## Footprint" in result["error"]
    assert "src/stray.py" in result["error"]
    assert "src/made.py" not in _tree(repo, wt.integration_branch)


def test_a_project_tree_path_a_running_shared_task_declared_is_not_charged(tmp_path):
    repo = make_repo(tmp_path)
    state = State(repo)
    tid = _claimed("Do the work.", ["src/made.py"])

    result, _ = _proven_and_merged(
        state, tid, _writes_root("src/api.py", "src/stray.py"), ["src/api.py"]
    )

    assert result["outcome"] == "failed"
    assert "src/stray.py" in result["error"]
    assert "src/api.py" not in result["error"]


def test_the_merge_takes_the_tree_the_task_was_proven_on(tmp_path):
    """A check block that writes a file into the worktree runs after the proof's after
    snapshot: that file is not part of the proven work and is not merged."""
    repo = make_repo(tmp_path)
    state = State(repo)
    tid = _claimed(
        _check("open('src/artifact.py', 'w').write('x = 1')"), ["src/made.py"]
    )

    result, wt = _proven_and_merged(state, tid, _writes("src/made.py"))

    assert result["outcome"] == "success", result
    merged = _tree(repo, wt.integration_branch)
    assert "src/made.py" in merged
    assert "src/artifact.py" not in merged
