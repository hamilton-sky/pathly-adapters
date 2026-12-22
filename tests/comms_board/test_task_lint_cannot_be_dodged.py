"""A planner's task lint writes nothing on refusal, wants its reason on the same line, and lints edits.

Ticket 08's lint refuses a planner run's `type: task` post with no check block and no
`Check: none <why>` line. Three ways round it are closed here: a refused post must not index
artifacts or post a `nudge` from its `context_refs` first; a `Check: none` line's reason must be
on that line (a bullet below it is not a reason); and `POST /comms/edit` by a planner run on a
task row runs the same lint, so a check block cannot be edited away after the post.
"""

from __future__ import annotations

import pytest

CHECK_BLOCK = (
    "```check\n$ python -m pytest tests/test_widget.py -q\nexit 0\nprints passed\n```"
)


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


def _mint(run_id, role, root="/proj"):
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.run_tokens import mint_run_token

    return mint_run_token(get_db(), run_id, role, "feat-a", root, "feature", "feat-a")


def _count(sql, *args):
    from sky_tower_orchestrator.db.connection import get_db

    return get_db().execute(sql, args).fetchone()[0]


def _text_of(message_id):
    from sky_tower_orchestrator.db.connection import get_db

    row = (
        get_db()
        .execute("SELECT text FROM comms_messages WHERE id=?", (message_id,))
        .fetchone()
    )
    return row["text"]


def _post(client, text, token=None, root="/proj", msg_type="task", **extra):
    headers = {"X-Tower-Run-Token": token} if token else {}
    body = {
        "feature": "feat-a",
        "from": "planner",
        "type": msg_type,
        "text": text,
        "project_root": root,
        "context_refs": [{"artifact": "tower/features/feat-a/DAG_PLAN.md"}],
        "files": ["src/widget.py"],
    }
    body.update(extra)
    return client.post("/comms/post", json=body, headers=headers)


def _edit(client, message_id, text, token=None):
    headers = {"X-Tower-Run-Token": token} if token else {}
    return client.post(
        "/comms/edit", json={"message_id": message_id, "text": text}, headers=headers
    )


def _anchor_root(tmp_path):
    """A project whose ``NOTES.md`` exists but has no ``nowhere`` heading."""
    feature_dir = tmp_path / "tower" / "features" / "feat-a"
    feature_dir.mkdir(parents=True)
    (feature_dir / "NOTES.md").write_text("# Notes\n\n## Intro\n\nSome text.\n")
    return str(tmp_path)


ANCHOR_REFS = [{"artifact": "NOTES.md", "anchor": "nowhere"}]
ARTIFACTS = "SELECT COUNT(*) FROM comms_artifacts"
NUDGES = "SELECT COUNT(*) FROM comms_messages WHERE type='nudge'"


def test_an_unresolved_anchor_indexes_and_nudges_when_the_post_is_kept(
    client, tmp_path
):
    """The control: the same refs on an accepted post do write, so the refusal test means something."""
    root = _anchor_root(tmp_path)
    token = _mint("run-planner-ok", "planner", root)
    before = (_count(ARTIFACTS), _count(NUDGES))
    resp = _post(
        client,
        "Kept task\n\n" + CHECK_BLOCK,
        token,
        root=root,
        context_refs=ANCHOR_REFS,
    )
    assert resp.status_code == 200, resp.get_json()
    assert _count(ARTIFACTS) > before[0]
    assert _count(NUDGES) == before[1] + 1


def test_a_refused_planner_task_writes_no_artifact_and_no_nudge(client, tmp_path):
    root = _anchor_root(tmp_path)
    token = _mint("run-planner-no", "planner", root)
    before = (_count(ARTIFACTS), _count(NUDGES))
    resp = _post(
        client,
        "Refused task-zx81\n\nNo check here.",
        token,
        root=root,
        context_refs=ANCHOR_REFS,
    )
    assert resp.status_code == 422, resp.get_json()
    assert (_count(ARTIFACTS), _count(NUDGES)) == before
    assert (
        _count("SELECT COUNT(*) FROM comms_messages WHERE text LIKE '%task-zx81%'") == 0
    )


def test_check_none_with_its_reason_on_the_next_line_is_refused(client):
    token = _mint("run-planner-bullet", "planner")
    text = "Docs task-qq17\n\nCheck: none\n- a bullet"
    resp = _post(client, text, token)
    assert resp.status_code == 422, resp.get_json()
    assert resp.get_json()["task"] == "Docs task-qq17"


def test_check_none_with_its_reason_on_the_same_line_passes(client):
    token = _mint("run-planner-same", "planner")
    resp = _post(client, "Docs task\n\nCheck: none - the docs only change", token)
    assert resp.status_code == 200, resp.get_json()


def test_the_lint_function_wants_the_reason_on_the_check_none_line():
    from sky_tower_orchestrator.http_server.blueprints.comms._task_post_lint import (
        NO_CHECK,
        task_check_refusal,
    )

    assert task_check_refusal("T\n\nCheck: none\n- a bullet") == NO_CHECK
    assert task_check_refusal("T\n\nCheck: none -\nthe docs only change") == NO_CHECK
    assert task_check_refusal("T\n\nCheck: none - the docs only change") is None


def _planner_task(client, token):
    resp = _post(client, "Edited task\n\n" + CHECK_BLOCK, token)
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()["message_id"]


def test_a_planner_edit_that_drops_the_check_is_refused_and_changes_nothing(client):
    token = _mint("run-planner-edit", "planner")
    message_id = _planner_task(client, token)
    old = _text_of(message_id)
    resp = _edit(client, message_id, "Edited task\n\nNo check any more.", token)
    assert resp.status_code == 422, resp.get_json()
    body = resp.get_json()
    assert set(body) == {"error", "reason", "task"}
    assert body["task"] == "Edited task"
    assert _text_of(message_id) == old


def test_a_tokenless_edit_of_a_task_still_succeeds(client):
    message_id = _planner_task(client, _mint("run-planner-tl", "planner"))
    resp = _edit(client, message_id, "Edited task\n\nNo check any more.")
    assert resp.status_code == 200, resp.get_json()
    assert _text_of(message_id) == "Edited task\n\nNo check any more."


def test_a_planner_edit_of_a_non_task_row_still_succeeds(client):
    token = _mint("run-planner-note", "planner")
    resp = _post(client, "A finding", token, msg_type="discovery")
    assert resp.status_code == 200, resp.get_json()
    message_id = resp.get_json()["message_id"]
    resp = _edit(client, message_id, "A finding, reworded", token)
    assert resp.status_code == 200, resp.get_json()
    assert _text_of(message_id) == "A finding, reworded"


def test_a_planner_edit_that_keeps_a_check_succeeds(client):
    token = _mint("run-planner-keep", "planner")
    message_id = _planner_task(client, token)
    new = "Edited task, renamed\n\n" + CHECK_BLOCK
    resp = _edit(client, message_id, new, token)
    assert resp.status_code == 200, resp.get_json()
    assert _text_of(message_id) == new
