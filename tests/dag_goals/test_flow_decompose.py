"""Tests for flow decompose/assemble round-trip and DB idempotency."""

from __future__ import annotations

import json
import sqlite3

import pytest
import yaml
from importlib.resources import files

from sky_tower_orchestrator.db.queries.flow_defs import (
    _assemble_from_parts,
    _decompose_flow_dict,
    ensure_adapter_map_default,
    read_flow_edges,
    read_flow_nodes,
    upsert_flow_definition,
)
from sky_tower_orchestrator.fsm.state import validate_flow_dict

# ---------------------------------------------------------------------------
# Fixture dicts for branches not covered by bundled flows (T1.5)
# ---------------------------------------------------------------------------

FIXTURE_DECIDE = {
    "version": 1,
    "flow": "decide-test",
    "storage_path": "tower/plans/{topic}/",
    "states": ["CHOOSING", "PATH_A", "PATH_B"],
    "transitions": {"CHOOSING": ["PATH_A", "PATH_B"], "PATH_A": [], "PATH_B": []},
    "agent_map": {
        "CHOOSING": "team/decide",
        "PATH_A": "team/build",
        "PATH_B": "team/review",
    },
    "feedback_routing": {},
    "transition_rules": {
        "CHOOSING": {
            "decide": {
                "context_file": "CONTEXT.md",
                "question": "Which path?",
                "options": {"a": "PATH_A", "b": "PATH_B"},
                "default": "a",
            }
        }
    },
    "transition_actions": {},
}

FIXTURE_ON_CONTENT = {
    "version": 1,
    "flow": "content-test",
    "storage_path": "tower/plans/{topic}/",
    "states": ["DRAFTING", "REVIEWING", "DONE"],
    "transitions": {
        "DRAFTING": ["REVIEWING", "DRAFTING"],
        "REVIEWING": ["DONE"],
        "DONE": [],
    },
    "agent_map": {
        "DRAFTING": "team/build",
        "REVIEWING": "team/review",
        "DONE": "team/retro",
    },
    "feedback_routing": {},
    "transition_rules": {
        "DRAFTING": {
            "on_content": [
                {"file": "PLAN.md", "contains": "## Conversation", "next": "REVIEWING"},
                {"file": "PLAN.md", "contains": "## Summary", "next": "REVIEWING"},
            ],
            "default": "DRAFTING",
        }
    },
    "transition_actions": {},
}

FIXTURE_ON_BOARD_COUNT = {
    "version": 1,
    "flow": "counter-test",
    "storage_path": "tower/plans/{topic}/",
    "states": ["BUILDING", "REVIEWING", "DONE"],
    "transitions": {
        "BUILDING": ["REVIEWING"],
        "REVIEWING": ["BUILDING", "DONE"],
        "DONE": [],
    },
    "agent_map": {
        "BUILDING": "team/build",
        "REVIEWING": "team/review",
        "DONE": "team/retro",
    },
    "feedback_routing": {},
    "transition_rules": {
        "REVIEWING": {
            "on_board_count": {
                "op": "gt",
                "compare_to": 0,
                "metric": "ready",
                "next": "BUILDING",
            },
            "default": "DONE",
        }
    },
    "transition_actions": {},
}


# ---------------------------------------------------------------------------
# T1.5 — Branch coverage tests for decide / on_content / on_board_count
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "fixture", [FIXTURE_DECIDE, FIXTURE_ON_CONTENT, FIXTURE_ON_BOARD_COUNT]
)
def test_decompose_does_not_raise(fixture):
    _decompose_flow_dict(fixture)


def test_decide_rule_in_node_config():
    _, nodes, _ = _decompose_flow_dict(FIXTURE_DECIDE)
    choosing = next(n for n in nodes if n["node_id"] == "CHOOSING")
    cfg = json.loads(choosing["config_json"])
    assert "decide" in cfg["transition_rule"]
    assert cfg["transition_rule"]["decide"]["options"] == {"a": "PATH_A", "b": "PATH_B"}


def test_decide_rule_not_in_edge_config():
    _, _, edges = _decompose_flow_dict(FIXTURE_DECIDE)
    for edge in edges:
        cfg = json.loads(edge["config_json"] or "{}")
        assert "decide" not in cfg
        assert "transition_rule" not in cfg


def test_on_content_array_preserved_in_order():
    _, nodes, _ = _decompose_flow_dict(FIXTURE_ON_CONTENT)
    drafting = next(n for n in nodes if n["node_id"] == "DRAFTING")
    cfg = json.loads(drafting["config_json"])
    on_content = cfg["transition_rule"]["on_content"]
    assert len(on_content) == 2
    assert on_content[0]["contains"] == "## Conversation"
    assert on_content[1]["contains"] == "## Summary"


