# Commands: parallel-lanes

The real commands for this project, read from its own CI (`.github/workflows/test.yml`,
`lint.yml`, `studio-ci.yml`) and the root `CLAUDE.md`: round two's
`tower/features/chief-autopilot-round-two/commands.md`, unchanged except `Sensitive:` (adds the
modules that run git on the person's repository, remove worktrees and branches, run the
project's `lanes.setup` command, or decide a task's footprint) and the new `Acceptance:` line. Approved by a human when the plan is approved.
Workers read this file and must not change it.

The flow runs Smoke before every ticket and Build, Test (or Quick mid-plan) and Lint after every
ticket, so each must run without asking anything and exit non zero on failure. Run them from the
repo root after Setup (the dev install, `import-linter==2.14` as CI pins it, `bandit` as CI uses
it, and Studio's packages). Only installed tools and `&&` are used, so they work under `bash -c`
and `cmd.exe`.

Test covers the domains this plan touches; ticket 17 (its Part B, was 19) runs the full suite
once. Quick is Test's Python part without Studio, `tests/install_skills` (the golden snapshots)
and `tests/db` (no ticket changes `db/`; the one db test that imports a module this plan changes,
`tests/db/test_run_history_identity.py`, runs in ticket 03 Part B's check block), for the tickets
in the middle of the plan; ticket 04, which changes a fragment and regenerates the snapshots, runs
`tests/install_skills` in its own check block, and the Studio parts (ticket 03 Part C, ticket 14
Part B) run the Studio tests in theirs.

Acceptance runs the tests a tester writes from `spec.md` before the build, in
`tower/features/parallel-lanes/acceptance/`. They sit outside `tests/`, so `-p tests.conftest`
loads `tests/conftest.py` as a plugin: they get its per-test temporary home and its refusal of the
developer's FSM server (checked on this machine: a probe test outside `tests/` saw a home under
`/tmp/tower-tests/`). The Test command never runs them.

Mode: `feature`
Build: `python -m build --wheel && npm --prefix studio run typecheck`
Test: `python -m pytest tests/comms_board tests/db tests/runner_supervisor tests/http_api tests/dag_goals tests/fsm_flows tests/telemetry tests/consistency tests/install_skills -q -x -p no:cacheprovider && npm --prefix studio run test`
Quick: `python -m pytest tests/comms_board tests/runner_supervisor tests/http_api tests/dag_goals tests/fsm_flows tests/telemetry tests/consistency -q -x -p no:cacheprovider`
Lint: `black --check src/ tests/ && mypy src/ --ignore-missing-imports --no-strict-optional && python scripts/check_file_size.py && python scripts/check_no_mirror_reads.py && python scripts/gen_test_index.py --check && lint-imports && bandit -q -r src/ -ll -x src/sky_tower_data/ && python scripts/check_adapters.py && python scripts/check_entry_points.py`
Smoke: `python -c "import sky_tower_orchestrator.http_server.app, sky_tower_orchestrator.supervisor.terminal, sky_tower_orchestrator.supervisor.fan_out, sky_tower_orchestrator.supervisor.scheduler"`
Setup: `pip install -e ".[dev]" "import-linter==2.14" "bandit==1.9.4" && npm --prefix studio ci`
Acceptance: `python -m pytest -p tests.conftest tower/features/parallel-lanes/acceptance -q -p no:cacheprovider`
Shared: CHANGELOG.md, src/sky_tower_orchestrator/CLAUDE.md, studio/CLAUDE.md, tests/INDEX.md, tests/*/INDEX.md, scripts/file_size_baseline.txt, tests/snapshots/, src/sky_tower_orchestrator/http_server/app.py, src/sky_tower_data/core/skills/composition.yaml, src/sky_tower_data/CLAUDE.md, studio/src/main/ipc/terminal.ts
Sensitive: src/sky_tower_orchestrator/supervisor/task_footprint.py, src/sky_tower_orchestrator/supervisor/lane_git.py, src/sky_tower_orchestrator/supervisor/worktree_isolation.py, src/sky_tower_orchestrator/supervisor/lane_merge.py, src/sky_tower_orchestrator/supervisor/lane_land.py, src/sky_tower_orchestrator/supervisor/lane_cleanup.py, src/sky_tower_orchestrator/supervisor/lane_setup.py, src/sky_tower_orchestrator/http_server/chief_*, src/sky_tower_orchestrator/http_server/middleware.py, src/sky_tower_orchestrator/http_server/run_identity.py, src/sky_tower_orchestrator/pty_host/host.py, studio/src/main/ipc/terminal/spawnEnv.ts, studio/src/main/ipc/terminal/promptInjector.ts, studio/src/main/ipc/terminal/chiefSecret.ts, *token*, *secret*
