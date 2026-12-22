"""Flask application factory and main entry point."""

from __future__ import annotations

import sys
import threading

try:
    from flask import Flask
except ImportError:
    print(
        "Error: Flask not installed. Install with: pip install flask", file=sys.stderr
    )
    sys.exit(1)

from sky_tower_orchestrator.api import api_bp
from .middleware import _log_request, _log_response, _setup_logging
from .chief_budget import refund_run_slot
from .chief_run_record import record_chief_run
from .consult_trigger import trigger_consult
from .chief_gate import chief_gate
from .run_token_guard import run_token_guard
from .consult_guard import consult_guard
from .feedback import _feedback_watcher
from .blueprints.core.health import bp as health_bp
from .blueprints.core.fsm import bp as fsm_bp
from .blueprints.runner.api import bp as runner_bp
from .blueprints.runner.streams import bp as streams_bp
from .blueprints.flows.defs import bp as flow_defs_bp
from .blueprints.flows.stage_configs import bp as stage_configs_bp
from .blueprints.catalog.items import bp as catalog_bp
from .blueprints.catalog.registry import bp as registry_bp
from .blueprints.skills.editor import bp as skills_bp
from .blueprints.chief import all_blueprints as chief_blueprints
from .blueprints.comms import all_blueprints as comms_blueprints
from .blueprints.control import all_blueprints as control_blueprints
from .blueprints.hq import all_blueprints as hq_blueprints
from .blueprints.ops.telemetry import bp as telemetry_bp
from .blueprints.ops.menu import bp as menu_bp
from .blueprints.ops.db_api import bp as db_api_bp
from .blueprints.ops.chat import bp as chat_bp
from .blueprints.ops.export import bp as export_bp
from .blueprints.code.query import bp as code_bp

app = Flask(__name__)

# Register the existing api blueprint
app.register_blueprint(api_bp)

# Register all new blueprints (no url_prefix — routes are absolute as in the original)
app.register_blueprint(health_bp)
app.register_blueprint(fsm_bp)
app.register_blueprint(runner_bp)
app.register_blueprint(telemetry_bp)
app.register_blueprint(skills_bp)
app.register_blueprint(flow_defs_bp)
app.register_blueprint(catalog_bp)
app.register_blueprint(registry_bp)
app.register_blueprint(stage_configs_bp)
app.register_blueprint(menu_bp)
app.register_blueprint(chat_bp)
app.register_blueprint(streams_bp)
app.register_blueprint(db_api_bp)
app.register_blueprint(export_bp)
app.register_blueprint(code_bp)
for _comms_bp in comms_blueprints:
    app.register_blueprint(_comms_bp)
for _control_bp in control_blueprints:
    app.register_blueprint(_control_bp)
for _hq_bp in hq_blueprints:
    app.register_blueprint(_hq_bp)
for _chief_bp in chief_blueprints:
    app.register_blueprint(_chief_bp)

# Register request/response hooks
app.before_request(_log_request)
app.before_request(run_token_guard)
# A consult run posts no answer of its own: Sky Tower posts it from the completion summary.
app.before_request(consult_guard)
app.before_request(chief_gate)
app.after_request(_log_response)
# A chief start the route refused with a 4xx gives its run slot back (after_request hooks run in
# reverse order of registration, so this one sees the response before `_log_response` does).
app.after_request(refund_run_slot)
# A chief start answered 2xx with a run id is recorded for the notices. Registered after the
# refund, so it runs before it and still sees the slot mark the refund pops.
app.after_request(record_chief_run)
# A role question a run posted is routed to a consult. Registered last, so it runs first; it
# reads only the response and the request body and never changes either.
app.after_request(trigger_consult)


