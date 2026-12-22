"""Stage resolution: the complete_stage feedback loop for a single agent stage."""

from __future__ import annotations

import time
from typing import Callable, Optional

from . import lane_registry, run_budget
from .human_escalation import post_human_escalation
from .registry import _lock, _set_status
from .state import MAX_FEEDBACK_ROUNDS, RunnerState, logger
from .task_wait_outcome import WAITING_FOR_ANSWER, take_run_waits


def _checkpoint_text(topic: str, file_name: str, res: dict) -> str:
    """The board text of a headless human checkpoint: the file to resolve, how to resume, and
    the question the FSM already put in the result (so no feedback-file read is needed).
    """
    content = res.get("instructions") or res.get("message") or ""
    body = (
        f"Human checkpoint required — {file_name}\n\n"
        f"Resolve it (edit the named feedback file with your answer), then resume this "
        f'run: `POST /runner/resume-parked {{"topic": {topic!r}}}`.'
    )
    if content:
        body += f"\n\n{content}"
    return body


def _record_waiting_outcome(state: RunnerState) -> None:
    """``RUN_OUTCOME`` failed / ``waiting_for_answer`` for a run that ends on parked loop tasks,
    in the storage ``run_history`` keys the run by, so ``GET /runs/<id>`` reads it."""
    try:
        from pathlib import Path

        from sky_tower_orchestrator.fsm_ops import _resolve_storage_path

        from .run_task_outcome import _record_run_outcome

        storage = (
            Path(state.storage_path)
            if state.storage_path
            else _resolve_storage_path(None, state.project_root, state.topic)
        )
        _record_run_outcome(storage, state.run_id, WAITING_FOR_ANSWER)
    except Exception:
        logger.warning(
            "RUN_OUTCOME of waiting run %s failed", state.run_id, exc_info=True
        )


