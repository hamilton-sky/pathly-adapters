# Map: parallel-lanes

## Destination

Round three of `tower/features/chief-autopilot/` ("Round three: parallel lanes in worktrees" in
its `map.md`). When it is done, a goal's tasks run several builders at once: tasks whose declared
`files` are disjoint build side by side in the project tree, and a task that overlaps another
(or declares none, or says `Isolation: worktree`) builds in its own git worktree under
`.sky-tower/lanes/<goal>/<task>`. The supervisor proves each task in its own folder (floor, footprint,
checks), merges worktree tasks one at a time into the goal's integration branch behind
`verify.build`, lands the result in the person's working tree before the join gates, and removes
the lanes when the goal ends. Goal file claims are per goal; overlapping `loop` goals use worktrees
instead of being refused. A project's `lanes.setup` command runs once in each new worktree
before anything runs there. `goal-loop` uses mixed lanes by default; team-build can opt in. The run
page and `GET /runs/<id>` show the lanes.

**The bar.** `python -m pytest tests/dag_goals/test_parallel_lanes_acceptance.py -q -p
no:cacheprovider` passes (ticket 19 writes and runs it), and `python -m pytest tests/ -q -p
no:cacheprovider` passes in full.

## How to work this

- Plans live in `tower/features/` (root `CLAUDE.md`, "Feature plans"); once this draft is copied
  there, run the scripts with `FLOW_DIR=tower/features FLOW_TICKETS=tasks`.
- See what is ready: `python3 scripts/flow-status.py parallel-lanes`. Take the lowest numbered
  READY ticket.
- Claim: set `Status: claimed` in the ticket and save before starting.
- Resolve: write the result under `## Answer`, set `Status: resolved`, then add one line to
  Decisions so far below.
- See the graph: `python3 scripts/flow-status.py parallel-lanes --mermaid`.
- Commands live in `commands.md` (frozen). Lessons live in `learnings.md` (append only). Round one's
  `tower/features/chief-autopilot/learnings.md` (12: driving a real goal-loop run in a test) and
  round two's `tower/features/chief-autopilot-round-two/learnings.md` (06: a goal-loop run ends
  `state.status == "done"`) have the test recipes: read them first.
- Status lives only in the ticket files. This map never repeats it.
- Design is in `spec.md`. The acceptance tests of the spec's stories live in
  `tower/features/parallel-lanes/acceptance/` (commands.md `Acceptance:`); they load
  `tests/conftest.py` with `-p tests.conftest`, so they get its temporary home and its refusal of
  the developer's FSM server.
- Hard rules from `CLAUDE.md`: 400-line ratchet (`scripts/check_file_size.py`; files at or near 400
  are named in each ticket), layer rule `db -> runner -> supervisor -> http_server` with lazy
  imports inside routes, unique test basenames and `python scripts/gen_test_index.py` after adding
  tests. CI runs `bandit -r src/ -ll -x src/sky_tower_data/`: git is run with an argv list, never a
  shell string, never `# nosec`.
- Do not touch the files of round two's cleanup tickets 26-29 (stalls to the person, Studio chief
  tab, consult UI, their docs), built in another thread. Tickets 15 and 17 re-read the files they
  share with that thread just before editing.
- The person's standing rule (2026-10-29): a ticket whose `Touches:` misses a file it plainly needs
  may be fixed by the session with a takeover reset or `replan-prompt repair`, telling the person
  each time.

## Round three tickets and the brief

| Ticket | Brief item |
|---|---|
| 01 footprint in the task proof | 1 |
| 02 goal-keyed file claims | 2 |
| 03 server lanes | 3 |
| 04 refuse a decompose task without files | 4 |
| 05 the spawn's folder (server) | 5 |
| 06 the spawn hosts keep the main project root | 5 |
| 07 real `WorktreeIsolation` | 6 |
| 08 mixed lanes per task | 7 |
| 09 prove a worktree task in its worktree | 8 |
| 10 fan-in | 9 |
| 11 land the goal; `goal-loop` uses mixed lanes | 10, 7 (the default) |
| 12 across goals | 11 |
| 13 cleanup | 12 |
| 14 lanes on `GET /runs/<id>` | 13 |
| 15 lanes in Studio's run page | 13 |
| 16 team-build lanes | 14 |
| 17 docs | 15 |
| 18 `lanes.setup` in each new worktree | the person's later `Decided:` line |
| 19 acceptance | 15 |

