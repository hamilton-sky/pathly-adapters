"""chief-autopilot-round-two 24: the forgery paths around a consult are closed.

A consult run is a headless agent whose answer Sky Tower posts for it and whose edits
``consult_window`` measures. Three paths let a caller forge around that:

1. a tokenless ``POST /comms/tasks/claim`` that names a consult or a minted run (so a task's
   files read as claimed by another run, exempting the consult's edit);
2. a tokenless or foreign-token ``POST /runner/event`` carrying a consult's ``AGENT_DONE``;
3. a consult's answer post through a URL spelling the guard's path match did not cover.

Each is refused here, and the completion-report fragment sends the run token so the honest
consult can still report.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from flask import Flask

from sky_tower_orchestrator.compose import compose_skill
from sky_tower_orchestrator.db.connection import get_db
from sky_tower_orchestrator.db.queries.comms_messages import post_message
from sky_tower_orchestrator.db.queries.comms_tasks import claim_task
from sky_tower_orchestrator.db.queries.run_tokens import (
    mint_run_token,
    revoke_run_tokens,
)
from sky_tower_orchestrator.supervisor import consult_window

BOARD, SCOPE, ROOT = "feature", "feat-consult-forgery", "/proj"
CONSULT_RUN = "consult-0123456789ab"
CLAIM_REFUSAL = "claim as that run, with its own run token"
TOKEN_HEADER = "X-Tower-Run-Token"


@pytest.fixture(autouse=True)
def _no_async_embed(monkeypatch):
    import sky_tower_orchestrator.runner.embeddings as _emb_mod

    monkeypatch.setattr(_emb_mod, "embed_async", lambda *a, **k: None)


@pytest.fixture()
def client():
    from sky_tower_orchestrator.http_server import app

    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def _token(run_id: str, role: str = "architect") -> str:
    return mint_run_token(get_db(), run_id, role, SCOPE, ROOT, BOARD, SCOPE)


def _pending_task(files: list[str] | None = None) -> str:
    return post_message(
        get_db(), BOARD, SCOPE, "planner", type="task", text="build it", files=files
    )


def _task_row(tid: str) -> dict:
    row = (
        get_db()
        .execute(
            "SELECT task_status, claimed_by FROM comms_messages WHERE id=?", (tid,)
        )
        .fetchone()
    )
    return dict(row)


# ── 1. a tokenless claim names no consult and no minted run ──────────────────


def _claim(client, tid: str, run_id: str, token: str | None = None):
    headers = {TOKEN_HEADER: token} if token else {}
    return client.post(
        "/comms/tasks/claim",
        json={"message_id": tid, "run_id": run_id},
        headers=headers,
    )


@pytest.mark.parametrize("run_id", ["consult-abc", CONSULT_RUN])
def test_a_tokenless_claim_as_a_consult_is_refused(client, run_id):
    tid = _pending_task()

    resp = _claim(client, tid, run_id)

    assert resp.status_code == 403
    assert resp.get_json() == {"error": CLAIM_REFUSAL}
    assert _task_row(tid) == {"task_status": "pending", "claimed_by": None}


@pytest.mark.parametrize("revoked", [False, True])
def test_a_tokenless_claim_naming_a_minted_run_is_refused(client, revoked):
    minted = "sched-minted#1"
    _token(minted, "builder")
    if revoked:
        assert revoke_run_tokens(get_db(), minted) == 1
    tid = _pending_task()

    resp = _claim(client, tid, minted)

    assert resp.status_code == 403
    assert resp.get_json() == {"error": CLAIM_REFUSAL}
    assert _task_row(tid) == {"task_status": "pending", "claimed_by": None}


def test_a_tokenless_claim_as_build_still_claims(client):
    tid = _pending_task()

    resp = _claim(client, tid, "build")

    assert resp.status_code == 200, resp.get_json()
    assert resp.get_json() == {"claimed": True}
    assert _task_row(tid) == {"task_status": "in_progress", "claimed_by": "build"}


def test_a_claim_with_the_runs_own_token_still_claims(client):
    minted = "sched-own#1"
    token = _token(minted, "builder")
    tid = _pending_task()

    resp = _claim(client, tid, "anything", token)

    assert resp.status_code == 200, resp.get_json()
    assert _task_row(tid) == {"task_status": "in_progress", "claimed_by": minted}


# ── 1b. the window counts only claims by a minted run ────────────────────────


def test_claimed_by_others_counts_only_a_minted_claimer(tmp_path: Path):
    (tmp_path / "tower" / "features" / SCOPE).mkdir(parents=True)
    made_up = _pending_task(["made/"])
    by_minted = _pending_task(["minted/"])
    window = consult_window.Window(
        root=str(tmp_path),
        before="",
        head=None,
        run_id=CONSULT_RUN,
        known={made_up, by_minted},
    )
    # During the window: one task claimed by an id no run carries, one by a minted run.
    conn = get_db()
    _token("sched-real#1", "builder")
    assert claim_task(conn, made_up, "made-up-run")
    assert claim_task(conn, by_minted, "sched-real#1")

    assert consult_window._claimed_by_others(window) == {"minted"}


def test_claimed_by_others_leaves_out_the_consults_own_minted_claim(tmp_path: Path):
    (tmp_path / "tower" / "features" / SCOPE).mkdir(parents=True)
    own = _pending_task(["own/"])
    window = consult_window.Window(
        root=str(tmp_path), before="", head=None, run_id=CONSULT_RUN, known={own}
    )
    _token(CONSULT_RUN)
    assert claim_task(get_db(), own, CONSULT_RUN)

    assert consult_window._claimed_by_others(window) == set()


# ── 2. a consult's AGENT_DONE comes only with the consult's own token ────────


def _event(client, token: str | None, run_id: str = CONSULT_RUN):
    body = {
        "type": "AGENT_DONE",
        "feature": SCOPE,
        "project_root": ROOT,
        "payload": {
            "type": "AGENT_DONE",
            "agent": "architect",
            "run_id": run_id,
            "outcome": "success",
            "summary": "ANSWER: use sqlite",
            "schema_version": 1,
        },
    }
    headers = {TOKEN_HEADER: token} if token else {}
    return client.post("/runner/event", json=body, headers=headers)


def _events_of(run_id: str) -> int:
    return (
        get_db()
        .execute(
            "SELECT COUNT(*) FROM fsm_events WHERE event_type='AGENT_DONE' "
            "AND json_extract(payload, '$.run_id')=?",
            (run_id,),
        )
        .fetchone()[0]
    )


def test_a_tokenless_agent_done_for_a_consult_is_refused(client):
    _token(CONSULT_RUN)

    resp = _event(client, None)

    assert resp.status_code == 403
    assert "error" in resp.get_json()
    assert _events_of(CONSULT_RUN) == 0


def test_an_agent_done_for_a_consult_with_another_runs_token_is_refused(client):
    _token(CONSULT_RUN)
    other = _token("sched-other#1", "builder")

    resp = _event(client, other)

    assert resp.status_code == 403
    assert "error" in resp.get_json()
    assert _events_of(CONSULT_RUN) == 0


def test_an_agent_done_for_a_consult_with_its_own_token_is_written(client):
    token = _token(CONSULT_RUN)

    resp = _event(client, token)

    assert resp.status_code == 200, resp.get_json()
    assert _events_of(CONSULT_RUN) == 1


def test_a_tokenless_agent_done_for_another_run_is_still_written(client):
    resp = _event(client, None, run_id="sched-plain#1")

    assert resp.status_code == 200, resp.get_json()
    assert _events_of("sched-plain#1") == 1


# ── 3. the guard decides by the routed endpoint ──────────────────────────────


@pytest.fixture()
def prefixed_client():
    """A Flask app routing ``/v2/comms/answer`` and ``/v2/comms/post`` to the real views
    (the messages blueprint under a prefix) with the real consult guard in front."""
    from sky_tower_orchestrator.http_server.blueprints.comms._messages_bp import bp
    from sky_tower_orchestrator.http_server.consult_guard import consult_guard

    other = Flask("prefixed")
    other.config["TESTING"] = True
    other.before_request(consult_guard)
    other.register_blueprint(bp, url_prefix="/v2")
    with other.test_client() as c:
        yield c


def _question() -> str:
    return post_message(
        get_db(),
        BOARD,
        SCOPE,
        "builder",
        to_agent="architect",
        type="question",
        text="which store?",
    )


def _answers(qid: str) -> int:
    return (
        get_db()
        .execute(
            "SELECT COUNT(*) FROM comms_messages WHERE type='answer' AND reply_to=?",
            (qid,),
        )
        .fetchone()[0]
    )


def test_a_consult_answer_through_another_spelling_of_the_answer_route_is_refused(
    prefixed_client,
):
    qid = _question()
    token = _token(CONSULT_RUN)

    resp = prefixed_client.post(
        "/v2/comms/answer",
        json={"question_id": qid, "answer": "use sqlite"},
        headers={TOKEN_HEADER: token},
    )

    assert resp.status_code == 403
    assert _answers(qid) == 0


def test_a_consult_answer_through_another_spelling_of_the_post_route_is_refused(
    prefixed_client,
):
    qid = _question()
    token = _token(CONSULT_RUN)
    body = {
        "feature": SCOPE,
        "from": "architect",
        "type": "answer",
        "text": "use sqlite",
        "board": BOARD,
        "scope": SCOPE,
        "reply_to": qid,
    }

    resp = prefixed_client.post(
        "/v2/comms/post", json=body, headers={TOKEN_HEADER: token}
    )

    assert resp.status_code == 403
    assert _answers(qid) == 0


# ── the completion-report fragment sends the run token ───────────────────────

_PLACEHOLDERS = ("CONV_N", "TOTAL_TOKENS", "TOOL_USES", "WALL_SECONDS", "COST_USD")


def _event_snippet() -> str:
    """The python3 -c program of the composed build skill's AGENT_DONE write."""
    text = compose_skill("development/build", "claude")
    blocks = re.findall(r'python3 -c "\n(.*?)\n"\n```', text, flags=re.DOTALL)
    found = [b for b in blocks if "/runner/event" in b]
    assert len(found) == 1, "one /runner/event write in the composed text"
    code = found[0]
    for name in _PLACEHOLDERS:
        code = re.sub(r"\b%s\b" % name, "1", code)
    return code


