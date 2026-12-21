"""Health, status, and shutdown endpoints."""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path

from flask import Blueprint, jsonify, request

from sky_tower_orchestrator.eventlog import read_state
from sky_tower_orchestrator.fsm_ops import build_menu_payload
from ...middleware import _metrics, _inc
from ...sse import _NO_FEATURE_MENU

logger = logging.getLogger("tower.http")

bp = Blueprint("health", __name__)


@bp.route("/shutdown", methods=["POST"])
def shutdown():
    """Graceful shutdown — lets Studio restart with updated code."""
    threading.Timer(0.1, lambda: os._exit(0)).start()
    return jsonify({"ok": True})


@bp.route("/health", methods=["GET"])
def health():
    """Deep health check."""
    checks: dict[str, object] = {
        "status": "ok",
        "server": "tower-fsm-http",
        "sse_clients": _metrics.get("tower_sse_clients_active", 0),
    }
    project_root = os.environ.get("SKY_TOWER_PROJECT_ROOT", "")
    if project_root:
        root = Path(project_root)
        checks["project_root_exists"] = root.exists()
        checks["project_root_writable"] = os.access(project_root, os.W_OK)
    try:
        from sky_tower_orchestrator.db.connection import retrieval_status

        checks["retrieval"] = retrieval_status()
    except Exception:
        logger.debug("health: retrieval_status failed", exc_info=True)
    # Query-embedder availability — makes a silently-degraded semantic search
    # (model failed to load → hybrid quietly runs keyword-only) visible.
    try:
        from sky_tower_orchestrator.runner.embeddings import embedder_status

        retrieval = checks.get("retrieval")
        if isinstance(retrieval, dict):
            retrieval["query_embedder"] = embedder_status()
        else:
            checks["query_embedder"] = embedder_status()
    except Exception:
        logger.debug("health: embedder_status failed", exc_info=True)
    return jsonify(checks), 200


@bp.route("/status", methods=["GET"])
def status_endpoint():
    """Read-only FSM state endpoint for the Studio renderer."""
    project_root = request.args.get("project_root", "").strip()
    if not project_root:
        project_root = os.environ.get("SKY_TOWER_PROJECT_ROOT", "").strip()

    if not project_root:
        return jsonify({"current_state": "unknown"}), 200

    resolved_root = Path(project_root).resolve()

    # Feature homes resolve through the shared resolver (tower/features/<name>/ first). The
    # endpoint no longer gates on a legacy tower/plans/ dir existing — that made it report
    # "no-feature" for a project whose features live only under tower/features/. The
    # downstream `best_state is None` path handles the genuine no-feature case.
    from sky_tower_orchestrator.fsm_ops import _resolve_storage_path

    topic = request.args.get("topic", "").strip()
    best_state: dict | None = None
    best_state_dir: Path | None = None

    if topic:
        try:
            topic_dir = _resolve_storage_path(None, str(resolved_root), topic)
            if not topic_dir.resolve().is_relative_to(resolved_root):
                return jsonify({"error": "Invalid topic"}), 400
        except Exception:
            return jsonify({"error": "Invalid topic"}), 400
        if topic_dir.is_dir():
            best_state = read_state(str(topic_dir))
            if best_state is not None:
                best_state_dir = topic_dir
    else:
        try:
            from sky_tower_orchestrator.db.connection import get_db as _get_db
            from sky_tower_orchestrator.db.queries.fsm_state import (
                read_all_states as _read_all,
            )

            rows = _read_all(_get_db(project_root), project_root)
            if rows:
                best_state = rows[0]["state"]
                best_state_dir = _resolve_storage_path(
                    None, str(resolved_root), rows[0]["feature"]
                )
        except Exception:
            logger.debug("status: error reading fsm_state", exc_info=True)
            return jsonify({"current_state": "unknown"}), 200

    if best_state is None:
        return (
            jsonify(
                {
                    "current_state": "no-feature",
                    "feature": "",
                    "project_root": project_root,
                    "menu": _NO_FEATURE_MENU,
                }
            ),
            200,
        )

    feature = best_state.get("feature", "") or (
        best_state_dir.name if best_state_dir else ""
    )

    menu = None
    try:
        from importlib.resources import files
        import yaml

        flow_config = yaml.safe_load(
            files("sky_tower_data")
            .joinpath("core/flows/team.flow.yaml")
            .read_text(encoding="utf-8")
        )
        storage_path = _resolve_storage_path(None, str(resolved_root), feature)
        menu = build_menu_payload(
            flow_config,
            best_state.get("current", "unknown"),
            storage_path,
        )
    except Exception:
        logger.debug("status: error building menu payload", exc_info=True)

    return (
        jsonify(
            {
                "current_state": best_state.get("current", "unknown"),
                "feature": feature,
                "project_root": project_root,
                "menu": menu,
            }
        ),
        200,
    )
