"""Tests for the skill-fragment composition resolver + validator.

Two delivery modes share one resolver (compose_skill); the validator is the
loud build-time gate. Conv 2 ships the engine as a behaviour-preserving no-op:
while the real manifest's `skills:` map is empty, every skill composes
byte-identical to its raw body.
"""

import pytest

from _paths import SNAPSHOT_DIR
from sky_tower_orchestrator.compose import (
    adapter_caps_for,
    compose_skill,
    compose_skill_segments,
    load_manifest,
    resolve_block,
    segments_to_prompt,
    validate_composition,
)

# A distinctive line from fragments/spawn-rules.md — used to assert gating.
_SPAWN_RULES_MARKER = "## Sub-agent spawning rules"

_SNAPSHOT_DIR = SNAPSHOT_DIR

# The five shared-section H2 headings; each must appear exactly once in a composed skill.
_SHARED_SECTIONS = [
    "## Live progress logging",
    "## Completion report",
    "## Scout choreography",
    "## Feedback protocol",
    "## Sub-agent spawning rules",
]


# ── Inert-seam: real (empty) manifest is a no-op ────────────────────────────


@pytest.mark.parametrize(
    "skill", ["development/fix", "development/quick-fix", "development/commit"]
)
def test_unconverted_skill_composes_raw_body(skill):
    """A skill ABSENT from the manifest composes byte-identical to its raw body.

    These development/* skills are not in the composition manifest, so the
    resolver must return their raw body unchanged — the inert-seam guarantee.
    (design/debug/explore were moved into the manifest for Gap 1 board write-back.)
    """
    from sky_tower_orchestrator.compose import _read_skill_body

    raw = _read_skill_body(skill)
    assert compose_skill(skill, "claude") == raw


def test_real_manifest_validates():
    """The shipped manifest must always pass its own validator."""
    validate_composition()  # raises on any problem


# ── Resolver: assembly + adapter gating ─────────────────────────────────────


def _synthetic_manifest(fragments):
    return {
        "version": 1,
        "fragments_dir": "fragments",
        "defaults": [],
        "skills": {"team/build": {"fragments": fragments}},
    }


def test_listed_skill_appends_fragment():
    manifest = _synthetic_manifest(["spawn-rules"])
    out = compose_skill("team/build", {"can_spawn": True}, manifest=manifest)
    assert _SPAWN_RULES_MARKER in out


def test_gated_fragment_kept_when_capability_true():
    manifest = _synthetic_manifest([{"name": "spawn-rules", "requires": "can_spawn"}])
    out = compose_skill("team/build", {"can_spawn": True}, manifest=manifest)
    assert _SPAWN_RULES_MARKER in out


def test_gated_fragment_dropped_when_capability_false():
    manifest = _synthetic_manifest([{"name": "spawn-rules", "requires": "can_spawn"}])
    out = compose_skill("team/build", {"can_spawn": False}, manifest=manifest)
    assert _SPAWN_RULES_MARKER not in out


def test_defaults_only_when_fragments_empty():
    manifest = {
        "version": 1,
        "fragments_dir": "fragments",
        "defaults": ["completion-report"],
        "skills": {"team/build": {"fragments": []}},
    }
    out = compose_skill("team/build", {}, manifest=manifest)
    from sky_tower_orchestrator.compose import _read_fragment

    assert _read_fragment("fragments", "completion-report").strip() in out


def test_adapter_string_resolves_to_caps():
    """compose_skill accepts an adapter-name string, not just a caps dict."""
    manifest = _synthetic_manifest([{"name": "spawn-rules", "requires": "can_spawn"}])
    # claude has can_spawn=True today, so the gated fragment stays.
    out = compose_skill("team/build", "claude", manifest=manifest)
    assert _SPAWN_RULES_MARKER in out


# ── adapter_caps_for ────────────────────────────────────────────────────────


def test_adapter_caps_for_claude_can_spawn():
    assert adapter_caps_for("claude") == {"can_spawn": True}


def test_adapter_caps_for_unknown_raises():
    with pytest.raises(ValueError):
        adapter_caps_for("nonsuch")


# ── Validator: rejects malformed manifests ──────────────────────────────────