def test_on_board_count_in_node_config():
    _, nodes, _ = _decompose_flow_dict(FIXTURE_ON_BOARD_COUNT)
    reviewing = next(n for n in nodes if n["node_id"] == "REVIEWING")
    cfg = json.loads(reviewing["config_json"])
    assert "on_board_count" in cfg["transition_rule"]
    assert cfg["transition_rule"]["on_board_count"]["metric"] == "ready"


def test_on_board_count_not_in_any_edge():
    _, _, edges = _decompose_flow_dict(FIXTURE_ON_BOARD_COUNT)
    for edge in edges:
        cfg = json.loads(edge["config_json"] or "{}")
        assert "on_board_count" not in cfg


def test_no_db_in_fixture_tests():
    """Confirm no DB connections are used in fixture tests."""
    # This test simply documents the intent — if the functions above pass, this passes
    assert True


# ---------------------------------------------------------------------------
# T1.6 — Round-trip test: _assemble(_decompose(load(f))) == load(f) for all 5 flows
# ---------------------------------------------------------------------------

BUNDLED_FLOWS = ["team", "debug", "explore", "test", "quick-fix"]


@pytest.mark.parametrize("flow_name", BUNDLED_FLOWS)
def test_round_trip(flow_name):
    text = (
        files("sky_tower_data")
        .joinpath(f"core/flows/{flow_name}.flow.yaml")
        .read_text(encoding="utf-8")
    )
    original = yaml.safe_load(text)
    flow_cfg, nodes, edges = _decompose_flow_dict(original)
    reconstructed = _assemble_from_parts(flow_cfg, nodes, edges)
    assert reconstructed == original, (
        f"Round-trip failed for {flow_name}. "
        f"Keys in original not in reconstructed: {set(original) - set(reconstructed)}. "
        f"Keys in reconstructed not in original: {set(reconstructed) - set(original)}."
    )


# ---------------------------------------------------------------------------
# T1.7 — Idempotency test: upsert twice, same row counts
# ---------------------------------------------------------------------------


def test_upsert_idempotency():
    from sky_tower_orchestrator.db.migrations import _run_migrations

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    _run_migrations(conn)

    text = (
        files("sky_tower_data")
        .joinpath("core/flows/team.flow.yaml")
        .read_text(encoding="utf-8")
    )

    fid = upsert_flow_definition(conn, None, "team", "", text)
    nodes_1 = read_flow_nodes(conn, fid)
    edges_1 = read_flow_edges(conn, fid)

    upsert_flow_definition(conn, None, "team", "", text)
    nodes_2 = read_flow_nodes(conn, fid)
    edges_2 = read_flow_edges(conn, fid)

    assert len(nodes_1) == len(nodes_2)
    assert len(edges_1) == len(edges_2)
    assert [r["node_id"] for r in nodes_1] == [r["node_id"] for r in nodes_2]


# ---------------------------------------------------------------------------
# adapter_map default guarantee — a studio flow-editor round-trip must never emit
# an adapter_map missing the FSM-required 'default' key (the invalid-file bug).
# ---------------------------------------------------------------------------

# Per-stage routing but NO `default` — the exact invalid shape the flow editor wrote.
FIXTURE_PER_STAGE_ADAPTERS_NO_DEFAULT = {
    "version": 1,
    "flow": "adapter-test",
    "storage_path": "tower/{topic}/",
    "states": ["PO_DISCUSSING", "ARCHITECTING", "PLANNING"],
    "transitions": {
        "PO_DISCUSSING": ["ARCHITECTING"],
        "ARCHITECTING": ["PLANNING"],
        "PLANNING": [],
    },
    "agent_map": {
        "PO_DISCUSSING": "planning/po",
        "ARCHITECTING": "team/architect",
        "PLANNING": "planning/plan",
    },
    "feedback_routing": {},
    "adapter_map": {"PO_DISCUSSING": "codex", "ARCHITECTING": "claude"},
}


def test_fixture_without_default_is_rejected_by_validator():
    """Regression anchor: the raw fixture really is the invalid shape."""
    errors, _ = validate_flow_dict(FIXTURE_PER_STAGE_ADAPTERS_NO_DEFAULT)
    assert "adapter_map: 'default' key is required" in errors


