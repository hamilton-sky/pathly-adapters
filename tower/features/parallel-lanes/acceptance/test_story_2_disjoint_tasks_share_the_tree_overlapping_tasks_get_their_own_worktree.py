"""Story 2: Disjoint tasks share the tree, overlapping tasks get their own worktree (spec.md)."""

from __future__ import annotations

import sys
import threading

import pytest
from lanes_acceptance_support import (
    append,
    four_agents,
    four_tasks,
    lane_branch,
    lane_dir,
    lanes,
    make_project,
    post_goal,
    post_task,
    real,
    store_project_flow,
    task_row,
)

__all__ = ["lanes"]


def _happy(tmp_path, lanes):
    root = make_project(tmp_path)
    goal = post_goal()
    ids = four_tasks(goal)
    four_agents(lanes.host, ids)
    result = lanes.start(goal, root).wait()
    return root, goal, ids, result


# In a `goal-loop` run (default `isolation: mixed`), ready tasks whose `files` are disjoint from
# every other ready or running task's run at the same time in the project tree
# (`TERMINAL_SPAWN.cwd` is the project root).
def test_disjoint_tasks_run_at_the_same_time_in_the_project_tree(tmp_path, lanes):
    root, goal, ids, result = _happy(tmp_path, lanes)
    a, b = lanes.host.of(ids["A"])[0], lanes.host.of(ids["B"])[0]
    assert a.where == real(root) and b.where == real(root)
    assert a.overlaps(b)
    # ... and alongside the overlapping pair: four builders at once.
    assert lanes.host.max_running >= 4
    assert result.get("status") == "done", result


# Two ready tasks whose `files` overlap both run at the same time, each in its own worktree
# (`TERMINAL_SPAWN.cwd` is `<root>/.sky-tower/lanes/<goal>/<task>`), on branch
# `tower/<goal>/<task>`.
def test_overlapping_tasks_run_at_once_each_in_its_own_worktree_and_branch(
    tmp_path, lanes
):
    root, goal, ids, result = _happy(tmp_path, lanes)
    c, d = lanes.host.of(ids["C"])[0], lanes.host.of(ids["D"])[0]
    assert c.where == lane_dir(root, goal, ids["C"])
    assert d.where == lane_dir(root, goal, ids["D"])
    assert c.overlaps(d)
    assert c.notes["branch"] == lane_branch(goal, ids["C"])
    assert d.notes["branch"] == lane_branch(goal, ids["D"])


# A task with no `files`, or whose text has a line `Isolation: worktree`, runs in its own
# worktree.
def test_a_task_with_no_files_or_isolation_worktree_runs_in_a_worktree(tmp_path, lanes):
    root = make_project(tmp_path)
    goal = post_goal()
    bare = post_task(goal, "Tidy whatever needs it")
    marked = post_task(goal, "Rework the api\n\nIsolation: worktree\n", ["src/api.py"])
    lanes.host.plan[bare] = lambda s: append(s.cwd, "src/bare.py", "BARE = 1\n")
    lanes.host.plan[marked] = lambda s: append(s.cwd, "src/api.py", "MARKED = 1\n")
    lanes.start(goal, root).wait()
    assert lanes.host.of(bare)[0].where == lane_dir(root, goal, bare)
    assert lanes.host.of(marked)[0].where == lane_dir(root, goal, marked)


# At most `max_workers` tasks run at once (4 unless the flow's `parallel_states` entry says
# otherwise).
def test_at_most_four_tasks_run_at_once_by_default(tmp_path, lanes):
    root = make_project(tmp_path)
    goal = post_goal()
    ids = [
        post_task(goal, f"Task {n}: touch shared", ["src/shared.py", f"src/t{n}.py"])
        for n in range(6)
    ]
    for n, tid in enumerate(ids):

        def agent(spawn, n=n):
            lanes.host.peers(5, timeout=3.0)
            append(spawn.cwd, f"src/t{n}.py", f"T{n} = 1\n")

        lanes.host.plan[tid] = agent
    lanes.start(goal, root).wait()
    assert lanes.host.max_running == 4
    assert all(task_row(t)["task_status"] == "done" for t in ids)


