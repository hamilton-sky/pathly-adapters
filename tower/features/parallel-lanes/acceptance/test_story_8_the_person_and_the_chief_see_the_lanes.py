"""Story 8: The person and the chief see the lanes (spec.md, Interfaces: `GET /runs/<run_id>`)."""

from __future__ import annotations

from lanes_acceptance_support import (
    append,
    client,
    db,
    four_tasks,
    lane_branch,
    lanes,
    make_project,
    post_goal,
    real,
    set_line,
    short,
    wait_for,
)

__all__ = ["client", "lanes"]

MISSING = object()


def _lanes_of(body: dict):
    """``lanes`` of a ``GET /runs/<run_id>`` body (the detail's top level, or its run)."""
    if "lanes" in body:
        return body["lanes"]
    return (body.get("run") or {}).get("lanes", MISSING)


def _held_goal(tmp_path, lanes):
    """The four-task goal with every agent held running until the test releases them."""
    root = make_project(tmp_path)
    goal = post_goal()
    ids = four_tasks(goal)
    work = {
        ids["A"]: lambda s: append(s.cwd, "src/api.py", "A_DONE = True\n"),
        ids["B"]: lambda s: append(
            s.cwd, "studio/src/app.tsx", "export const B = 1;\n"
        ),
        ids["C"]: lambda s: set_line(s.cwd, "src/shared.py", 2, "'C'"),
        ids["D"]: lambda s: set_line(s.cwd, "src/shared.py", 18, "'D'"),
    }
    for tid, do in work.items():

        def agent(spawn, do=do):
            do(spawn)
            lanes.host.hold(30)

        lanes.host.plan[tid] = agent
    run = lanes.start(goal, root)
    assert run.out.get("ok"), run.out
    wait_for(lambda: len(lanes.host.running) >= 1, "a task agent to start")
    lanes.host.peers(4)
    return root, goal, ids, run


def _chief_token(root) -> str:
    from sky_tower_orchestrator.db.queries import chief as sessions
    from sky_tower_orchestrator.db.queries.run_tokens import mint_run_token

    run_id = "chief-lanes-view"
    token = mint_run_token(db(), run_id, "chief", None, str(root), "project", str(root))
    sessions.create_session(
        db(),
        run_id=run_id,
        project_root=str(root),
        preset="operator",
        tier="operator",
        engine="claude",
        tab_id=None,
        cli_session_id=None,
        hook_secret_hash=None,
        settings_dir=None,
    )
    return token


# `GET /runs/<run_id>` of a live fan-out run has a `lanes` object: the running tasks with
# `place` (`shared` or `worktree`), and the merge queue.
def test_a_live_fan_out_runs_detail_shows_its_lanes(tmp_path, lanes, client):
    root, goal, ids, run = _held_goal(tmp_path, lanes)
    try:
        resp = client.get(f"/runs/{run.run_id}")
        assert resp.status_code == 200, resp.get_data(as_text=True)
        view = _lanes_of(resp.get_json())
    finally:
        lanes.host.release.set()
    run.wait()

    assert isinstance(view, dict), view
    assert view["max_workers"] == 4
    assert isinstance(view["merge_queue"], list)
    for entry in view["merge_queue"]:
        assert entry["state"] in ("waiting", "merging")
    running = {entry["task_id"]: entry for entry in view["running"]}
    assert set(running) == set(ids.values()), view
    assert running[ids["A"]]["place"] == "shared"
    assert running[ids["B"]]["place"] == "shared"
    for name in ("C", "D"):
        entry = running[ids[name]]
        assert entry["place"] == "worktree"
        assert real(entry["path"]).endswith(
            f"/.sky-tower/lanes/{short(goal)}/{short(ids[name])}"
        )
        assert entry["branch"] == lane_branch(goal, ids[name])
        assert entry["text"].startswith(f"{name}:")


def test_a_run_with_no_live_fan_out_shows_no_lanes(tmp_path, lanes, client):
    root, goal, ids, run = _held_goal(tmp_path, lanes)
    lanes.host.release.set()
    run.wait()
    resp = client.get(f"/runs/{run.run_id}")
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _lanes_of(resp.get_json()) is None


# A chief's run token can read it (`tower api GET /runs/<run_id>`).
def test_a_chiefs_run_token_can_read_the_lanes(tmp_path, lanes, client):
    root, goal, ids, run = _held_goal(tmp_path, lanes)
    try:
        resp = client.get(
            f"/runs/{run.run_id}", headers={"X-Tower-Run-Token": _chief_token(root)}
        )
        assert resp.status_code == 200, resp.get_data(as_text=True)
        view = _lanes_of(resp.get_json())
    finally:
        lanes.host.release.set()
    run.wait()
    assert isinstance(view, dict), view
    assert {e["task_id"] for e in view["running"]} == set(ids.values())
