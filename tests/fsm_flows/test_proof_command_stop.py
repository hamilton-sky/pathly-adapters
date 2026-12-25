"""`proof.command.run_command` with a child that leaves the process group and keeps the output
pipes open: neither the timeout nor `stop` waits for it (parallel-lanes cleanup 23).
"""

from __future__ import annotations

import json
import os
import signal
import time

import pytest
from _paths import PYTHON

from sky_tower_orchestrator.proof.command import run_command

LEAVES_A_DAEMON = """\
import subprocess, sys
daemon = subprocess.Popen(
    [sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True
)
with open(sys.argv[1], "w") as handle:
    handle.write(str(daemon.pid))
print("started", flush=True)
"""


@pytest.fixture
def command(tmp_path):
    pid = tmp_path / "daemon.pid"
    yield json.dumps([PYTHON, "-c", LEAVES_A_DAEMON, str(pid)])
    if pid.exists():
        os.kill(int(pid.read_text()), getattr(signal, "SIGKILL", signal.SIGTERM))


def test_the_timeout_does_not_wait_for_an_escaped_child(tmp_path, command):
    started = time.monotonic()
    result = run_command(command, tmp_path, 3, stop=lambda: False)

    assert time.monotonic() - started < 20
    assert result.code is None and result.timed_out
    assert "started" in result.output


def test_stop_does_not_wait_for_an_escaped_child(tmp_path, command):
    started = time.monotonic()
    run_command(command, tmp_path, 120, stop=lambda: time.monotonic() - started > 2)

    assert time.monotonic() - started < 20


def test_a_group_left_with_only_a_zombie_still_times_out(
    tmp_path, command, monkeypatch
):
    """macOS refuses ``killpg`` with EPERM when the group's only member is the zombie leader
    (the command exited, its escaped child left the group): that is still a timeout, not an
    error."""
    import sky_tower_orchestrator.proof.command as proof_command

    def refused(pid, sig):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(proof_command.os, "killpg", refused)
    result = run_command(command, tmp_path, 3, stop=lambda: False)

    assert result.code is None and result.timed_out, result
    assert "started" in result.output
