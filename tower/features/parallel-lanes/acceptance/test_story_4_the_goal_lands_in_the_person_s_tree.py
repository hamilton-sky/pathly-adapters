"""Story 4: The goal lands in the person's tree (spec.md)."""

from __future__ import annotations

from lanes_acceptance_support import (
    C_VALUE,
    D_VALUE,
    append,
    command,
    escalations,
    four_agents,
    four_tasks,
    git,
    goal_branches,
    integration_branch,
    landed_everything,
    lane_dir,
    lanes,
    make_project,
    post_goal,
    post_task,
    set_line,
    set_setting,
    tool,
)

__all__ = ["lanes"]

ALL_LANDED = """\
import pathlib, sys
api = pathlib.Path("src/api.py").read_text(encoding="utf-8")
app = pathlib.Path("studio/src/app.tsx").read_text(encoding="utf-8")
shared = pathlib.Path("src/shared.py").read_text(encoding="utf-8")
ok = "A_DONE" in api and "B_DONE" in app and "v02 = 'C'" in shared and "v18 = 'D'" in shared
print("ALL-LANDED" if ok else "MISSING-WORK")
sys.exit(0 if ok else 1)
"""


# When the drain ends, the integration branch's changes since its base are applied to the
# project tree as uncommitted changes: `HEAD` and the index are unchanged, and no commit is made
# on the person's branch.
def test_the_goal_lands_as_uncommitted_changes_with_head_and_index_unchanged(
    tmp_path, lanes
):
    root = make_project(tmp_path)
    head = git(root, "rev-parse", "HEAD").strip()
    branch = git(root, "branch", "--show-current").strip()
    goal = post_goal()
    ids = four_tasks(goal)
    four_agents(lanes.host, ids)

    def look_at_root(spawn):
        spawn.notes["root_shared_while_running"] = (
            root / "src" / "shared.py"
        ).read_text(encoding="utf-8")

    inner_c = lanes.host.plan[ids["C"]]
    lanes.host.plan[ids["C"]] = lambda s: (inner_c(s), look_at_root(s))[0]
    result = lanes.start(goal, root).wait()

    c = lanes.host.of(ids["C"])[0]
    assert c.where == lane_dir(root, goal, ids["C"])
    assert f"v02 = {C_VALUE}" not in c.notes["root_shared_while_running"]
    assert result.get("status") == "done", result
    assert landed_everything(root)
    assert git(root, "rev-parse", "HEAD").strip() == head
    assert git(root, "branch", "--show-current").strip() == branch
    assert git(root, "diff", "--cached", "--name-only").strip() == ""
    status = git(root, "status", "--porcelain")
    assert " M src/shared.py" in status


# The join gates (`floor_gate`, `task_checks`, `verify.test` via `command_gate`) then run on the
# project tree, which holds every task's change (shared-tree and worktree).
def test_the_join_gates_run_on_the_project_tree_holding_every_tasks_change(
    tmp_path, lanes
):
    root = make_project(tmp_path)
    set_setting("verify.test", command(tool(tmp_path, "all_landed", ALL_LANDED)))
    goal = post_goal()
    ids = four_tasks(goal)
    four_agents(lanes.host, ids)
    result = lanes.start(goal, root).wait()

    assert lanes.host.of(ids["D"])[0].where == lane_dir(root, goal, ids["D"])
    assert result.get("status") == "done", result
    # No builder was sent TEST_FAILURES: the only spawns are the four tasks'.
    assert lanes.host.stage_spawns() == []
    assert landed_everything(root)


# When the project tree moved so that the changes do not apply cleanly, nothing is applied, the
# branch `tower/<goal>/integration` is kept, and the run parks (`error_kind: lane_landing`)
# with a human escalation that names the branch.
def test_a_landing_that_does_not_apply_parks_the_run_and_keeps_the_branch(
    tmp_path, lanes
):
    root = make_project(tmp_path)
    goal = post_goal()
    c = post_task(goal, "C: set the limit", ["src/shared.py", "src/c_new.py"])
    d = post_task(goal, "D: move the constants", ["src/shared.py"])

    def agent_c(spawn):
        lanes.host.peers(2)
        set_line(spawn.cwd, "src/shared.py", 10, "'C'")
        append(spawn.cwd, "src/c_new.py", "C_NEW = 1\n")
        # Meanwhile the person edits the same line in their own tree.
        set_line(root, "src/shared.py", 10, "'PERSON'")

    def agent_d(spawn):
        lanes.host.peers(2)
        set_line(spawn.cwd, "src/shared.py", 18, D_VALUE)

    lanes.host.plan.update({c: agent_c, d: agent_d})
    result = lanes.start(goal, root).wait()

    assert lanes.host.of(c)[0].where == lane_dir(root, goal, c)
    assert result.get("status") == "parked", result
    assert result.get("error") == "lane_landing", result
    shared = (root / "src" / "shared.py").read_text(encoding="utf-8")
    assert "v10 = 'PERSON'" in shared
    assert f"v18 = {D_VALUE}" not in shared
    assert not (root / "src" / "c_new.py").exists()
    assert integration_branch(goal) in goal_branches(root, goal)
    assert any(
        integration_branch(goal) in text for text in escalations()
    ), escalations()
