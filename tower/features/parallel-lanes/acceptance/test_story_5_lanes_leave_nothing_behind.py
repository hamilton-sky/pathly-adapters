"""Story 5: Lanes leave nothing behind (spec.md)."""

from __future__ import annotations

import os

from lanes_acceptance_support import (
    four_agents,
    four_tasks,
    git,
    goal_branches,
    lane_dir,
    lane_worktrees,
    lanes,
    make_project,
    post_goal,
    post_task,
    set_line,
    set_setting,
    task_row,
    wait_for,
)

__all__ = ["lanes"]


# After a goal run reaches `DONE`, `git worktree list` shows no path under `.sky-tower/lanes/`,
# and no branch `tower/<goal>/...` is left.
def test_after_done_no_lane_worktree_or_branch_is_left(tmp_path, lanes):
    root = make_project(tmp_path)
    goal = post_goal()
    ids = four_tasks(goal)
    four_agents(lanes.host, ids)

    def look(spawn, inner=lanes.host.plan[ids["C"]]):
        inner(spawn)
        spawn.notes["worktrees_while_running"] = lane_worktrees(root)

    lanes.host.plan[ids["C"]] = look
    result = lanes.start(goal, root).wait()

    c = lanes.host.of(ids["C"])[0]
    assert lane_dir(root, goal, ids["C"]) in c.notes["worktrees_while_running"]
    assert result.get("status") == "done", result
    assert lane_worktrees(root) == []
    assert goal_branches(root, goal) == []


# The same holds after the run is aborted or ends in error, except an integration branch left
# for the person (Story 4).
def test_after_an_abort_mid_drain_no_lane_worktree_or_branch_is_left(tmp_path, lanes):
    root = make_project(tmp_path)
    goal = post_goal()
    c = post_task(goal, "C: rename the shared helpers", ["src/shared.py"])
    d = post_task(goal, "D: move the shared constants", ["src/shared.py"])

    def holding(line):
        def run(spawn):
            set_line(spawn.cwd, "src/shared.py", line, "'X'")
            lanes.host.hold(30)

        return run

    lanes.host.plan.update({c: holding(2), d: holding(18)})
    run = lanes.start(goal, root)
    wait_for(lambda: len(lanes.host.running) >= 1, "a task agent to start")
    seen = lane_worktrees(root)
    lanes.abort(run)
    lanes.host.release.set()
    result = run.wait()

    assert seen, "no lane worktree existed mid-drain"
    assert result.get("status") == "aborted", result
    assert lane_worktrees(root) == []
    assert goal_branches(root, goal) == []


# A failed task's worktree stays on disk until its goal's run ends.
def test_a_failed_tasks_worktree_stays_until_the_run_ends(tmp_path, lanes):
    root = make_project(tmp_path)
    set_setting("goal.task_max_attempts", "1")
    goal = post_goal()
    c = post_task(goal, "C: rename the shared helpers", ["src/shared.py"])
    d = post_task(goal, "D: move the shared constants", ["src/shared.py"])

    def agent_c(spawn):
        lanes.host.peers(2)
        return {"outcome": "failed", "error": "could not rename"}

    def agent_d(spawn):
        lanes.host.peers(2)
        wait_for(
            lambda: task_row(c)["task_status"] == "failed", "C to fail", timeout=20
        )
        spawn.notes["c_folder_exists"] = os.path.isdir(lane_dir(root, goal, c))
        set_line(spawn.cwd, "src/shared.py", 18, "'D'")

    lanes.host.plan.update({c: agent_c, d: agent_d})
    lanes.start(goal, root).wait()

    assert lanes.host.of(c)[0].where == lane_dir(root, goal, c)
    assert lanes.host.of(d)[0].notes["c_folder_exists"] is True
    assert not os.path.isdir(lane_dir(root, goal, c))


# `.sky-tower/lanes/` is listed in the repository's `info/exclude`, so lane folders never show
# in `git status` or in a proof's snapshot.
def test_lane_folders_are_excluded_and_never_show_in_git_status(tmp_path, lanes):
    root = make_project(tmp_path)
    goal = post_goal()
    ids = four_tasks(goal)
    four_agents(lanes.host, ids)

    def look(spawn, inner=lanes.host.plan[ids["D"]]):
        inner(spawn)
        spawn.notes["status"] = git(
            root, "status", "--porcelain", "--untracked-files=all"
        )

    lanes.host.plan[ids["D"]] = look
    lanes.start(goal, root).wait()

    d = lanes.host.of(ids["D"])[0]
    assert d.where == lane_dir(root, goal, ids["D"])
    assert ".sky-tower" not in d.notes["status"]
    common = git(root, "rev-parse", "--git-common-dir").strip()
    exclude = (root / common / "info" / "exclude").read_text(encoding="utf-8")
    assert any(
        line.strip().strip("/") == ".sky-tower/lanes" for line in exclude.splitlines()
    ), exclude
