# Scout 1 — Orientation (Structural Map)

Objective: Map file structure, layer connectivity, and dependency direction across:
- src/sky_tower_hooks/
- src/sky_tower_orchestrator/
- src/sky_tower_data/core/flows/
- src/install_cli/
- src/sky_tower_telemetry/
- src/sky_tower_data/core/skills/

Task:
1. List all files in each layer with 1-line descriptions
2. Identify key entry points (installer, hooks, orchestrator main)
3. Map dependency direction (e.g., installer → orchestrator → skills)
4. Identify files most critical to the three questions
5. Cross-reference with tower/explorations/architecture-risk-assessment/TRACE.md for prior findings

Output: Structured map with file counts, layer roles, and risk hotspots.