def test_validator_rejects_unknown_fragment():
    manifest = {
        "fragments_dir": "fragments",
        "defaults": [],
        "skills": {"team/build": {"fragments": ["no-such-fragment"]}},
    }
    with pytest.raises(ValueError, match="unknown fragment"):
        validate_composition(manifest)


def test_validator_rejects_unknown_skill():
    manifest = {
        "fragments_dir": "fragments",
        "defaults": [],
        "skills": {"team/does-not-exist": {"fragments": ["feedback-protocol"]}},
    }
    with pytest.raises(ValueError, match="unknown skill"):
        validate_composition(manifest)


def test_validator_rejects_duplicate_include():
    manifest = {
        "fragments_dir": "fragments",
        "defaults": [],
        "skills": {
            "team/build": {"fragments": ["feedback-protocol", "feedback-protocol"]}
        },
    }
    with pytest.raises(ValueError, match="duplicate"):
        validate_composition(manifest)


def test_validator_rejects_duplicate_against_defaults():
    """A fragment in defaults AND a skill's own list is a duplicate include."""
    manifest = {
        "fragments_dir": "fragments",
        "defaults": ["feedback-protocol"],
        "skills": {"team/build": {"fragments": ["feedback-protocol"]}},
    }
    with pytest.raises(ValueError, match="duplicate"):
        validate_composition(manifest)


def test_validator_rejects_unknown_capability():
    manifest = {
        "fragments_dir": "fragments",
        "defaults": [],
        "skills": {
            "team/build": {
                "fragments": [{"name": "spawn-rules", "requires": "can_fly"}]
            }
        },
    }
    with pytest.raises(ValueError, match="unknown capability"):
        validate_composition(manifest)


def test_load_manifest_shape():
    manifest = load_manifest()
    assert "progress-logging" in [
        e if isinstance(e, str) else e.get("name") for e in manifest.get("defaults", [])
    ]


# ── board_default: custom (absent) skills get the board bundle on board/flow runs ──

# Distinctive H2 headings of the two board-bundle fragments.
_COMMS_POST_MARKER = "## Posting to the Comms Board"
_PROGRESS_MARKER = "## Live progress logging"

# A real skill file on disk that is ABSENT from the shipped manifest (see
# test_unconverted_skill_composes_raw_body). Used as the "custom skill" stand-in.
_ABSENT_SKILL = "development/commit"


def test_absent_skill_raw_without_board_default():
    """Default (board_default=False): an absent skill is raw — no board fragments.

    This is the build-time install / editor-preview contract; it must not change.
    """
    from sky_tower_orchestrator.compose import _read_skill_body

    out = compose_skill(_ABSENT_SKILL, "claude")
    assert out == _read_skill_body(_ABSENT_SKILL)
    assert _COMMS_POST_MARKER not in out
    assert _PROGRESS_MARKER not in out


def test_absent_skill_gets_board_bundle_with_board_default():
    """board_default=True: an absent (custom) skill composes comms-post + progress-logging.

    This is the fix — a user-created skill run on a board still posts its artifacts/progress.
    """
    out = compose_skill(_ABSENT_SKILL, "claude", board_default=True)
    assert (
        _COMMS_POST_MARKER in out
    ), "custom skill must get the comms-post recipe on a board"
    assert _PROGRESS_MARKER in out, "custom skill must get progress-logging on a board"
    # The skill body itself is still present (bundle is appended, not a replacement).
    assert out.count(_COMMS_POST_MARKER) == 1


def test_board_default_no_effect_on_listed_skill():
    """The flag only touches the absent branch: a manifest-listed skill composes identically."""
    assert compose_skill("team/build", "claude") == compose_skill(
        "team/build", "claude", board_default=True
    )


def test_board_default_uses_manifest_board_defaults_key():
    """When the manifest declares board_defaults, an absent skill composes exactly those."""
    manifest = {
        "version": 1,
        "fragments_dir": "fragments",
        "defaults": ["progress-logging"],
        "board_defaults": ["comms-post"],  # comms-post only, no progress-logging
        "skills": {"team/build": {"fragments": []}},
    }
    out = compose_skill(_ABSENT_SKILL, "claude", manifest=manifest, board_default=True)
    assert _COMMS_POST_MARKER in out
    assert (
        _PROGRESS_MARKER not in out
    ), "board_defaults must override the hardcoded bundle"