def _resolve_stage_supervised(
    state: RunnerState,
    flow: str,
    topic: str,
    project_root: str,
    model: str,
    broadcast_fn: Optional[Callable],
    fhc,
) -> Optional[dict]:
    """Run the complete_stage feedback loop without blocking input().

    Returns a result dict (done/next_state/blocked), or None if the loop
    was aborted or errored during this phase.
    """
    import sky_tower_orchestrator.supervisor as _sup

    run_budget.refresh(state)
    _run_stage_via_terminal = _sup._run_stage_via_terminal

    resolved: list[str] = []
    feedback_rounds = 0

    def _broadcast(payload: dict) -> None:
        if broadcast_fn:
            try:
                broadcast_fn(topic, payload)
            except Exception as exc:
                logger.warning("broadcast_fn error: %s", exc)

    def _fail(reason: str, message: str) -> None:
        """Terminate the stage in error with a SPECIFIC reason (not the catch-all "subprocess").

        `reason` becomes ``state.error_kind`` → the board's "goal run failed — <reason>" text:
        fsm_unreachable / human_checkpoint / feedback_exhausted / spawn_failed.
        """
        with _lock:
            state.error_kind = reason
            _set_status(state, "error", broadcast_fn)
        _broadcast(
            {"type": "RUNNER_ERROR", "topic": topic, "message": message, "kind": reason}
        )

    def _park(reason: str, message: str) -> None:
        """Stop the loop on a headless human checkpoint WITHOUT reporting it as a failure.

        The FSM's own state is untouched by parking — it is still sitting exactly where the
        checkpoint left it, waiting on whatever feedback file `target_agent == "human"` named.
        Status "parked" (not "error") is what makes this resumable: `start_run` only refuses a
        topic whose status is running/paused/awaiting_decision, so a fresh
        `api.resume_parked_run` call re-enters `/next_action` and picks the SAME state back up
        — once a human has resolved the checkpoint, that call routes forward normally.
        """
        with _lock:
            state.error_kind = reason
            _set_status(state, "parked", broadcast_fn)
        _broadcast(
            {
                "type": "RUNNER_PARKED",
                "topic": topic,
                "message": message,
                "kind": reason,
            }
        )

    while True:
        # Abort check before each FSM call
        with _lock:
            if state._abort_flag:
                _set_status(state, "aborted", broadcast_fn)
                lane_registry.take_park(state.run_id)  # the run ends: drop a lane park
                return None

        # Taken before any other way out, so a park never outlives the run.
        lane_park = lane_registry.take_park(state.run_id)
        # A fan-out drain that parked loop tasks on their questions ends the run here: the join
        # would send INCOMPLETE_TASKS to a builder over a task that waits for a person.
        waiting = take_run_waits(state)
        if waiting:
            _record_waiting_outcome(state)
            _fail(
                WAITING_FOR_ANSWER,
                f"{len(waiting)} task(s) wait for an answer to a question: {waiting}",
            )
            return None

        # A worktree task that failed its merge twice (lane_merge), or a goal whose integration
        # branch did not apply to the project tree (lane_landing) or a failed lanes.setup
        # (lane_setup) parked the drain: park the run with the record's kind.
        if lane_park:
            from . import lane_land, lane_merge, lane_setup

            kind = str(lane_park.get("kind") or "lane_merge")
            texts = {lane_land.KIND: lane_land, lane_setup.KIND: lane_setup}.get(
                kind, lane_merge
            )
            post_human_escalation(state, texts.park_text(state, lane_park))
            _park(kind, str(lane_park.get("reason") or "")[:500])
            return None

        try:
            result = fhc.complete_stage(
                {
                    "flow": flow,
                    "topic": topic,
                    "project_root": project_root,
                    "resolved_files": resolved or None,
                    "board": "feature",
                    "scope": topic,
                    "goal_id": state.goal_id or None,
                }
            )
        except RuntimeError as exc:
            _fail("fsm_unreachable", str(exc))
            return None

        resolved = []

        if result.get("done") or result.get("next_state"):
            return result

        # ── Decision point ────────────────────────────────────────────────────
        if result.get("decide"):
            menu = {
                "question": result.get("question", ""),
                "options": result.get("options", {}),
                "default": result.get("default", ""),
            }
            with _lock:
                state.pending_menu = menu
                _set_status(state, "awaiting_decision", broadcast_fn)
                state._decision = None
                state._decision_event.clear()

            _broadcast({"type": "DECISION_MENU", "topic": topic, "menu": menu})

            # Wait for a decision to be supplied
            while True:
                with _lock:
                    if state._abort_flag:
                        _set_status(state, "aborted", broadcast_fn)
                        return None
                    decision = state._decision
                if decision is not None:
                    break
                time.sleep(0.05)

            with _lock:
                state.pending_menu = None
                state._decision = None
                _set_status(state, "running", broadcast_fn)

            # Feed decision to FSM
            try:
                decision_result = fhc.complete_stage(
                    {
                        "flow": flow,
                        "topic": topic,
                        "project_root": project_root,
                        "decision": decision,
                        "board": "feature",
                        "scope": topic,
                        "goal_id": state.goal_id or None,
                    }
                )
            except RuntimeError as exc:
                _fail("fsm_unreachable", str(exc))
                return None

            return decision_result

        # ── Blocked / feedback ────────────────────────────────────────────────
        if result.get("blocked"):
            target = result.get("target_agent", "")
            file_ = result.get("file", "")

            if target == "human":
                post_human_escalation(state, _checkpoint_text(topic, file_, result))
                _park("human_checkpoint", f"Human checkpoint required: {file_}")
                return None

            feedback_rounds += 1
            if feedback_rounds > MAX_FEEDBACK_ROUNDS:
                _fail(
                    "feedback_exhausted",
                    f"Feedback loop exceeded {MAX_FEEDBACK_ROUNDS} rounds on {file_}",
                )
                return None

            fb_instructions = result.get(
                "instructions", f"Resolve feedback in feedback/{file_}"
            )

            with _lock:
                if state._abort_flag:
                    _set_status(state, "aborted", broadcast_fn)
                    return None
                autonomy_for_adapter = state.autonomy.get(state.current_adapter, True)

            fb_run_id = f"{topic}-fb{feedback_rounds}-{int(time.time() * 1000)}"
            # spawn-policy: the feedback-resolving agent (target_agent) honors the configured model
            # too — fail-safe, same rule as the main stage spawn.
            from sky_tower_orchestrator.supervisor.spawn_policy import effective_model

            fb_adapter = state.current_adapter or "claude"
            fb_model = effective_model(target, fb_adapter, model)
            # build-proof: record what the feedback agent changed, as ITS role (target), not
            # the state's — a planner routed a file inside BUILDING may edit the plan.
            from sky_tower_orchestrator.supervisor import fan_out, spawn_window

            try:
                spawn_window.observe(
                    state,
                    fan_out.load_flow_config(flow, project_root),
                    target,
                    fb_run_id,
                    lambda: _run_stage_via_terminal(
                        state,
                        fb_instructions,
                        fb_adapter,
                        fb_model,
                        fb_run_id,
                        broadcast_fn,
                        session=None,
                        autonomy=autonomy_for_adapter,
                    ),
                )
            except RuntimeError as exc:
                _fail("spawn_failed", str(exc))
                return None

            resolved = [file_]
            continue

        return result
