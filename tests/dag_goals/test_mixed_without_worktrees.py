"""`isolation: mixed` on a project with no worktrees (not a git repo): a task with no `files`
runs alone instead of pulling the ready tasks into its group, and a task that overlaps another
goal's earlier file claim waits for it instead of sharing the tree."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from types import SimpleNamespace

import pytest

from sky_tower_orchestrator.supervisor import file_claims, lane_registry
from sky_tower_orchestrator.supervisor.mixed_isolation import MixedIsolation


@pytest.fixture(autouse=True)
def _claims():
    file_claims._claims.clear()
    yield
    file_claims._claims.clear()


def _task(files) -> dict:
    return {"id": uuid.uuid4().hex, "files": files, "text": "t", "attempts": 0}


class Goal:
    """One goal's drain isolation over a folder that cannot have worktrees."""

    def __init__(self, root, goal_id: str) -> None:
        self.iso = MixedIsolation(
            "feature", "s", goal_id, max_workers=4, project_root=str(root)
        )
        self.state = SimpleNamespace(
            project_root=str(root), db_path="", fsm_port=8765, run_id=goal_id
        )
        self.ws = None
        self.result: list[bool] = []
        self.stop = threading.Event()

    def start(self, files) -> threading.Thread:
        task = _task(files)
        self.iso.assign_lanes([task], [])
        self.ws = self.iso.acquire(task, self.state)
        thread = threading.Thread(
            target=lambda: self.result.append(
                self.iso.wait_turn(self.ws, self.stop.is_set)
            ),
            daemon=True,
        )
        thread.start()
        return thread

    def finish(self) -> None:
        self.iso.release(self.ws, success=True)


def _ids() -> tuple[str, str]:
    return uuid.uuid4().hex, uuid.uuid4().hex


def test_a_task_with_no_files_does_not_group_the_ready_tasks(tmp_path):
    iso = MixedIsolation("feature", "s", "g", project_root=str(tmp_path))
    declared, bare, other = _task(["a.py"]), _task([]), _task(["b.py"])

    lanes = iso.assign_lanes([declared, bare, other], [])

    assert lanes[declared["id"]] != lanes[other["id"]]
    assert lanes[bare["id"]] == lanes[declared["id"]]


def test_a_task_overlapping_an_earlier_goals_claim_waits_for_it(tmp_path):
    first, second = _ids()
    file_claims.register(first, ["src/x.py"])
    file_claims.register(second, ["src/x.py"])
    later = Goal(tmp_path, second)

    thread = later.start(["src/x.py"])
    thread.join(1.0)
    assert thread.is_alive(), "shared the tree beside another goal's claim"
    assert lane_registry.running(second) == []

    file_claims.release(first)
    thread.join(10)
    assert later.result == [True]
    assert len(lane_registry.running(second)) == 1
    later.finish()


def test_the_earlier_goal_does_not_wait_on_the_task_that_waits_for_it(tmp_path):
    first, second = _ids()
    file_claims.register(first, ["src/x.py"])
    file_claims.register(second, ["src/x.py"])
    later, earlier = Goal(tmp_path, second), Goal(tmp_path, first)
    waiting = later.start(["src/x.py"])

    running = earlier.start(["src/x.py"])
    running.join(10)
    assert earlier.result == [True], "both goals wait on each other"

    file_claims.release(first)  # its task still runs: the later one waits for that
    waiting.join(1.0)
    assert waiting.is_alive()
    earlier.finish()
    waiting.join(10)
    assert later.result == [True]
    later.finish()


def test_a_disjoint_task_does_not_wait_and_a_stopped_or_released_one_gives_up(
    tmp_path,
):
    first, second = _ids()
    file_claims.register(first, ["src/x.py"])
    file_claims.register(second, ["src/x.py", "src/y.py"])

    free = Goal(tmp_path, second)
    free.start(["src/y.py"]).join(10)
    assert free.result == [True]
    free.finish()

    stopped = Goal(tmp_path, second)
    thread = stopped.start(["src/x.py"])
    stopped.stop.set()
    thread.join(10)
    assert stopped.result == [False]
    stopped.finish()

    released = Goal(tmp_path, second)
    thread = released.start(["src/x.py"])
    time.sleep(0.2)
    released.finish()
    file_claims.release(first)
    thread.join(10)
    assert released.result == [False]
    assert lane_registry.running(second) == []


def test_a_task_waiting_on_an_earlier_goals_claim_logs_the_wait_once(tmp_path, caplog):
    first, second = _ids()
    file_claims.register(first, ["src/x.py"])
    file_claims.register(second, ["src/x.py"])
    later = Goal(tmp_path, second)

    with caplog.at_level(logging.INFO, logger="tower.mixed_isolation"):
        thread = later.start(["src/x.py"])
        thread.join(1.6)  # several polls
        assert thread.is_alive()
        file_claims.release(first)
        thread.join(10)

    waits = [r for r in caplog.records if "earlier goal" in r.getMessage()]
    assert len(waits) == 1, [r.getMessage() for r in caplog.records]
    assert str(later.ws.lease_id) in waits[0].getMessage()
    later.finish()


def test_a_task_that_waits_for_no_claim_logs_no_wait(tmp_path, caplog):
    only = Goal(tmp_path, _ids()[0])

    with caplog.at_level(logging.INFO, logger="tower.mixed_isolation"):
        only.start(["src/x.py"]).join(10)

    assert not [r for r in caplog.records if "earlier goal" in r.getMessage()]
    only.finish()
