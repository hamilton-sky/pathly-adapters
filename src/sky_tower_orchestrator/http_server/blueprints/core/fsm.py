"""FSM next_action and complete_stage endpoints."""

from __future__ import annotations

import logging

from flask import Blueprint, jsonify, request

from ...sse import _push_menu_to_sse

bp = Blueprint("fsm", __name__)


@bp.route("/next_action", methods=["POST"])
def next_action_endpoint():
    """Call next_action FSM function."""
    try:
        data = request.get_json()
        if not data:
            return jsonify({"error": "Missing JSON body"}), 400

        required = {"flow", "topic", "project_root"}
        missing = required - set(data.keys())
        if missing:
            return (
                jsonify({"error": f"Missing fields: {', '.join(sorted(missing))}"}),
                400,
            )

        for field in ("flow", "topic", "project_root"):
            if not isinstance(data.get(field), str) or not data[field].strip():
                return (
                    jsonify({"error": f"Field '{field}' must be a non-empty string"}),
                    400,
                )

        import sky_tower_orchestrator.http_server as _hs

        result = _hs.next_action(data)
        if isinstance(result.get("menu"), dict):
            _push_menu_to_sse(result["menu"])
        return jsonify(result), 200
    except Exception as e:
        logging.exception("next_action error")
        return jsonify({"error": str(e), "type": type(e).__name__}), 500


@bp.route("/complete_stage", methods=["POST"])
def complete_stage_endpoint():
    """Call complete_stage FSM function."""
    try:
        data = request.get_json()
        if not data:
            return jsonify({"error": "Missing JSON body"}), 400

        # board/scope/goal_id are optional pass-through fields handled by complete_stage
        required = {"flow", "topic", "project_root"}
        missing = required - set(data.keys())
        if missing:
            return (
                jsonify({"error": f"Missing fields: {', '.join(sorted(missing))}"}),
                400,
            )

        for field in ("flow", "topic", "project_root"):
            if not isinstance(data.get(field), str) or not data[field].strip():
                return (
                    jsonify({"error": f"Field '{field}' must be a non-empty string"}),
                    400,
                )

        if data.get("force_past_gate"):
            from sky_tower_orchestrator.http_server.run_identity import caller_identity

            # Forcing past a human escalation gate is a human affordance; an agent run
            # (live run token) may never use it.
            if caller_identity(request).kind == "run":
                return (
                    jsonify({"error": "force_past_gate is refused for an agent run"}),
                    403,
                )

        import sky_tower_orchestrator.http_server as _hs

        result = _hs.complete_stage(data)
        if isinstance(result.get("menu"), dict):
            _push_menu_to_sse(result["menu"])
        return jsonify(result), 200
    except Exception as e:
        logging.exception("complete_stage error")
        return jsonify({"error": str(e), "type": type(e).__name__}), 500
