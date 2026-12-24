"""Goal file claims are keyed by the goal, not the feature (parallel-lanes Story 6, Part A).

Two goals of one feature used to claim under one key (the feature scope): the second never
checked the first, and the first to finish dropped both. A ``single`` goal is held running by a
``spawn_fn`` that waits; a ``team`` goal by a ``start_fn`` that records the ``on_done`` it was
handed and never runs the FSM.
"""

from __future__ import annotations

import threading
import types

import pytest

from sky_tower_orchestrator.supervisor import file_claims

SCOPE = "gc_feature"


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    import sky_tower_orchestrator.runner.embeddings as emb

    monkeypatch.setattr(emb, "embed_async", lambda *a, **k: None)
    monkeypatch.setattr(emb, "embed", lambda *a, **k: None)
    file_claims._claims.clear()
    yield
    file_claims._claims.clear()


def _conn():
    from sky_tower_orchestrator.db.connection import get_db

    return get_db()


def _goal(files: list[str], text: str = "Goal: x") -> str:
    from sky_tower_orchestrator.db.queries.comms import post_message

    goal = post_message(
        _conn(),
        board="feature",
        scope=SCOPE,
        from_agent="planner",
        type="goal",
        text=text,
    )
    post_message(
        _conn(),
        board="feature",
        scope=SCOPE,
        from_agent="planner",
        type="task",
        text=f"edit {files}",
        goal_id=goal,
        files=files,
    )
    return goal


class HeldSingle:
    """A ``single`` goal whose drain agent runs until ``end()``."""

    def __init__(self, goal: str) -> None:
        from sky_tower_orchestrator.supervisor.goal_executor import start_goal_run

        self.goal = goal
        self.spawned = threading.Event()
        self.release = threading.Event()
        self.done = threading.Event()

        def spawn(*a, **k):
            self.spawned.set()
            self.release.wait(30)
            return {"cost_usd": 0.0, "session_id": None}

        self.out = start_goal_run(
            goal,
            executor_override="single",
            spawn_fn=spawn,
            on_done=lambda *a: self.done.set(),
            block=False,
        )
        if self.out.get("ok"):
            assert self.spawned.wait(30), "the drain agent never started"

    def end(self) -> None:
        self.release.set()
        if self.out.get("ok"):
            assert self.done.wait(30), "the drain never ended"


class HeldTeam:
    """A ``team`` goal whose FSM start is recorded, not run; ``end()`` finishes it."""

    def __init__(self, goal: str) -> None:
        from sky_tower_orchestrator.supervisor.goal_executor import start_goal_run

        self.goal = goal
        self.on_done = None

        def start(**kwargs):
            self.on_done = kwargs.get("on_done")
            return types.SimpleNamespace(run_id=f"held-{goal[:8]}", status="running")

        self.out = start_goal_run(goal, executor_override="team", start_fn=start)

    def end(self) -> None:
        if self.on_done is not None:
            done, self.on_done = self.on_done, None
            done(f"held-{self.goal[:8]}", {"status": "done"})


@pytest.fixture()
def held():
    runs: list = []
    yield runs
    for run in runs:
        run.end()


def test_a_single_goal_overlapping_a_running_goal_of_its_feature_is_refused(held):
    first = _goal(["src/shared.py"])
    second = _goal(["src/shared.py"])
    one = HeldSingle(first)
    held.append(one)
    assert one.out.get("ok"), one.out

    two = HeldSingle(second)
    held.append(two)
    assert two.out.get("ok") is False, two.out
    assert two.out.get("reason") == "project_busy", two.out
    assert two.out.get("holder") == first, two.out


def test_ending_one_goal_keeps_the_other_goals_claim():
    first = _goal(["src/api.py"])
    second = _goal(["studio/src/app.tsx"])
    one, two = HeldTeam(first), HeldTeam(second)
    try:
        assert one.out.get("ok") and two.out.get("ok"), (one.out, two.out)
        one.end()

        assert second in file_claims.active()
        assert first not in file_claims.active()
        three = HeldSingle(_goal(["studio/src/app.tsx"]))
        three.end()
        assert three.out.get("reason") == "project_busy", three.out
        assert three.out.get("holder") == second, three.out
    finally:
        one.end()
        two.end()


def test_a_refused_goal_does_not_drop_the_running_goals_claim(held):
    """The second single goal is disjoint, so it claims, then the board lock refuses it."""
    first = _goal(["src/api.py"])
    second = _goal(["studio/src/app.tsx"])
    one = HeldSingle(first)
    held.append(one)
    two = HeldSingle(second)
    held.append(two)
    assert two.out.get("ok") is False, two.out
    assert two.out.get("reason") != "project_busy", two.out

    assert file_claims.active() == {first: ["src/api.py"]}