def main() -> None:
    """Start the HTTP server."""
    from pathlib import Path
    from ..upgrade import migrate_home

    migrate_home(Path.home())  # Logging creates the new home, so import first.
    _setup_logging()

    from sky_tower_orchestrator.config import Settings
    from sky_tower_orchestrator.feature_flags import flags
    import sky_tower_orchestrator.http_server as _self
    import logging

    settings = Settings.from_env()
    port = settings.port
    host = settings.host

    # Update the middleware module globals (where the values actually live)
    from sky_tower_orchestrator.http_server import middleware as _middleware

    _middleware._RATE_LIMIT_MAX = settings.rate_limit_max
    _middleware._RATE_LIMIT_WINDOW = settings.rate_limit_window
    _middleware.configure(
        cors_origin=settings.cors_origin, api_secret=settings.api_secret
    )
    # Also keep the package-level names in sync for backward compat
    _self._RATE_LIMIT_MAX = settings.rate_limit_max
    _self._RATE_LIMIT_WINDOW = settings.rate_limit_window

    logger = logging.getLogger("tower.http")
    logger.info("Starting tower-fsm HTTP server on %s:%s", host, port)
    logger.info("  POST %s:%s/next_action", host, port)
    logger.info("  POST %s:%s/complete_stage", host, port)
    logger.info("  GET  %s:%s/health", host, port)
    logger.info("  GET  %s:%s/events/stream?topic=TOPIC&project_root=PATH", host, port)

    # Instantiate pipeline-level subscribers (EventBus side-effects on import).
    import sky_tower_orchestrator.metrics  # noqa: F401
    import sky_tower_orchestrator.webhook  # noqa: F401

    project_root = settings.project_root
    _watcher_stop = threading.Event()
    if project_root and flags.feedback_watcher:
        threading.Thread(
            target=_feedback_watcher, args=(project_root, _watcher_stop), daemon=True
        ).start()

    # Warm the embedding model in the background so the first POST /comms/post
    # doesn't block on the ~1-2s model load.
    from sky_tower_orchestrator.runner.embeddings import warm as _warm_embeddings

    threading.Thread(target=_warm_embeddings, daemon=True).start()

    # Eagerly open the DB on the MAIN thread NOW, before serving requests. The first
    # get_db() runs the one-time sqlite-vec probe; when that happens lazily inside a
    # Flask worker thread (threaded=True), the extension load intermittently fails and
    # latches _VEC_AVAILABLE=False for the whole process — silently disabling every
    # embedding write and all semantic search (they fall back to recency). Probing here
    # on the main thread at startup makes it deterministic. Best-effort: never blocks boot.
    try:
        from sky_tower_orchestrator.db.connection import get_db, retrieval_status

        get_db()
        logger.info("retrieval status: %s", retrieval_status())
    except Exception:
        logger.debug("startup DB/vec warm failed", exc_info=True)

    # A chief open when the last process died has no watcher left: close its session and
    # revoke its token before any request is served. A cleanup failure must not stop boot.
    # Not when something already answers on this host and port: that is a server that is
    # running, whose chief this one would close before dying with "address already in use".
    try:
        from sky_tower_orchestrator.supervisor.chief_session import (
            chief_startup_cleanup,
            something_answers,
        )

        if something_answers(host, port):
            logger.warning(
                "something already answers on %s:%s: the chief sessions are left open",
                host,
                port,
            )
        else:
            # No consult run survives a restart: a route left queued or running goes to the
            # person. Its own try, so it and the chief cleanup cannot skip each other.
            try:
                from sky_tower_orchestrator.db.connection import get_db
                from sky_tower_orchestrator.db.queries.consult_routes import (
                    end_stale_routes,
                )

                handed = end_stale_routes(get_db())
                if handed:
                    logger.info(
                        "handed %d routed question(s) left open to the person: %s",
                        len(handed),
                        handed,
                    )
            except Exception:
                logger.warning("consult startup cleanup failed", exc_info=True)
            # No goal run survives a restart either: remove the lanes it left.
            try:
                from sky_tower_orchestrator.supervisor.lane_cleanup import sweep_lanes

                sweep_lanes()
            except Exception:
                logger.warning("lane startup cleanup failed", exc_info=True)
            stale = chief_startup_cleanup()
            if stale:
                logger.info(
                    "closed %d chief session(s) left open: %s", len(stale), stale
                )
    except Exception:
        logger.warning("chief startup cleanup failed", exc_info=True)

    # Run Flask in non-debug mode, with warnings suppressed
    app.run(host=host, port=port, debug=False, use_reloader=False, threaded=True)
