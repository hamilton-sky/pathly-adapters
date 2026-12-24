"""Story 3: Worktree tasks merge one at a time behind the build gate (spec.md)."""

from __future__ import annotations

import os

from lanes_acceptance_support import (
    LOG_CWD,
    append,
    command,
    escalations,
    git,
    integrate_dir,
    integration_branch,
    lane_branch,
    lane_dir,
    lanes,
    log_lines,
    make_project,
    note_place,
    post_goal,
    post_task,
    section,
    set_line,
    set_setting,
    task_row,
    tool,
    wait_for,
)

__all__ = ["lanes"]

MARKER_CHECK = """\
import pathlib, sys
sys.exit(0 if pathlib.Path(sys.argv[1]).exists() else 1)
"""

RED_ON_BAD = """\
import os, pathlib, sys
with open(sys.argv[1], "a", encoding="utf-8") as fh:
    fh.write("verify\\t" + os.path.realpath(os.getcwd()) + "\\n")
shared = pathlib.Path("src/shared.py")
if shared.exists() and "BAD" in shared.read_text(encoding="utf-8"):
    print("BUILD-RED: src/shared.py holds BAD")
    sys.exit(1)
"""


def _check_block(script: str, marker: str) -> str:
    import sys

    return f"```check\n$ {sys.executable} {script} {marker}\nexit 0\n```"


# A worktree task's proof (floor, footprint, check blocks) runs in its worktree.
def test_a_worktree_tasks_proof_runs_in_its_worktree(tmp_path, lanes):
    root = make_project(tmp_path)
    script = tool(tmp_path, "marker_check", MARKER_CHECK)
    goal = post_goal()
    c = post_task(
        goal,
        "C: rename the shared helpers\n\n" + _check_block(script, "src/c_marker.txt"),
        ["src/shared.py", "src/c_marker.txt"],
    )
    d = post_task(
        goal,
        "D: move the shared constants\n\n" + _check_block(script, "src/d_marker.txt"),
        ["src/shared.py", "src/d_marker.txt"],
    )

    def agent(name, line):
        def run(spawn):
            lanes.host.peers(2)
            set_line(spawn.cwd, "src/shared.py", line, f"'{name}'")
            append(spawn.cwd, f"src/{name.lower()}_marker.txt", "here\n")
            # The marker exists only in the worktree while the task is proven.
            spawn.notes["root_has_marker"] = (
                root / "src" / f"{name.lower()}_marker.txt"
            ).exists()

        return run

    lanes.host.plan.update({c: agent("C", 2), d: agent("D", 18)})
    lanes.start(goal, root).wait()
    for tid in (c, d):
        spawns = lanes.host.of(tid)
        assert spawns[0].where == lane_dir(root, goal, tid)
        assert spawns[0].notes["root_has_marker"] is False
        row = task_row(tid)
        assert row["task_status"] == "done" and row["attempts"] == 1, row


# A proven worktree task is committed on its branch and merged with `git merge --no-ff` into
# the integration branch `tower/<goal>/integration`, one task at a time per goal.
def test_proven_worktree_tasks_are_merged_no_ff_one_at_a_time_into_integration(
    tmp_path, lanes
):
    root = make_project(tmp_path)
    goal = post_goal()
    c = post_task(goal, "C: rename the shared helpers", ["src/shared.py"])
    d = post_task(goal, "D: move the shared constants", ["src/shared.py"])
    e = post_task(goal, "E: check both landed", depends_on=[c, d])

    def agent_c(spawn):
        lanes.host.peers(2)
        set_line(spawn.cwd, "src/shared.py", 2, "'C'")

    def agent_d(spawn):
        lanes.host.peers(2)
        set_line(spawn.cwd, "src/shared.py", 18, "'D'")

    def agent_e(spawn):
        note_place(spawn)
        branch = integration_branch(goal)
        spawn.notes["merges"] = git(
            root, "rev-list", "--first-parent", "--merges", branch, check=False
        ).split()
        spawn.notes["second_parents"] = {
            git(root, "rev-parse", f"{m}^2", check=False).strip()
            for m in spawn.notes["merges"]
        }
        spawn.notes["tips"] = {
            git(root, "rev-parse", lane_branch(goal, t), check=False).strip()
            for t in (c, d)
        }
        append(spawn.cwd, "src/e_done.py", "E = 1\n")

    lanes.host.plan.update({c: agent_c, d: agent_d, e: agent_e})
    lanes.start(goal, root).wait()

    spawn_e = lanes.host.of(e)[0]
    # Each task's branch tip is the second parent of its own merge commit on the integration
    # branch's first-parent line: two merges, one per task, one after the other.
    tips = spawn_e.notes["tips"]
    assert len(tips) == 2 and all(len(t) == 40 for t in tips), spawn_e.notes
    assert tips <= spawn_e.notes["second_parents"], spawn_e.notes
    assert len(spawn_e.notes["merges"]) >= 2
    assert "v02 = 'C'" in spawn_e.notes["shared"]
    assert "v18 = 'D'" in spawn_e.notes["shared"]


