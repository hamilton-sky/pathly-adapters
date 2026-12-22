"""`tower-pty-host` keeps the main project root in a worktree child's environment (parallel-lanes).

A `TERMINAL_SPAWN` carries `project_root` (the main project root) beside `cwd` (the task's
folder, a worktree for a worktree task). The child's `SKY_TOWER_PROJECT_ROOT` is `project_root`
when the payload has one, else `cwd` (an older server). The values here are made up.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from sky_tower_orchestrator.pty_host.host import SpawnHost

FAKE_SECRET = "made-up-chief-secret-for-project-root"


def test_project_root_wins_over_the_worktree_cwd(tmp_path):
    worktree = tmp_path / "project" / ".sky-tower" / "lanes" / "g" / "t"
    worktree.mkdir(parents=True)
    root = str(tmp_path / "project")

    env = SpawnHost._child_env(str(worktree), "tok-made-up", root)

    assert env["SKY_TOWER_PROJECT_ROOT"] == root
    code = "import os; print(os.getcwd()); print(os.environ['SKY_TOWER_PROJECT_ROOT'])"
    out = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        cwd=str(worktree),
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    ).stdout.splitlines()
    assert out[0] == str(worktree)
    assert out[1] == root


@pytest.mark.parametrize("project_root", [None, "", 7])
def test_without_a_project_root_it_is_the_cwd(tmp_path, project_root):
    env = SpawnHost._child_env(str(tmp_path), None, project_root)
    assert env["SKY_TOWER_PROJECT_ROOT"] == str(tmp_path)


def test_the_old_two_argument_call_still_uses_the_cwd(tmp_path):
    assert SpawnHost._child_env(str(tmp_path))["SKY_TOWER_PROJECT_ROOT"] == str(
        tmp_path
    )


def test_the_rest_of_the_environment_is_unchanged(monkeypatch, tmp_path):
    monkeypatch.setenv("SKY_TOWER_CHIEF_HOOK_SECRET", FAKE_SECRET)
    monkeypatch.setenv("SKY_TOWER_RUN_TOKEN", "inherited-made-up")

    env = SpawnHost._child_env(str(tmp_path / "wt"), "tok-made-up", str(tmp_path))

    assert env["SKY_TOWER_GATE_BILLED"] == "1"
    assert env["SKY_TOWER_RUN_TOKEN"] == "tok-made-up"
    assert "SKY_TOWER_CHIEF_HOOK_SECRET" not in env


def test_start_passes_the_payloads_project_root(monkeypatch, tmp_path):
    from sky_tower_orchestrator.pty_host import host as host_mod

    captured: dict = {}

    class _Proc:
        pid = 1

        def __init__(self, argv, cwd, env):
            captured["cwd"] = cwd
            captured["env"] = env

    monkeypatch.setattr(host_mod, "SpawnedProcess", _Proc)
    monkeypatch.setattr(host_mod.client, "post_started", lambda **_k: None)
    spawn_host = SpawnHost(port=1)
    worktree = tmp_path / "wt"
    worktree.mkdir()

    spawn_host._start(
        {"cwd": str(worktree), "project_root": str(tmp_path), "run_id": "r"},
        "tab",
        ["echo"],
    )

    assert captured["cwd"] == str(worktree)
    assert captured["env"]["SKY_TOWER_PROJECT_ROOT"] == str(tmp_path)
