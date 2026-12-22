"""supervisor/lane_groups.py — lanes derived on the server from the tasks' declared files.

`derive(ready, running)` puts two tasks in one group when their `files` overlap (no `files`
is the wildcard) or they carry the same client `lane`; a group holding a running task is named by
that task's lane, any other group by its smallest task id. The drain test runs the real
`scheduler_loop` through `fan_out.run_stage` with `isolation: lane`.
"""

from __future__ import annotations

import json
import threading
import time

import pytest

from sky_tower_orchestrator.supervisor import fan_out, lane_groups


@pytest.fixture(autouse=True)
def _no_async_embed(monkeypatch):
    import sky_tower_orchestrator.runner.embeddings as _emb_mod

    monkeypatch.setattr(_emb_mod, "embed_async", lambda *a, **k: None)
    # No model download in a test: a prompt's semantic context degrades as with no model.
    monkeypatch.setattr(_emb_mod, "embed", lambda *a, **k: None)


def _t(task_id: str, files=None, lane=None, as_json: bool = False) -> dict:
    row = {"id": task_id, "lane": lane}
    if files is not None:
        row["files"] = json.dumps(files) if as_json else files
    return row


# ── derive ───────────────────────────────────────────────────────────────────


def test_disjoint_tasks_get_their_own_lanes():
    lanes = lane_groups.derive(
        [_t("a", ["src/api.py"]), _t("b", ["web/app.tsx"]), _t("c", ["README.md"])], []
    )
    assert lanes["a"] == "a" and lanes["b"] == "b" and lanes["c"] == "c"


def test_overlapping_tasks_share_one_lane_named_by_the_smallest_id():
    lanes = lane_groups.derive(
        [
            _t("t2", ["src/shared.py"], lane="frontend"),
            _t("t1", ["src/shared.py"], lane="backend"),
            _t("t3", ["web/app.tsx"]),
        ],
        [],
    )
    assert lanes["t1"] == lanes["t2"] == "t1"
    assert lanes["t3"] == "t3"


def test_a_directory_contains_its_files():
    lanes = lane_groups.derive(
        [_t("a", ["src/api"]), _t("b", ["src/api/routes.py"])], []
    )
    assert lanes["a"] == lanes["b"]


def test_files_stored_as_json_text_are_read():
    lanes = lane_groups.derive(
        [_t("a", ["src/x.py"], as_json=True), _t("b", ["src/x.py"], as_json=True)], []
    )
    assert lanes["a"] == lanes["b"] == "a"


def test_an_undeclared_task_overlaps_every_task():
    lanes = lane_groups.derive(
        [_t("a", ["src/api.py"]), _t("b", ["web/app.tsx"]), _t("c")], []
    )
    assert lanes["a"] == lanes["b"] == lanes["c"] == "a"


def test_an_empty_files_list_is_undeclared():
    lanes = lane_groups.derive([_t("a", ["src/api.py"]), _t("b", [])], [])
    assert lanes["a"] == lanes["b"]


def test_the_same_client_lane_joins_disjoint_tasks():
    lanes = lane_groups.derive(
        [_t("a", ["src/api.py"], lane="seq"), _t("b", ["web/app.tsx"], lane="seq")], []
    )
    assert lanes["a"] == lanes["b"] == "a"


def test_a_client_lane_no_longer_splits_overlapping_tasks():
    lanes = lane_groups.derive(
        [_t("a", ["src/x.py"], lane="one"), _t("b", ["src/x.py"], lane="two")], []
    )
    assert lanes["a"] == lanes["b"]


def test_a_running_tasks_lane_names_its_group():
    running = [_t("r", ["src/x.py"], lane="backend")]
    lanes = lane_groups.derive([_t("a", ["src/x.py"]), _t("b", ["web/y.ts"])], running)
    assert lanes["a"] == "backend"
    assert lanes["b"] == "b"


def test_a_running_task_without_a_client_lane_names_its_group_by_its_id():
    lanes = lane_groups.derive([_t("a", ["src/x.py"])], [_t("zz", ["src/x.py"])])
    assert lanes["a"] == "zz"


def test_the_scheduler_lane_of_a_running_task_wins_over_its_client_lane():
    running = [{**_t("r", ["src/x.py"], lane="client"), "run_lane": "r0"}]
    lanes = lane_groups.derive([_t("a", ["src/x.py"])], running)
    assert lanes["a"] == "r0"


def test_a_task_overlapping_two_running_lanes_waits_for_both():
    running = [_t("r1", ["src/a.py"], lane="L1"), _t("r2", ["src/b.py"], lane="L2")]
    ready = [_t("x", ["src/a.py", "src/b.py"])]
    first = lane_groups.derive(ready, running)["x"]
    assert first in ("L1", "L2")
    # When the lane it was named after finishes, it is named after the other one.
    other = [r for r in running if (r["lane"]) != first]
    assert lane_groups.derive(ready, other)["x"] == other[0]["lane"]
    assert lane_groups.derive(ready, [])["x"] == "x"