def test_a_flows_max_workers_caps_the_tasks_that_run_at_once(tmp_path, lanes):
    root = make_project(tmp_path)
    store_project_flow(
        root, "goal-loop", {"DRAINING": {"isolation": "mixed", "max_workers": 2}}
    )
    goal = post_goal()
    ids = [
        post_task(goal, f"Task {n}: touch shared", ["src/shared.py", f"src/t{n}.py"])
        for n in range(3)
    ]
    for n, tid in enumerate(ids):

        def agent(spawn, n=n):
            lanes.host.peers(3, timeout=3.0)
            append(spawn.cwd, f"src/t{n}.py", f"T{n} = 1\n")

        lanes.host.plan[tid] = agent
    lanes.start(goal, root).wait()
    assert lanes.host.max_running == 2


# Every `TERMINAL_SPAWN` carries `project_root` (the main project root), and the spawned
# process's `SKY_TOWER_PROJECT_ROOT` is that root, also for a worktree task.
def test_every_spawn_carries_the_main_project_root(tmp_path, lanes):
    root, goal, ids, result = _happy(tmp_path, lanes)
    spawns = lanes.host.all()
    assert len(spawns) >= 4
    for spawn in spawns:
        assert "project_root" in spawn.payload, spawn.payload.keys()
        assert real(spawn.payload["project_root"]) == real(root)
    worktree = lanes.host.of(ids["C"])[0]
    assert worktree.where != real(root)


def test_the_headless_spawn_host_exports_the_main_project_root(monkeypatch, tmp_path):
    from sky_tower_orchestrator.pty_host import SpawnHost
    from sky_tower_orchestrator.pty_host import client as host_client
    from sky_tower_orchestrator.pty_host import host as host_mod

    results: list = []
    seen = threading.Event()

    def _result(**kwargs):
        results.append(kwargs)
        seen.set()
        return True

    for module in (host_client, host_mod.client):
        monkeypatch.setattr(module, "post_started", lambda **k: True, raising=False)
        monkeypatch.setattr(module, "post_result", _result, raising=False)

    main_root = tmp_path / "main"
    worktree = tmp_path / "main" / ".sky-tower" / "lanes" / "g" / "t"
    worktree.mkdir(parents=True)
    code = "import os; print('ROOT=' + os.environ['SKY_TOWER_PROJECT_ROOT'] + '|END')"
    SpawnHost()._dispatch(
        {
            "type": "TERMINAL_SPAWN",
            "topic": "demo",
            "run_id": "run-lanes-env",
            "tab_id": "runner-lanes-env",
            "label": "claude — DRAINING",
            "adapter": "claude",
            "argv": [sys.executable, "-c", code],
            "cwd": str(worktree),
            "project_root": str(main_root),
            "interactive": False,
        }
    )
    assert seen.wait(30), "the host never reported a result"
    assert f"ROOT={main_root}|END" in results[-1]["stdout_tail"]


# In a project that is not a git repository with at least one commit, tasks that would get a
# worktree run in the shared tree one overlap group at a time instead, and the run goes on.
@pytest.mark.parametrize("kind", ["no_git", "no_commit"])
def test_without_a_committed_git_repo_overlapping_tasks_share_the_tree_one_at_a_time(
    tmp_path, lanes, kind
):
    root = make_project(
        tmp_path, git_repo=(kind != "no_git"), commit=(kind != "no_commit")
    )
    goal = post_goal()
    ids = four_tasks(goal)
    four_agents(lanes.host, ids, peers=3)
    result = lanes.start(goal, root).wait()

    spawns = {k: lanes.host.of(v)[0] for k, v in ids.items()}
    assert all(s.where == real(root) for s in spawns.values())
    assert not spawns["C"].overlaps(spawns["D"])
    # The disjoint tasks still run alongside the overlap group.
    assert spawns["A"].overlaps(spawns["B"])
    assert spawns["A"].overlaps(spawns["C"]) or spawns["A"].overlaps(spawns["D"])
    assert all(task_row(t)["task_status"] == "done" for t in ids.values())
    assert result.get("status") == "done", result
