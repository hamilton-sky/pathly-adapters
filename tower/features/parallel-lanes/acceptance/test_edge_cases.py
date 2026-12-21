"""spec.md "Edge cases": the rows no story test already covers.

Rows covered by a story's tests: a builder edits outside its files and two shared-tree tasks
(Story 1); two goals of one feature and a loop goal beside a single's claim (Story 6); a planner
task without files (Story 7); a spawn with `project_root` (Story 2); the non-git project
(Story 2); a first and a second conflict or red build and `verify.build` unset (Story 3); a
landing that does not apply (Story 4); an abort mid-drain (Story 5); team-build after a failed
review (Story 9); and `lanes.setup` unset, failing, leaving a file, and on a reused worktree
(Story 10).
"""

from __future__ import annotations

import time

from lanes_acceptance_support import (
    LOG_CWD,
    append,
    command,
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
    real,
    set_line,
    set_setting,
    store_project_flow,
    task_row,
    tool,
)

__all__ = ["lanes"]


def _lane_flow(root):
    store_project_flow(root, "goal-loop", {"DRAINING": {"isolation": "lane"}})


# A task declares no `files` | No footprint check; in `mixed` it runs in a worktree; in `lane`
# it runs alone.
def test_in_lane_isolation_a_task_without_files_runs_alone_and_the_rest_in_parallel(
    tmp_path, lanes
):
    root = make_project(tmp_path)
    _lane_flow(root)
    goal = post_goal()
    first = post_task(goal, "Add the endpoint", ["src/api.py"])
    second = post_task(goal, "Show the page", ["studio/src/app.tsx"])
    bare = post_task(goal, "Tidy whatever needs it")

    def agent(path):
        def run(spawn):
            lanes.host.peers(2, timeout=3.0)
            append(spawn.cwd, path, "X = 1\n")

        return run

    lanes.host.plan.update(
        {
            first: agent("src/api.py"),
            second: agent("studio/src/app.tsx"),
            bare: agent("src/bare.py"),
        }
    )
    result = lanes.start(goal, root).wait()
    a, b, n = lanes.host.of(first)[0], lanes.host.of(second)[0], lanes.host.of(bare)[0]
    assert a.overlaps(b)
    assert not n.overlaps(a) and not n.overlaps(b)
    assert all(s.where == real(root) for s in (a, b, n))
    assert result.get("status") == "done", result


# Client lanes put overlapping tasks in different lanes (`lane` isolation) | Server lanes put
# them in one lane; only they wait, the rest still run in parallel.
def test_server_lanes_join_overlapping_tasks_the_client_put_in_different_lanes(
    tmp_path, lanes
):
    root = make_project(tmp_path)
    _lane_flow(root)
    goal = post_goal()
    a = post_task(goal, "A: the endpoint", ["src/api.py"], lane="backend")
    b = post_task(goal, "B: the page", ["studio/src/app.tsx"], lane="frontend")
    c = post_task(goal, "C: shared one", ["src/shared.py"], lane="left")
    d = post_task(goal, "D: shared two", ["src/shared.py"], lane="right")

    def agent(path, line=None):
        def run(spawn):
            lanes.host.peers(3, timeout=3.0)
            if line is None:
                append(spawn.cwd, path, "X = 1\n")
            else:
                set_line(spawn.cwd, path, line, "'Y'")

        return run

    lanes.host.plan.update(
        {
            a: agent("src/api.py"),
            b: agent("studio/src/app.tsx"),
            c: agent("src/shared.py", 2),
            d: agent("src/shared.py", 18),
        }
    )
    result = lanes.start(goal, root).wait()
    sa, sb, sc, sd = (lanes.host.of(t)[0] for t in (a, b, c, d))
    assert not sc.overlaps(sd)
    assert sa.overlaps(sb)
    assert sa.overlaps(sc) or sa.overlaps(sd)
    assert result.get("status") == "done", result