## Decisions so far

- Planning — outside facts relied on (all fetched 2026-12-21):
  - `git worktree add -B` resets the branch to the commit-ish; `add` refuses a branch checked out
    in another worktree; `remove` refuses an unclean worktree without `--force` and a locked one
    without `--force` twice; `lock` prevents pruning, moving and deleting; `list --porcelain`
    prints `worktree`, `HEAD`, `branch`, `locked`, `prunable` records separated by blank lines.
    docs: https://git-scm.com/docs/git-worktree
  - Plain `git apply` changes only files, never the index; `--check` tests without applying;
    `--3way` implies `--index`. docs: https://git-scm.com/docs/git-apply
  - `git diff --binary` outputs a binary diff `git apply` can apply. docs:
    https://git-scm.com/docs/git-diff
  - `git commit-tree` creates a commit object from a tree and `-p` parents and prints its id.
    docs: https://git-scm.com/docs/git-commit-tree
  - `$GIT_COMMON_DIR/info/exclude` holds patterns specific to one repository that are not shared.
    docs: https://git-scm.com/docs/gitignore
  - `git merge --no-commit` cannot stop a fast-forward, so `--no-ff` is needed; `git merge --abort`
    restores the pre-merge state. docs: https://git-scm.com/docs/git-merge
  - Concurrent `git gc` carries a low risk of deleting an object another process has not yet
    referenced. docs: https://git-scm.com/docs/git-gc
  - `git diff --name-only` shows only the name of each changed file; `--diff-filter=U` selects
    only unmerged files ("you must complete the merge before it can be committed"), so
    `git diff --name-only --diff-filter=U` during a stopped merge lists the conflicting paths
    (ticket 07's `lane_git`, used by ticket 10). docs: https://git-scm.com/docs/git-diff
  - `git for-each-ref <pattern>` shows only refs matching a pattern by `fnmatch(3)` or literally
    "from the beginning up to a slash"; `%(refname:short)` prints the non-ambiguous short name, so
    `for-each-ref --format=%(refname:short) refs/heads/tower/<goal>/` lists that goal's lane
    branches as `tower/<goal>/...` (ticket 07, used by ticket 13). docs:
    https://git-scm.com/docs/git-for-each-ref
  - `git update-ref <ref> <new-oid>` stores the object id in the ref; `git update-ref -d <ref>`
    deletes it (verifying the old value only when one is given) (ticket 07, used by tickets 11 and
    13 for `refs/tower/<goal>/base`). docs: https://git-scm.com/docs/git-update-ref
  - A ref name needs at least one `/` and no component starting with `.`; the category after
    `refs/` is "not restricted", so `refs/tower/<goal>/base` is a valid name outside `refs/heads`
    (no branch, no reflog by default). docs: https://git-scm.com/docs/git-check-ref-format
- Planning — the machine has git 2.43.0.
- Planning — the person decided (2026-12-21) to add a per-worktree setup command, the app
  setting `lanes.setup` (unset = skip), run once in each new lane worktree and in the integration
  worktree before any agent or `verify.build`; a failure parks for the person with the output.
  Ticket 18; spec Story 10 and Decisions "Lane setup". It closes the earlier open question about
  worktrees without installed dependencies.

## Open questions

- The person re-measures one real loop goal with claude on their machine (worktree cwd, the
  `## Your working folder` note, landing); the acceptance test uses fake agents only.
- 01 — a loop task's attempt is failed with a `## Footprint` section when it changes a path outside its `files`, the `files` of overlapping tasks, the board home and the builder's own writes; a stray that no task declared, changed while windows overlap, is charged to every overlapping task, and the text tells the agent to undo only its own changes
- 01 — a stray a lone attempt was charged with stays charged on later attempts until it is back as it was (in-process record; overlapped strays are not carried), and `proof.tree.snapshot` clears skip-worktree/assume-unchanged on its index copy so they cannot hide an edit
- 01 — a carried footprint stray is dropped once another task changed the path between attempts or the task's own files cover it; footprint names are capped at 20 and control-escaped; snapshot keeps skip-worktree bits only for absent entries in a sparse checkout
- 01 — a self-reported failed attempt is not proven but its strays are carried; a carried path is dropped as taken over only when another task window opened between attempts; carry record bounded at 1000 tasks.
- 01 — round 3 review: a lone attempt's strays are recorded on every exit that skips the proof (self-reported failure, park, raised spawn); a carried path is taken over only by a task that opened between attempts and declares it.
- 01 — round 4 review: `proof.tree.guard` reads git's state outside the tree (effective config, info/exclude, info/attributes, the excludes file, entries a sparse checkout hides); a declaring task's footprint charges each part that changed since its window opened, kept across a lone attempt's retries until put back; `_declared` moved to `task_footprint.py`.
- 01 — round 5 review: `tree.guard` also digests ignored untracked `.gitignore` files (a self-ignoring one is charged); a declaring attempt with a before snapshot that git cannot diff from (broken index, pruned snapshot) is charged with `UNREADABLE`, and its before snapshot is kept for a retry that cannot take its own; guard drift is compared even when the diff fails.
- 01 — round 6 review: `tree.guard` lists only ignored `.gitignore` files outside folders git already ignores (`ls-files --directory`), digests only the `core.`/`filter.`/`index.`/`extensions.` config, and `_drift` skips an ignored `.gitignore` the covering paths cover.
- 01 — round 7 review: an ignored `.gitignore` in a tool-cache folder (any depth) or holding a tool's exact marker is not charged; `changes_or_none`/`diff_text_or_none` pass `--ignore-submodules=none`.
- 01 — round 8 review: the tool-folder exemption for a self-ignoring `.gitignore` lives in `tree.guard` (`_tool_folder`): own parent folder only, by name or by a `pyvenv.cfg`/`CACHEDIR.TAG` beside it; marker bodies no longer count.
- 03 — server lanes: `lane_groups.derive` (overlap/client-lane groups over ready+running, named by a running task's lane), scheduler one task per lane via `assign_lanes`; `lane_workspace` run-id binding puts `cwd`+`project_root` in TERMINAL_SPAWN; both spawn hosts use `project_root`; real `WorktreeIsolation` over `lane_git`; `MixedIsolation` (+ optional `project_root`) with `lane_registry`; `mixed` in the vocab
- 03 — round 2 review: the shared-tree choice is atomic (`lane_registry.claim_shared`); a task that must share the tree beside an overlapping one waits on its worker thread (`wait_turn`); `isolation.py` re-exports the strategies lazily (`__getattr__`); an existing integration branch is never reset.
- 03 — round 3: scheduler_loop releases leases still in flight after an abort (no leaked lane_registry placements); a symlink at a lane path is never a worktree
- 03 — round 5: a task waiting its turn (lane_registry.wait_turn) returns False when its placement is released or stop() is set, and _worker re-checks abort before the spawn
- 04 — a planner run's task without `files` (absent/null/[]/blank) is a 422 `task declares no files` after the check-block refusal; `decompose_refusal`'s `files` defaults to a not-judged sentinel so `edit_refusal` is unchanged; the fragment makes `files` required and `lane` optional
- 09 — a task is proven in `lane_workspace.folder(run_id, root)`; `lane_merge.wrap` (around the proof, given the drain's isolation) commits a proven worktree task, merges it `--no-ff --no-commit` into the integration worktree under the goal's merge lock and the drain's worktree lock, runs `verify.build`, commits `tower: merge task <id>`; conflict/red -> abort + `## Merge`, recut once, then park (`lane_registry.park`, `fan_out` abort, `orchestrator_stage` parks `lane_merge` with an escalation)
- 09 (round 1) — lane_merge commits the proven tree itself (commit-tree on the cut), parks on an integration head the supervisor did not vouch for, fails a worktree attempt that wrote into the project tree, drops exempt paths from the merge.
- 09 (round 2) — the supervisor's merge is plumbing through `lane_git.sealed` (scratch git dir: no repo config, hooks, drivers); every lane git command runs with `core.hooksPath` off; integration heads/bases are vouched only after the supervisor's own merge or an acquire watched by `lane_merge.guard` (drain wraps the isolation), never read from `refs/tower/<goal>/base`
- 09 (round 3) — an acquire vouches a refresh only when it cut a worktree and the tip/base before it were the vouched pair (`lane_registry.look`); `verify.build` runs in a temporary checkout of the merged tree from git objects, without the worktree lock, and the merge is redone on a head an acquire refreshed meanwhile
- 11 — `lane_land.land` applies the vouched base..head of `tower/<goal>/integration` to the project tree (sealed `diff --binary --no-textconv`, `apply --check`, plain `apply`) at the end of `fan_out._drain` unless aborted/parked; a refusal parks `lane_landing` (park record `kind`, `orchestrator_stage` takes it); landed heads remembered per integration worktree; `goal-loop` is `isolation: mixed`
- 02 — goal file claims are keyed by goal id (`supervisor/goal_claims.claim`, moved out of `start_goal_run`); `single`/`team` overlap → `project_busy` with holder = the other goal; `loop` goals `file_claims.register` without the check and skip the board-lock refusal; `MixedIsolation` counts other goals' active claims as running shared-tree footprints, so overlapping loop tasks build in worktrees
- 13 — `supervisor/lane_cleanup` removes a goal's lanes after a clean drain and from the goal claim's release (given `on_done`'s result; `lane_landing` keeps the integration branch, other parks keep all), sweeps at server start; an integration branch this process never vouched is kept by a run's end
- 14 — `GET /runs/<id>` `lanes` is `supervisor/lane_view.view` (null without a live placement; merging, waiting-turn and refused tasks are not in `running`); the run page has a `Lanes` tab (`LanesTab/`)
- 16 — a parallel state with no ready task and nothing unlanded runs its one agent (`fan_out_frontier.nothing_to_drain`, not for `goal-loop`); team-build opts in by a project flow row; `lane_land.pending` keeps a resumed landing park on the drain
- 18 — `lanes.setup` (`supervisor/lane_setup.py`) runs in each new task and integration worktree and in `verify.build`'s temporary checkout (`lane_build.py`); a failure or a git-visible leftover parks `lane_setup`; `lane_registry.refused` returns `{kind, reason, ...}`
- 17 (Part A) — the living docs describe parallel lanes; (Part B) stays open on three bugs: the supervisor's info/exclude write is charged to a shared task, and two lane-isolation serialisations (ticket Answer, Attempt 1)
- 17 (bug fixes) — every drain writes the `info/exclude` line before any task starts; in `lane` a task with no `files` runs alone (`lane_groups.derive_exclusive`) and `max_concurrency` counts running lanes; Part B passes (full suite left to CI)
- 20 resolved: resumed and retried runs remove their lanes; an aborted run spawns, cuts, proves and merges nothing new (abort_gate); lanes never `git worktree prune`.
- 21 resolved: without worktrees mixed uses derive_exclusive and waits for an earlier goal's claim; goal claim is atomic; goal-less merges queue per run; parked or blocked tasks start no builder.
- 22 resolved: refresh merge sealed (`lane_refresh`), verify.build refuses outside symlinks, a restart parks unlanded work `lane_landing`.
- 23 resolved: files naming the root mean everything; lanes.setup runs off the scheduler thread without the worktree lock, once per worktree, and its git config is not charged to footprints.
- 24 resolved: a duplicate goal start is refused `board_busy`, goals/stop stops only the goal's own run (`goal_stop`), merge-queue rows carry text, run page tabs are ARIA tabs, CI runs the acceptance folder.
