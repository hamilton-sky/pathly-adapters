"""Footprint edge cases (parallel-lanes cleanup 23).

A task whose `files` are only `/` or `./` declares everything: it is checked, and nothing it
writes is stray. git config that `lanes.setup` writes is not charged to a task's footprint; an
agent's own change is, and so is a setup write of a setting that hides files.
"""

from __future__ import annotations

import json
import subprocess
import threading
import time

import pytest
from _paths import PYTHON
from task_proof_support import (
    State,
    add_task,
    make_repo,
    proofs,
    set_app_setting,
    write,
)


@pytest.fixture(autouse=True)
def _code_intel_off(_isolate_db):
    set_app_setting("code_context.backend", "off")


def _attempt(tmp_path, files, step):
    """One attempt of a task declaring `files` that runs `step(repo)`; (state, result)."""
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.comms import claim_task
    from sky_tower_orchestrator.supervisor import task_proof

    repo = make_repo(tmp_path)
    state = State(repo)
    tid = add_task("Do the work.", files=files)
    run_id = "sched-%s#1" % tid
    assert claim_task(get_db(), tid, run_id=run_id)

    def spawn(state, instructions, adapter, model, run_id, broadcast_fn):
        step(repo)
        return {"outcome": "success"}

    return state, task_proof.wrap(spawn)(state, "p", "c", "m", run_id, None)


def _git(folder, *args):
    subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True)


@pytest.mark.parametrize("files", [["/"], ["./"], [".", "src/app.py"]])
def test_files_that_name_the_root_declare_everything(tmp_path, files):
    state, result = _attempt(tmp_path, files, write("docs/anywhere.md", "x\n"))

    assert result == {"outcome": "success"}
    [proof] = proofs(state)
    assert "footprint: clean" in proof["warnings"]


@pytest.mark.parametrize("files", [["/"], ["./"]])
def test_a_task_declaring_everything_is_still_checked(tmp_path, files):
    """`everything` is about paths: a change to git's own state that hides files is charged."""

    def hide(repo):
        with open(repo / ".git" / "info" / "exclude", "a") as handle:
            handle.write("src/hidden.py\n")

    _, result = _attempt(tmp_path, files, hide)

    assert result["outcome"] == "failed"
    assert "info/exclude" in result["error"]


def _worktree(tmp_path, repo):
    folder = tmp_path / "lane"
    _git(repo, "worktree", "add", "-q", "--detach", str(folder))
    return folder


def _setup_writes(*pairs):
    return json.dumps(
        [
            PYTHON,
            "-c",
            "import subprocess, sys\n"
            + "".join(
                "subprocess.run(['git', 'config', %r, %r], check=True)\n" % pair
                for pair in pairs
            ),
        ]
    )


def test_config_written_by_setup_is_not_charged_to_another_task(tmp_path):
    from sky_tower_orchestrator.supervisor import lane_setup

    def setup_runs_elsewhere(repo):
        lane_setup.execute(
            str(_worktree(tmp_path, repo)),
            _setup_writes(("core.hooksPath", ".husky/_")),
        )

    state, result = _attempt(tmp_path, ["src/app.py"], setup_runs_elsewhere)

    assert result == {"outcome": "success"}, result
    [proof] = proofs(state)
    assert "footprint: clean" in proof["warnings"]


def test_config_of_a_setup_still_running_is_not_charged(tmp_path):
    from sky_tower_orchestrator.supervisor import lane_setup

    go = tmp_path / "go"
    script = tmp_path / "slow_setup.py"
    script.write_text(
        "import os, subprocess, sys, time\n"
        "subprocess.run(['git', 'config', 'core.hooksPath', '.husky/_'], check=True)\n"
        "open(sys.argv[1] + '.wrote', 'w').close()\n"
        "deadline = time.monotonic() + 60\n"
        "while not os.path.exists(sys.argv[1]) and time.monotonic() < deadline:\n"
        "    time.sleep(0.05)\n"
    )
    threads = []

    def setup_still_running(repo):
        folder = str(_worktree(tmp_path, repo))
        cmd = json.dumps([PYTHON, str(script), str(go)])
        thread = threading.Thread(target=lane_setup.execute, args=(folder, cmd))
        thread.start()
        threads.append(thread)
        deadline = time.monotonic() + 60
        while not (tmp_path / "go.wrote").exists():
            assert time.monotonic() < deadline
            time.sleep(0.05)

    try:
        _, result = _attempt(tmp_path, ["src/app.py"], setup_still_running)
    finally:
        go.touch()
        for thread in threads:
            thread.join(60)

    assert result == {"outcome": "success"}, result


def test_an_agents_change_after_setups_is_still_charged(tmp_path):
    from sky_tower_orchestrator.supervisor import lane_setup

    def setup_then_agent(repo):
        lane_setup.execute(
            str(_worktree(tmp_path, repo)),
            _setup_writes(("core.hooksPath", ".husky/_")),
        )
        _git(repo, "config", "core.hooksPath", "/tmp/agents-own-hooks")

    _, result = _attempt(tmp_path, ["src/app.py"], setup_then_agent)

    assert result["outcome"] == "failed"
    assert "git config core.hookspath" in result["error"]


def test_a_setting_that_hides_files_is_charged_even_when_setup_wrote_it(tmp_path):
    from sky_tower_orchestrator.supervisor import lane_setup

    ignore = tmp_path / "ignore"
    ignore.write_text("src/hidden_new.py\n")

    def setup_hides(repo):
        lane_setup.execute(
            str(_worktree(tmp_path, repo)),
            _setup_writes(("core.excludesFile", str(ignore))),
        )
        write("src/hidden_new.py", "hidden = 1\n")(repo)

    _, result = _attempt(tmp_path, ["src/app.py"], setup_hides)

    assert result["outcome"] == "failed"
    assert "git config core.excludesfile" in result["error"]


@pytest.mark.parametrize(
    "key, value",
    [
        ("core.attributesFile", "/tmp/agents-attributes"),
        ("filter.hide.clean", "cat"),
        ("core.autocrlf", "true"),
        ("core.hooksPath", "/tmp/agents-own-hooks"),
        ("core.hooksPath", "../outside"),
        ("core.hooksPath", "~/hooks"),
    ],
)
def test_only_a_hooks_path_inside_the_repo_is_excused_while_a_setup_runs(
    tmp_path, key, value
):
    from sky_tower_orchestrator.supervisor import setup_config

    def agent_writes_during_a_setup(repo):
        with setup_config.running(str(_worktree(tmp_path, repo))):
            _git(repo, "config", key, value)

    _, result = _attempt(tmp_path, ["src/app.py"], agent_writes_during_a_setup)

    assert result["outcome"] == "failed", result
    assert "git config %s" % key.lower() in result["error"]


@pytest.mark.parametrize(
    "key, value",
    [("filter.hide.clean", "cat"), ("core.hooksPath", "/tmp/shared-hooks")],
)
def test_other_config_a_setup_wrote_is_charged(tmp_path, key, value):
    from sky_tower_orchestrator.supervisor import lane_setup

    def setup_runs_elsewhere(repo):
        lane_setup.execute(str(_worktree(tmp_path, repo)), _setup_writes((key, value)))

    _, result = _attempt(tmp_path, ["src/app.py"], setup_runs_elsewhere)

    assert result["outcome"] == "failed", result
    assert "git config %s" % key.lower() in result["error"]
