"""Runner control endpoints: pause, resume, advance, decision, agent-answer, reroute, retry, event."""

from __future__ import annotations

import logging

from flask import jsonify, request

from ...sse import _broadcast_runner
from ._runner_bp import _topic_from_body, bp


@bp.route("/runner/pause", methods=["POST"])
def runner_pause():
    """Pause an active run at its next boundary."""
    try:
        from sky_tower_orchestrator import supervisor as _sup

        data = request.get_json() or {}
        topic = _topic_from_body(data)
        if not topic:
            return jsonify({"error": "Field 'topic' must be a non-empty string"}), 400
        _sup.pause_run(topic)
        return jsonify({"status": "pausing", "topic": topic}), 200
    except KeyError:
        return jsonify({"error": "No run found for topic"}), 404
    except Exception as exc:
        logging.exception("runner_pause error")
        return jsonify({"error": str(exc), "type": type(exc).__name__}), 500


@bp.route("/runner/resume", methods=["POST"])
def runner_resume():
    """Resume a paused run."""
    try:
        from sky_tower_orchestrator import supervisor as _sup

        data = request.get_json() or {}
        topic = _topic_from_body(data)
        if not topic:
            return jsonify({"error": "Field 'topic' must be a non-empty string"}), 400
        _sup.resume_run(topic)
        return jsonify({"status": "resumed", "topic": topic}), 200
    except KeyError:
        return jsonify({"error": "No run found for topic"}), 404
    except Exception as exc:
        logging.exception("runner_resume error")
        return jsonify({"error": str(exc), "type": type(exc).__name__}), 500


