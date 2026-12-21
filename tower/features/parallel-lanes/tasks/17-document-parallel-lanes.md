# Document parallel lanes in the living docs

Type: task
Status: open
Blocked by: 04, 06, 12, 13, 14, 15, 16, 18
Test first: no
Level: 1
Builder: docs
Touches: CLAUDE.md, src/sky_tower_orchestrator/CLAUDE.md, studio/CLAUDE.md, docs/WHAT_IS_SKY_TOWER.md, CHANGELOG.md

Brief item 15 (docs). The living docs still say worktrees are a stub and parallelism is all or
nothing. Verify each claim against the code and change only what is stale (root `CLAUDE.md`,
"Documentation sync"):

1. Root `CLAUDE.md`, "Comms board": the sentence "Only **P3** (parallel: across-goal lanes →
   worktree fan-in) remains" becomes a short description of what shipped (mixed lanes in
   `goal-loop`, worktrees under `.sky-tower/lanes/`, fan-in behind `verify.build`, landing as
   uncommitted changes, the per-worktree `lanes.setup` command, team-build opt-in) and points at `src/sky_tower_orchestrator/CLAUDE.md`. The
   "Ground truth" paragraph names the per-task footprint check beside the floor scan.
2. `src/sky_tower_orchestrator/CLAUDE.md`: the fan-out diagram and module list (`lane -> 
   AuditedLaneIsolation`, `file_claims.py`, the `parallel_states` vocabulary and its `worktree`
   warning, the "WorktreeIsolation is still a stub" sentences); add the new modules (spec § Design),
   the `TERMINAL_SPAWN.project_root` key, the `lane_merge` / `lane_landing` / `lane_setup` park kinds, the
   `lanes` field of `GET /runs/<run_id>`, the decompose `files` refusal, the start-up sweep, and how
   the person deletes a branch left for them; the `lanes.setup` setting (ticket 18: a command run
   once in each new lane worktree and in the integration worktree, unset means skip, what it
   writes must be git-ignored, a failure parks the run) and how to set it
   (`PUT /db/settings/lanes.setup`), next to `verify.build`.
3. `studio/CLAUDE.md`: `registerRunner`'s `projectRoot` argument and `SKY_TOWER_PROJECT_ROOT` in
   `buildSpawnEnv`; the run page's Lanes tab.
4. `docs/WHAT_IS_SKY_TOWER.md`: lead with the headless-board framing; one short paragraph on several
   builders at once (shared tree vs own worktree, the supervisor merges, no agent resolves a
   conflict).
5. `CHANGELOG.md`: one entry for the round, in the file's existing style.

Re-read each file right before editing it: round two's cleanup tickets 26-29, in another thread,
may have changed the same docs (their docs ticket). Do not rewrite their lines.

## Not in this ticket

- Records (`tower/features/*/SPEC.md`, archived features, walkthroughs): never synced.

## Done when

- The docs check below prints `docs ok`: the root `CLAUDE.md` no longer says "Only **P3**" and
  names `.sky-tower/lanes/` and `lanes.setup`; `src/sky_tower_orchestrator/CLAUDE.md` no longer says "still a stub" and
  names every new module of spec § Design, `sweep_lanes`, the `lane_merge`, `lane_landing` and
  `lane_setup` park kinds, the `lanes.setup` setting, `TERMINAL_SPAWN` and `SKY_TOWER_PROJECT_ROOT`; `studio/CLAUDE.md` names
  `SKY_TOWER_PROJECT_ROOT` and the Lanes tab; `docs/WHAT_IS_SKY_TOWER.md` mentions worktrees; and
  `CHANGELOG.md` has a `parallel-lanes` entry. When it fails it prints `stale:` and the items.
- `python scripts/check_adapters.py` passes (no adapter doc drift).
- The reviewer checks that each new sentence matches the function it names (prose, no command).

```check
$ python -c "from pathlib import Path as P; r=P('CLAUDE.md').read_text(encoding='utf-8'); o=P('src/sky_tower_orchestrator/CLAUDE.md').read_text(encoding='utf-8'); s=P('studio/CLAUDE.md').read_text(encoding='utf-8'); w=P('docs/WHAT_IS_SKY_TOWER.md').read_text(encoding='utf-8'); c=P('CHANGELOG.md').read_text(encoding='utf-8'); bad=[n for n, ok in [('root P3 line', 'Only **P3**' not in r), ('root lanes', '.sky-tower/lanes/' in r), ('orchestrator stub', 'still a stub' not in o), ('park kinds', 'lane_merge' in o and 'lane_landing' in o and 'lane_setup' in o), ('setup setting', 'lanes.setup' in o and 'lanes.setup' in r), ('modules', all(m in o for m in ['task_footprint', 'lane_groups', 'lane_workspace', 'lane_git', 'worktree_isolation', 'mixed_isolation', 'lane_registry', 'lane_land', 'lane_cleanup', 'lane_setup.py', 'sweep_lanes'])), ('spawn key', 'TERMINAL_SPAWN' in o and 'SKY_TOWER_PROJECT_ROOT' in o), ('studio env', 'SKY_TOWER_PROJECT_ROOT' in s and 'Lanes' in s), ('what is sky tower', 'worktree' in w), ('changelog', 'parallel-lanes' in c)] if not ok]; print('docs ok' if not bad else 'stale: ' + ', '.join(bad)); raise SystemExit(1 if bad else 0)"
exit 0
prints docs ok
$ python scripts/check_adapters.py
exit 0
```

## Reference

- spec.md (all), map.md § Decisions so far
- root `CLAUDE.md` § "Documentation sync"

## Answer