def test_lane_isolation_runs_a_task_without_files_alone_and_keeps_the_rest_apart():
    """A no-files task does not join the declared tasks into one group (ticket 17 bug 2)."""
    a, b, none = _t("a", ["src/api.py"]), _t("b", ["web/app.tsx"]), _t("n")
    lanes = lane_groups.derive_exclusive([a, b, none], [])
    assert lanes["a"] != lanes["b"]
    assert lanes["n"] in (
        lanes["a"],
        lanes["b"],
    )  # it waits; it starts no lane of its own

    first = lane_groups.derive_exclusive([none, a, b], [])
    assert (
        first["n"] == first["a"] == first["b"]
    )  # first and nothing runs: only it starts

    beside = lane_groups.derive_exclusive([a, b], [dict(none, lane="n")])
    assert beside["a"] == beside["b"] == beside["n"]  # while it runs, everything waits


def test_lane_isolation_counts_running_lanes_in_its_concurrency():
    """A new ready lane is granted a worker beside two running lanes (ticket 17 bug 3)."""
    from sky_tower_orchestrator.supervisor.lane_partition import AuditedLaneIsolation

    iso = AuditedLaneIsolation("feature", "featX", max_workers=4)
    running = [_t("p", ["src/p.py"], lane="p"), _t("q", ["src/q.py"], lane="q")]
    lanes = iso.assign_lanes([_t("r", ["src/r.py"])], running)
    assert iso.max_concurrency({lanes["r"]}) == 3


def test_empty_input_gives_no_lanes():
    assert lane_groups.derive([], []) == {}


# ── a real drain through fan_out.run_stage ───────────────────────────────────


class _FakeState:
    project_root = "/repo"
    db_path = ""
    fsm_port = 8765
    current_adapter = "claude"
    model = "claude-sonnet-4-6"
    goal_id = ""
    _abort_flag = False

    def __init__(self, topic: str) -> None:
        self.topic = topic


def _make_task(conn, scope: str, text: str, lane: str, files) -> str:
    from sky_tower_orchestrator.db.queries.comms import post_message

    mid = post_message(
        conn,
        board="feature",
        scope=scope,
        from_agent="builder",
        type="task",
        text=text,
        lane=lane,
        files=files,
    )
    conn.execute("UPDATE comms_messages SET task_status='pending' WHERE id=?", (mid,))
    conn.commit()
    return mid


def _recording_spawn(records: dict, sleep_s: float):
    lock = threading.Lock()

    def _spawn(state, instructions, adapter, model, run_id, broadcast_fn, **kwargs):
        task_id = run_id[len("sched-") :].split("#", 1)[0]
        with lock:
            records[task_id] = {"start": time.monotonic(), "end": None}
        time.sleep(sleep_s)
        with lock:
            records[task_id]["end"] = time.monotonic()
        return {"ok": True, "cost_usd": 0.0}

    return _spawn


def _peak(records: dict) -> int:
    events = []
    for r in records.values():
        events.append((r["start"], 1))
        events.append((r["end"], -1))
    events.sort()
    peak = running = 0
    for _, delta in events:
        running += delta
        peak = max(peak, running)
    return peak


def _overlap(r1: dict, r2: dict) -> bool:
    return r1["start"] < r2["end"] and r2["start"] < r1["end"]


def test_a_lane_drain_runs_disjoint_tasks_beside_one_of_an_overlapping_pair(
    monkeypatch,
):
    from sky_tower_orchestrator.db.connection import get_db

    conn = get_db()
    scope = "lane-groups-drain"
    backend = _make_task(conn, scope, "backend", "backend", ["src/api.py"])
    frontend = _make_task(conn, scope, "frontend", "frontend", ["web/app.tsx"])
    first = _make_task(conn, scope, "pair one", "one", ["src/shared.py"])
    second = _make_task(conn, scope, "pair two", "two", ["src/shared.py"])

    records: dict = {}
    monkeypatch.setattr(
        "sky_tower_orchestrator.supervisor._run_stage_via_terminal",
        _recording_spawn(records, sleep_s=0.3),
    )
    fan_out.run_stage(
        _FakeState(scope),
        {
            "states": ["PLANNING", "BUILDING", "DONE"],
            "parallel_states": {"BUILDING": {"isolation": "lane"}},
        },
        "BUILDING",
        "x",
        "claude",
        "m",
        "run-lanes",
        None,
    )

    assert set(records) == {backend, frontend, first, second}
    assert not _overlap(records[first], records[second]), "the pair ran together"
    assert _peak(records) == 3