def test_board_default_falls_back_to_hardcoded_bundle_when_key_absent():
    """A manifest with no board_defaults key falls back to progress-logging + comms-post."""
    manifest = {
        "version": 1,
        "fragments_dir": "fragments",
        "defaults": ["progress-logging"],
        "skills": {"team/build": {"fragments": []}},
    }  # no board_defaults key
    out = compose_skill(_ABSENT_SKILL, "claude", manifest=manifest, board_default=True)
    assert _COMMS_POST_MARKER in out
    assert _PROGRESS_MARKER in out


def test_board_default_gates_fragment_on_capability():
    """A gated board_defaults entry is dropped when the adapter lacks the capability."""
    manifest = {
        "version": 1,
        "fragments_dir": "fragments",
        "defaults": [],
        "board_defaults": [{"name": "spawn-rules", "requires": "can_spawn"}],
        "skills": {},
    }
    out = compose_skill(
        _ABSENT_SKILL, {"can_spawn": False}, manifest=manifest, board_default=True
    )
    assert _SPAWN_RULES_MARKER not in out


def test_real_manifest_board_defaults_bundle():
    """The shipped manifest declares the comms-post + progress-logging board bundle."""
    names = [
        e if isinstance(e, str) else e.get("name")
        for e in load_manifest().get("board_defaults", [])
    ]
    assert "comms-post" in names
    assert "progress-logging" in names


def test_validator_rejects_unknown_board_default_fragment():
    manifest = {
        "fragments_dir": "fragments",
        "defaults": [],
        "board_defaults": ["no-such-fragment"],
        "skills": {},
    }
    with pytest.raises(ValueError, match="unknown fragment"):
        validate_composition(manifest)


def test_validator_rejects_duplicate_board_default_fragment():
    manifest = {
        "fragments_dir": "fragments",
        "defaults": [],
        "board_defaults": ["comms-post", "comms-post"],
        "skills": {},
    }
    with pytest.raises(ValueError, match="duplicate"):
        validate_composition(manifest)


# ── Converted team/* family: golden snapshots + exactly-once guarantee ───────

_CONVERTED_TEAM_SKILLS = [
    "team/build",
    "team/review",
    "team/test",
    "team/design",
    "team/retro",
    "planning/plan",
]


@pytest.mark.parametrize("skill", _CONVERTED_TEAM_SKILLS)
def test_team_skill_matches_golden_snapshot(skill):
    """Composed claude output must match the reviewed snapshot — fails on drift."""
    snap = _SNAPSHOT_DIR / (skill.replace("/", "__") + ".claude.md")
    assert snap.exists(), f"missing golden snapshot: {snap}"
    expected = snap.read_text(encoding="utf-8")
    assert compose_skill(skill, "claude") == expected


@pytest.mark.parametrize("skill", _CONVERTED_TEAM_SKILLS)
def test_team_skill_shared_sections_appear_at_most_once(skill):
    """No shared section may appear twice (no duplication between body and fragment)."""
    out = compose_skill(skill, "claude")
    for heading in _SHARED_SECTIONS:
        assert out.count(heading) <= 1, f"{skill}: {heading!r} duplicated"


def test_team_build_and_review_include_all_five_sections():
    """build/review compose every shared section exactly once (spawn-rules included)."""
    for skill in ("team/build", "team/review"):
        out = compose_skill(skill, "claude")
        for heading in _SHARED_SECTIONS:
            assert out.count(heading) == 1, f"{skill}: {heading!r} not exactly once"


def test_team_test_omits_spawn_rules():
    """team/test has no spawn-rules in its manifest entry."""
    out = compose_skill("team/test", "claude")
    assert _SPAWN_RULES_MARKER not in out
    for heading in _SHARED_SECTIONS:
        if heading != _SPAWN_RULES_MARKER:
            assert out.count(heading) == 1


