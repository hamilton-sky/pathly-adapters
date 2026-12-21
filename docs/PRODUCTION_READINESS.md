# Sky Tower Adapters Production Readiness

> **Refreshed 2026-07-01 (v2.18.1):** CI confirmed (6 GitHub Actions workflows); Codex local marketplace, Antigravity adapter, and comms-board features (Board→Goals→Task-DAG, context-retrieval, memory consolidation, goal-stop) are shipped; 2.17–2.18 added structured summaries + depth formats, hierarchical chunked retrieval, DB-backed fragment composition, and the CommandCenter board UI. Studio installer code-signing remains still-needed.

Release criteria for sky-tower. Until these gates are met, describe
sky-tower publicly as a public beta / technical preview.

> **Framing:** Sky Tower's primary surface is **board-driven headless orchestration** (Studio Start
> → supervisor drives the FSM / goal executors; interactive `/tower` slash-commands are
> secondary). The install/adapter gates below are necessary but not sufficient — readiness of
> the primary runner/board path is tracked in *Runner / Board Readiness* below.

## Release Position

sky-tower is currently at **version 3.0.0**:

- Stable for the core install path (`--dry-run`, `--apply`, `--uninstall`) with
  full rollback on failure.
- Supported for Claude Code, Codex, Copilot, and Antigravity (Gemini CLI).
- Copilot destination paths follow the VS Code Copilot agent spec and may
  require `--repair` after a VS Code update.
- Antigravity model names (`gemini-2.5-pro`, `gemini-2.5-flash`) are
  placeholders until verified against a live binary install.
- Not yet adapter-based for Cursor, Windsurf, BMAD, or generic prompts.

## Claude Code Install Checks

Required before calling the release production-ready:

- Install scripts work on macOS, Linux, and Windows.
- `src/sky_tower_data/adapters/claude/.claude-plugin/plugin.json` parses as valid JSON.
- Plugin manifest validates against the Claude Code plugin schema.
- Smoke tests confirm every documented skill exists under `~/.claude/skills/`
  after install.
- Smoke tests confirm every README command maps to a real installed skill.
- Clean-machine smoke run for Claude Code install and uninstall.
- `--repair` correctly re-installs Sky Tower-owned files that were modified or
  deleted.

## Codex Readiness

Done:

- `src/sky_tower_data/adapters/codex/.codex-plugin/plugin.json` committed.
- Public Codex marketplace metadata at `.agents/plugins/marketplace.json`.
- `tower-setup codex --apply` creates the Codex local marketplace files and refreshes the local marketplace through the Codex CLI when available.

Still needed:

- Test local plugin install in a clean Codex environment.
- Confirm how Codex displays the skill prompts in the current app build.
- Add Codex-specific install screenshots or exact UI steps once verified.
- Keep docs clear that Codex uses natural-language skill prompts, not
  `/tower` slash commands in current builds.
- Clean-machine smoke run for Codex local marketplace install.

## Copilot Readiness

- Copilot destination paths follow the VS Code Copilot agent spec.
- `tower-setup copilot --apply` installs agent files as Copilot custom
  instructions.
- May require `--repair` after a VS Code update changes the agent spec path.
- Invocation syntax varies by VS Code / Copilot version — document verified
  steps after testing.

## Antigravity Readiness

Done:

- `src/sky_tower_data/adapters/antigravity/` committed with `_meta/` YAML files.
- `tower-setup antigravity --apply` is wired in `install_cli/orchestrate.py` (`ALLOWED_HOSTS`)
  and `install_cli/detect.py` (detects `~/.gemini/antigravity-cli/`).
- `antigravity` added to `_KNOWN_ADAPTERS` in FSM validator (`sky_tower_orchestrator/fsm/state.py`).

Still needed:

- Verify actual Antigravity binary install path and confirm
  `~/.gemini/antigravity-cli/` is the correct detection path.
- Confirm model names (`gemini-2.5-pro`, `gemini-2.5-flash`) against live binary.
- Clean-machine smoke run for Antigravity install and uninstall.
- Document hook surface coverage for Antigravity (hooks.json equivalent, if any).

## tower-setup Flags

Required before production-ready:

- `--dry-run` never writes any files.
- Dry-run output shows: detected hosts, Sky Tower version, planned adapter writes,
  existing files that would be replaced, final start command per host.
- `--apply` is the only flag that mutates host config.
- `--repair` overwrites only Sky Tower-owned files (tracked in manifest).
- `--force` overwrites all files, including non-Sky Tower-owned.
- `--uninstall` removes all Sky Tower-owned files with no orphan residue.
- Unsupported or missing hosts produce useful next steps, not a crash.

## Runner / Board Readiness (primary surface)

The headless runner + Command Center board is Sky Tower's primary runtime; release gates for it:

