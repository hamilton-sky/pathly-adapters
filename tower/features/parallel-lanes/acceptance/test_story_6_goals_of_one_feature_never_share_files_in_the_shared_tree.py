"""Story 6: Goals of one feature never share files in the shared tree (spec.md).

A ``team`` goal that holds its claim is started through ``start_goal_run``'s own ``start_fn``
seam (the FSM start it calls), so it is "running" until the test ends it by calling the
``on_done`` the executor handed that start. A ``single`` goal's drain agent is the ``spawn_fn``
``start_goal_run`` takes.
"""

from __future__ import annotations

import threading
import types

import pytest
from lanes_acceptance_support import (
    append,
    lane_dir,
    lanes,
    make_project,
    post_goal,
    post_task,
    task_row,
)

__all__ = ["lanes"]


class HeldTeam:
    """A ``team`` goal whose FSM start is recorded, not run; ``end()`` finishes it."""

    def __init__(self, goal: str, root) -> None:
        from sky_tower_orchestrator.supervisor.goal_executor import start_goal_run

        self.on_done = None
        self.goal = goal

        def start(**kwargs):
            self.on_done = kwargs.get("on_done")
            return types.SimpleNamespace(run_id=f"held-{goal[:8]}", status="running")

        self.out = start_goal_run(
            goal, executor_override="team", project_root=str(root), start_fn=start
        )

    def end(self) -> None:
        if self.on_done is not None:
            done, self.on_done = self.on_done, None
            done(f"held-{self.goal[:8]}", {"status": "done"})


@pytest.fixture()
def held():
    teams: list[HeldTeam] = []
    yield teams
    for team in teams:
        team.end()


def _start(goal: str, root, executor: str, teams: list):
    """Start ``goal`` with ``executor``; a team is held, a single's agent returns at once."""
    from sky_tower_orchestrator.supervisor.goal_executor import start_goal_run

    if executor == "team":
        team = HeldTeam(goal, root)
        teams.append(team)
        return team.out
    finished = threading.Event()
    out = start_goal_run(
        goal,
        executor_override="single",
        project_root=str(root),
        spawn_fn=lambda *a, **k: {"cost_usd": 0.0, "session_id": None},
        on_done=lambda *a: finished.set(),
    )
    if out.get("ok"):
        finished.wait(30)
    return out


# Starting a `single` or `team` goal whose files overlap a running goal of the same feature is
# refused with `reason: project_busy` and `holder` set to the other goal's id.
@pytest.mark.parametrize("executor", ["single", "team"])
def test_a_goal_overlapping_a_running_goal_of_its_feature_is_refused(
    tmp_path, lanes, held, executor
):
    root = make_project(tmp_path)
    first = post_goal("Goal: rename the helpers")
    post_task(first, "Rename the helpers", ["src/shared.py"])
    second = post_goal("Goal: move the constants")
    post_task(second, "Move the constants", ["src/shared.py"])

    running = HeldTeam(first, root)
    held.append(running)
    assert running.out.get("ok"), running.out

    out = _start(second, root, executor, held)
    assert out.get("ok") is False, out
    assert out.get("reason") == "project_busy", out
    assert out.get("holder") == first, out


# When either of two goals of one feature ends, the other goal's claim is still held.
@pytest.mark.parametrize("ending", ["first", "second"])
def test_when_one_of_two_goals_ends_the_others_claim_is_still_held(
    tmp_path, lanes, held, ending
):
    root = make_project(tmp_path)
    first = post_goal("Goal: the api")
    post_task(first, "Add the endpoint", ["src/api.py"])
    second = post_goal("Goal: the page")
    post_task(second, "Show the page", ["studio/src/app.tsx"])

    one, two = HeldTeam(first, root), HeldTeam(second, root)
    held.extend([one, two])
    assert one.out.get("ok") and two.out.get("ok"), (one.out, two.out)
    ended, still = (one, two) if ending == "first" else (two, one)
    ended.end()

    still_file = "src/api.py" if still is one else "studio/src/app.tsx"
    third = post_goal("Goal: touch the same file")
    post_task(third, "Touch it", [still_file])
    out = _start(third, root, "single", held)
    assert out.get("ok") is False, out
    assert out.get("reason") == "project_busy", out
    assert out.get("holder") == still.goal, out


# A `loop` goal is never refused for overlap: its tasks that overlap a running task or another
# goal's claim run in their own worktrees instead.
def test_a_loop_goal_overlapping_a_running_single_goal_runs_its_task_in_a_worktree(
    tmp_path, lanes
):
    from sky_tower_orchestrator.supervisor.goal_executor import start_goal_run

    root = make_project(tmp_path)
    single = post_goal("Goal: rename the helpers")
    post_task(single, "Rename the helpers", ["src/shared.py"])
    loop = post_goal("Goal: move the constants")
    task = post_task(loop, "Move the constants", ["src/shared.py"])

    release = threading.Event()
    single_done = threading.Event()

    def held_drain(*a, **k):
        release.wait(60)
        return {"cost_usd": 0.0, "session_id": None}

    try:
        out = start_goal_run(
            single,
            executor_override="single",
            project_root=str(root),
            spawn_fn=held_drain,
            on_done=lambda *a: single_done.set(),
        )
        assert out.get("ok"), out
        lanes.host.plan[task] = lambda s: append(s.cwd, "src/shared.py", "MOVED = 1\n")
        run = lanes.start(loop, root)
        assert run.out.get("ok"), run.out
        result = run.wait()
    finally:
        release.set()
        single_done.wait(30)

    assert lanes.host.of(task)[0].where == lane_dir(root, loop, task)
    assert task_row(task)["task_status"] == "done"
    assert result.get("status") == "done", result
