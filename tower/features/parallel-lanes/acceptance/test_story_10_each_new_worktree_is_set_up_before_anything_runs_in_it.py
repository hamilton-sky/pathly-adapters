"""Story 10: Each new worktree is set up before anything runs in it (spec.md, `lanes.setup`).

The setup command is a script outside the project that logs the folder it ran in, then writes
``.lanes_setup/marker`` there (git-ignored by the project). ``verify.build`` logs its folder too,
so the log shows the order of the two.
"""

from __future__ import annotations

import os

import pytest
from lanes_acceptance_support import (
    append,
    client,
    command,
    escalations,
    four_agents,
    four_tasks,
    integrate_dir,
    lane_dir,
    lanes,
    log_lines,
    make_project,
    post_goal,
    post_task,
    real,
    set_line,
    set_setting,
    short,
    tool,
)

__all__ = ["client", "lanes"]

IGNORE = ".lanes_setup/\n"

SETUP = """\
import os, pathlib, sys
with open(sys.argv[1], "a", encoding="utf-8") as fh:
    fh.write("setup\\t" + os.path.realpath(os.getcwd()) + "\\n")
mode = sys.argv[2] if len(sys.argv) > 2 else "ok"
if mode == "boom" or (mode == "boom-integrate" and os.path.basename(os.getcwd()) == "integrate"):
    print("SETUP-BOOM: could not install")
    sys.exit(3)
folder = pathlib.Path(".lanes_setup")
folder.mkdir(exist_ok=True)
(folder / "marker").write_text("installed\\n", encoding="utf-8")
if mode == "leave":
    pathlib.Path("setup_left.txt").write_text("left behind\\n", encoding="utf-8")
"""

VERIFY = """\
import os, pathlib, sys
with open(sys.argv[1], "a", encoding="utf-8") as fh:
    fh.write("verify\\t" + os.path.realpath(os.getcwd()) + "\\n")
shared = pathlib.Path("src/shared.py")
if shared.exists() and "BAD" in shared.read_text(encoding="utf-8"):
    print("BUILD-RED")
    sys.exit(1)
"""


def _settings(client, tmp_path, mode: str = "ok", verify: bool = True):
    log = tmp_path / "lanes.log"
    setup = command(tool(tmp_path, "setup", SETUP), str(log), mode)
    resp = client.put("/db/settings/lanes.setup", json={"value": setup})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    if verify:
        set_setting("verify.build", command(tool(tmp_path, "verify", VERIFY), str(log)))
    return log


def _setups(log) -> list[str]:
    return [cwd for kind, cwd in log_lines(log) if kind == "setup"]


def _note_marker(spawn) -> None:
    spawn.notes["marker"] = (spawn.cwd / ".lanes_setup" / "marker").exists()


# With the app setting `lanes.setup` set (`PUT /db/settings/lanes.setup`), the command runs once
# in each new lane worktree before its agent is spawned, and once in the integration worktree
# before `verify.build` runs there; the agent finds what the command wrote in its `cwd`.
# Shared-tree tasks (in the project root) never run it.
def test_setup_runs_once_in_each_new_worktree_and_the_integration_worktree(
    tmp_path, lanes, client
):
    root = make_project(tmp_path, ignore=IGNORE)
    log = _settings(client, tmp_path)
    goal = post_goal()
    ids = four_tasks(goal)
    four_agents(lanes.host, ids)
    for name in ("A", "C", "D"):
        inner = lanes.host.plan[ids[name]]
        lanes.host.plan[ids[name]] = lambda s, inner=inner: (_note_marker(s), inner(s))[
            1
        ]
    result = lanes.start(goal, root).wait()

    setups = _setups(log)
    c_dir, d_dir = lane_dir(root, goal, ids["C"]), lane_dir(root, goal, ids["D"])
    assert setups.count(c_dir) == 1, setups
    assert setups.count(d_dir) == 1, setups
    assert setups.count(integrate_dir(root, goal)) == 1, setups
    assert real(root) not in setups
    assert lanes.host.of(ids["C"])[0].notes["marker"] is True
    assert lanes.host.of(ids["D"])[0].notes["marker"] is True
    assert lanes.host.of(ids["A"])[0].notes["marker"] is False
    # ``verify.build`` judges a scratch checkout of the merged tree, set up before each build.
    lines = log_lines(log)
    builds = [
        (i, cwd)
        for i, (kind, cwd) in enumerate(lines)
        if kind == "verify" and os.path.basename(cwd).startswith("tower-build-")
    ]
    assert builds, lines
    first_setup = lines.index(("setup", integrate_dir(root, goal)))
    assert builds[0][0] > first_setup, lines
    assert all(("setup", cwd) in lines[:i] for i, cwd in builds), lines
    assert result.get("status") == "done", result


