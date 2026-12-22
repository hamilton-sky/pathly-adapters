"""A decompose's planner run must post each task with the files it will write.

`POST /comms/post` refuses (422, nothing stored) a `type: task` post whose caller holds a live
planner run token and whose `files` is absent, `null`, `[]` or only blank strings: a task with no
files overlaps everything, so it would serialise a `lane` drain and go to a worktree under
`mixed`. The role is read from the token, never the body: a tokenless caller, a chief token and
any other role post as before. A task missing both its check block and its files gets the
check-block refusal.
"""

from __future__ import annotations

import json

import pytest

from sky_tower_orchestrator.http_server.blueprints.comms._task_post_lint import (
    FILES_REASON,
    NO_CHECK,
    NO_FILES,
    REASON,
)

CHECK_BLOCK = (
    "```check\n$ python -m pytest tests/test_widget.py -q\nexit 0\nprints passed\n```"
)
ABSENT = object()


@pytest.fixture(autouse=True)
def _no_embed(monkeypatch):
    """Stub embed_async so posting never spawns background threads during tests."""
    import sky_tower_orchestrator.runner.embeddings as _emb_mod

    monkeypatch.setattr(_emb_mod, "embed_async", lambda *a, **k: None)


@pytest.fixture()
def client():
    from sky_tower_orchestrator.http_server import app

    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def _mint(run_id, role):
    """A live run token of ``role``; a chief token also gets its open session row."""
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries import chief as sessions
    from sky_tower_orchestrator.db.queries.run_tokens import mint_run_token

    token = mint_run_token(
        get_db(), run_id, role, "feat-f", "/proj-f", "feature", "feat-f"
    )
    if role == "chief":
        sessions.create_session(
            get_db(),
            run_id=run_id,
            project_root="/proj-f",
            preset="operator",
            tier="operator",
            engine="claude",
            tab_id=None,
            cli_session_id=None,
            hook_secret_hash=None,
            settings_dir=None,
        )
    return token


def _task_count(marker):
    from sky_tower_orchestrator.db.connection import get_db

    row = (
        get_db()
        .execute(
            "SELECT COUNT(*) FROM comms_messages WHERE type='task' AND text LIKE ?",
            ("%" + marker + "%",),
        )
        .fetchone()
    )
    return row[0]


def _post(client, text, role=None, files=ABSENT):
    headers = {}
    if role is not None:
        headers["X-Tower-Run-Token"] = _mint(
            "run-%s-%s" % (role, abs(hash(text))), role
        )
    body = {
        "feature": "feat-f",
        "from": role or "human",
        "type": "task",
        "text": text,
        "project_root": "/proj-f",
        "context_refs": [{"artifact": "tower/features/feat-f/DAG_PLAN.md"}],
    }
    if files is not ABSENT:
        body["files"] = files
    return client.post("/comms/post", json=body, headers=headers)


@pytest.mark.parametrize(
    "files",
    [ABSENT, None, [], [" "], ["*"], [" * "], ["*", "src/a.py"]],
    ids=["absent", "null", "empty", "blank", "wildcard", "padded", "with-wildcard"],
)
def test_a_planner_task_without_files_is_refused_and_not_stored(client, files):
    marker = "marker-nofiles-%s" % (
        "absent" if files is ABSENT else repr(files).replace(" ", "_")
    )
    text = "T1 parse the rows %s\n\n%s" % (marker, CHECK_BLOCK)
    r = _post(client, text, role="planner", files=files)
    assert r.status_code == 422, r.get_json()
    assert r.get_json() == {
        "error": NO_FILES,
        "reason": FILES_REASON,
        "task": "T1 parse the rows " + marker,
    }
    assert _task_count(marker) == 0


def test_the_refusal_strings_are_the_specs():
    assert NO_FILES == "task declares no files"
    assert (
        FILES_REASON == "a decompose must post each task with the files it will write"
    )


def test_a_planner_task_with_files_is_stored(client):
    r = _post(
        client,
        "T2 marker-withfiles\n\n" + CHECK_BLOCK,
        role="planner",
        files=["src/widget.py"],
    )
    assert r.status_code == 200, r.get_json()
    assert _task_count("marker-withfiles") == 1


@pytest.mark.parametrize("role", [None, "chief", "builder"])
def test_other_callers_post_a_task_without_files_as_before(client, role):
    marker = "marker-other-files-%s" % (role or "tokenless")
    r = _post(client, "T3 %s\n\n%s" % (marker, CHECK_BLOCK), role=role)
    assert r.status_code == 200, r.get_json()
    assert _task_count(marker) == 1


def test_a_task_missing_both_gets_the_check_block_refusal(client):
    r = _post(client, "T4 marker-neither\nno check here", role="planner")
    assert r.status_code == 422, r.get_json()
    assert r.get_json() == {
        "error": NO_CHECK,
        "reason": REASON,
        "task": "T4 marker-neither",
    }
    assert _task_count("marker-neither") == 0


def test_the_lint_function_refuses_only_a_planner_task_without_files():
    from types import SimpleNamespace

    from sky_tower_orchestrator.http_server.blueprints.comms._task_post_lint import (
        decompose_refusal,
    )

    planner = SimpleNamespace(kind="run", role="planner")
    builder = SimpleNamespace(kind="run", role="builder")
    text = "T5 a task\n\n" + CHECK_BLOCK
    assert decompose_refusal(planner, "task", text, None)["error"] == NO_FILES
    assert decompose_refusal(planner, "task", text, ["", "  "])["error"] == NO_FILES
    assert decompose_refusal(planner, "task", text, ["src/a.py"]) is None
    assert decompose_refusal(planner, "task", text, ["*/"])["error"] == NO_FILES
    assert decompose_refusal(planner, "task", text, ["src/*.py"]) is None
    assert decompose_refusal(planner, "status", text, None) is None
    assert decompose_refusal(builder, "task", text, None) is None


def test_a_planner_task_is_stored_without_its_blank_files(client):
    from sky_tower_orchestrator.db.connection import get_db

    r = _post(
        client,
        "T6 marker-blankfiles\n\n" + CHECK_BLOCK,
        role="planner",
        files=[" ", "src/a.py", ""],
    )
    assert r.status_code == 200, r.get_json()
    row = (
        get_db()
        .execute(
            "SELECT files FROM comms_messages WHERE type='task' AND text LIKE ?",
            ("%marker-blankfiles%",),
        )
        .fetchone()
    )
    assert json.loads(row["files"]) == ["src/a.py"]
