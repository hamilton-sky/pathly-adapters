"""Public API: start/pause/resume/abort/supply_decision/supply_agent_answer/reroute."""

from __future__ import annotations

import secrets
import threading
from typing import Callable, Optional

from . import base_smoke, goal_claims, lane_registry
from .state import RunnerState, logger
from .registry import (
    _lock,
    _record_run_history,
    _registry,
    _set_status,
    _write_mirror,
)


def start_run(
    topic: str,
    flow: str,
    project_root: str,
    model: str = "claude-sonnet-4-6",
    timeout: int = 600,
    max_iterations: int = 10,
    max_cost_usd: float = 1.0,
    autonomy: Optional[dict] = None,
    broadcast_fn: Optional[Callable] = None,
    interactive: bool = True,
    goal_id: str = "",
    on_done: Optional[Callable] = None,
    stage_overrides: Optional[dict] = None,
    event_broadcast_fn: Optional[Callable] = None,
    smoke_base: bool = True,
    board: str = "",
) -> RunnerState:
    """Start a new supervised run for *topic*.  Raises ValueError if already active.

    goal_id: when set, this run is a goal decompose/executor — the terminal planner
        stage is told to seed THIS goal's DAG (see orchestrator._decompose_directive).
    on_done: called as ``on_done(run_id, result)`` exactly once when the run reaches a
        terminal status (done/error/aborted). ``result`` carries ``status`` and, on
        failure, ``error`` — so a caller (e.g. the decompose lifecycle poster) can clear
        a "running" UI indicator that would otherwise hang forever when _loop errors out.
    stage_overrides: transient, per-run {state: prompt} map from the flow gate preview
        (already validated by the caller). Lives only on the returned RunnerState — never
        persisted. See fsm_compose.build_prompt(stage_override=...).
    event_broadcast_fn: the COMMS broadcaster, ``fn(scope, payload)``. A fan-out state emits
        per-task task_claimed/task_done COMMS_UPDATEs through it, which is how the board and
        Studio's toasts see progress inside one stage. Best-effort: without one those events
        are simply not sent.
    smoke_base: run ``base_smoke.check_base`` before the first spawn. A red base parks the
        run (``error_kind="base_red"``) with nothing spawned. ``resume_parked_run`` turns it
        off unless the run was parked for exactly that.
    board: the board the run is on (``goal_executor`` passes the goal's for a ``goal-loop`` run
        only). It sets ``scope_tier`` (``runner.telemetry.scope_tier_for``), which the run's
        spawn tokens are minted with, so a ``goal-loop`` task's token names the board its prompt
        posts on. Default ``feature``: a team stage's prompt derives its ``<board>`` from the
        storage folder (``fsm_compose.build_prompt``), so its token stays ``feature`` to match.
        ``resume_parked_run`` carries the parked run's ``scope_tier``.
    """
    import uuid as _uuid

    from ..runner.telemetry import scope_tier_for

    with _lock:
        existing = _registry.get(topic)
        if existing and existing.status in {"running", "paused", "awaiting_decision"}:
            raise ValueError(
                f"Run for topic {topic!r} is already active (status={existing.status})"
            )

        state = RunnerState(
            topic=topic,
            flow=flow,
            project_root=project_root,
            model=model,
            timeout=timeout,
            max_iterations=max_iterations,
            max_cost_usd=max_cost_usd,
            autonomy=autonomy or {},
            run_id=str(_uuid.uuid4()),
            _broadcast_fn=broadcast_fn,
            interactive=interactive,
            goal_id=goal_id,
            stage_overrides=stage_overrides or {},
            _comms_broadcast_fn=event_broadcast_fn,
            scope_tier=scope_tier_for(board),
        )
        state.trace_id = secrets.token_hex(16)
        _registry[topic] = state
        state.status = "running"
        _write_mirror(state)

    # Early run_history parent row so this FSM flow is visible in GET /runs WHILE it runs —
    # not only after it finishes. The team executor + consultation/feature/project decomposes
    # call start_run directly (bypassing POST /runner/start, which writes its own early row),
    # so without this they were invisible in the Pipeline until completion (adapter=flow name
    # → classified as a flow, per _record_run_history). Outside the registry lock (own DB lock).
    _record_run_history(state, "running")

    if broadcast_fn:
        try:
            broadcast_fn(
                topic,
                {
                    "type": "RUN_STARTED",
                    "topic": topic,
                    "run_id": state.run_id,
                },
            )
        except Exception as exc:
            logger.warning("broadcast_fn error: %s", exc)

    from .orchestrator import _loop

    def _run_and_finalize() -> None:
        # The loop owns all status transitions; we only OBSERVE the terminal status and
        # fire on_done once, so a decompose/goal run always reports completion even when
        # _loop returns via an error path (otherwise the board's timer never stops).
        try:
            if smoke_base and not base_smoke.check_base(state, broadcast_fn):
                return
            _loop(state, broadcast_fn)
        finally:
            # A spawn refused because the run was aborted (abort_gate) is no spawn failure.
            if state._abort_flag and state.error_kind == "spawn_failed":
                state.error_kind = None
                _set_status(state, "aborted", broadcast_fn)
            lane_registry.workers.pop(state.run_id, None)
            if on_done is not None:
                result: dict[str, object] = {"status": state.status}
                # "parked" (headless human checkpoint) carries `error` too: every existing
                # on_done consumer branches on `res.get("error")` to avoid reporting a
                # non-clean stop as success (see goals.py's `_on_done`) — without this a
                # parked run fell through to their "finished" branch, hiding that a human
                # checkpoint is waiting. `status` still reads "parked", not "error"/"aborted",
                # for any caller that wants to distinguish resumable-parked from dead.
                if state.status in {"error", "aborted", "parked"}:
                    result["error"] = state.error_kind or state.status
                    result["announced"] = state.stop_announced
                try:
                    on_done(state.run_id, result)
                except Exception:
                    logger.warning("on_done callback error", exc_info=True)

    t = threading.Thread(
        target=_run_and_finalize,
        daemon=True,
        name=f"supervisor-{topic}",
    )
    t.start()
    return state


