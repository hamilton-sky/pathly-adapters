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

Test and Quick run only the story's own tests (the person's decision, 2026-12-21: the full suite
ran three times per gate, about an hour; each PR's CI runs the full suite before merge). They run
`tests/consistency` (about 8 seconds) plus every test file this feature has added or changed since
the re-plan commit `d1e41bf` (`git diff --diff-filter=d`), so a story's new failing test is what the
test-first check sees. Each ticket's own check blocks still run the domain folders its parts touch
(for example `tests/dag_goals`, `tests/runner_supervisor`, `tests/install_skills`, the Studio tests),
and the Acceptance gate runs the story's own acceptance file. Test adds the Studio tests. Ticket 17
(its Part B, was 19) runs the full suite once, and CI runs it on every PR. These two lines use
`$(...)`, so they need bash (the conductor runs commands with `bash -c` on Linux and macOS).

Acceptance runs the tests a tester writes from `spec.md` before the build, in
`tower/features/parallel-lanes/acceptance/`. They sit outside `tests/`, so `-p tests.conftest`
loads `tests/conftest.py` as a plugin: they get its per-test temporary home and its refusal of the
developer's FSM server (checked on this machine: a probe test outside `tests/` saw a home under
`/tmp/tower-tests/`). The Test command never runs them.

Mode: `feature`
Build: `python -m build --wheel && npm --prefix studio run typecheck`
Test: `python -m pytest tests/consistency $(git diff --name-only --diff-filter=d d1e41bf -- "tests/*test_*.py") -q -x -p no:cacheprovider && npm --prefix studio run test`
Quick: `python -m pytest tests/consistency $(git diff --name-only --diff-filter=d d1e41bf -- "tests/*test_*.py") -q -x -p no:cacheprovider`
Lint: `black --check src/ tests/ && mypy src/ --ignore-missing-imports --no-strict-optional && python scripts/check_file_size.py && python scripts/check_no_mirror_reads.py && python scripts/gen_test_index.py --check && lint-imports && bandit -q -r src/ -ll -x src/sky_tower_data/ && python scripts/check_adapters.py && python scripts/check_entry_points.py`
Smoke: `python -c "import sky_tower_orchestrator.http_server.app, sky_tower_orchestrator.supervisor.terminal, sky_tower_orchestrator.supervisor.fan_out, sky_tower_orchestrator.supervisor.scheduler"`
Setup: `pip install -e ".[dev]" "import-linter==2.14" "bandit==1.9.4" && npm --prefix studio ci`
Acceptance: `python -m pytest -p tests.conftest tower/features/parallel-lanes/acceptance -q -p no:cacheprovider`
Shared: CHANGELOG.md, src/sky_tower_orchestrator/CLAUDE.md, studio/CLAUDE.md, tests/INDEX.md, tests/*/INDEX.md, scripts/file_size_baseline.txt, tests/snapshots/, src/sky_tower_orchestrator/http_server/app.py, src/sky_tower_data/core/skills/composition.yaml, src/sky_tower_data/CLAUDE.md, studio/src/main/ipc/terminal.ts
Sensitive: src/sky_tower_orchestrator/supervisor/task_footprint.py, src/sky_tower_orchestrator/supervisor/lane_git.py, src/sky_tower_orchestrator/supervisor/worktree_isolation.py, src/sky_tower_orchestrator/supervisor/lane_merge.py, src/sky_tower_orchestrator/supervisor/lane_land.py, src/sky_tower_orchestrator/supervisor/lane_cleanup.py, src/sky_tower_orchestrator/supervisor/lane_setup.py, src/sky_tower_orchestrator/http_server/chief_*, src/sky_tower_orchestrator/http_server/middleware.py, src/sky_tower_orchestrator/http_server/run_identity.py, src/sky_tower_orchestrator/pty_host/host.py, studio/src/main/ipc/terminal/spawnEnv.ts, studio/src/main/ipc/terminal/promptInjector.ts, studio/src/main/ipc/terminal/chiefSecret.ts, *token*, *secret*
