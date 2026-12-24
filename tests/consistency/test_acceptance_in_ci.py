"""The parallel-lanes acceptance folder sits outside ``testpaths``, so CI must name it."""

from __future__ import annotations

from tests._paths import REPO_ROOT

_FOLDER = "tower/features/parallel-lanes/acceptance"


def test_the_test_workflow_runs_the_parallel_lanes_acceptance_folder():
    workflow = (REPO_ROOT / ".github" / "workflows" / "test.yml").read_text(
        encoding="utf-8"
    )
    runs = [
        line.strip()
        for line in workflow.splitlines()
        if line.strip().startswith("run: pytest") and _FOLDER in line
    ]
    assert runs, "no step of test.yml runs the acceptance folder"
    # ``tests/conftest.py`` must be loaded: it keeps a test out of the real ~/.sky-tower.
    assert all("-p tests.conftest" in line for line in runs), runs
