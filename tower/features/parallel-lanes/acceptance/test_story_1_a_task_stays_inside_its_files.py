"""Story 1: A task stays inside its files (spec.md)."""

from __future__ import annotations

from lanes_acceptance_support import (
    append,
    lanes,
    make_project,
    post_goal,
    post_task,
    section,
    set_setting,
    task_row,
)

__all__ = ["lanes"]


# A loop task that declares `files` and whose attempt changes a path outside them (and outside
# what the builder stage may always write, its feedback files and the server's exports) fails
# that attempt, even when its agent reported success.
# The failed attempt's `fail_reason`, and the next attempt's prompt, contain a `## Footprint`
# section that names every such path.
def test_an_attempt_that_changes_a_path_outside_its_files_fails_and_names_it(
    tmp_path, lanes
):
    root = make_project(tmp_path)
    set_setting("goal.task_max_attempts", "2")
    goal = post_goal()
    task = post_task(goal, "Add the parser endpoint", ["src/api.py"])
    seen: dict = {}

    def agent(spawn):
        if spawn.attempt == 2:
            seen["fail_reason"] = task_row(task)["fail_reason"]
        append(spawn.cwd, "src/api.py", f"API_{spawn.attempt} = 1\n")
        append(spawn.cwd, "src/stray_one.py", f"S1_{spawn.attempt} = 1\n")
        append(spawn.cwd, "src/other.py", f"O_{spawn.attempt} = 1\n")
        return {}  # the agent reports success

    lanes.host.plan[task] = agent
    lanes.start(goal, root).wait()

    spawns = lanes.host.of(task)
    assert len(spawns) == 2, [s.run_id for s in spawns]
    assert task_row(task)["task_status"] != "done"
    for text in (seen.get("fail_reason") or "", spawns[1].prompt):
        footprint = section(text, "Footprint")
        assert footprint is not None, text[-2000:]
        assert "src/stray_one.py" in footprint
        assert "src/other.py" in footprint
        assert "src/api.py" not in footprint
    last = section(task_row(task)["fail_reason"] or "", "Footprint")
    assert last is not None and "src/stray_one.py" in last


# While two shared-tree tasks run at the same time, a path the other task declared is not
# charged to this task.
def test_a_path_the_other_running_task_declared_is_not_charged(tmp_path, lanes):
    root = make_project(tmp_path)
    goal = post_goal()
    first = post_task(goal, "Add the parser endpoint", ["src/api.py"])
    second = post_task(goal, "Tune the other module", ["src/other.py"])

    def agent_first(spawn):
        if spawn.attempt == 1:
            lanes.host.peers(2)
            append(spawn.cwd, "src/other.py", "FROM_FIRST = 1\n")
            append(spawn.cwd, "src/stray_first.py", "STRAY = 1\n")
        append(spawn.cwd, "src/api.py", f"API_{spawn.attempt} = 1\n")

    def agent_second(spawn):
        lanes.host.peers(2)
        append(spawn.cwd, "src/other.py", "FROM_SECOND = 1\n")

    lanes.host.plan.update({first: agent_first, second: agent_second})
    lanes.start(goal, root).wait()

    a, b = lanes.host.of(first), lanes.host.of(second)
    assert (
        a and b and a[0].overlaps(b[0])
    ), "the two shared-tree tasks did not run at once"
    assert len(a) >= 2, "the attempt with a stray path was not sent back"
    footprint = section(a[1].prompt, "Footprint")
    assert footprint is not None
    assert "src/stray_first.py" in footprint
    assert "src/other.py" not in footprint
    assert task_row(second)["task_status"] == "done"
    # The second is not charged the path the first declared. (It may still be sent back for the
    # undeclared stray, which a shared tree cannot pin on one agent.)
    for text in [s.prompt for s in b[1:]] + [task_row(second)["fail_reason"] or ""]:
        assert "src/api.py" not in (section(text, "Footprint") or "")


# A task that declares no `files` is not footprint-checked.
def test_a_task_that_declares_no_files_is_not_footprint_checked(tmp_path, lanes):
    root = make_project(tmp_path)
    goal = post_goal()
    declared = post_task(goal, "Add the parser endpoint", ["src/api.py"])
    free = post_task(goal, "Tidy whatever needs it")  # no files

    def agent_declared(spawn):
        append(spawn.cwd, "src/api.py", f"API_{spawn.attempt} = 1\n")
        if spawn.attempt == 1:
            append(spawn.cwd, "src/stray_declared.py", "STRAY = 1\n")

    def agent_free(spawn):
        append(spawn.cwd, "src/free_one.py", "FREE = 1\n")
        append(spawn.cwd, "src/other.py", "FREE_OTHER = 1\n")

    lanes.host.plan.update({declared: agent_declared, free: agent_free})
    lanes.start(goal, root).wait()

    # The declared task is checked: its stray path sends it back with a Footprint section.
    checked = lanes.host.of(declared)
    assert len(checked) >= 2 and section(checked[1].prompt, "Footprint") is not None
    # The task with no files is not: one attempt, done, no Footprint anywhere.
    free_spawns = lanes.host.of(free)
    assert len(free_spawns) == 1
    row = task_row(free)
    assert row["task_status"] == "done" and row["attempts"] == 1
    assert "## Footprint" not in (row["fail_reason"] or "")
