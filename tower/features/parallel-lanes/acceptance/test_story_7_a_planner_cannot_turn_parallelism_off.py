"""Story 7: A planner cannot turn parallelism off (spec.md, Interfaces: `POST /comms/post`)."""

from __future__ import annotations

import pytest
from lanes_acceptance_support import client, db

__all__ = ["client"]

ROOT = "/proj-lanes"
CHECK = "```check\n$ python -m pytest tests/test_parser.py -q\nexit 0\n```"
TOKEN_HEADER = "X-Tower-Run-Token"


@pytest.fixture(autouse=True)
def _no_embed(monkeypatch):
    import sky_tower_orchestrator.runner.embeddings as emb

    monkeypatch.setattr(emb, "embed_async", lambda *a, **k: None)


def _token(run_id: str, role: str) -> str:
    """A live run token of ``role`` (a chief's also gets its open session row)."""
    from sky_tower_orchestrator.db.queries import chief as sessions
    from sky_tower_orchestrator.db.queries.run_tokens import mint_run_token

    token = mint_run_token(
        db(), run_id, role, "feat-lanes", ROOT, "feature", "feat-lanes"
    )
    if role == "chief":
        sessions.create_session(
            db(),
            run_id=run_id,
            project_root=ROOT,
            preset="operator",
            tier="operator",
            engine="claude",
            tab_id=None,
            cli_session_id=None,
            hook_secret_hash=None,
            settings_dir=None,
        )
    return token


def _post(client, text: str, role, files="absent"):
    body = {
        "feature": "feat-lanes",
        "from": role or "human",
        "type": "task",
        "text": text,
        "project_root": ROOT,
        "context_refs": [{"artifact": "tower/features/feat-lanes/spec.md"}],
    }
    if files != "absent":
        body["files"] = files
    headers = (
        {TOKEN_HEADER: _token(f"run-{role}-{abs(hash(text))}", role)} if role else {}
    )
    return client.post("/comms/post", json=body, headers=headers)


def _stored(marker: str) -> int:
    row = db().execute(
        "SELECT COUNT(*) FROM comms_messages WHERE type='task' AND text LIKE ?",
        ("%" + marker + "%",),
    )
    return row.fetchone()[0]


# A planner run's `POST /comms/post` of a `type: task` with no `files` (absent, `null` or
# `[]`) is refused with HTTP 422 and nothing is stored.
@pytest.mark.parametrize("files", ["absent", None, []])
def test_a_planner_runs_task_without_files_is_422_and_not_stored(client, files):
    marker = f"marker-no-files-{files!r}"
    text = f"T1 parse the rows {marker}\n\n{CHECK}"
    resp = _post(client, text, "planner", files)
    assert resp.status_code == 422, resp.get_data(as_text=True)
    body = resp.get_json()
    assert body["error"] == "task declares no files"
    assert (
        body["reason"] == "a decompose must post each task with the files it will write"
    )
    assert body["task"] == f"T1 parse the rows {marker}"
    assert _stored(marker) == 0


# A task post by the person, the chief or any other role without `files` is stored as before.
@pytest.mark.parametrize("role", [None, "chief", "builder"])
def test_a_task_without_files_from_anyone_else_is_stored(client, role):
    # The contrast: the same post from a planner run is refused.
    refused = _post(client, f"T0 planner contrast {role}\n\n{CHECK}", "planner")
    assert refused.status_code == 422, refused.get_data(as_text=True)

    marker = f"marker-other-{role}"
    resp = _post(client, f"T2 parse the rows {marker}\n\n{CHECK}", role)
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _stored(marker) == 1


def test_a_planner_runs_task_with_files_is_stored(client):
    refused = _post(client, f"T3 contrast\n\n{CHECK}", "planner", [])
    assert refused.status_code == 422, refused.get_data(as_text=True)

    resp = _post(
        client,
        f"T4 parse the rows marker-with-files\n\n{CHECK}",
        "planner",
        ["src/p.py"],
    )
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _stored("marker-with-files") == 1
