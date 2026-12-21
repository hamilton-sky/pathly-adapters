"""Shared feature-discovery for the tower-* CLI shortcuts (status / ff / back / log).

Covers the storage layouts so a feature/run is found wherever it lives:
  - feature-centric flat (current):   tower/features/<name>/STATE.json
  - board-scoped nested run (current): tower/features/<f>/<kind>/<slug>/STATE.json
                                       tower/project/<kind>/<slug>/STATE.json
  - feature-centric nested (legacy):  tower/features/<name>/plans/STATE.json
  - type-nested (legacy):             tower/plans|debugs|explorations/<name>/STATE.json
  - flat (legacy):                    tower/<name>/STATE.json

Reserved container dirs under tower/ are skipped; results de-dupe by resolved path.
Each result carries its own ``topic`` (the FEATURE name) because it is NOT always
``state_file.parent.name`` — for the nested feature-centric layout the name is the
grandparent (``tower/features/<name>/plans/``), not the immediate parent (``plans``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

# (relative root, flow label) for the legacy type-nested layout. board-scoped-storage P2 moved
# every bucket run under its board (features/<f>/<kind>/<slug> or project/<kind>/<slug>), so the
# retired tower/debugs + tower/explorations roots are no longer scanned (P3) — the board-scoped
# globs in iter_state_files find all current runs. Only the legacy tower/plans root remains
# (back-compat; its DB refs are the separate S2 migration).
SCAN_ROOTS = [
    ("tower/plans", "team"),
]

# Run kinds and their flow label, for board-scoped nested discovery
# (tower/features/<f>/<kind>/<slug> and tower/project/<kind>/<slug>).
_KIND_FLOW = (
    ("goals", "team"),
    ("debugs", "debug"),
    ("explorations", "explore"),
    ("fixes", "quick-fix"),
)

# Direct children of tower/ that are containers, not features.
_RESERVED = {
    "features",
    "project",
    "plans",
    "debugs",
    "explorations",
    "fixes",
    "goals",
    "lessons",
    "board-artifacts",
    "pipeline-walkthrough",
    ".archive",
}


def iter_state_files(cwd: Path) -> Iterator[tuple[Path, str, str]]:
    """Yield ``(state_file, flow, topic)`` for every feature across all three layouts.
    De-duplicates by resolved path; skips ``.archive`` and reserved container dirs."""
    seen: set[str] = set()
    triples: list[tuple[Path, str, str]] = []

    # feature-centric flat (current):   tower/features/<name>/STATE.json        → topic = <name>
    # feature-centric nested (legacy):  tower/features/<name>/plans/STATE.json  → topic = <name>
    features = cwd / "tower" / "features"
    if features.is_dir():
        # tower:allow-mirror-read: human CLI feature discovery — globs state snapshots in DB-less cwd
        for sf in features.glob("*/STATE.json"):
            triples.append((sf, "team", sf.parent.name))
        # tower:allow-mirror-read: human CLI feature discovery (legacy nested layout)
        for sf in features.glob("*/plans/STATE.json"):
            triples.append((sf, "team", sf.parent.parent.name))
        # board-scoped nested runs: features/<f>/<kind>/<slug>/STATE.json → topic = <slug>
        for kind, flow in _KIND_FLOW:
            # tower:allow-mirror-read: human CLI feature discovery (board-scoped nested runs)
            for sf in features.glob(f"*/{kind}/*/STATE.json"):
                triples.append((sf, flow, sf.parent.name))

    # project board: tower/project/<kind>/<slug>/STATE.json → topic = <slug>
    project = cwd / "tower" / "project"
    if project.is_dir():
        for kind, flow in _KIND_FLOW:
            # tower:allow-mirror-read: human CLI feature discovery (project-board runs)
            for sf in (project / kind).glob("*/STATE.json"):
                triples.append((sf, flow, sf.parent.name))

    # legacy type-nested roots  → topic = parent.name
    for root_rel, flow in SCAN_ROOTS:
        root = cwd / root_rel
        if root.is_dir():
            # tower:allow-mirror-read: human CLI feature discovery (legacy type-nested roots)
            for sf in root.glob("*/STATE.json"):
                triples.append((sf, flow, sf.parent.name))

    # legacy flat: tower/<name>/STATE.json  → topic = parent.name
    tower = cwd / "tower"
    if tower.is_dir():
        # tower:allow-mirror-read: human CLI feature discovery (legacy flat root)
        for sf in tower.glob("*/STATE.json"):
            if sf.parent.name not in _RESERVED:
                triples.append((sf, "team", sf.parent.name))

    for sf, flow, topic in triples:
        if ".archive" in sf.parts:
            continue
        key = str(sf.resolve())
        if key in seen:
            continue
        seen.add(key)
        yield sf, flow, topic


def find_most_recent_state(cwd: Path) -> tuple[Path, str, str] | None:
    """``(storage_path, topic, flow)`` for the most-recently-modified feature, or None."""
    best_mtime = -1.0
    best: tuple[Path, str, str] | None = None
    for state_file, flow, topic in iter_state_files(cwd):
        try:
            mtime = state_file.stat().st_mtime
        except OSError:
            continue
        if mtime > best_mtime:
            best_mtime = mtime
            best = (state_file.parent, topic, flow)
    return best


def find_topic_dir(cwd: Path, topic: str) -> tuple[Path, str] | None:
    """``(storage_path, flow)`` for a named topic — feature-centric (flat, then nested)
    first, then legacy flat, then the type-nested roots."""
    feat_flat = cwd / "tower" / "features" / topic
    if (feat_flat / "STATE.json").exists():
        return feat_flat, "team"
    feat = cwd / "tower" / "features" / topic / "plans"
    if (feat / "STATE.json").exists():
        return feat, "team"
    flat = cwd / "tower" / topic
    if (flat / "STATE.json").exists():
        return flat, "team"
    # board-scoped project runs: tower/project/<kind>/<topic>/STATE.json
    for kind, flow in _KIND_FLOW:
        cand = cwd / "tower" / "project" / kind / topic
        # tower:allow-mirror-read: human CLI feature discovery (project-board nested runs)
        if (cand / "STATE.json").exists():
            return cand, flow
    # board-scoped feature runs: tower/features/<f>/<kind>/<topic>/STATE.json — without
    # this a feature-board debug/explore run is discoverable by iter_state_files but not
    # addressable by name (reads and writes must land in the same place).
    features = cwd / "tower" / "features"
    if features.is_dir():
        for kind, flow in _KIND_FLOW:
            for cand in features.glob(f"*/{kind}/{topic}"):
                # tower:allow-mirror-read: human CLI feature discovery (feature-board nested runs)
                if (cand / "STATE.json").exists():
                    return cand, flow
    for root_rel, flow in SCAN_ROOTS:
        candidate = cwd / root_rel / topic
        if (candidate / "STATE.json").exists():
            return candidate, flow
    return None
