"""The parallel-lanes bar: several builders at once, merged and landed by the supervisor.

Real routes, supervisor and git; a fake spawn host and fake agents
(``parallel_lanes_support.py``).
"""

from __future__ import annotations

import os

from parallel_lanes_support import (
    FAILING_SETUP,
    SETUP,
    TOPIC,
    VERIFY,
    append,
    escalations,
    git,
    integrate_dir,
    lane_dir,
    lanes,
    log_lines,
    make_project,
    read,
    real,
    script,
    set_line,
    short,
    task_row,
    wait_for,
)

__all__ = ["lanes"]


def _four_tasks(lanes, goal):
    """A writes under ``src/``, B under ``studio/``, C and D one shared file."""
    ids = {
        "A": lanes.task(goal, "A: the endpoint", ["src/api.py"]),
        "B": lanes.task(goal, "B: the page", ["studio/src/app.tsx"]),
        "C": lanes.task(goal, "C: rename the helpers", ["src/shared.py"]),
        "D": lanes.task(goal, "D: move the constants", ["src/shared.py"]),
    }
    edits = {
        "A": lambda s: append(s.cwd, "src/api.py", "A_DONE = True\n"),
        "B": lambda s: append(s.cwd, "studio/src/app.tsx", "const B = 1;\n"),
        "C": lambda s: set_line(s.cwd, "src/shared.py", 2, "'C'"),
        "D": lambda s: set_line(s.cwd, "src/shared.py", 18, "'D'"),
    }

    def agent(edit):
        def run(spawn):
            spawn.notes["marker"] = (spawn.cwd / ".lanes_setup" / "marker").exists()
            spawn.notes["branch"] = git(spawn.cwd, "branch", "--show-current").strip()
            lanes.host.hold()
            edit(spawn)

        return run

    lanes.host.agents.update({ids[n]: agent(edits[n]) for n in ids})
    return ids


def _assert_no_lanes_left(root):
    listed = git(root, "worktree", "list", "--porcelain").splitlines()
    worktrees = [real(x.split(" ", 1)[1]) for x in listed if x.startswith("worktree ")]
    assert worktrees == [real(root)]
    assert git(root, "branch", "--list", "tower/*") == ""


# Items 1, 3 and 5 (and lanes.setup of item 7, first goal).
def test_four_builders_run_at_once_and_merge_one_at_a_time_into_the_tree(
    tmp_path, lanes
):
    root = make_project(tmp_path, ignore=".lanes_setup/\n")
    log = tmp_path / "lanes.log"
    red = tmp_path / "red.flag"
    lanes.setting("verify.build", script(tmp_path, "verify", VERIFY, log, red))
    lanes.setting("lanes.setup", script(tmp_path, "setup", SETUP, log))
    head = git(root, "rev-parse", "HEAD")
    goal = lanes.goal()
    ids = _four_tasks(lanes, goal)

    out = lanes.start(goal, root)
    wait_for(lambda: len(lanes.host.running) == 4, "four spawns held at once")
    wait_for(
        lambda: all("branch" in s.notes for s in lanes.host.running),
        "the four agents to look at their folders",
    )

    spawns = {n: lanes.host.of(t)[0] for n, t in ids.items()}
    assert [spawns[n].where for n in "AB"] == [real(root)] * 2
    for n in "CD":
        assert spawns[n].where == lane_dir(root, goal, ids[n])
        assert spawns[n].notes["branch"] == f"tower/{short(goal)}/{short(ids[n])}"
        assert spawns[n].notes["marker"] is True
    assert spawns["A"].notes["marker"] is False
    assert {real(s.payload["project_root"]) for s in spawns.values()} == {real(root)}
    running = lanes.get_run(out["run_id"])["lanes"]["running"]
    assert {r["task_id"]: r["place"] for r in running} == {
        ids["A"]: "shared",
        ids["B"]: "shared",
        ids["C"]: "worktree",
        ids["D"]: "worktree",
    }

    lanes.host.release.set()
    state = lanes.finish(goal, out)

    assert state.status == "done", state.error_kind
    attempts = {n: len(lanes.host.of(t)) for n, t in ids.items()}
    assert attempts == {"A": 1, "B": 1, "C": 1, "D": 1}, task_row(ids["A"])
    lines = log_lines(log)
    builds = [
        (word, cwd)
        for word, cwd in lines
        if word != "setup" and os.path.basename(cwd).startswith("tower-build-")
    ]
    # One merge's build ends before the next begins, in the order they were recorded.
    assert [word for word, _ in builds] == ["begin", "end", "begin", "end"], lines
    # The integration worktree, then each build checkout, was set up before its build.
    assert lines.index(("setup", integrate_dir(root, goal))) < lines.index(builds[0])
    for word, cwd in builds:
        if word == "begin":
            assert lines.index(("setup", cwd)) < lines.index((word, cwd))
    assert ("setup", real(root)) not in lines

    shared = read(root, "src/shared.py")
    assert "v02 = 'C'\n" in shared and "v18 = 'D'\n" in shared
    assert "A_DONE" in read(root, "src/api.py")
    assert "const B" in read(root, "studio/src/app.tsx")
    assert git(root, "rev-parse", "HEAD") == head
    status = git(root, "status", "--porcelain")
    for path in ("src/api.py", "studio/src/app.tsx", "src/shared.py"):
        assert f" M {path}" in status, status  # changed, not staged
    _assert_no_lanes_left(root)