# A new ready task overlaps two running tasks of different lanes | It waits until neither runs.
def test_a_new_ready_task_overlapping_two_running_lanes_waits_for_both(tmp_path, lanes):
    root = make_project(tmp_path)
    _lane_flow(root)
    goal = post_goal()
    p = post_task(goal, "P: the endpoint", ["src/api.py"], lane="lp")
    q = post_task(goal, "Q: the other module", ["src/other.py"], lane="lq")
    t0 = post_task(goal, "T0: a quick one", ["src/t0.py"], lane="l0")
    r = post_task(
        goal, "R: both", ["src/api.py", "src/other.py"], lane="lr", depends_on=[t0]
    )
    s2 = post_task(goal, "S2: elsewhere", ["src/s2.py"], lane="ls", depends_on=[t0])

    def slow(path):
        def run(spawn):
            lanes.host.peers(3, timeout=3.0)
            time.sleep(1.5)
            append(spawn.cwd, path, "SLOW = 1\n")

        return run

    lanes.host.plan.update(
        {
            p: slow("src/api.py"),
            q: slow("src/other.py"),
            t0: lambda s: (
                lanes.host.peers(3, timeout=3.0),
                append(s.cwd, "src/t0.py", "T = 1\n"),
            ),
            r: lambda s: append(s.cwd, "src/api.py", "R = 1\n"),
            s2: lambda s: append(s.cwd, "src/s2.py", "S2 = 1\n"),
        }
    )
    lanes.start(goal, root).wait()
    sp, sq, s0, sr = (lanes.host.of(t)[0] for t in (p, q, t0, r))
    assert sp.overlaps(sq) and sp.overlaps(s0)
    assert not sr.overlaps(sp) and not sr.overlaps(sq)
    # Only R waits: S2, ready with it and disjoint, runs while P and Q still run.
    s_two = lanes.host.of(s2)[0]
    assert s_two.overlaps(sp) and s_two.overlaps(sq)
    assert task_row(r)["task_status"] == "done"


# Studio or `tower-pty-host` gets a spawn with `project_root` | Child `SKY_TOWER_PROJECT_ROOT` =
# `project_root`; a payload without it keeps today's `cwd`.
def test_the_pty_host_uses_project_root_when_given_and_cwd_without_it(
    monkeypatch, tmp_path
):
    import sys
    import threading

    from sky_tower_orchestrator.pty_host import SpawnHost
    from sky_tower_orchestrator.pty_host import client as host_client
    from sky_tower_orchestrator.pty_host import host as host_mod

    results: dict = {}
    done = threading.Event()

    def _result(**kwargs):
        results[kwargs.get("run_id")] = kwargs
        if len(results) == 2:
            done.set()
        return True

    for module in (host_client, host_mod.client):
        monkeypatch.setattr(module, "post_started", lambda **k: True, raising=False)
        monkeypatch.setattr(module, "post_result", _result, raising=False)
    main = tmp_path / "main"
    folder = main / ".sky-tower" / "lanes" / "g" / "t"
    folder.mkdir(parents=True)
    code = "import os; print('ROOT=' + os.environ['SKY_TOWER_PROJECT_ROOT'] + '|END')"
    host = SpawnHost()
    for run_id, extra in (
        ("run-with", {"project_root": str(main)}),
        ("run-without", {}),
    ):
        host._dispatch(
            {
                "type": "TERMINAL_SPAWN",
                "topic": "demo",
                "run_id": run_id,
                "tab_id": f"tab-{run_id}",
                "adapter": "claude",
                "argv": [sys.executable, "-c", code],
                "cwd": str(folder),
                "interactive": False,
                **extra,
            }
        )
    assert done.wait(30), results
    assert f"ROOT={main}|END" in results["run-with"]["stdout_tail"]
    assert f"ROOT={folder}|END" in results["run-without"]["stdout_tail"]


# Retry of a worktree task (same lease, proof failed) | The same worktree and branch are
# reused, not recreated.
def test_a_retried_worktree_task_reuses_its_worktree_and_branch(tmp_path, lanes):
    root = make_project(tmp_path, ignore=".scratch/\n")
    goal = post_goal()
    c = post_task(goal, "C: rename the helpers", ["src/shared.py"])
    d = post_task(goal, "D: move the constants", ["src/shared.py"])

    def agent_c(spawn):
        note_place(spawn)
        spawn.notes["left"] = (spawn.cwd / ".scratch" / "attempt1").exists()
        if spawn.attempt == 1:
            (spawn.cwd / ".scratch").mkdir(exist_ok=True)
            (spawn.cwd / ".scratch" / "attempt1").write_text("x", encoding="utf-8")
            return {"outcome": "failed", "error": "not yet"}
        set_line(spawn.cwd, "src/shared.py", 2, "'C'")

    lanes.host.plan.update(
        {c: agent_c, d: lambda s: set_line(s.cwd, "src/shared.py", 18, "'D'")}
    )
    lanes.start(goal, root).wait()
    first, second = lanes.host.of(c)[:2]
    assert first.where == second.where == lane_dir(root, goal, c)
    assert first.notes["branch"] == second.notes["branch"] == lane_branch(goal, c)
    assert second.notes["left"] is True


