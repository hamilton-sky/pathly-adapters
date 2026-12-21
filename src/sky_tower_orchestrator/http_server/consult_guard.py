"""The consult guard: a consult run cannot post its own answer (chief-autopilot-round-two 17).

A ``type: answer`` post frees the tasks parked on its question the moment ``post_message`` writes
it (``release_on_answer``), before the router measures what the consult changed. So a consult
delivers its answer in its completion summary and Sky Tower posts it. This ``before_request`` answers
403 ``{"error": "a consult answers in its completion summary; Sky Tower posts the answer"}`` to
``POST /comms/answer``, and to ``POST /comms/post`` whose JSON body has ``"type": "answer"``, when
the caller holds a live run token whose run id starts ``consult-``. The two routes are recognised
by their routed endpoint (``request.endpoint``), not the path string, so any spelling Flask routes
to them is covered (round two, 24).

Every other post of a consult (status, discovery, question) passes, an answer from any other
caller is unchanged, and a body that is not JSON passes to the route, which refuses it. A revoked
token never gets here: ``run_token_guard``, registered before this hook in ``app.py``, answers it
401.
"""

from __future__ import annotations

# The routed endpoints of POST /comms/answer and POST /comms/post (blueprint "comms_messages"):
# matched on the endpoint, not the path string, so every spelling Flask routes to them counts.
ANSWER_ENDPOINT = "comms_messages.comms_answer"
POST_ENDPOINT = "comms_messages.comms_post"
REFUSAL = "a consult answers in its completion summary; Sky Tower posts the answer"


def _posts_an_answer(request) -> bool:
    if request.endpoint == ANSWER_ENDPOINT:
        return True
    if request.endpoint != POST_ENDPOINT:
        return False
    from sky_tower_orchestrator.http_server.blueprints.comms._helpers import (
        read_json_body,
    )

    data = read_json_body()
    return isinstance(data, dict) and data.get("type") == "answer"


def consult_guard():
    """403 for a consult run's own answer; None lets every other request through."""
    from flask import jsonify, request

    from sky_tower_orchestrator.http_server.run_identity import RUN_TOKEN_HEADER

    if request.method != "POST":
        return None
    token = (request.headers.get(RUN_TOKEN_HEADER) or "").strip()
    if not token or not _posts_an_answer(request):
        return None

    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.consult_routes import CONSULT_RUN_PREFIX
    from sky_tower_orchestrator.db.queries.run_tokens import resolve_run_token

    row = resolve_run_token(get_db(), token)
    run_id = row.get("run_id") if row is not None else None
    if not (isinstance(run_id, str) and run_id.startswith(CONSULT_RUN_PREFIX)):
        return None
    return jsonify({"error": REFUSAL}), 403
