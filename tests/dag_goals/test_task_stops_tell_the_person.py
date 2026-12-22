"""chief-autopilot-round-two 26: a task that stops on a question tells the person.

* A loop task parked past ``task_waits.wait_ceiling`` waits is ``held`` for the person:
  ``task_wait_outcome.park_if_asked`` posts one system escalation to ``human`` on the task's board
  and scope naming the task, its question ids and the ceiling. A second ``held`` park of the same
  hold posts no second one; a park that is not ``held`` posts none; a post that raises leaves the
  park as it was.
* The chief's Operator style names ``answer_ready`` (a single run whose questions were answered)
  and stays under 4,000 characters.
* ``POST /comms/answer`` stamps the answering run when the caller holds a run token, so a run
  answering its own role question there is a self-answer to ``asked_questions_by_run``; a
  tokenless answer stays ``none`` and a chief's cited answer stays ``chief_relayed``.
"""

from __future__ import annotations

import secrets
import time
from pathlib import Path

import pytest

SCOPE = "feat-stops-tell"
WAITING = "waiting_for_answer"


@pytest.fixture(autouse=True)
def _no_async_embed(monkeypatch):
    import sky_tower_orchestrator.runner.embeddings as _emb

    monkeypatch.setattr(_emb, "embed_async", lambda *a, **k: None)
    monkeypatch.setattr(_emb, "embed_artifact_async", lambda *a, **k: None)


@pytest.fixture()
def client():
    from sky_tower_orchestrator.http_server import app

    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def _conn():
    from sky_tower_orchestrator.db.connection import get_db

    return get_db()


def _row(tid: str) -> dict:
    row = _conn().execute("SELECT * FROM comms_messages WHERE id=?", (tid,))
    return dict(row.fetchone())


def _task(scope: str, status: str = "in_progress", waits: int = 0) -> str:
    from sky_tower_orchestrator.db.queries.comms import post_message

    conn = _conn()
    tid = post_message(
        conn,
        board="feature",
        scope=scope,
        from_agent="planner",
        type="task",
        text="Build the printer.",
    )
    conn.execute(
        "UPDATE comms_messages SET task_status=?, depends_on='[]', waits=? WHERE id=?",
        (status, waits, tid),
    )
    conn.commit()
    return tid


def _ask(scope: str, run_id: str, text: str, to: str = "architect") -> str:
    from sky_tower_orchestrator.db.queries.comms import post_message

    return post_message(
        _conn(),
        board="feature",
        scope=scope,
        from_agent="builder",
        to_agent=to,
        type="question",
        text=text,
        author_run_id=run_id,
    )


def _ceiling(max_per_task: int = 1) -> int:
    from sky_tower_orchestrator.db.queries.app_settings import set_setting
    from sky_tower_orchestrator.db.queries.task_waits import WAIT_MARGIN, wait_ceiling

    set_setting(_conn(), "consult.max_per_task", str(max_per_task))
    ceiling = wait_ceiling(_conn())
    assert ceiling == max_per_task + WAIT_MARGIN
    return ceiling


def _escalations(scope: str) -> list[dict]:
    rows = _conn().execute(
        "SELECT * FROM comms_messages WHERE type='escalation' AND scope=? "
        "AND deleted_at IS NULL ORDER BY ts ASC",
        (scope,),
    )
    return [dict(r) for r in rows.fetchall()]


def _park(tid: str) -> bool:
    from sky_tower_orchestrator.supervisor.task_wait_outcome import park_if_asked

    return park_if_asked(_conn(), tid, {tid: 0}, {tid: "x"}, None, "ignored-scope")


def _in_progress_again(tid: str) -> None:
    _conn().execute(
        "UPDATE comms_messages SET task_status='in_progress' WHERE id=?", (tid,)
    )
    _conn().commit()


# ── a held park tells the person, once ───────────────────────────────────────────────────────


def test_a_task_parked_past_the_ceiling_gets_one_escalation_to_the_person():
    scope = SCOPE + "-held"
    ceiling = _ceiling()
    tid = _task(scope, waits=ceiling)
    first = _ask(scope, f"sched-{tid}#1", "Which font?")
    second = _ask(scope, f"sched-{tid}#1", "Which paper?", to="human")

    assert _park(tid) is True

    row = _row(tid)
    assert row["task_status"] == "blocked"
    assert row["waits"] == ceiling + 1
    found = _escalations(scope)
    assert len(found) == 1, found
    esc = found[0]
    assert esc["board"] == "feature" and esc["scope"] == scope
    assert esc["to_agent"] == "human"
    assert esc["from_agent"] == "system"
    assert esc["author_source"] == "system"
    assert esc["status"] == "pending"
    assert tid in esc["text"]
    assert first in esc["text"] and second in esc["text"]
    assert str(ceiling) in esc["text"]

    # The same hold parks again: no second escalation.
    _in_progress_again(tid)
    assert _park(tid) is True
    assert _row(tid)["task_status"] == "blocked"
    assert len(_escalations(scope)) == 1