# Item 2.
def test_a_task_that_strays_outside_its_files_is_sent_back(tmp_path, lanes):
    root = make_project(tmp_path)
    goal = lanes.goal()
    task = lanes.task(goal, "Add the endpoint", ["src/api.py"])
    seen: dict = {}

    def agent(spawn):
        append(spawn.cwd, "src/api.py", f"API_{spawn.attempt} = 1\n")
        if spawn.attempt == 1:
            append(spawn.cwd, "src/stray.py", "STRAY = 1\n")
        else:
            seen["fail_reason"] = task_row(task)["fail_reason"]
            os.remove(spawn.cwd / "src" / "stray.py")

    lanes.host.agents[task] = agent
    state = lanes.finish(goal, lanes.start(goal, root))

    first, second = lanes.host.of(task)
    for text in (seen["fail_reason"], second.prompt):
        assert "## Footprint" in text
        assert "src/stray.py" in text.split("## Footprint", 1)[1]
    assert task_row(task)["task_status"] == "done"
    assert state.status == "done", state.error_kind


# The verify.build marker makes one merge red: that task is rebuilt and lands.
def test_a_red_build_sends_the_task_back_once(tmp_path, lanes):
    root = make_project(tmp_path)
    log = tmp_path / "verify.log"
    red = tmp_path / "red.flag"
    lanes.setting("verify.build", script(tmp_path, "verify", VERIFY, log, red))
    goal = lanes.goal()
    task = lanes.task(goal, "Move it\n\nIsolation: worktree\n", ["src/shared.py"])

    def agent(spawn):
        set_line(spawn.cwd, "src/shared.py", 2, "'X'")
        if spawn.attempt == 1:
            red.write_text("red\n", encoding="utf-8")

    lanes.host.agents[task] = agent
    state = lanes.finish(goal, lanes.start(goal, root))

    first, second = lanes.host.of(task)
    assert "## Merge" in second.prompt and "BUILD-RED" in second.prompt
    assert state.status == "done", state.error_kind
    assert "v02 = 'X'\n" in read(root, "src/shared.py")


# Item 4, first goal (and item 5).
def test_a_merge_conflict_rebuilds_the_task_from_the_new_head(tmp_path, lanes):
    root = make_project(tmp_path)
    goal = lanes.goal()
    tasks = [
        lanes.task(goal, f"{n}: set the limit", ["src/shared.py"]) for n in ("C", "D")
    ]
    both = lambda: len(lanes.host.running) == 2 or lanes.host.release.is_set()

    def agent(spawn):
        spawn.notes["shared"] = read(spawn.cwd, "src/shared.py")
        wait_for(both, "both tasks running")
        lanes.host.release.set()
        set_line(spawn.cwd, "src/shared.py", 10, f"'{spawn.run_id[6:14]}'")

    lanes.host.agents.update({t: agent for t in tasks})
    state = lanes.finish(goal, lanes.start(goal, root))

    assert state.status == "done", state.error_kind
    retried = [t for t in tasks if len(lanes.host.of(t)) == 2]
    assert len(retried) == 1
    loser = retried[0]
    winner = next(t for t in tasks if t != loser)
    second = lanes.host.of(loser)[1]
    assert "## Merge" in second.prompt and "src/shared.py" in second.prompt
    assert second.where == lane_dir(root, goal, loser)
    assert f"v10 = '{winner[:8]}'" in second.notes["shared"]
    assert f"v10 = '{loser[:8]}'\n" in read(root, "src/shared.py")
    _assert_no_lanes_left(root)