def test_disjoint_goals_of_one_feature_both_run():
    first = _goal(["src/api.py"])
    second = _goal(["studio/src/app.tsx"])
    one, two = HeldTeam(first), HeldTeam(second)
    try:
        assert one.out.get("ok") and two.out.get("ok"), (one.out, two.out)
        assert file_claims.active() == {
            first: ["src/api.py"],
            second: ["studio/src/app.tsx"],
        }
    finally:
        one.end()
        two.end()
    assert file_claims.active() == {}


def test_serialize_feature_builds_false_turns_the_gate_off():
    from sky_tower_orchestrator.db.queries.app_settings import set_setting

    set_setting(_conn(), "serialize_feature_builds", "false")
    try:
        one = HeldTeam(_goal(["src/shared.py"]))
        two = HeldTeam(_goal(["src/shared.py"]))
        try:
            assert one.out.get("ok") and two.out.get("ok"), (one.out, two.out)
            assert file_claims.active() == {}
        finally:
            one.end()
            two.end()
    finally:
        set_setting(_conn(), "serialize_feature_builds", "true")


def test_a_refused_duplicate_start_of_a_running_goal_keeps_its_claim(held):
    """Review round 1: the duplicate start is refused, and must not drop the running claim."""
    from sky_tower_orchestrator.supervisor.goal_executor import start_goal_run

    goal = _goal(["src/x.py"])
    one = HeldSingle(goal)
    held.append(one)
    assert one.out.get("ok"), one.out

    dup = start_goal_run(
        goal, executor_override="single", spawn_fn=lambda *a, **k: {}, block=False
    )
    assert dup.get("ok") is False, dup
    assert file_claims.active() == {goal: ["src/x.py"]}


def test_a_loop_goal_beside_a_board_run_that_is_no_goal_is_refused_board_busy():
    """Review round 1: only a goal run with a file claim lets a loop goal share its board.

    A board run that is no goal (here a single-agent board run) claims no files, so the
    loop's tasks could not see it; the loop goal is refused ``board_busy``, as before.
    """
    from sky_tower_orchestrator.supervisor.board_run import start_board_run
    from sky_tower_orchestrator.supervisor.goal_executor import start_goal_run

    release, spawned, ended = threading.Event(), threading.Event(), threading.Event()

    def spawn(*a, **k):
        spawned.set()
        release.wait(30)
        return {"cost_usd": 0.0, "session_id": None}

    run = start_board_run(
        "feature",
        SCOPE,
        "single-agent",
        instructions="edit src/y.py",
        spawn_fn=spawn,
        on_done=lambda *a: ended.set(),
    )
    assert run.get("ok"), run
    started: dict = {}
    try:
        assert spawned.wait(30), "the board run never started"

        def start(**kwargs):
            started.update(kwargs)
            return types.SimpleNamespace(run_id="loop-run", status="running")

        out = start_goal_run(
            _goal(["src/y.py"]), executor_override="loop", start_fn=start
        )
        assert out.get("ok") is False, out
        assert out.get("reason") == "board_busy", out
        assert file_claims.active() == {}
    finally:
        release.set()
        assert ended.wait(30), "the board run never ended"
        if started.get("on_done"):
            started["on_done"]("loop-run", {"status": "done"})


def test_a_goal_running_as_single_is_refused_a_second_start_as_loop(held):
    """Review round 2: the loop bypass of the board lock is for OTHER goals' runs only.

    Started again as ``loop`` while it runs as ``single``, a goal would drain its DAG twice and
    lose its claim when the single run ends; it is refused ``board_busy`` and keeps its claim.
    """
    from sky_tower_orchestrator.supervisor.goal_executor import start_goal_run

    goal = _goal(["src/x.py"])
    one = HeldSingle(goal)
    held.append(one)
    assert one.out.get("ok"), one.out

    started: dict = {}

    def start(**kw):
        started.update(kw)
        return types.SimpleNamespace(run_id="L", status="running")

    dup = start_goal_run(goal, executor_override="loop", start_fn=start)
    assert dup.get("ok") is False and dup.get("reason") == "board_busy", dup
    assert not started
    assert file_claims.active() == {goal: ["src/x.py"]}