@bp.route("/runner/resume-parked", methods=["POST"])
def runner_resume_parked():
    """Resume a run parked on a headless human checkpoint (status == 'parked').

    Unlike /runner/resume (wakes a sleeping paused-run thread), a parked run's thread
    already exited — this starts a fresh run under the same flow/topic, which re-enters
    /next_action at the FSM's unchanged current_state (see api.resume_parked_run).
    """
    try:
        from sky_tower_orchestrator import supervisor as _sup

        data = request.get_json() or {}
        topic = _topic_from_body(data)
        if not topic:
            return jsonify({"error": "Field 'topic' must be a non-empty string"}), 400
        state = _sup.resume_parked_run(topic, broadcast_fn=_broadcast_runner)
        return (
            jsonify({"status": "resumed", "topic": topic, "run_id": state.run_id}),
            200,
        )
    except KeyError:
        return jsonify({"error": "No run found for topic"}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 409
    except Exception as exc:
        logging.exception("runner_resume_parked error")
        return jsonify({"error": str(exc), "type": type(exc).__name__}), 500


@bp.route("/runner/advance", methods=["POST"])
def runner_advance():
    """Advance a paused run by one stage."""
    try:
        from sky_tower_orchestrator import supervisor as _sup

        data = request.get_json() or {}
        topic = _topic_from_body(data)
        if not topic:
            return jsonify({"error": "Field 'topic' must be a non-empty string"}), 400
        _sup.resume_run(topic)
        return jsonify({"status": "advancing", "topic": topic}), 200
    except KeyError:
        return jsonify({"error": "No run found for topic"}), 404
    except Exception as exc:
        logging.exception("runner_advance error")
        return jsonify({"error": str(exc), "type": type(exc).__name__}), 500


@bp.route("/runner/decision", methods=["POST"])
def runner_decision():
    """Supply a decision for an awaiting_decision run."""
    try:
        from sky_tower_orchestrator import supervisor as _sup

        data = request.get_json()
        if not data:
            return jsonify({"error": "Missing JSON body"}), 400

        topic = _topic_from_body(data)
        if not topic:
            return jsonify({"error": "Field 'topic' must be a non-empty string"}), 400

        decision = data.get("decision", "")
        if not isinstance(decision, str) or not decision.strip():
            return (
                jsonify({"error": "Field 'decision' must be a non-empty string"}),
                400,
            )

        state = _sup.get_state(topic)
        if state is None:
            return jsonify({"error": "No run found for topic"}), 404
        if state.status != "awaiting_decision":
            return (
                jsonify(
                    {"error": f"Run is not awaiting a decision (status={state.status})"}
                ),
                409,
            )

        if state.pending_menu:
            options = state.pending_menu.get("options", {})
            if options and decision not in options:
                return (
                    jsonify(
                        {
                            "error": f"Invalid decision {decision!r}; valid options: {list(options)}"
                        }
                    ),
                    400,
                )

        _sup.supply_decision(topic, decision)
        return (
            jsonify({"status": "accepted", "topic": topic, "decision": decision}),
            200,
        )
    except KeyError:
        return jsonify({"error": "No run found for topic"}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 409
    except Exception as exc:
        logging.exception("runner_decision error")
        return jsonify({"error": str(exc), "type": type(exc).__name__}), 500


@bp.route("/runner/agent-answer", methods=["POST"])
def runner_agent_answer():
    """Supply a user answer for a stage that asked a question."""
    try:
        from sky_tower_orchestrator import supervisor as _sup
        from sky_tower_orchestrator.http_server.chief_cite import answer_text

        data = request.get_json() or {}
        topic = _topic_from_body(data)
        answer = answer_text(data)
        if not topic:
            return jsonify({"error": "Field 'topic' must be a non-empty string"}), 400
        if not isinstance(answer, str) or not answer.strip():
            return jsonify({"error": "Field 'answer' must be a non-empty string"}), 400

        _sup.supply_agent_answer(topic, answer.strip())
        return jsonify({"status": "accepted", "topic": topic}), 200
    except KeyError:
        return jsonify({"error": "No run found for topic"}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 409
    except Exception as exc:
        logging.exception("runner_agent_answer error")
        return jsonify({"error": str(exc), "type": type(exc).__name__}), 500


@bp.route("/runner/reroute", methods=["POST"])
def runner_reroute():
    """Override the adapter for the next stage of an active run."""
    try:
        from sky_tower_orchestrator import supervisor as _sup

        data = request.get_json()
        if not data:
            return jsonify({"error": "Missing JSON body"}), 400

        topic = _topic_from_body(data)
        if not topic:
            return jsonify({"error": "Field 'topic' must be a non-empty string"}), 400

        adapter = data.get("adapter", "")
        if not isinstance(adapter, str) or not adapter.strip():
            return jsonify({"error": "Field 'adapter' must be a non-empty string"}), 400

        _sup.reroute_run(topic, adapter)
        return jsonify({"status": "rerouted", "topic": topic, "adapter": adapter}), 200
    except KeyError:
        return jsonify({"error": "No run found for topic"}), 404
    except Exception as exc:
        logging.exception("runner_reroute error")
        return jsonify({"error": str(exc), "type": type(exc).__name__}), 500


@bp.route("/runner/retry", methods=["POST"])
def runner_retry():
    """Retry a run that ended in error."""
    try:
        from sky_tower_orchestrator import supervisor as _sup

        data = request.get_json()
        if not data:
            return jsonify({"error": "Missing JSON body"}), 400

        topic = _topic_from_body(data)
        if not topic:
            return jsonify({"error": "Field 'topic' must be a non-empty string"}), 400

        state = _sup.get_state(topic)
        if state is not None and state.status in {
            "running",
            "paused",
            "awaiting_decision",
        }:
            return (
                jsonify(
                    {
                        "error": f"Run is currently active (status={state.status}); abort it first"
                    }
                ),
                409,
            )

        required = {"flow", "project_root", "max_iterations", "max_cost_usd"}
        missing = required - set(data.keys())
        if missing:
            return (
                jsonify({"error": f"Missing fields: {', '.join(sorted(missing))}"}),
                400,
            )

        max_iterations = data.get("max_iterations")
        if not isinstance(max_iterations, int) or max_iterations <= 0:
            return (
                jsonify({"error": "Field 'max_iterations' must be a positive integer"}),
                400,
            )

        from ..control._cost import MESSAGE, as_cost

        max_cost_usd = as_cost(data.get("max_cost_usd"))
        if max_cost_usd is None:
            return jsonify({"error": MESSAGE}), 400

        model = data.get("model", "claude-sonnet-4-6") or "claude-sonnet-4-6"
        timeout = data.get("timeout", 600)
        if not isinstance(timeout, int) or timeout <= 0:
            timeout = 600
        autonomy = data.get("autonomy", {})
        if not isinstance(autonomy, dict):
            autonomy = {}

        # The ended run's goal, board and mode carry over; with no prior state the
        # defaults stand. Drop the entry only once the body is valid.
        carried = (
            {}
            if state is None
            else {
                "interactive": state.interactive,
                "goal_id": state.goal_id,
                "board": state.scope_tier,
            }
        )
        from sky_tower_orchestrator.supervisor import _lock, _registry, goal_claims

        on_done = goal_claims.lanes_on_done(
            carried.get("goal_id", ""), data["project_root"]
        )
        with _lock:
            _registry.pop(topic, None)

        _sup.start_run(
            topic=topic,
            flow=data["flow"],
            project_root=data["project_root"],
            model=model,
            timeout=timeout,
            max_iterations=max_iterations,
            max_cost_usd=max_cost_usd,
            autonomy=autonomy,
            broadcast_fn=_broadcast_runner,
            on_done=on_done,
            **carried,
        )
        return jsonify({"status": "retried", "topic": topic}), 200
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 409
    except Exception as exc:
        logging.exception("runner_retry error")
        return jsonify({"error": str(exc), "type": type(exc).__name__}), 500


CONSULT_EVENT_REFUSAL = "an event of a consult run needs that run's own run token"


def _forges_a_consult(payload: dict) -> bool:
    """A consult's event (``payload.run_id`` starts ``consult-``) from a caller whose live run
    token does not name that run: ``consult_run._agent_done`` would read it as the consult's.
    """
    from sky_tower_orchestrator.db.queries.consult_routes import CONSULT_RUN_PREFIX
    from sky_tower_orchestrator.http_server.run_identity import caller_identity

    run_id = payload.get("run_id")
    if not (isinstance(run_id, str) and run_id.startswith(CONSULT_RUN_PREFIX)):
        return False
    caller = caller_identity(request)
    return caller.kind != "run" or caller.run_id != run_id


@bp.route("/runner/event", methods=["POST"])
def runner_event():
    """Accept an event from an agent and persist it via eventlog.

    An event whose ``payload.run_id`` is a consult's is refused 403, nothing written, unless the
    caller's live run token names that same run (``_forges_a_consult``).
    """
    try:
        from sky_tower_orchestrator import eventlog as _evtlog
        from sky_tower_orchestrator.fsm_ops import _resolve_storage_path

        data = request.get_json()
        if not data:
            return jsonify({"error": "Missing JSON body"}), 400

        required = {"type", "feature", "project_root", "payload"}
        missing = required - set(data.keys())
        if missing:
            return (
                jsonify({"error": f"Missing fields: {', '.join(sorted(missing))}"}),
                400,
            )

        feature = data["feature"]
        project_root = data["project_root"]
        payload = data["payload"]

        if not isinstance(feature, str) or not feature.strip():
            return jsonify({"error": "Field 'feature' must be a non-empty string"}), 400
        if not isinstance(project_root, str) or not project_root.strip():
            return (
                jsonify({"error": "Field 'project_root' must be a non-empty string"}),
                400,
            )
        if not isinstance(payload, dict):
            return jsonify({"error": "Field 'payload' must be a JSON object"}), 400
        if _forges_a_consult(payload):
            return jsonify({"error": CONSULT_EVENT_REFUSAL}), 403

        # Record to the DB keyed by (project_root, feature). create_dir=False: this endpoint
        # only has a feature NAME, and debug/fix/goal agents post here too — mkdir-ing the
        # resolved features/<feature> for a run whose real home is elsewhere would plant a decoy
        # that hijacks _resolve_storage_path's existence probe. The event is DB-backed, so no
        # dir is needed to persist it.
        storage_path = str(_resolve_storage_path(None, project_root, feature))
        _evtlog.append_event(storage_path, payload, create_dir=False)
        return jsonify({"ok": True}), 200
    except Exception as exc:
        logging.exception("runner_event error")
        return jsonify({"error": str(exc), "type": type(exc).__name__}), 500
