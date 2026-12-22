"""A debug, explore or quick-fix run started with a bare topic lands on the project board.

Such a run (an interactive /tower skill, `tower-fsm-call next-action`) has no board, so its
flow's storage_path decides where it is written. It used to be the retired top-level bucket
(tower/fixes/<topic>, ...), which the tower-* CLI no longer scans, so `tower-status` and
`tower-log` could not find the run. It is now tower/project/<kind>/<topic>, where discovery
looks.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from _paths import SRC
from sky_tower_orchestrator.cli._discovery import find_topic_dir, iter_state_files
from sky_tower_orchestrator.fsm.state import load_flow
from sky_tower_orchestrator.fsm_ops import _resolve_storage_path

FLOWS = SRC / "sky_tower_data" / "core" / "flows"


@pytest.mark.parametrize(
    "flow,kind",
    [("quick-fix", "fixes"), ("debug", "debugs"), ("explore", "explorations")],
)
def test_a_bare_topic_run_is_written_where_the_cli_finds_it(tmp_path: Path, flow, kind):
    config = load_flow(str(FLOWS / f"{flow}.flow.yaml"))

    storage = _resolve_storage_path(config, str(tmp_path), "smoke")

    assert storage == tmp_path / "tower" / "project" / kind / "smoke"
    storage.mkdir(parents=True)
    (storage / "STATE.json").write_text(json.dumps({"current": "X"}), encoding="utf-8")
    assert find_topic_dir(tmp_path, "smoke") == (storage, flow)
    assert ("smoke", flow) in {(t, f) for _, f, t in iter_state_files(tmp_path)}