def test_team_build_drops_spawn_rules_for_non_spawn_adapter():
    """A converted skill drops spawn-rules when the adapter can't spawn."""
    out = compose_skill("team/build", {"can_spawn": False})
    assert _SPAWN_RULES_MARKER not in out
    # the non-gated shared sections still compose in
    assert "## Feedback protocol" in out
    assert "## Scout choreography" in out


# ── Converted development/* family: golden snapshots + exactly-once guarantee ─

_CONVERTED_DEV_SKILLS = ["development/build", "development/review", "development/test"]


@pytest.mark.parametrize("skill", _CONVERTED_DEV_SKILLS)
def test_dev_skill_matches_golden_snapshot(skill):
    """Composed claude output must match the reviewed snapshot — fails on drift."""
    snap = _SNAPSHOT_DIR / (skill.replace("/", "__") + ".claude.md")
    assert snap.exists(), f"missing golden snapshot: {snap}"
    expected = snap.read_text(encoding="utf-8")
    assert compose_skill(skill, "claude") == expected


@pytest.mark.parametrize("skill", _CONVERTED_DEV_SKILLS)
def test_dev_skill_shared_sections_appear_at_most_once(skill):
    """No shared section may appear twice (no duplication between body and fragment)."""
    out = compose_skill(skill, "claude")
    for heading in _SHARED_SECTIONS:
        assert out.count(heading) <= 1, f"{skill}: {heading!r} duplicated"


@pytest.mark.parametrize("skill", ["development/drain-dag", "development/execute-task"])
def test_task_executors_do_not_compose_task_progress(skill):
    """Task executors must NOT compose an agent-side progress fragment. Per-task progress is
    guaranteed SERVER-SIDE — the loop via scheduler._post_task_status, the single via the
    /comms/tasks/{claim,complete,fail} handlers (blueprints/comms/_helpers.post_task_status) — so an
    agent-side fragment would only duplicate it. This guards against re-introducing that dup.
    """
    out = compose_skill(skill, "claude")
    assert (
        "Task progress (board status)" not in out
    ), f"{skill} should not compose task-progress"
    # It still composes code-query + completion-report (the latter stays last).
    assert "Completion report (AGENT_DONE)" in out, f"{skill} missing completion-report"


# Every skill whose agent reads / edits / reviews / traces CODE STRUCTURE composes the
# code-query fragment, so the agent asks Sky Tower's code graph (POST /code/query) for
# structure before Grep — safe-nulling back to Grep when the backend is off. Design /
# research / planning / summarize skills are intentionally excluded (no code structure).
_CODE_TOUCHING_SKILLS = [
    "team/build",
    "team/review",
    "team/test",
    "team/architect",
    "development/build",
    "development/review",
    "development/test",
    "development/explore",
    "development/debug",
    "development/execute-task",
    "development/drain-dag",
    "debug/build",
    "debug/verify",
    "fix/build",
]


@pytest.mark.parametrize("skill", _CODE_TOUCHING_SKILLS)
def test_code_touching_skills_include_code_query_fragment(skill):
    """Any code-structure skill must compose the code-query fragment, so its agent asks Sky Tower's
    code graph (POST /code/query) for structure before Grep — safe-nulling back to Grep when the
    backend is off. Without this, that agent never uses Sky Tower's code-intelligence.
    """
    out = compose_skill(skill, "claude")
    assert (
        "Code intelligence (ask Sky Tower's code graph before Grep)" in out
    ), f"{skill} missing code-query"
    assert "/code/query" in out, f"{skill} missing the /code/query endpoint"
    # completion-report, where present, owns the "final act" slot — code-query composes before it.
    if "Completion report (AGENT_DONE)" in out:
        assert out.index("/code/query") < out.index(
            "Completion report (AGENT_DONE)"
        ), f"{skill}: code-query must compose before completion-report"


def test_dev_build_includes_completion_scout_and_spawn():
    """development/build composes completion-report + scout-choreography + spawn-rules.

    It is the only development skill that records BUILD_START, so it keeps the
    completion-report fragment. It has no feedback-protocol.
    """
    out = compose_skill("development/build", "claude")
    assert out.count("## Completion report") == 1
    assert out.count("## Scout choreography") == 1
    assert out.count(_SPAWN_RULES_MARKER) == 1
    assert out.count("## Feedback protocol") == 0