def test_an_agents_escalation_naming_the_hold_does_not_stop_the_system_one():
    from sky_tower_orchestrator.db.queries.comms import post_message

    scope = SCOPE + "-agent-esc"
    ceiling = _ceiling()
    tid = _task(scope, waits=ceiling)
    run_id = f"sched-{tid}#1"
    qid = _ask(scope, run_id, "Which font?")
    post_message(
        _conn(),
        board="feature",
        scope=scope,
        from_agent="system",
        to_agent="human",
        type="escalation",
        reply_to=tid,
        text=f"Nothing to do here ({WAITING}:{qid}).",
        author_role="builder",
        author_run_id=run_id,
        author_source="token",
    )

    assert _park(tid) is True

    found = [e for e in _escalations(scope) if e["author_source"] == "system"]
    assert len(found) == 1, _escalations(scope)
    assert tid in found[0]["text"] and qid in found[0]["text"]


def test_a_later_hold_on_fewer_questions_is_told_again():
    scope = SCOPE + "-subset"
    ceiling = _ceiling()
    tid = _task(scope, waits=ceiling)
    first = _ask(scope, f"sched-{tid}#1", "Which font?")
    second = _ask(scope, f"sched-{tid}#1", "Which paper?")

    assert _park(tid) is True
    assert len(_escalations(scope)) == 1

    # The next attempt asks only the first question again: a new hold, a new escalation.
    _conn().execute(
        "UPDATE comms_messages SET task_status='in_progress', fail_reason=NULL, waits=? "
        "WHERE id=?",
        (ceiling, tid),
    )
    _conn().commit()
    _conn().execute(
        "UPDATE comms_messages SET author_run_id=? WHERE id=?",
        (f"sched-{tid}#2", first),
    )
    _conn().commit()
    assert _row(tid)["task_status"] == "in_progress"

    from sky_tower_orchestrator.supervisor.task_wait_outcome import park_if_asked

    assert park_if_asked(_conn(), tid, {tid: 1}, {tid: "x"}, None, "x") is True

    assert _row(tid)["fail_reason"] == f"{WAITING}:{first}"
    found = _escalations(scope)
    assert len(found) == 2, found
    assert first in found[1]["text"] and second not in found[1]["text"]


def test_a_carried_held_park_posts_the_escalation_too():
    from sky_tower_orchestrator.supervisor.task_wait_outcome import carry_park

    scope = SCOPE + "-carried"
    ceiling = _ceiling()
    tid = _task(scope, waits=ceiling + 1)
    qid = _ask(scope, f"sched-{tid}#1", "Which font?")
    _conn().execute(
        "UPDATE comms_messages SET task_status='blocked', fail_reason=? WHERE id=?",
        (f"{WAITING}:{qid}", tid),
    )
    _conn().commit()
    carry_park(f"sched-{tid}#1", [qid], "held")

    assert _park(tid) is True

    found = _escalations(scope)
    assert len(found) == 1, found
    assert tid in found[0]["text"] and qid in found[0]["text"]
    assert found[0]["to_agent"] == "human"


def test_a_park_that_is_not_held_posts_no_escalation():
    scope = SCOPE + "-parked"
    _ceiling()
    tid = _task(scope, waits=0)
    _ask(scope, f"sched-{tid}#1", "Which font?")

    assert _park(tid) is True

    assert _row(tid)["task_status"] == "blocked"
    assert _escalations(scope) == []


def test_an_escalation_that_fails_to_post_leaves_the_park_held(monkeypatch, caplog):
    import logging

    from sky_tower_orchestrator.runner import provenance

    def _raise(*a, **k):
        raise RuntimeError("board is down")

    monkeypatch.setattr(provenance, "post_system", _raise)
    scope = SCOPE + "-raise"
    ceiling = _ceiling()
    tid = _task(scope, waits=ceiling)
    qid = _ask(scope, f"sched-{tid}#1", "Which font?")

    with caplog.at_level(logging.WARNING, logger="tower.task_wait_outcome"):
        assert _park(tid) is True

    row = _row(tid)
    assert row["task_status"] == "blocked"
    assert row["fail_reason"] == f"{WAITING}:{qid}"
    assert row["waits"] == ceiling + 1
    assert _escalations(scope) == []
    assert any(tid in r.getMessage() for r in caplog.records), caplog.records


# ── the Operator style names answer_ready ─────────────────────────────────────────────────────


