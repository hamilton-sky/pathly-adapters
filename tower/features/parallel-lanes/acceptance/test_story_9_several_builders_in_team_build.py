"""Story 9: Several builders in team-build (spec.md, Interfaces: the team-build opt-in).

The goal runs as a ``team`` goal on the project-scoped ``team-build`` flow definition whose YAML
adds ``parallel_states: {BUILDING: {isolation: mixed}}``. The reviewer's spawn is where each test
looks; the run is aborted after what it needs to see.
"""

from __future__ import annotations

import threading
from pathlib import Path

from lanes_acceptance_support import (
    four_agents,
    four_tasks,
    landed_everything,
    lane_dir,
    lanes,
    make_project,
    post_goal,
    real,
    store_project_flow,
)

__all__ = ["lanes"]

REVIEW_WAIT = 90.0


def _opted_in_goal(tmp_path, lanes):
    root = make_project(tmp_path)
    store_project_flow(root, "team-build", {"BUILDING": {"isolation": "mixed"}})
    goal = post_goal()
    ids = four_tasks(goal)
    four_agents(lanes.host, ids)
    return root, goal, ids


def _storage(run, root) -> Path:
    state = run.state()
    assert state is not None, "the team run is not registered"
    if getattr(state, "storage_path", ""):
        return Path(state.storage_path)
    return Path(root) / "tower" / state.topic


# With a project-scoped `team-build` flow definition whose YAML adds
# `parallel_states: {BUILDING: {isolation: mixed}}` ..., a team goal's `BUILDING` runs the
# goal's ready tasks in lanes.
# The reviewer is spawned once, after the lanes landed, and reviews the joined result.
def test_an_opted_in_team_goal_builds_in_lanes_then_spawns_one_reviewer(
    tmp_path, lanes
):
    root, goal, ids = _opted_in_goal(tmp_path, lanes)
    reviewed = threading.Event()
    seen: dict = {}

    def stage_agent(spawn):
        if spawn.stage == "REVIEWING":
            seen.setdefault("landed", landed_everything(root))
            seen.setdefault(
                "tasks_ended",
                all(
                    s.ended is not None and s.ended <= spawn.started
                    for s in lanes.host.all()
                    if s.task_id
                ),
            )
            reviewed.set()
            lanes.host.hold(60)
        return {}

    lanes.host.stage_agent = stage_agent
    run = lanes.start(goal, root, executor="team")
    assert run.out.get("ok"), run.out
    try:
        assert reviewed.wait(REVIEW_WAIT), [
            (s.run_id, s.stage) for s in lanes.host.all()
        ]
        stage_spawns = lanes.host.stage_spawns()
    finally:
        lanes.abort(run)
        lanes.host.release.set()
        run.wait()

    task_spawns = {name: lanes.host.of(tid) for name, tid in ids.items()}
    assert all(task_spawns.values()), {k: len(v) for k, v in task_spawns.items()}
    assert task_spawns["A"][0].where == real(root)
    assert task_spawns["C"][0].where == lane_dir(root, goal, ids["C"])
    assert task_spawns["D"][0].where == lane_dir(root, goal, ids["D"])
    assert lanes.host.max_running >= 4
    # No one-builder BUILDING spawn: the stage's only spawn before review is the reviewer's.
    assert [s.stage for s in stage_spawns] == ["REVIEWING"], [
        (s.run_id, s.stage) for s in stage_spawns
    ]
    assert seen["tasks_ended"] is True
    assert seen["landed"] is True


# A `BUILDING` entered again after a failed review, with no ready task, runs the one builder
# spawn as today, so the review's failures are fixed.
def test_building_after_a_failed_review_with_no_ready_task_runs_one_builder(
    tmp_path, lanes
):
    root, goal, ids = _opted_in_goal(tmp_path, lanes)
    fixing = threading.Event()
    holder: dict = {}

    def stage_agent(spawn):
        if spawn.stage == "REVIEWING" and "reviewed" not in holder:
            holder["reviewed"] = spawn
            storage = _storage(holder["run"], root)
            (storage / "feedback").mkdir(parents=True, exist_ok=True)
            (storage / "feedback" / "REVIEW_FAILURES.md").write_text(
                "RESULT: FAIL\n\n- REVIEW-MARKER: rename `v02` back\n", encoding="utf-8"
            )
            return {}
        if "reviewed" in holder and "fix" not in holder:
            holder["fix"] = spawn
            fixing.set()
            lanes.host.hold(60)
        return {}

    lanes.host.stage_agent = stage_agent
    run = lanes.start(goal, root, executor="team")
    holder["run"] = run
    assert run.out.get("ok"), run.out
    try:
        assert fixing.wait(REVIEW_WAIT), [(s.run_id, s.stage) for s in lanes.host.all()]
        after_review = [
            s for s in lanes.host.all() if s.started > holder["reviewed"].started
        ]
    finally:
        lanes.abort(run)
        lanes.host.release.set()
        run.wait()

    # The first BUILDING drained the tasks in lanes ...
    assert all(lanes.host.of(tid) for tid in ids.values())
    assert lanes.host.of(ids["C"])[0].where == lane_dir(root, goal, ids["C"])
    # ... and after the failed review one builder spawn, not a drain, fixes the failures.
    assert after_review == [holder["fix"]], [(s.run_id, s.stage) for s in after_review]
    assert holder["fix"].task_id is None
    assert "REVIEW_FAILURES" in holder["fix"].prompt