def pause_run(topic: str) -> None:
    with _lock:
        state = _registry.get(topic)
        if state is None:
            raise KeyError(topic)
        state._pause_flag = True


def resume_run(topic: str) -> None:
    with _lock:
        state = _registry.get(topic)
        if state is None:
            raise KeyError(topic)
        state._pause_flag = False


def resume_parked_run(
    topic: str,
    broadcast_fn: Optional[Callable] = None,
    on_done: Optional[Callable] = None,
) -> RunnerState:
    """Re-enter the supervisor loop for a run parked on a human checkpoint.

    A parked run's THREAD has already exited (orchestrator_stage._park set status and
    returned None) — unlike a paused run, there is nothing sleeping to wake, so resuming
    means a fresh `start_run` under the SAME flow/topic. That is safe and sufficient
    because the FSM's own state (the `fsm_state` table) was never touched by parking: it
    is still sitting at whatever state the checkpoint left it in, and `/next_action`
    re-evaluates the checkpoint's feedback file from its CURRENT content on this call —
    so a human's edit to that file takes effect immediately, with no separate "replay"
    step needed.

    Cost/iteration counters restart at zero under the SAME caps (a fresh run_id, like
    every other start_run call) rather than carrying over the parked run's partial spend.

    A resumed goal run that ends ``error`` or ``aborted`` removes its goal's lanes
    (``goal_claims.lanes_on_done``), before ``on_done``.

    The base smoke runs again only after a ``base_red`` park: a run parked on a human
    checkpoint mid-build has red work in progress that is its own, and must not be re-parked
    by it.
    """
    with _lock:
        prior = _registry.get(topic)
        if prior is None:
            raise KeyError(topic)
        if prior.status != "parked":
            raise ValueError(
                f"Run for topic {topic!r} is not parked (status={prior.status})"
            )
        flow, project_root, model, timeout = (
            prior.flow,
            prior.project_root,
            prior.model,
            prior.timeout,
        )
        max_iterations, max_cost_usd = prior.max_iterations, prior.max_cost_usd
        smoke_base = prior.error_kind == "base_red"
        autonomy, interactive, goal_id = (
            dict(prior.autonomy),
            prior.interactive,
            prior.goal_id,
        )
        # The tier is the board (scope_tier_for maps it back), so the resumed run's spawn
        # tokens name the board the parked run's did.
        board = prior.scope_tier

    return start_run(
        topic,
        flow,
        project_root,
        model=model,
        timeout=timeout,
        max_iterations=max_iterations,
        max_cost_usd=max_cost_usd,
        autonomy=autonomy,
        broadcast_fn=broadcast_fn,
        interactive=interactive,
        goal_id=goal_id,
        on_done=goal_claims.lanes_on_done(goal_id, project_root, on_done),
        smoke_base=smoke_base,
        board=board,
    )


def abort_run(topic: str, *, announced: bool = False) -> None:
    """Hard-kill the in-flight subprocess (if any) and set status=aborted.

    announced: set True when the caller has already posted a user-facing "stopped"
        message (the ■ Stop route does). The run's on_done reads this and stays quiet
        so the stop isn't announced twice. A killed runner tab leaves it False, so
        on_done becomes the sole announcer that clears the board's timer pill.
    """
    with _lock:
        state = _registry.get(topic)
        if state is None:
            raise KeyError(topic)
        state._abort_flag = True
        # Monotonic: once the ■ Stop route announces a stop, a follow-up abort (e.g. the
        # TERMINAL_SIGNAL → frontend kill → user_initiated terminal/result cascade) must
        # not reset it back to un-announced, or on_done would announce the same stop twice.
        state.stop_announced = announced or state.stop_announced
        proc = state._proc
        active_tab_id = state.active_tab_id
        run_id = state.run_id
        broadcast_fn = state._broadcast_fn

    if proc is not None:
        try:
            proc.kill()
        except Exception:
            pass

    if active_tab_id and broadcast_fn:
        try:
            broadcast_fn(
                topic,
                {
                    "type": "TERMINAL_SIGNAL",
                    "topic": topic,
                    "signal": "term",
                    "tab_id": active_tab_id,
                    "run_id": run_id,
                },
            )
        except Exception as exc:
            logger.warning("broadcast_fn error: %s", exc)


def supply_decision(topic: str, decision: str) -> None:
    """Supply a decision for an awaiting_decision run."""
    with _lock:
        state = _registry.get(topic)
        if state is None:
            raise KeyError(topic)
        if state.status != "awaiting_decision":
            raise ValueError(
                f"Topic {topic!r} is not awaiting a decision (status={state.status})"
            )
        state._decision = decision
        state._decision_event.set()


def supply_agent_answer(topic: str, answer: str) -> None:
    """Supply a user answer for a stage that asked a question (denied AskUserQuestion)."""
    with _lock:
        state = _registry.get(topic)
        if state is None:
            raise KeyError(topic)
        if not state._awaiting_agent_answer:
            raise ValueError(f"Topic {topic!r} is not awaiting an agent answer")
        state._agent_question_answer = answer
        state._agent_question_event.set()


def reroute_run(topic: str, adapter: str) -> None:
    """Override the adapter for the next stage only."""
    with _lock:
        state = _registry.get(topic)
        if state is None:
            raise KeyError(topic)
        state._reroute_adapter = adapter
