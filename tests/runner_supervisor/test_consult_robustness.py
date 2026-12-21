"""chief-autopilot-round-two 25: a consult route never stays running or ends half-done.

An exception anywhere in a started consult ends its route ``failed`` and hands the question to
the person; an ``ANSWER:`` longer than the cap is cut with a line saying so; a person's answer
that lands before the consult delivers is the only answer; a second ``hand_to_person`` changes
nothing; ``route_decision`` treats a question as one to the person by the waits' SQL rule; and
``record_route`` refuses a ``none`` decision.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from sky_tower_orchestrator.db.connection import get_db
from sky_tower_orchestrator.db.queries import consult_routes as cr
from sky_tower_orchestrator.db.queries.comms_messages import post_message
from sky_tower_orchestrator.db.queries.comms_tasks import claim_task
from sky_tower_orchestrator.supervisor import consult_run, consult_window

BOARD, SCOPE = "feature", "feat-consult-robust"
TASK_TEXT = "Build the export button. Files: export.py. Done when: it exports."
QUESTION_TEXT = "Should the export stream rows or buffer the whole file?"


@pytest.fixture(autouse=True)
def _no_async_embed(monkeypatch):
    import sky_tower_orchestrator.runner.embeddings as _emb

    monkeypatch.setattr(_emb, "embed_async", lambda *a, **k: None)


@pytest.fixture()
def conn():
    return get_db()


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    (tmp_path / "tower" / "features" / SCOPE).mkdir(parents=True)
    return tmp_path


def _ask(conn, *, to: str = "architect") -> str:
    """A question from a claimed loop task's run to ``to``; not routed yet."""
    tid = post_message(conn, BOARD, SCOPE, "planner", type="task", text=TASK_TEXT)
    run_id = f"sched-{tid}#1"
    assert claim_task(conn, tid, run_id)
    return post_message(
        conn,
        BOARD,
        SCOPE,
        "builder",
        to_agent=to,
        type="question",
        text=QUESTION_TEXT,
        author_role="builder",
        author_run_id=run_id,
        author_source="token",
    )


def _routed(conn) -> str:
    qid = _ask(conn)
    decision = cr.route_decision(conn, qid)
    assert decision.kind == "route", decision
    assert cr.record_route(conn, decision, qid)
    return qid


class FakeSpawn:
    """A spawn_fn that writes the consult's own AGENT_DONE with ``summary``."""

    def __init__(self, project: Path, summary: str):
        self.project = project
        self.summary = summary

    def __call__(self, **kwargs) -> dict:
        from sky_tower_orchestrator.eventlog import append_event

        append_event(
            str(self.project / "tower" / "features" / SCOPE),
            {
                "type": "AGENT_DONE",
                "agent": kwargs["agent"],
                "run_id": kwargs["run_id"],
                "outcome": "success",
                "error": "",
                "summary": self.summary,
            },
        )
        return {"exit_code": 0}


def _start(qid: str, project: Path, summary: str) -> dict:
    return consult_run.start_consult(
        qid,
        project_root=str(project),
        broadcast_fn=None,
        spawn_fn=FakeSpawn(project, summary),
        block=True,
    )


def _replies(conn, qid: str, type_: str) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM comms_messages WHERE reply_to=? AND type=? AND deleted_at IS NULL",
        (qid, type_),
    ).fetchall()
    return [dict(r) for r in rows]


def _to_agent(conn, qid: str) -> str:
    row = conn.execute(
        "SELECT to_agent FROM comms_messages WHERE id=?", (qid,)
    ).fetchone()
    return row["to_agent"]


def _route(conn, qid: str) -> dict:
    return cr.routes_for_questions(conn, [qid])[0]


def test_an_exception_after_the_claim_ends_the_route_failed(conn, project, monkeypatch):
    qid = _routed(conn)

    def _boom(window):
        raise RuntimeError("the window broke")

    monkeypatch.setattr(consult_window, "blamed", _boom)
    result = _start(qid, project, "ANSWER: Stream the rows.")

    assert result["started"] is True
    assert result["status"] == "failed"
    assert _route(conn, qid)["status"] == "failed"
    assert _to_agent(conn, qid) == "human"
    assert len(_replies(conn, qid, "status")) == 1
    assert _replies(conn, qid, "answer") == []