# With `verify.build` set, the integration branch advances only when `verify.build` exits 0 in
# the integration worktree; when it is not set the merge alone decides.
# A merge conflict or a red `verify.build` fails the attempt with a `## Merge` section naming
# the conflicting paths or the build output, and the task runs once more in a worktree cut
# from the new integration head.
def test_a_red_build_in_the_integration_worktree_fails_the_attempt_and_reruns_it(
    tmp_path, lanes
):
    root = make_project(tmp_path)
    log = tmp_path / "verify.log"
    set_setting(
        "verify.build", command(tool(tmp_path, "red_on_bad", RED_ON_BAD), str(log))
    )
    goal = post_goal()
    c = post_task(goal, "C: rename the shared helpers", ["src/shared.py"])
    d = post_task(goal, "D: move the shared constants", ["src/shared.py"])

    def agent_c(spawn):
        lanes.host.peers(2)
        set_line(spawn.cwd, "src/shared.py", 2, "'C'")

    def agent_d(spawn):
        lanes.host.peers(2)
        if spawn.attempt == 1:
            # C merges first, so the rerun is cut from a head that has it: without this the
            # order of the two merges is up to the scheduler.
            wait_for(
                lambda: "'C'"
                in git(
                    root,
                    "show",
                    f"{integration_branch(goal)}:src/shared.py",
                    check=False,
                ),
                "C's merge",
            )
        note_place(spawn)
        value = "'BAD'" if spawn.attempt == 1 else "'D'"
        set_line(spawn.cwd, "src/shared.py", 18, value)

    lanes.host.plan.update({c: agent_c, d: agent_d})
    result = lanes.start(goal, root).wait()

    spawns = lanes.host.of(d)
    assert len(spawns) == 2, [s.run_id for s in spawns]
    merge = section(spawns[1].prompt, "Merge")
    assert merge is not None and "BUILD-RED" in merge
    # The second attempt runs in a worktree cut from the new integration head (C merged).
    assert spawns[1].where == lane_dir(root, goal, d)
    assert "v02 = 'C'" in spawns[1].notes["shared"]
    assert "BAD" not in spawns[1].notes["shared"]
    # It ran in a scratch checkout of the merged tree, never in the integration worktree.
    builds = [cwd for kind, cwd in log_lines(log)]
    assert any(os.path.basename(cwd).startswith("tower-build-") for cwd in builds)
    assert integrate_dir(root, goal) not in builds
    assert task_row(d)["task_status"] == "done"
    assert result.get("status") == "done", result
    shared = (root / "src" / "shared.py").read_text(encoding="utf-8")
    assert "v18 = 'D'" in shared and "BAD" not in shared


def test_a_merge_conflict_fails_the_attempt_naming_the_path_and_reruns_from_the_new_head(
    tmp_path, lanes
):
    root = make_project(tmp_path)
    goal = post_goal()
    c = post_task(goal, "C: set the limit", ["src/shared.py"])
    d = post_task(goal, "D: set the limit too", ["src/shared.py"])

    def agent(name):
        def run(spawn):
            lanes.host.peers(2)
            note_place(spawn)
            set_line(spawn.cwd, "src/shared.py", 10, f"'{name}{spawn.attempt}'")

        return run

    lanes.host.plan.update({c: agent("C"), d: agent("D")})
    result = lanes.start(goal, root).wait()

    retried = [t for t in (c, d) if len(lanes.host.of(t)) == 2]
    assert len(retried) == 1, {t: len(lanes.host.of(t)) for t in (c, d)}
    loser = retried[0]
    winner = d if loser == c else c
    spawns = lanes.host.of(loser)
    merge = section(spawns[1].prompt, "Merge")
    assert merge is not None and "src/shared.py" in merge
    winner_value = "'C1'" if winner == c else "'D1'"
    assert f"v10 = {winner_value}" in spawns[1].notes["shared"]
    assert task_row(c)["task_status"] == "done" and task_row(d)["task_status"] == "done"
    assert result.get("status") == "done", result


# A second conflict or red build of the same task parks the run (`status: parked`,
# `error_kind: lane_merge`) with a human escalation naming the task and its branch.
def test_a_second_red_build_of_the_same_task_parks_the_run_for_the_person(
    tmp_path, lanes
):
    root = make_project(tmp_path)
    log = tmp_path / "verify.log"
    set_setting(
        "verify.build", command(tool(tmp_path, "red_on_bad", RED_ON_BAD), str(log))
    )
    goal = post_goal()
    c = post_task(goal, "C: rename the shared helpers", ["src/shared.py"])
    d = post_task(goal, "D: move the shared constants", ["src/shared.py"])

    def agent_c(spawn):
        lanes.host.peers(2)
        set_line(spawn.cwd, "src/shared.py", 2, "'C'")

    def agent_d(spawn):
        lanes.host.peers(2)
        set_line(spawn.cwd, "src/shared.py", 18, "'BAD'")

    lanes.host.plan.update({c: agent_c, d: agent_d})
    result = lanes.start(goal, root).wait()

    assert len(lanes.host.of(d)) == 2
    assert result.get("status") == "parked", result
    assert result.get("error") == "lane_merge", result
    named = [
        text
        for text in escalations()
        if lane_branch(goal, d) in text and (d in text or d[:8] in text)
    ]
    assert named, escalations()
