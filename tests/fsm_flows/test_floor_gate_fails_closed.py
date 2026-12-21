"""``floor_gate`` blocks when it cannot snapshot a tree it could snapshot at the base.

A run whose ``proof_base`` holds a tree was a git repo top when it began, so a snapshot that now
fails means nothing was scanned: the transition is sent back with a feedback file naming the
failure and ``floor.enabled``, never passed as a skip. A base without a tree still skips
(``no_snapshot``). Also here: ``proof/tree.py`` runs every git command with ``LC_ALL=C``, and
``_add_all`` waits between attempts when only a path vanished.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from review_packet_support import (
    _args,
    _as,
    _claim,
    _enter_building,
    _git,
    _storage,
    _write,
    flow,
    repo,
)

from sky_tower_orchestrator import eventlog, fsm_ops
from sky_tower_orchestrator.fsm.gates import floor
from sky_tower_orchestrator.proof import tree

TESTS = "tests/test_calc.py"
CLEAN = "def test_calc():\n    assert 1 + 1 == 2\n"
EDITED = CLEAN + "\n\ndef test_more():\n    assert 2 * 2 == 4\n"
FEEDBACK = "FLOOR_FAILURES.md"

_REAL_RUN = subprocess.run

_VANISHED = (
    b'error: open("tower/features/demo/EVENTS.tmp"): No such file or directory\n'
    b"fatal: unable to stat 'tower/features/demo/EVENTS.tmp': No such file or directory\n"
)


@pytest.fixture
def proj(repo):
    """The shared project plus a committed test file."""
    _write(repo, TESTS, CLEAN)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "tests")
    return repo


def _complete(repo) -> dict:
    return fsm_ops.complete_stage({**_args(repo), "flow": "team-build"})


def _events(repo, kind: str) -> list[dict]:
    return [e for e in eventlog.read_events(str(_storage(repo))) if e["type"] == kind]


def _floor_events(repo, kind: str) -> list[dict]:
    return [e for e in _events(repo, kind) if e.get("gate") == "floor_gate"]


# --- the gate ----------------------------------------------------------------------------


def test_a_snapshot_that_fails_after_a_base_tree_blocks_the_transition(
    proj, flow, monkeypatch
):
    _enter_building(proj, flow)
    _claim()
    _as(proj, flow, "builder", "BUILDING", lambda: _write(proj, TESTS, EDITED))
    state = eventlog.read_state(str(_storage(proj)))
    assert state["proof_base"]["tree"]
    # Only the gate's view of git fails; every other caller of tree.snapshot is untouched.
    monkeypatch.setattr(floor, "tree", SimpleNamespace(snapshot=lambda root: None))

    moved = _complete(proj)

    assert moved.get("blocked") is True, moved
    assert moved["target_agent"] == "builder"
    assert moved["file"] == FEEDBACK
    text = (_storage(proj) / "feedback" / FEEDBACK).read_text(encoding="utf-8")
    assert "could not snapshot the working tree" in text
    assert "nothing was scanned" in text
    assert "floor.enabled" in text
    failed = _floor_events(proj, "GATE_FAILED")
    assert failed and failed[-1]["reason"] == "snapshot_failed"
    assert failed[-1]["transition"] == "BUILDING->REVIEWING"
    skipped = _floor_events(proj, "GATE_SKIPPED")
    assert not [e for e in skipped if e.get("reason") == "snapshot_failed"]
    assert not _events(proj, "FLOOR_CHECKED")


def test_a_base_without_a_tree_still_skips_with_no_snapshot(proj, flow, monkeypatch):
    _enter_building(proj, flow)
    _claim()
    state = eventlog.read_state(str(_storage(proj)))
    state["proof_base"]["tree"] = None
    eventlog.write_state(str(_storage(proj)), state, flow)
    _as(proj, flow, "builder", "BUILDING", lambda: _write(proj, TESTS, EDITED))
    monkeypatch.setattr(floor, "tree", SimpleNamespace(snapshot=lambda root: None))

    moved = _complete(proj)

    assert moved.get("next_state") == "REVIEWING", moved
    skipped = _floor_events(proj, "GATE_SKIPPED")
    assert skipped and skipped[-1]["reason"] == "no_snapshot"
    assert not _floor_events(proj, "GATE_FAILED")


# --- proof/tree.py -----------------------------------------------------------------------


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    root = tmp_path / "plain"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "config", "user.name", "test")
    _write(root, "src/app.py", "x = 1\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "initial")
    _write(root, "src/new.py", "y = 2\n")
    return root


def test_every_git_command_runs_with_lc_all_c(git_repo, monkeypatch):
    envs: list[tuple[list[str], dict]] = []

    def recording_run(argv, *args, **kwargs):
        envs.append((list(argv), dict(kwargs.get("env") or {})))
        return _REAL_RUN(argv, *args, **kwargs)

    monkeypatch.setenv("LC_ALL", "de_DE.UTF-8")
    monkeypatch.setattr(tree.subprocess, "run", recording_run)

    first = tree.snapshot(git_repo)
    _write(git_repo, "src/app.py", "x = 2\n")
    second = tree.snapshot(git_repo)
    tree.head(git_repo)
    tree.changes(git_repo, first, second)
    tree.diff_text(git_repo, first, second)
    tree.blob(git_repo, second, "src/app.py")
    tree.read(git_repo, second, "src/app.py")

    monkeypatch.undo()
    assert first and second and first != second
    assert {argv[3] for argv, _ in envs} >= {
        "rev-parse",
        "add",
        "write-tree",
        "diff",
        "cat-file",
    }
    for argv, env in envs:
        assert env.get("LC_ALL") == "C", argv


def _patch_add(monkeypatch, failures: list[bytes]) -> list[str]:
    """Each ``git add -A`` takes the next stderr in ``failures`` (exit 128), then runs for real.

    Returns one shared log of ``add`` and ``sleep`` entries, in the order they happened.
    """
    log: list[str] = []
    pending = list(failures)

    def fake_run(argv, *args, **kwargs):
        if not ("add" in argv and "-A" in argv):
            return _REAL_RUN(argv, *args, **kwargs)
        log.append("add")
        if pending:
            return subprocess.CompletedProcess(argv, 128, b"", pending.pop(0))
        return _REAL_RUN(argv, *args, **kwargs)

    def fake_sleep(seconds: float) -> None:
        log.append("sleep %s" % seconds)

    monkeypatch.setattr(tree.subprocess, "run", fake_run)
    monkeypatch.setattr(tree, "_sleep", fake_sleep)
    return log


def test_add_all_waits_between_attempts_when_only_a_path_vanished(
    git_repo, monkeypatch
):
    log = _patch_add(monkeypatch, [_VANISHED])

    snap = tree.snapshot(git_repo)

    monkeypatch.undo()
    assert snap is not None
    assert tree.ADD_RETRY_SECONDS == 0.2
    assert log == ["add", "sleep 0.2", "add"]


def test_add_all_waits_only_between_attempts(git_repo, monkeypatch):
    log = _patch_add(monkeypatch, [_VANISHED, _VANISHED, _VANISHED])

    assert tree.snapshot(git_repo) is None
    assert log == ["add", "sleep 0.2", "add", "sleep 0.2", "add"]


def test_add_all_does_not_wait_after_a_success(git_repo, monkeypatch):
    log = _patch_add(monkeypatch, [])

    assert tree.snapshot(git_repo) is not None
    assert log == ["add"]


def test_add_all_does_not_wait_after_another_failure(git_repo, monkeypatch):
    log = _patch_add(monkeypatch, [b"fatal: Unable to create '.git/index.lock'\n"])

    assert tree.snapshot(git_repo) is None
    assert log == ["add"]