def _sent_headers(monkeypatch, token: str | None) -> dict:
    """Run the composed snippet with ``urlopen`` captured; the request's headers."""
    import urllib.request

    if token is None:
        monkeypatch.delenv("SKY_TOWER_RUN_TOKEN", raising=False)
    else:
        monkeypatch.setenv("SKY_TOWER_RUN_TOKEN", token)
    sent: list = []

    class _Resp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def _urlopen(req, timeout=None):
        sent.append(req)
        return _Resp()

    monkeypatch.setattr(urllib.request, "urlopen", _urlopen)
    exec(compile(_event_snippet(), "<completion-report>", "exec"), {})
    assert len(sent) == 1
    assert sent[0].full_url == "http://127.0.0.1:8765/runner/event"
    return {k.lower(): v for k, v in sent[0].header_items()}


def test_the_completion_report_sends_the_run_token_when_it_is_set(monkeypatch):
    headers = _sent_headers(monkeypatch, "tok-from-env")

    assert headers["x-tower-run-token"] == "tok-from-env"


def test_the_completion_report_sends_no_token_header_when_it_is_unset(monkeypatch):
    headers = _sent_headers(monkeypatch, None)

    assert "x-tower-run-token" not in headers
    assert headers["content-type"] == "application/json"


def test_the_completion_report_never_names_the_token_in_shell_text():
    """Inside the double-quoted shell argument a ``$SKY_TOWER_RUN_TOKEN`` would be expanded into
    the command line; the program reads the variable itself."""
    code = _event_snippet()

    assert "$SKY_TOWER_RUN_TOKEN" not in code
    assert "SKY_TOWER_RUN_TOKEN" in code