@pytest.mark.parametrize("executor", ["single", "loop"])
def test_two_simultaneous_starts_of_a_goal_give_only_one_the_claim(
    monkeypatch, executor
):
    from sky_tower_orchestrator.db.queries import comms_tasks
    from sky_tower_orchestrator.supervisor import goal_claims

    goal = _goal(["src/a.py"])
    both_passed_the_check = threading.Barrier(2)
    read = comms_tasks.feature_task_files

    def slow_read(*args):
        both_passed_the_check.wait(10)
        return read(*args)

    monkeypatch.setattr(comms_tasks, "feature_task_files", slow_read)
    releases: list = []

    refusals: list = []

    def start() -> None:
        refusal, release = goal_claims.claim(_conn(), goal, SCOPE, "", executor)
        refusals.append(refusal and refusal["reason"])
        releases.append(release)

    threads = [threading.Thread(target=start) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)

    assert sorted(refusals, key=str) == [None, "board_busy"]
    dropped = []
    for release in releases:
        file_claims.register(goal, ["src/a.py"])
        release()
        dropped.append(goal not in file_claims.active())
    assert sorted(dropped) == [False, True]


@pytest.mark.parametrize("executor", ["team", "loop"])
def test_a_duplicate_start_of_a_running_goal_never_runs_without_a_claim(held, executor):
    """The duplicate wins the board lock (no run holds it), so only the claim can stop it."""
    from sky_tower_orchestrator.supervisor.goal_executor import start_goal_run

    goal = _goal(["src/x.py"])
    one = HeldTeam(goal)
    held.append(one)
    assert one.out.get("ok"), one.out

    started: list = []

    def start(**kwargs):
        started.append(kwargs)
        return types.SimpleNamespace(run_id="dup", status="running")

    dup = start_goal_run(goal, executor_override=executor, start_fn=start)
    assert dup.get("ok") is False and dup.get("reason") == "board_busy", dup
    assert not started
    assert file_claims.active() == {goal: ["src/x.py"]}


def test_claims_everything_says_whether_a_file_list_claims_all_files():
    for files in (None, [], ["  "], ["."], ["/"], ["src/a.py", "./"], ["*"]):
        assert file_claims.claims_everything(files), files
    assert not file_claims.claims_everything(["src/a.py", "src/api/"])


def test_a_restart_of_a_goal_whose_run_just_ended_waits_for_its_claim(
    held, monkeypatch
):
    """A run shows ``parked`` before its ``on_done`` releases the claim: a restart in that
    window is no duplicate."""
    from sky_tower_orchestrator.supervisor import registry

    goal = _goal(["src/x.py"])
    one = HeldTeam(goal)
    held.append(one)
    assert one.out.get("ok"), one.out
    ended = types.SimpleNamespace(goal_id=goal, status="parked")
    monkeypatch.setitem(registry._registry, f"features/{SCOPE}/goals/ended", ended)

    release = threading.Timer(0.3, one.end)
    release.start()
    two = HeldTeam(goal)
    held.append(two)
    release.join(10)

    assert two.out.get("ok"), two.out
    assert file_claims.active() == {goal: ["src/x.py"]}


def test_a_duplicate_of_a_running_single_goal_is_refused_at_once_after_an_ended_run(
    held, monkeypatch
):
    """Review round 1: an ended FSM run of the goal (an earlier decompose, say) does not make a
    duplicate start of its running single goal wait 30 s before being refused."""
    import time as _time

    from sky_tower_orchestrator.supervisor import registry
    from sky_tower_orchestrator.supervisor.goal_executor import start_goal_run

    goal = _goal(["src/x.py"])
    one = HeldSingle(goal)
    held.append(one)
    assert one.out.get("ok"), one.out
    ended = types.SimpleNamespace(goal_id=goal, status="done")
    monkeypatch.setitem(registry._registry, f"features/{SCOPE}/goals/old", ended)

    began = _time.monotonic()
    dup = start_goal_run(
        goal, executor_override="single", spawn_fn=lambda *a, **k: {}, block=False
    )
    assert dup.get("ok") is False, dup
    assert _time.monotonic() - began < 5


def test_the_claim_is_released_even_when_lane_cleanup_raises(monkeypatch):
    """Review round 1: a failing end hook never leaves the goal claimed until a restart."""
    from sky_tower_orchestrator.supervisor import goal_claims

    goal = _goal(["src/x.py"])
    refusal, release = goal_claims.claim(_conn(), goal, SCOPE, "")
    assert refusal is None, refusal

    def boom(*_a, **_k):
        raise RuntimeError("cleanup failed")

    monkeypatch.setattr(goal_claims, "_end_lanes", boom)
    with pytest.raises(RuntimeError):
        release({"status": "error"})
    assert goal not in file_claims.active()