def test_dev_review_includes_scout_and_spawn_only():
    """development/review keeps its own PASS/FAIL exit — scout + spawn-rules, no completion-report."""
    out = compose_skill("development/review", "claude")
    assert out.count("## Scout choreography") == 1
    assert out.count(_SPAWN_RULES_MARKER) == 1
    assert out.count("## Completion report") == 0
    assert out.count("## Feedback protocol") == 0


def test_dev_test_includes_scout_only():
    """development/test composes scout-choreography only — no spawn-rules, no completion-report."""
    out = compose_skill("development/test", "claude")
    assert out.count("## Scout choreography") == 1
    assert _SPAWN_RULES_MARKER not in out
    assert out.count("## Completion report") == 0
    assert out.count("## Feedback protocol") == 0


def test_dev_build_drops_spawn_rules_for_non_spawn_adapter():
    """development/build drops spawn-rules when the adapter can't spawn, keeps the rest."""
    out = compose_skill("development/build", {"can_spawn": False})
    assert _SPAWN_RULES_MARKER not in out
    assert "## Completion report" in out
    assert "## Scout choreography" in out


# ── Block resolver tests ──────────────────────────────────────────────────────


def test_valid_default_blocks_pass_validation():
    """The shipped manifest's blocks (full-build, lite-build, review-strict) are all valid."""
    validate_composition()  # raises on any problem


def test_block_unknown_fragment_raises():
    manifest = {
        "fragments_dir": "fragments",
        "defaults": [],
        "skills": {},
        "blocks": {"bad": ["nonexistent-fragment"]},
    }
    with pytest.raises(ValueError, match="nonexistent-fragment"):
        validate_composition(manifest)


def test_block_unknown_requires_capability_raises():
    manifest = {
        "fragments_dir": "fragments",
        "defaults": [],
        "skills": {},
        "blocks": {"bad": [{"name": "completion-report", "requires": "bad-cap"}]},
    }
    with pytest.raises(ValueError, match="bad-cap"):
        validate_composition(manifest)


def test_block_duplicate_fragment_raises():
    manifest = {
        "fragments_dir": "fragments",
        "defaults": [],
        "skills": {},
        "blocks": {"bad": ["completion-report", "completion-report"]},
    }
    with pytest.raises(ValueError, match="duplicate|completion-report"):
        validate_composition(manifest)


def test_task_dag_post_block_retired():
    """The task-dag-post stopgap is gone — `planning/plan` is the real decomposer now
    (it derives context_refs + depends_on). The consultation-plan block must not exist.
    """
    with pytest.raises(KeyError):
        resolve_block("consultation-plan", "claude")
    # planning/plan still composes cleanly (it stays the terminal planner for all decompose tiers).
    assert "context_refs" in compose_skill("planning/plan", "claude")


def test_manifest_without_blocks_key_passes_validation():
    manifest = {
        "fragments_dir": "fragments",
        "defaults": [],
        "skills": {},
    }
    validate_composition(manifest)  # no exception expected


def test_resolve_block_gated_fragment_dropped_when_cap_false():
    """full-build has spawn-rules gated on can_spawn; passing empty caps drops it."""
    result = resolve_block("full-build", {})
    spawn_rules_text = _SPAWN_RULES_MARKER
    assert all(spawn_rules_text not in item for item in result)


def test_resolve_block_unknown_block_raises_key_error():
    with pytest.raises(KeyError):
        resolve_block("no-such-block", {})


def test_user_block_overrides_core_block():
    """A user_blocks entry for an existing block name replaces it entirely."""
    user_blocks = {"full-build": ["completion-report"]}
    result = resolve_block("full-build", {}, user_blocks=user_blocks)
    assert len(result) == 1


def test_build_adapter_caps_merges_goal_context():
    from sky_tower_orchestrator.skills.compose import build_adapter_caps

    caps = build_adapter_caps("claude", goal_id="g1", executor="loop", kind="dag")
    assert caps["goal_id"] == "g1"
    assert caps["executor"] == "loop"
    assert caps["kind"] == "dag"
    # can_spawn from the adapter
    assert isinstance(caps.get("can_spawn"), bool)


