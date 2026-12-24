"""``GET /runs/<run_id>`` shows a live fan-out run's lanes (parallel-lanes, Story 8).

The registry is filled the way ``MixedIsolation`` and ``lane_merge`` fill it; ids are unique
per test because ``lane_registry`` is process-wide.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest

from sky_tower_orchestrator.supervisor import lane_registry


@pytest.fixture()
def client():
    from sky_tower_orchestrator.http_server import app

    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


class Run:
    """One FSM run in ``root``, its history row, and the lanes a test gives it."""

    def __init__(self, root: str) -> None:
        from sky_tower_orchestrator.db.connection import get_db
        from sky_tower_orchestrator.db.queries.run_history import upsert_run

        self.root = root
        self.id = f"run-{uuid.uuid4().hex}"
        self.goal = f"goal-{uuid.uuid4().hex}"
        self.keys: list[str] = []
        self.queued: list[str] = []
        upsert_run(get_db(), root, "featX", self.id, "running", board_scope="featX")

    def place(self, task_id, *, worktree=False, text="do it", files=None) -> str:
        key = f"sched-{self.id}-{task_id}"
        path = f"{self.root}/.sky-tower/lanes/g/{task_id}" if worktree else self.root
        placement = {
            "run_id": self.id,
            "project_root": self.root,
            "goal_id": self.goal,
            "task_id": task_id,
            "text": text,
            "files": files if files is not None else [f"{task_id}.py"],
            "place": "worktree" if worktree else "shared",
            "path": path,
            "branch": f"tower/g/{task_id}" if worktree else "",
        }
        lane_registry.add(key, placement)
        self.keys.append(key)
        return key

    @property
    def queue_key(self) -> str:
        """``lane_merge`` queues a goal-less run's tasks under the run."""
        return self.goal or f"run:{self.id}"

    def queue(self, task_id: str, *, merging: bool = False) -> None:
        lane_registry.join_merge_queue(self.queue_key, task_id)
        if merging:
            lane_registry.merging(self.queue_key, task_id)
        self.queued.append(task_id)

    def end(self) -> None:
        for task_id in self.queued:
            lane_registry.leave_merge_queue(self.queue_key, task_id, "merged")
        for key in self.keys:
            lane_registry.remove(key)
        lane_registry.landed(self.goal)
        self.queued, self.keys = [], []


@pytest.fixture()
def make_run(tmp_path):
    runs: list[Run] = []

    def make() -> Run:
        runs.append(Run(str(tmp_path).replace("\\", "/")))
        return runs[-1]

    yield make
    for run in runs:
        run.end()


def _lanes(client, run, **kwargs):
    resp = client.get(f"/runs/{run.id}", **kwargs)
    assert resp.status_code == 200, resp.get_data(as_text=True)
    body = resp.get_json()
    assert "lanes" in body, sorted(body)
    return body["lanes"]


def _busy_run(make_run) -> Run:
    """Two shared-tree tasks and one worktree task running, one merging, one waiting."""
    run = make_run()
    lane_registry.set_max_workers(run.id, 6)
    run.place("aaaa", text="Add the parser endpoint\nwith more detail below")
    run.place("bbbb", text="x" * 120)
    run.place("cccc", worktree=True, text="Rename shared helpers")
    run.place("dddd", worktree=True, text="Split the parser\nwith notes")
    run.place("eeee", worktree=True, text="y" * 120)
    run.queue("dddd", merging=True)
    run.queue("eeee")
    return run


def test_a_live_fan_out_run_shows_running_tasks_and_the_merge_queue(client, make_run):
    view = _lanes(client, _busy_run(make_run))

    assert view["max_workers"] == 6
    assert view["running"] == [
        {
            "task_id": "aaaa",
            "text": "Add the parser endpoint",
            "place": "shared",
            "path": ".",
            "branch": None,
        },
        {
            "task_id": "bbbb",
            "text": "x" * 80,
            "place": "shared",
            "path": ".",
            "branch": None,
        },
        {
            "task_id": "cccc",
            "text": "Rename shared helpers",
            "place": "worktree",
            "path": ".sky-tower/lanes/g/cccc",
            "branch": "tower/g/cccc",
        },
    ]
    assert view["merge_queue"] == [
        {"task_id": "dddd", "text": "Split the parser", "state": "merging"},
        {"task_id": "eeee", "text": "y" * 80, "state": "waiting"},
    ]


def test_a_task_waiting_its_turn_or_refused_is_not_shown_running(client, make_run):
    run = make_run()
    run.place("first", files=["same.py"])
    run.place("second", files=["same.py"])
    refused = run.place("third")
    lane_registry.refuse(refused, "the integration refresh conflicted")

    view = _lanes(client, run)

    assert [e["task_id"] for e in view["running"]] == ["first"]
    assert view["merge_queue"] == []


def test_a_finished_run_shows_no_lanes(client, make_run):
    run = _busy_run(make_run)
    run.end()

    assert _lanes(client, run) is None


def test_a_single_spawn_run_shows_no_lanes(client, make_run):
    assert _lanes(client, make_run()) is None


def test_the_run_list_is_unchanged(client, make_run):
    run = _busy_run(make_run)

    rows = client.get(f"/runs?project_root={run.root}").get_json()

    assert [r["run_id"] for r in rows] == [run.id]
    assert "lanes" not in rows[0]


def test_a_chiefs_run_token_gets_the_same_lanes(client, make_run):
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries import chief as sessions
    from sky_tower_orchestrator.db.queries.run_tokens import mint_run_token

    run = _busy_run(make_run)
    chief = f"chief-{uuid.uuid4().hex}"
    token = mint_run_token(
        get_db(), chief, "chief", None, run.root, "project", run.root
    )
    sessions.create_session(
        get_db(),
        run_id=chief,
        project_root=run.root,
        preset="operator",
        tier="operator",
        engine="claude",
        tab_id=None,
        cli_session_id=None,
        hook_secret_hash=None,
        settings_dir=None,
    )

    seen = _lanes(client, run, headers={"X-Tower-Run-Token": token})

    assert seen == _lanes(client, run)
    assert seen["running"]


def test_mixed_isolation_records_its_worker_cap_for_the_run(client, make_run, tmp_path):
    from sky_tower_orchestrator.supervisor.mixed_isolation import MixedIsolation

    run = make_run()
    isolation = MixedIsolation("featX", "featX", run.goal, max_workers=2)
    state = SimpleNamespace(
        project_root=run.root, run_id=run.id, db_path="", fsm_port=0
    )
    workspace = isolation.acquire(
        {"id": "solo", "text": "solo", "files": '["a.py"]'}, state
    )
    try:
        view = _lanes(client, run)
    finally:
        isolation.release(workspace, success=True)

    assert view["max_workers"] == 2
    assert [e["task_id"] for e in view["running"]] == ["solo"]


def test_two_goal_less_runs_never_show_each_others_merge_queue(client, make_run):
    """Goal-less runs each have their own merge queue, keyed by the run."""
    one, two = make_run(), make_run()
    one.goal = two.goal = ""
    one.place("a111", worktree=True)
    two.place("b222", worktree=True)
    two.queue("b222", merging=True)

    assert _lanes(client, one)["merge_queue"] == []
    assert _lanes(client, two)["merge_queue"] == [
        {"task_id": "b222", "text": "do it", "state": "merging"}
    ]