# A task depends on a worktree task that has not landed yet | It runs in a worktree cut from the
# integration head (which holds that work).
def test_a_task_depending_on_an_unlanded_worktree_task_runs_from_the_integration_head(
    tmp_path, lanes
):
    root = make_project(tmp_path)
    goal = post_goal()
    c = post_task(goal, "C: rename the helpers", ["src/shared.py"])
    d = post_task(goal, "D: move the constants", ["src/shared.py"])
    e = post_task(goal, "E: use the renamed helpers", ["src/api.py"], depends_on=[c])

    def agent_e(spawn):
        note_place(spawn)
        append(spawn.cwd, "src/api.py", "E = 1\n")

    lanes.host.plan.update(
        {
            c: lambda s: (
                lanes.host.peers(2),
                set_line(s.cwd, "src/shared.py", 2, "'C'"),
            ),
            d: lambda s: (
                lanes.host.peers(2),
                set_line(s.cwd, "src/shared.py", 18, "'D'"),
            ),
            e: agent_e,
        }
    )
    result = lanes.start(goal, root).wait()
    spawn_e = lanes.host.of(e)[0]
    assert spawn_e.where == lane_dir(root, goal, e)
    assert "v02 = 'C'" in spawn_e.notes["shared"]
    assert result.get("status") == "done", result


# A worktree task depends on a shared-tree task that finished after the integration base was
# cut | The integration branch is refreshed with the project tree before the worktree is cut.
def test_a_worktree_cut_after_a_shared_task_finished_sees_its_change(tmp_path, lanes):
    root = make_project(tmp_path)
    goal = post_goal()
    a = post_task(goal, "A: the endpoint", ["src/api.py"])
    c = post_task(goal, "C: rename the helpers", ["src/shared.py"])
    d = post_task(goal, "D: move the constants", ["src/shared.py"])
    f = post_task(
        goal,
        "F: wire the endpoint\n\nIsolation: worktree\n",
        ["src/other.py"],
        depends_on=[a],
    )

    def agent_f(spawn):
        spawn.notes["api"] = (spawn.cwd / "src" / "api.py").read_text(encoding="utf-8")
        append(spawn.cwd, "src/other.py", "F = 1\n")

    lanes.host.plan.update(
        {
            a: lambda s: (
                lanes.host.peers(3),
                append(s.cwd, "src/api.py", "A_DONE = True\n"),
            ),
            c: lambda s: (
                lanes.host.peers(3),
                set_line(s.cwd, "src/shared.py", 2, "'C'"),
            ),
            d: lambda s: (
                lanes.host.peers(3),
                set_line(s.cwd, "src/shared.py", 18, "'D'"),
            ),
            f: agent_f,
        }
    )
    result = lanes.start(goal, root).wait()
    spawn_f = lanes.host.of(f)[0]
    assert spawn_f.where == lane_dir(root, goal, f)
    assert "A_DONE = True" in spawn_f.notes["api"]
    assert result.get("status") == "done", result


# The refresh itself conflicts | The run parks for the person (`lane_merge`).
def test_a_refresh_that_conflicts_parks_the_run(tmp_path, lanes):
    root = make_project(tmp_path)
    goal = post_goal()
    c = post_task(goal, "C: set the limit\n\nIsolation: worktree\n", ["src/shared.py"])
    f = post_task(
        goal,
        "F: use the limit\n\nIsolation: worktree\n",
        ["src/other.py"],
        depends_on=[c],
    )

    def agent_c(spawn):
        set_line(spawn.cwd, "src/shared.py", 10, "'C'")
        # The person edits the same line in the project tree meanwhile.
        set_line(root, "src/shared.py", 10, "'PERSON'")

    lanes.host.plan.update(
        {c: agent_c, f: lambda s: append(s.cwd, "src/other.py", "F\n")}
    )
    result = lanes.start(goal, root).wait()
    assert lanes.host.of(c)[0].where == lane_dir(root, goal, c)
    assert lanes.host.of(f) == []
    assert result.get("status") == "parked", result
    assert result.get("error") == "lane_merge", result