- Studio **Start** drives a flow end-to-end headlessly (`/runner/start` → supervisor → visible PTY per stage → `/complete_stage`), with Pause/Resume/Abort working.
- A goal **decompose → executor run** (`single`/`loop`/`team`) completes and writes task rows + artifacts to the board.
- Every stage prompt is composed server-side (skill body + fragments) and injected via argv — no reliance on disk-installed skill files for runner mode.
- `goal-stop` (`POST /comms/goals/stop`) cleanly terminates an in-progress goal run.
- Clean-machine smoke run: Studio launches, starts the FSM server, and drives one full pipeline.

## Package Build and Publish

Required before production-ready:

- `python -m build` produces a wheel with all `sky_tower_data/` assets included.
- `pip install dist/sky-tower-*.whl` in a fresh venv:
  - `tower-setup --version` works.
  - `tower-setup --dry-run` reports detected hosts without error.
  - All `sky_tower_data/` resources are readable from installed wheel.
  - No command depends on the source checkout path.
- `twine upload dist/*` succeeds for PyPI release.
- PyPI package name `sky-tower` reserved.

## Studio Installer Signing

Required before broad distribution (not yet done — infrastructure exists, secrets not filled in):

### Windows

- Obtain a code-signing certificate (EV certificate recommended; without EV the
  first-run SmartScreen warning persists until sufficient reputation is built).
- Export as `.pfx`, base64-encode it.
- Add two GitHub repository secrets:
  - `WIN_CSC_LINK` — base64-encoded `.pfx`
  - `WIN_CSC_KEY_PASSWORD` — password for the `.pfx`
- Uncomment the two `CSC_*` lines in `.github/workflows/studio-release.yml` under
  the "Package and publish (Windows)" step.
- Verify the signed `.exe` shows a publisher name in the SmartScreen dialog.

### macOS

- Enroll in the Apple Developer Program (USD 99/year).
- Create a "Developer ID Application" certificate in Keychain Access.
- Export → base64-encode.
- Create an app-specific password at `appleid.apple.com`.
- Add five GitHub repository secrets:
  - `MAC_CSC_LINK`, `MAC_CSC_KEY_PASSWORD` — certificate
  - `APPLE_ID`, `APPLE_APP_SPECIFIC_PASSWORD`, `APPLE_TEAM_ID` — notarization
- Remove `CSC_IDENTITY_AUTO_DISCOVERY: false` from the macOS step in
  `studio-release.yml`.
- Verify the packaged `.dmg` passes `spctl --assess --type open --context context:primary-signature`.

### Current status without signing

Users on Windows see the **"Windows protected your PC — Unknown Publisher"**
SmartScreen block. Users on macOS see **"cannot be opened because Apple cannot
check it for malicious software"** and must navigate to System Settings to
override it. Both are significant friction for first-run adoption.

---

## Marketplace Manifests

Required before production-ready:

- `src/sky_tower_data/adapters/claude/.claude-plugin/plugin.json` parses as valid JSON.
- `src/sky_tower_data/adapters/codex/.codex-plugin/plugin.json` parses as valid JSON.
- `.agents/plugins/marketplace.json` parses as valid JSON.
- All three manifests are validated in CI.

## Naming

Public brand: `Sky Tower`
Python distribution: `sky-tower`
CLI command: `tower-setup`

Before publishing broadly:

- Check PyPI package name `sky-tower` availability.
- Keep uninstall cleanup scoped to Sky Tower-owned files only.

## Multi-Tool Adapters

Use `docs/INSTALLER_DESIGN.md` as the long-term architecture, but do not block
the beta release on future adapters.

Adapter work should begin when there is real demand for:

- Cursor rules.
- Windsurf rules.
- BMAD chat modes.
- Generic copy-paste prompts.

## Quality Gates

Required before production-ready:

- `pytest -q` passes.
- GitHub Actions green on Python 3.11, 3.12, and 3.13.
- **Studio CI green on every PR** — `npm run typecheck` (renderer + main process)
  and `npm run test` (Vitest) must pass. Workflow: `.github/workflows/studio-ci.yml`.
- Plugin manifests parse as valid JSON.
- Install scripts pass dry-run or temp-home smoke tests.
- README start commands are covered by skill existence checks.
- Security and reliability notes are current.
- Public known-limitations section exists in README.
- **Windows installer is code-signed** — no "Unknown Publisher" SmartScreen block.
- **macOS installer is signed and notarized** — passes `spctl --assess` without
  user override. See "Studio Installer Signing" section above for steps.

Recommended:

- Changelog for every public release.
- Version tag before large restructuring.
- Example walkthroughs:
  - Claude Code install + first `/tower help`.
  - Codex local marketplace install + first `Use Sky Tower help`.

## Security Notes

Before broad distribution, make these explicit in README:

- Install scripts write to user-level AI tool config directories.
- Hook setup modifies Claude Code settings only when the user runs the hook
  setup script.
- No production source files are modified by install scripts.
- No network access is required after the repository is cloned.
- `--repair` and `--force` are explicit opt-in — default install never
  overwrites non-Sky Tower-owned files.