def test_goal_id_gate_known_capability():
    """goal_id is a known capability and gates fragments correctly."""
    from sky_tower_orchestrator.skills.compose import (
        _KNOWN_CAPABILITIES,
        build_adapter_caps,
    )

    assert "goal_id" in _KNOWN_CAPABILITIES

    # With goal_id — a gated fragment would be kept
    caps_with = build_adapter_caps("claude", goal_id="g1")
    assert caps_with.get("goal_id") == "g1"  # truthy → gated fragment kept

    # Without goal_id — gated fragment dropped
    caps_without = build_adapter_caps("claude", goal_id="")
    assert not caps_without.get("goal_id")  # falsy → gated fragment dropped


def test_dag_sketch_composes_task_post_and_completion():
    from sky_tower_orchestrator.skills.compose import compose_skill, build_adapter_caps

    # With goal_id — both gated fragments included
    out = compose_skill(
        "planning/dag-sketch", build_adapter_caps("claude", goal_id="g1")
    )
    assert "## Posting the task DAG to the Comms Board" in out
    assert "## Reading the board before you decompose" in out
    assert "## Completion report" in out

    # Without goal_id — gated fragments dropped but completion-report stays
    out_no_goal = compose_skill("planning/dag-sketch", build_adapter_caps("claude"))
    assert "## Posting the task DAG to the Comms Board" not in out_no_goal
    assert "## Reading the board before you decompose" not in out_no_goal
    assert "## Completion report" in out_no_goal


def test_plan_composes_task_dag_post_before_completion():
    """planning/plan includes task-dag-post before completion-report when goal_id set."""
    from sky_tower_orchestrator.skills.compose import compose_skill, build_adapter_caps

    # With goal_id — task-dag-post fragment included
    out = compose_skill("planning/plan", build_adapter_caps("claude", goal_id="g1"))
    assert "## Posting the task DAG to the Comms Board" in out
    task_idx = out.index("## Posting the task DAG to the Comms Board")
    completion_idx = out.index("## Completion report")
    assert (
        task_idx < completion_idx
    ), "task-dag-post must appear before completion-report"


# ── artifact-manifest + artifact-register tests ───────────────────────────────


def test_artifact_manifest_loads():
    from sky_tower_orchestrator.skills.compose import load_artifact_manifest

    m = load_artifact_manifest()
    assert m["version"] == 1
    assert "planner" in m["roles"]
    assert m["roles"]["designer"]["gate"] == "## Design System Output"


def test_manifest_role_file_override():
    from sky_tower_orchestrator.skills.compose import manifest_role_file

    assert manifest_role_file("planner", "planning/dag-sketch") == (
        "DAG_PLAN.md",
        "## Tasks",
    )
    assert manifest_role_file("planner") == ("IMPLEMENTATION_PLAN.md", "## Phase")
    assert manifest_role_file("designer") == ("DESIGN.md", "## Design System Output")
    assert manifest_role_file("nonexistent-role") is None


def test_artifact_register_composed():
    out = compose_skill("team/build", "claude")
    assert "## Registering your output artifact" in out


def test_artifact_register_not_in_po():
    out = compose_skill("planning/po", "claude")
    assert "## Registering your output artifact" not in out


def test_artifact_register_never_last():
    """No ordering-invariant skill may end on artifact-register."""
    for skill in (
        "team/build",
        "team/review",
        "team/test",
        "team/design",
        "team/retro",
        "planning/plan",
    ):
        out = compose_skill(skill, "claude").rstrip()
        # the artifact-register section must not be the final section
        reg = "## Registering your output artifact"
        assert reg in out
        tail = out[out.index(reg) + len(reg) :]
        assert (
            tail.lstrip().count("## ") >= 1
            or "comms-post" in tail.lower()
            or "Completion" in tail
        ), f"{skill}: artifact-register appears to be the last section"


# ── Segmented composition (K) — segments are the source of truth, string is join ──
#
# The UI renders SEGMENTS (body + each fragment/ability as a togglable unit); the CLI
# spawns the STRING. These lock the two together so the preview can never diverge from
# what actually runs: segments_to_prompt(compose_skill_segments(x)) == compose_skill(x).

