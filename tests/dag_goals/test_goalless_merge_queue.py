"""Goal-less runs queue their merges under their own run, not under one shared "" goal, so one
run's slow `verify.build` never holds back another project's merge. Runs of one project share
the integration worktree, so their merges there still go one at a time."""

from __future__ import annotations

import subprocess
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from _paths import PYTHON
from task_proof_support import set_app_setting

from sky_tower_orchestrator.supervisor import lane_merge, lane_registry
from sky_tower_orchestrator.supervisor.worktree_isolation import WorktreeIsolation

# Blocks while the merged tree has a `block` file, until the release file (argv 1) exists.
BUILD = """
import os, sys, time
if os.path.exists("block"):
    open(sys.argv[1] + ".started", "w").close()
    while not os.path.exists(sys.argv[1]):
        time.sleep(0.05)
"""


@pytest.fixture
def release_file(tmp_path, _isolate_db):
    script, release = tmp_path / "build.py", tmp_path / "release"
    script.write_text(BUILD, encoding="utf-8")
    set_app_setting("verify.build", f"{PYTHON} {script} {release}")
    yield release
    release.touch()


def _repo(root: Path) -> Path:
    root.mkdir()
    (root / "seed.txt").write_text("seed\n", encoding="utf-8")
    for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-qm", "1"]):
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
            cwd=str(root),
            check=True,
        )
    return root


class Merge:
    """One goal-less run's proven worktree task, merged on a thread."""

    def __init__(self, root: Path, file: str) -> None:
        self.run_id = f"run-{uuid.uuid4().hex}"
        self.task = uuid.uuid4().hex
        key = f"sched-{self.task}#0"
        iso = WorktreeIsolation("", str(root))
        ws = iso.acquire({"id": self.task}, SimpleNamespace())
        (Path(ws.cwd) / file).write_text("x\n", encoding="utf-8")
        lane_registry.add(
            key,
            {
                "run_id": self.run_id,
                "project_root": str(root),
                "goal_id": "",
                "task_id": self.task,
                "text": "t",
                "files": [file],
                "place": lane_registry.WORKTREE,
                "path": ws.cwd,
                "branch": iso.branch_of(self.task),
            },
        )
        state = SimpleNamespace(
            run_id=self.run_id,
            project_root=str(root),
            goal_id="",
            storage_path=str(root / "tower"),
        )
        spawn = lane_merge.wrap(lambda *_a: {"outcome": "success"}, iso)
        self.outcome: list = []
        self.thread = threading.Thread(
            target=lambda: self.outcome.append(
                spawn(state, "x", "claude", "m", key, None)
            ),
            daemon=True,
        )
        self.key = key

    def done(self, timeout: float = 60) -> bool:
        self.thread.join(timeout)
        return self.outcome == [{"outcome": "success"}]


def _wait_for(path: Path) -> None:
    deadline = time.monotonic() + 60
    while not path.exists():
        assert time.monotonic() < deadline, f"{path} never appeared"
        time.sleep(0.05)


def test_a_goal_less_run_does_not_wait_for_another_projects_merge(
    tmp_path, release_file
):
    slow = Merge(_repo(tmp_path / "one"), "block")
    slow.thread.start()
    _wait_for(Path(f"{release_file}.started"))
    quick = Merge(_repo(tmp_path / "two"), "quick.py")
    quick.thread.start()

    assert quick.done(30), "waited for another run's build"
    assert lane_registry.merge_queue("") == []
    release_file.touch()
    assert slow.done()
    for merge in (slow, quick):
        lane_registry.remove(merge.key)


def test_goal_less_runs_of_one_project_still_merge_one_at_a_time(
    tmp_path, release_file
):
    root = _repo(tmp_path / "one")
    slow, second = Merge(root, "block"), Merge(root, "second.py")
    slow.thread.start()
    _wait_for(Path(f"{release_file}.started"))
    second.thread.start()

    assert not second.done(2), "merged into the integration worktree during a merge"
    release_file.touch()
    assert slow.done() and second.done()
    for merge in (slow, second):
        lane_registry.remove(merge.key)