def test_the_operator_style_names_answer_ready_and_stays_under_the_limit():
    from sky_tower_orchestrator.supervisor.chief_presets import OPERATOR
    from sky_tower_orchestrator.supervisor.run_task_outcome import ANSWER_READY

    assert ANSWER_READY == "answer_ready"
    assert ANSWER_READY in OPERATOR
    assert WAITING in OPERATOR
    assert len(OPERATOR) < 4000


# ── POST /comms/answer stamps the answering run ───────────────────────────────────────────────


def _answer_row(question_id: str) -> dict:
    rows = _conn().execute(
        "SELECT from_agent, author_role, author_run_id, author_source"
        " FROM comms_messages WHERE reply_to = ? AND type = 'answer'",
        (question_id,),
    )
    found = [dict(r) for r in rows.fetchall()]
    assert len(found) == 1, found
    return found[0]


def _token(run_id: str, role: str, scope: str, root: str = "/proj") -> dict:
    from sky_tower_orchestrator.db.queries.run_tokens import mint_run_token

    token = mint_run_token(_conn(), run_id, role, scope, root, "feature", scope)
    return {"X-Tower-Run-Token": token}


def test_an_answer_with_a_run_token_stores_that_runs_role_and_id(client):
    scope = SCOPE + "-token"
    qid = _ask(scope, "sched-other#1", "Which font?")
    run_id = "sched-answerer#1"

    resp = client.post(
        "/comms/answer",
        json={"question_id": qid, "answer": "Serif."},
        headers=_token(run_id, "reviewer", scope),
    )

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _answer_row(qid) == {
        "from_agent": "human",
        "author_role": "reviewer",
        "author_run_id": run_id,
        "author_source": "token",
    }


def test_a_tokenless_answer_stores_none(client):
    scope = SCOPE + "-tokenless"
    qid = _ask(scope, "sched-other#1", "Which font?")

    resp = client.post("/comms/answer", json={"question_id": qid, "answer": "Serif."})

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _answer_row(qid) == {
        "from_agent": "human",
        "author_role": None,
        "author_run_id": None,
        "author_source": "none",
    }


def _chief(root: Path) -> tuple[str, dict]:
    from sky_tower_orchestrator.db.queries import chief as sessions
    from sky_tower_orchestrator.db.queries.chief import add_human_message
    from sky_tower_orchestrator.db.queries.run_tokens import mint_run_token

    run_id = "chief-" + secrets.token_hex(6)
    sessions.create_session(
        _conn(),
        run_id=run_id,
        project_root=str(root),
        preset="operator",
        tier="operator",
        engine="claude",
        tab_id=run_id,
        cli_session_id=None,
        hook_secret_hash=None,
        settings_dir=None,
    )
    token = mint_run_token(
        _conn(), run_id, "chief", None, str(root), "project", str(root)
    )
    add_human_message(_conn(), run_id, str(root), "You are the chief of this project.")
    return run_id, {"X-Tower-Run-Token": token}


def test_a_chiefs_cited_answer_still_stores_chief_relayed(client, tmp_path):
    from sky_tower_orchestrator.db.queries.chief import add_human_message
    from sky_tower_orchestrator.db.queries.comms_messages import post_message

    root = tmp_path / "proj"
    (root / "tower" / "features" / "demo").mkdir(parents=True)
    run_id, headers = _chief(root)
    qid = post_message(
        _conn(),
        board="feature",
        scope="demo",
        from_agent="builder",
        to_agent="*",
        type="question",
        text="A or B?",
    )
    time.sleep(0.02)
    typed = add_human_message(_conn(), run_id, str(root), "B, please")["id"]

    resp = client.post(
        "/comms/answer", json={"question_id": qid, "cite": typed}, headers=headers
    )

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _answer_row(qid) == {
        "from_agent": "human",
        "author_role": "chief",
        "author_run_id": run_id,
        "author_source": "chief_relayed",
    }


def test_a_loop_run_answering_its_own_role_question_is_not_answered(client):
    """``asked_questions_by_run`` lists the questions a task waits on, answered by someone else
    or not: a question only the asking run answered is not listed (not answered for the park).
    """
    from sky_tower_orchestrator.db.queries.task_waits import asked_questions_by_run

    scope = SCOPE + "-self"
    tid = _task(scope)
    run_id = f"sched-{tid}#1"
    qid = _ask(scope, run_id, "Which queue?")

    resp = client.post(
        "/comms/answer",
        json={"question_id": qid, "answer": "The fast one."},
        headers=_token(run_id, "builder", scope),
    )

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert _answer_row(qid)["author_run_id"] == run_id
    # The run read its own answer: no wait, so no free attempt.
    assert asked_questions_by_run(_conn(), run_id) == []

    # The same question answered by the person (no token) is a wait the task parks on.
    other = _ask(scope, run_id, "Which disk?")
    resp = client.post("/comms/answer", json={"question_id": other, "answer": "SSD."})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert asked_questions_by_run(_conn(), run_id) == [other]