# Item 4, second goal.
def test_a_second_conflict_parks_the_run_for_the_person(tmp_path, lanes):
    root = make_project(tmp_path)
    goal = lanes.goal()
    c = lanes.task(goal, "C: set the limit", ["src/shared.py"])
    d = lanes.task(goal, "D: set the limit", ["src/shared.py"])
    e = lanes.task(goal, "E: set it again", ["src/shared.py"], depends_on=[c])

    def integrated(value):
        def check():
            folder = integrate_dir(root, goal)
            try:
                return value in read(folder, "src/shared.py")
            except (
                OSError
            ):  # not cut yet, or mid-refresh (the switch rewrites the file)
                return False

        return check

    def agent_c(spawn):
        wait_for(lambda: lanes.host.of(d), "D to start")
        set_line(spawn.cwd, "src/shared.py", 10, "'C'")

    def agent_d(spawn):
        # Each attempt of D finishes only after another task changed the same line.
        if spawn.attempt == 1:
            wait_for(integrated("v10 = 'C'"), "C to merge")
        else:
            lanes.host.release.set()
            wait_for(integrated("v10 = 'E'"), "E to merge")
        set_line(spawn.cwd, "src/shared.py", 10, f"'D{spawn.attempt}'")

    def agent_e(spawn):
        lanes.host.hold()  # until D's second worktree is cut
        set_line(spawn.cwd, "src/shared.py", 10, "'E'")

    lanes.host.agents.update({c: agent_c, d: agent_d, e: agent_e})
    state = lanes.finish(goal, lanes.start(goal, root))

    assert (state.status, state.error_kind) == ("parked", "lane_merge")
    assert len(lanes.host.of(d)) == 2
    assert len(escalations()) == 1, escalations()
    assert f"tower/{short(goal)}/{short(d)}" in escalations()[0]


# Item 6.
def test_two_goals_never_share_a_file_in_the_shared_tree(tmp_path, lanes):
    root = make_project(tmp_path)
    first = lanes.goal("Goal: rename the helpers")
    second = lanes.goal("Goal: move the constants")
    one = lanes.task(first, "Rename the helpers", ["src/shared.py"])
    two = lanes.task(second, "Move the constants", ["src/shared.py"])

    def agent(line):
        def run(spawn):
            lanes.host.hold()
            set_line(spawn.cwd, "src/shared.py", line, "'Y'")

        return run

    lanes.host.agents.update({one: agent(2), two: agent(18)})
    out_one = lanes.start(first, root)
    wait_for(lambda: lanes.host.of(one), "the first goal's task")
    out_two = lanes.start(second, root)
    wait_for(lambda: lanes.host.of(two), "the second goal's task")

    assert lanes.host.of(one)[0].where == real(root)
    assert lanes.host.of(two)[0].where == lane_dir(root, second, two)
    single = lanes.goal("Goal: touch it too")
    lanes.task(single, "Touch it", ["src/shared.py"])
    refused = lanes.start(single, root, executor="single")
    assert refused["ok"] is False and refused["reason"] == "project_busy", refused
    assert refused["holder"] in (first, second)

    lanes.host.release.set()
    assert lanes.finish(first, out_one).status == "done"
    assert lanes.finish(second, out_two).status == "done"
    _assert_no_lanes_left(root)


# Item 7, second goal (the first is in the four-builder test).
def test_a_failing_lane_setup_spawns_no_agent_and_parks_the_run(tmp_path, lanes):
    root = make_project(tmp_path)
    lanes.setting("lanes.setup", script(tmp_path, "boom", FAILING_SETUP))
    goal = lanes.goal()
    task = lanes.task(goal, "Tidy it\n\nIsolation: worktree\n", ["src/api.py"])

    state = lanes.finish(goal, lanes.start(goal, root))

    assert (state.status, state.error_kind) == ("parked", "lane_setup")
    assert lanes.host.of(task) == []
    assert len(escalations()) == 1, escalations()
    assert "SETUP-BOOM" in escalations()[0]
    assert TOPIC in state.topic