_SEGMENT_EQUIV_SKILLS = [
    "development/commit",  # absent from manifest → raw passthrough
    "development/analyze",  # no_defaults transform (client-file-output + artifact-transform)
    "team/build",  # manifest skill, defaults + many fragments (+ gated spawn-rules)
    "team/test",  # manifest skill, no spawn-rules
    "planning/plan",  # manifest skill
    "development/review",  # manifest skill, keeps its own PASS/FAIL exit
]


@pytest.mark.parametrize("skill", _SEGMENT_EQUIV_SKILLS)
def test_segments_join_equals_compose_skill(skill):
    """The join of the segments is byte-identical to compose_skill, for both cap sets."""
    for caps in ("claude", {"can_spawn": False}):
        segs = compose_skill_segments(skill, caps)
        assert segments_to_prompt(segs) == compose_skill(
            skill, caps
        ), f"{skill} @ {caps}: segment join drifted from compose_skill"


def test_segments_equivalence_with_goal_gated_fragments():
    """Fragments gated on goal_id still round-trip for both goal / no-goal caps."""
    from sky_tower_orchestrator.skills.compose import build_adapter_caps

    for caps in (
        build_adapter_caps("claude", goal_id="g1"),
        build_adapter_caps("claude"),
    ):
        segs = compose_skill_segments("planning/dag-sketch", caps)
        assert segments_to_prompt(segs) == compose_skill("planning/dag-sketch", caps)


def test_segments_equivalence_board_default():
    """board_default=True (a custom skill run on a board) also round-trips."""
    segs = compose_skill_segments("development/commit", "claude", board_default=True)
    assert segments_to_prompt(segs) == compose_skill(
        "development/commit", "claude", board_default=True
    )


def test_segment_shape_body_first_and_labeled():
    """First segment is the body; every segment carries the documented JSON-safe keys."""
    segs = compose_skill_segments("team/build", "claude")
    assert segs[0]["kind"] == "body"
    assert segs[0]["id"] == "body"
    assert segs[0]["source"] == "skill"
    keys = {"id", "kind", "label", "text", "source", "optional", "requires", "included"}
    for s in segs:
        assert keys.issubset(s), f"segment missing keys: {keys - set(s)}"
    # body is frontmatter-stripped (composed path)
    assert not segs[0]["text"].startswith("---")


def test_segment_gated_fragment_carried_but_excluded_when_cap_false():
    """A gated-out fragment is LISTED (included=False) for the UI but NOT joined."""
    segs = compose_skill_segments("team/build", {"can_spawn": False})
    spawn = [s for s in segs if s["id"] == "spawn-rules"]
    assert spawn, "spawn-rules segment must still be listed so the UI can grey it"
    assert spawn[0]["included"] is False
    assert spawn[0]["requires"] == "can_spawn"
    assert _SPAWN_RULES_MARKER not in segments_to_prompt(segs)


def test_segment_gated_fragment_included_when_cap_true():
    segs = compose_skill_segments("team/build", {"can_spawn": True})
    spawn = [s for s in segs if s["id"] == "spawn-rules"]
    assert spawn and spawn[0]["included"] is True
    assert _SPAWN_RULES_MARKER in segments_to_prompt(segs)


def test_extra_segments_append_after_fragments():
    """Layer-3 abilities: extra_segments append AFTER the skill's own fragments (server-side)."""
    ability = {
        "id": "ability:react-web",
        "kind": "ability",
        "label": "React web",
        "text": "## Ability: React web\nPrefer function components.",
        "source": "ability",
        "optional": True,
        "requires": None,
        "included": True,
        "raw": False,
    }
    segs = compose_skill_segments("team/build", "claude", extra_segments=[ability])
    assert segs[-1]["id"] == "ability:react-web"
    joined = segments_to_prompt(segs)
    assert "## Ability: React web" in joined
    assert joined.rstrip().endswith("Prefer function components.")
    # the ability adds content the base compose_skill does not have
    assert "## Ability: React web" not in compose_skill("team/build", "claude")