# A worktree task changed nothing | Nothing to commit or merge; the task completes.
def test_a_worktree_task_that_changed_nothing_completes(tmp_path, lanes):
    root = make_project(tmp_path)
    goal = post_goal()
    c = post_task(
        goal, "C: check the helpers\n\nIsolation: worktree\n", ["src/shared.py"]
    )
    lanes.host.plan[c] = lambda s: None
    result = lanes.start(goal, root).wait()
    assert lanes.host.of(c)[0].where == lane_dir(root, goal, c)
    row = task_row(c)
    assert row["task_status"] == "done" and row["attempts"] == 1
    assert result.get("status") == "done", result


# No git identity configured | Commits are made with `-c user.name=Sky-Tower
# -c user.email=tower@localhost`.
def test_without_a_git_identity_lane_commits_are_made_as_sky_tower(
    tmp_path, lanes, monkeypatch
):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-global-gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in (
        "GIT_AUTHOR_NAME",
        "GIT_AUTHOR_EMAIL",
        "GIT_COMMITTER_NAME",
        "GIT_COMMITTER_EMAIL",
        "EMAIL",
    ):
        monkeypatch.delenv(name, raising=False)
    root = make_project(tmp_path, identity=False)
    git(root, "config", "user.useConfigOnly", "true")
    goal = post_goal()
    c = post_task(goal, "C: rename the helpers", ["src/shared.py"])
    d = post_task(goal, "D: move the constants", ["src/shared.py"])
    e = post_task(
        goal, "E: look at the integration branch", ["src/api.py"], depends_on=[c, d]
    )

    def agent_e(spawn):
        spawn.notes["authors"] = git(
            root,
            "log",
            "--format=%an <%ae>|%cn <%ce>",
            "--first-parent",
            "-2",
            integration_branch(goal),
            check=False,
        )
        append(spawn.cwd, "src/api.py", "E = 1\n")

    lanes.host.plan.update(
        {
            c: lambda s: (
                lanes.host.peers(2),
                set_line(s.cwd, "src/shared.py", 2, "'C'"),
            ),
            d: lambda s: (
                lanes.host.peers(2),
                set_line(s.cwd, "src/shared.py", 18, "'D'"),
            ),
            e: agent_e,
        }
    )
    result = lanes.start(goal, root).wait()
    authors = [
        line for line in lanes.host.of(e)[0].notes["authors"].splitlines() if line
    ]
    assert authors, "no commit on the integration branch"
    assert all(
        line == "Sky-Tower <tower@localhost>|Sky-Tower <tower@localhost>"
        for line in authors
    ), authors
    assert result.get("status") == "done", result


# `lanes.setup` fails in the integration worktree | The acquiring task is refused the same way;
# `verify.build` never runs in an unset-up tree.
def test_a_setup_failing_in_the_integration_worktree_refuses_the_task(tmp_path, lanes):
    root = make_project(tmp_path, ignore=".lanes_setup/\n")
    log = tmp_path / "lanes.log"
    setup = tool(
        tmp_path,
        "setup_boom_integrate",
        LOG_CWD
        + "if os.path.basename(os.getcwd()) == 'integrate':\n"
        + "    print('SETUP-BOOM')\n    sys.exit(3)\n",
    )
    set_setting("lanes.setup", command(setup, str(log), "setup"))
    set_setting(
        "verify.build",
        command(tool(tmp_path, "verify_log", LOG_CWD), str(log), "verify"),
    )
    goal = post_goal()
    c = post_task(goal, "C: rename the helpers", ["src/shared.py"])
    d = post_task(goal, "D: move the constants", ["src/shared.py"])
    result = lanes.start(goal, root).wait()

    lines = log_lines(log)
    assert ("setup", integrate_dir(root, goal)) in lines, lines
    assert ("verify", integrate_dir(root, goal)) not in lines
    assert result.get("status") == "parked", result
    assert result.get("error") == "lane_setup", result
    lanes_root = real(root / ".sky-tower" / "lanes")
    assert [s.run_id for s in lanes.host.all() if s.where.startswith(lanes_root)] == []