def test_a_long_answer_is_cut_to_the_cap_with_a_cut_line(conn, project):
    from sky_tower_orchestrator.supervisor import consult_deliver

    qid = _routed(conn)
    _start(qid, project, "ANSWER: " + "x" * 5000)

    answers = _replies(conn, qid, "answer")
    assert len(answers) == 1
    text = answers[0]["text"]
    assert consult_deliver.ANSWER_MAX == 4000
    kept, cut_line = text.rsplit("\n", 1)
    assert kept == "x" * 4000
    assert cut_line == consult_deliver.ANSWER_CUT_LINE
    assert "cut" in cut_line
    assert _route(conn, qid)["status"] == "answered"


def test_an_answer_up_to_the_cap_is_posted_whole(conn, project):
    qid = _routed(conn)
    _start(qid, project, "ANSWER: " + "y" * 4000)

    assert [a["text"] for a in _replies(conn, qid, "answer")] == ["y" * 4000]


def test_a_person_answer_before_delivery_is_the_only_answer(conn, project, monkeypatch):
    qid = _routed(conn)
    real = consult_run.parse_summary

    def _read_then_person_answers(summary):
        out = real(summary)
        post_message(
            get_db(),
            BOARD,
            SCOPE,
            "human",
            "builder",
            "answer",
            "buffer it",
            reply_to=qid,
        )
        return out

    monkeypatch.setattr(consult_run, "parse_summary", _read_then_person_answers)
    _start(qid, project, "ANSWER: Stream the rows.")

    answers = _replies(conn, qid, "answer")
    assert [(a["from_agent"], a["text"]) for a in answers] == [("human", "buffer it")]
    route = _route(conn, qid)
    assert route["status"] == "answered"
    assert route["reason"] == "answered while it ran"


def test_a_second_hand_to_person_changes_nothing(conn):
    qid = _routed(conn)

    assert cr.hand_to_person(conn, qid, "first hand", by="the chief") is True
    assert cr.hand_to_person(conn, qid, "second hand", by="the server") is False

    statuses = _replies(conn, qid, "status")
    assert len(statuses) == 1
    assert "first hand" in statuses[0]["text"]
    route = _route(conn, qid)
    assert route["status"] == "to_person"
    assert route["reason"] == "first hand"


def test_a_hand_after_a_failed_route_still_hands_once(conn):
    qid = _routed(conn)
    cr.set_route_status(conn, qid, "failed", reason="spawn raised")

    assert cr.hand_to_person(conn, qid, "the consult failed", by="the server") is True
    assert cr.hand_to_person(conn, qid, "again", by="the server") is False
    assert len(_replies(conn, qid, "status")) == 1
    assert _route(conn, qid)["status"] == "failed"


def _sql_says_person(conn, qid: str) -> bool:
    row = conn.execute(
        "SELECT lower(trim(COALESCE(to_agent, '*'))) IN ('human', '*') AS p "
        "FROM comms_messages WHERE id=?",
        (qid,),
    ).fetchone()
    return bool(row["p"])


@pytest.mark.parametrize(
    "to", ["human\n", " Human ", "HUMAN", "*", " * ", "\thuman", "architect"]
)
def test_route_decision_uses_the_waits_rule_for_the_person(conn, to):
    qid = _ask(conn, to=to)
    decision = cr.route_decision(conn, qid)

    to_person = (
        decision.kind == "none" and decision.reason == "a question to the person"
    )
    assert to_person == _sql_says_person(conn, qid), (to, decision)


def test_a_question_to_human_newline_goes_to_the_person_as_an_unknown_role(conn):
    qid = _ask(conn, to="human\n")
    decision = cr.route_decision(conn, qid)

    assert decision.kind == "person"
    assert decision.reason == "unknown role human"


def test_record_route_refuses_a_none_decision(conn):
    qid = _ask(conn)

    with pytest.raises(ValueError):
        cr.record_route(conn, cr.Decision("none", "a question to the person"), qid)
    assert cr.routes_for_questions(conn, [qid]) == []