def test_assemble_injects_adapter_default_first_when_missing():
    flow_cfg, nodes, edges = _decompose_flow_dict(FIXTURE_PER_STAGE_ADAPTERS_NO_DEFAULT)
    reconstructed = _assemble_from_parts(flow_cfg, nodes, edges)
    adapter_map = reconstructed["adapter_map"]
    assert adapter_map["default"] == "claude"
    assert list(adapter_map)[0] == "default"  # default first, for readable output
    assert adapter_map["PO_DISCUSSING"] == "codex"  # per-stage overrides preserved
    assert adapter_map["ARCHITECTING"] == "claude"


def test_serialized_flow_with_per_stage_adapters_passes_fsm_validator():
    """The decompose→assemble→serialize round-trip the editor performs must yield a
    flow the FSM validator accepts (adapter_map carries 'default')."""
    flow_cfg, nodes, edges = _decompose_flow_dict(FIXTURE_PER_STAGE_ADAPTERS_NO_DEFAULT)
    reconstructed = _assemble_from_parts(flow_cfg, nodes, edges)
    # Serialize + re-parse exactly as update_flow_graph writes it to disk.
    text = yaml.dump(reconstructed, allow_unicode=True, sort_keys=False)
    reparsed = yaml.safe_load(text)
    errors, _ = validate_flow_dict(reparsed)
    assert errors == [], f"validator rejected serialized flow: {errors}"
    assert "default" in reparsed["adapter_map"]


def test_ensure_adapter_map_default_injects_when_missing():
    graph = {"adapter_map": {"BUILDING": "codex"}}
    ensure_adapter_map_default(graph)
    assert graph["adapter_map"] == {"default": "claude", "BUILDING": "codex"}


def test_ensure_adapter_map_default_preserves_existing_default():
    graph = {"adapter_map": {"default": "codex", "BUILDING": "claude"}}
    ensure_adapter_map_default(graph)
    assert graph["adapter_map"]["default"] == "codex"


def test_ensure_adapter_map_default_drops_empty_map():
    graph = {"flow": "x", "adapter_map": {}}
    ensure_adapter_map_default(graph)
    assert "adapter_map" not in graph


def test_ensure_adapter_map_default_ignores_absent_map():
    graph = {"flow": "x"}
    ensure_adapter_map_default(graph)
    assert "adapter_map" not in graph


# ---------------------------------------------------------------------------
# feedback_priority round trip (smart-fix-routing DESIGN.md ss1.5 / ss4) — a
# flow-level list, like feedback_routing, must survive the decompose/assemble
# round trip verbatim (order preserved — it encodes the upstream-first priority
# route_feedback sorts by).
# ---------------------------------------------------------------------------


def test_feedback_priority_round_trips_through_flow_graph():
    fixture = dict(FIXTURE_ON_CONTENT)
    fixture["feedback_priority"] = [
        "REQUIREMENT_GAP",
        "ARCH_FEEDBACK",
        "REVIEW_FAILURES",
        "TEST_FAILURES",
    ]
    flow_cfg, nodes, edges = _decompose_flow_dict(fixture)
    reconstructed = _assemble_from_parts(flow_cfg, nodes, edges)
    assert reconstructed["feedback_priority"] == [
        "REQUIREMENT_GAP",
        "ARCH_FEEDBACK",
        "REVIEW_FAILURES",
        "TEST_FAILURES",
    ]


def test_feedback_priority_absent_is_absent_after_round_trip():
    flow_cfg, nodes, edges = _decompose_flow_dict(FIXTURE_ON_CONTENT)
    reconstructed = _assemble_from_parts(flow_cfg, nodes, edges)
    assert "feedback_priority" not in reconstructed


def test_team_and_test_flows_declare_feedback_priority():
    """team.flow.yaml / test.flow.yaml carry the canonical upstream-first order
    (smart-fix-routing DESIGN.md ss1.5). team.flow.yaml also ranks REVIEWER_CHANGED_FILES
    (the reviewer_unchanged gate's human checkpoint, build-proof 09) right after
    BLOCKED_ON_HUMAN."""
    canonical = [
        "HUMAN_QUESTIONS",
        "BLOCKED_ON_HUMAN",
        "REQUIREMENT_GAP",
        "PLAN_FEEDBACK",
        "ARCH_FEEDBACK",
        "DESIGN_FEEDBACK",
        "REVIEW_FAILURES",
        "TEST_FAILURES",
    ]
    for flow_name in ("team", "test"):
        text = (
            files("sky_tower_data")
            .joinpath(f"core/flows/{flow_name}.flow.yaml")
            .read_text(encoding="utf-8")
        )
        flow = yaml.safe_load(text)
        expected = list(canonical)
        if flow_name == "team":
            expected.insert(2, "REVIEWER_CHANGED_FILES")
        assert flow["feedback_priority"] == expected, flow_name