# A retry of a worktree task that reuses its worktree does not run the command again; a
# worktree cut again from the new integration head (after a merge failure) runs it again.
def test_a_reused_worktree_is_not_set_up_again_and_a_recut_one_is(
    tmp_path, lanes, client
):
    root = make_project(tmp_path, ignore=IGNORE)
    log = _settings(client, tmp_path)
    goal = post_goal()
    c = post_task(goal, "C: rename the shared helpers", ["src/shared.py"])
    d = post_task(goal, "D: move the shared constants", ["src/shared.py"])

    def agent_c(spawn):
        lanes.host.peers(2)
        if spawn.attempt == 1:
            return {"outcome": "failed", "error": "not yet"}
        set_line(spawn.cwd, "src/shared.py", 2, "'C'")

    def agent_d(spawn):
        lanes.host.peers(2)
        set_line(
            spawn.cwd, "src/shared.py", 18, "'BAD'" if spawn.attempt == 1 else "'D'"
        )

    lanes.host.plan.update({c: agent_c, d: agent_d})
    lanes.start(goal, root).wait()

    assert len(lanes.host.of(c)) == 2 and len(lanes.host.of(d)) == 2
    setups = _setups(log)
    assert setups.count(lane_dir(root, goal, c)) == 1, setups
    assert setups.count(lane_dir(root, goal, d)) == 2, setups


# ... with `lanes.setup` unset or blank nothing runs and lanes behave as without this story.
@pytest.mark.parametrize("value", [None, "   "])
def test_unset_or_blank_setup_runs_nothing(tmp_path, lanes, client, value):
    root = make_project(tmp_path, ignore=IGNORE)
    log = tmp_path / "lanes.log"
    set_setting("verify.build", command(tool(tmp_path, "verify", VERIFY), str(log)))
    if value is not None:
        resp = client.put("/db/settings/lanes.setup", json={"value": value})
        assert resp.status_code == 200
    goal = post_goal()
    ids = four_tasks(goal)
    four_agents(lanes.host, ids)
    result = lanes.start(goal, root).wait()

    assert lanes.host.of(ids["C"])[0].where == lane_dir(root, goal, ids["C"])
    assert _setups(log) == []
    assert result.get("status") == "done", result


# A command that exits non-zero, times out or cannot start spawns no agent for that task and
# parks the run (`status: parked`, `error_kind: lane_setup`) with a human escalation that holds
# the worktree folder and the command's output; the worktree is kept until the goal ends.
def test_a_failing_setup_spawns_no_agent_and_parks_the_run(tmp_path, lanes, client):
    root = make_project(tmp_path, ignore=IGNORE)
    _settings(client, tmp_path, mode="boom")
    goal = post_goal()
    c = post_task(goal, "C: rename the shared helpers", ["src/shared.py"])
    d = post_task(goal, "D: move the shared constants", ["src/shared.py"])
    lanes.host.plan.update(
        {
            c: lambda s: set_line(s.cwd, "src/shared.py", 2, "'C'"),
            d: lambda s: set_line(s.cwd, "src/shared.py", 18, "'D'"),
        }
    )
    result = lanes.start(goal, root).wait()

    lanes_root = real(root / ".sky-tower" / "lanes" / short(goal))
    assert [s for s in lanes.host.all() if s.where.startswith(lanes_root)] == []
    assert result.get("status") == "parked", result
    assert result.get("error") == "lane_setup", result
    named = [
        t for t in escalations() if "SETUP-BOOM" in t and f"lanes/{short(goal)}/" in t
    ]
    assert named, escalations()
    assert os.path.isdir(lanes_root) and os.listdir(
        lanes_root
    ), "the worktree was not kept"


@pytest.mark.parametrize("failure", ["cannot_start", "times_out"])
def test_a_setup_that_cannot_start_or_times_out_parks_the_run(
    tmp_path, lanes, client, failure
):
    import json
    import sys

    root = make_project(tmp_path, ignore=IGNORE)
    if failure == "cannot_start":
        value = json.dumps([str(tmp_path / "no-such-program-lanes")])
    else:
        set_setting("verify.timeout_seconds", "2")
        value = json.dumps([sys.executable, "-c", "import time; time.sleep(30)"])
    resp = client.put("/db/settings/lanes.setup", json={"value": value})
    assert resp.status_code == 200
    goal = post_goal()
    c = post_task(goal, "C: rename the shared helpers", ["src/shared.py"])
    d = post_task(goal, "D: move the shared constants", ["src/shared.py"])
    result = lanes.start(goal, root).wait()

    assert lanes.host.of(c) == [] and lanes.host.of(d) == []
    assert result.get("status") == "parked", result
    assert result.get("error") == "lane_setup", result


# A command that leaves a change git would commit (a file that is not git-ignored) is treated
# as a failure the same way, and the escalation names that file.
def test_a_setup_that_leaves_a_committable_file_parks_naming_it(
    tmp_path, lanes, client
):
    root = make_project(tmp_path, ignore=IGNORE)
    _settings(client, tmp_path, mode="leave")
    goal = post_goal()
    c = post_task(goal, "C: rename the shared helpers", ["src/shared.py"])
    d = post_task(goal, "D: move the shared constants", ["src/shared.py"])
    lanes.host.plan.update({c: lambda s: append(s.cwd, "src/c.py", "C = 1\n")})
    result = lanes.start(goal, root).wait()

    assert lanes.host.of(c) == [] and lanes.host.of(d) == []
    assert result.get("status") == "parked", result
    assert result.get("error") == "lane_setup", result
    assert any("setup_left.txt" in t for t in escalations()), escalations()
    assert not (root / "setup_left.txt").exists()
