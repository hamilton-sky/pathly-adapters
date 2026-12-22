"""`--help` on the small tower-* commands prints their usage and exits 0.

tower-validate-flow and tower-state read `--help` as a file or topic name, tower-events exited 1
and tower-tokens ignored it.
"""

from __future__ import annotations

import sys

import pytest

from sky_tower_orchestrator import eventlog
from sky_tower_orchestrator.fsm import state
from sky_tower_telemetry import report

COMMANDS = [
    ("tower-validate-flow", state.validate_flow_cli, "Usage: tower-validate-flow"),
    ("tower-events", eventlog._cli, "Usage: tower-events"),
    ("tower-state", eventlog._state_cli, "Usage: tower-state"),
    ("tower-tokens", report.main, "Usage: tower-tokens"),
]


@pytest.mark.parametrize("flag", ["--help", "-h"])
@pytest.mark.parametrize("name,main,usage", COMMANDS, ids=[c[0] for c in COMMANDS])
def test_help_prints_usage_and_exits_zero(monkeypatch, capsys, flag, name, main, usage):
    monkeypatch.setattr(sys, "argv", [name, flag])
    try:
        main()
        code = 0
    except SystemExit as exc:
        code = exc.code or 0
    assert code == 0
    assert usage in capsys.readouterr().out


@pytest.mark.parametrize(
    "name,main",
    [
        ("tower-validate-flow", state.validate_flow_cli),
        ("tower-events", eventlog._cli),
        ("tower-state", eventlog._state_cli),
    ],
)
def test_no_arguments_is_still_a_usage_error(monkeypatch, capsys, name, main):
    monkeypatch.setattr(sys, "argv", [name])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 1
    assert "Usage:" in capsys.readouterr().out
