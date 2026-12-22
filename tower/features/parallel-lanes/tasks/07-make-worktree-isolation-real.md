# Make `WorktreeIsolation` real: a git worktree per task, cut from the goal's integration head

Type: task
Status: parked (folded into 03)
Blocked by: —
Test first: yes
Level: 3
Builder: backend
Touches: src/sky_tower_orchestrator/supervisor/lane_git.py (new), src/sky_tower_orchestrator/supervisor/worktree_isolation.py (new), src/sky_tower_orchestrator/supervisor/isolation.py, .gitignore, tests/runner_supervisor/test_worktree_isolation.py (new), tests/runner_supervisor/test_isolation.py, tests/INDEX.md, tests/runner_supervisor/INDEX.md

Brief item 6. `WorktreeIsolation` in `src/sky_tower_orchestrator/supervisor/isolation.py` raises `NotImplementedError("P3")`
and its docstring promises a private DB and port, which this round does not do (the DB and server
stay shared). Build it.

1. New `supervisor/lane_git.py`, the one home of every git command lanes run (spec Design), so
   tickets 10, 11 and 13 call it instead of running git themselves. Each runs with an argv list in
   a given folder (commits with `-c user.name=Sky-Tower -c user.email=tower@localhost`, so a repo
   with no identity still works) with the repo-redirecting variables scrubbed (reuse
   `proof.tree._git_run`, do not copy it), returning the completed process or None:
   - worktree: `add -B`, `remove --force`, `lock`, `unlock`, `list --porcelain`, `prune`;
   - refs and branches: `rev-parse`, `update-ref` (set and `-d`), `branch -D`, a branch list by
     prefix (`for-each-ref --format=%(refname:short) refs/heads/tower/<goal>/`);
   - commits: `add -A` + `commit` (with `--allow-empty` off: "nothing to commit" is a result, not
     an error), `commit-tree`;
   - merges: `merge --no-ff` (with and without `--no-commit`), `merge --abort`, and the conflicting
     paths (`diff --name-only --diff-filter=U`);
   - patches: `diff --binary <a> <b>`, `apply --check`, `apply` (patch text on stdin);
   - `ensure_excluded(root)`, which adds the line `.sky-tower/lanes/` once to
     `$(git rev-parse --git-common-dir)/info/exclude`.
   The Done when tests exercise each group once on a temporary repo.
2. New `supervisor/worktree_isolation.py`, `WorktreeIsolation(goal_id, project_root, max_workers=4)` implementing
   the `Isolation` protocol. Names: `<goal>`/`<task>` = first 8 characters of the ids.
   - The integration base, on the goal's first `acquire` (after `ensure_excluded`, so no lane
     folder is ever in a snapshot): `snapshot = proof.tree.snapshot(root)`,
     `base = git commit-tree <snapshot> -p HEAD -m "tower: base of <goal>"`; the integration
     worktree `<root>/.sky-tower/lanes/<goal>/integrate` on branch `tower/<goal>/integration` at
     `base`. Before each later new worktree, refresh it: a new snapshot commit whose parent is the
     previous base is merged into the integration worktree (`--no-ff`), so a worktree task sees the
     project tree's work done since (spec Decisions, "Integration head"). Keep the latest base in
     the ref `refs/tower/<goal>/base` (`git update-ref`), so a later drain of the same goal reuses
     the existing integration worktree and ticket 11 lands `refs/tower/<goal>/base..integration`.
     A refresh that conflicts is aborted and `acquire` raises
     `LaneMergeConflict` (a new exception in this module; ticket 08 turns it into a refused lease,
     ticket 10 parks the run on it).
   - `acquire(task, state)`: `git worktree add -B tower/<goal>/<task> <root>/.sky-tower/lanes/<goal>/<task>
     <integration head>`, then `git worktree lock`; returns `TaskWorkspace(cwd=<worktree>,
     env=<the shared DB path and FSM port, as LaneIsolation>, lease_id=<task id>)`. Idempotent: an
     `acquire` of a task whose worktree exists (a retry) returns the same workspace without
     recreating it.
   - `recut(task_id)`: this ticket builds it (ticket 10 only calls it). It marks the task so its
     next `acquire` unlocks and removes the task's worktree (`worktree remove --force`), and
     re-adds it with `add -B` on the same branch at the current integration head, then locks it;
     the mark is cleared by that `acquire`. A `recut` of a task with no worktree is a no-op.
   - `release(ws, success)`: unlock; on success nothing more (ticket 10 merges, ticket 13
     removes); on failure keep the worktree for inspection.
   - `max_concurrency(ready_lanes)`: the configured `max_workers` (default 4).
   - When `root` is not the top of a git work tree with a commit, `usable(root)` is False and
     `acquire` raises `WorktreeUnavailable`; ticket 08 falls back on it.
3. `isolation.py`: the stub goes; `WorktreeIsolation` stays importable from `isolation` (import it
   from the new module at the bottom of `isolation.py`), and the docstrings say the DB and server
   are shared and point at this feature, not at `tower/plans/comms-board/...`.
4. Add `.sky-tower/lanes/` to this repo's `.gitignore`.

## Not in this ticket

- Choosing which tasks get a worktree: ticket 08. Merging: ticket 10. Landing: ticket 11. Removing
  worktrees and branches at goal end: ticket 13.

## Done when

- `python -m pytest tests/runner_supervisor/test_worktree_isolation.py -q -p no:cacheprovider`
  passes and covers, on a real temporary git repo: the first `acquire` creates the integration
  worktree and branch from a base commit that holds an uncommitted and an untracked file of the
  project tree, and the task worktree with that content; `git worktree list --porcelain` shows the
  task worktree locked; a second `acquire` of the same task returns the same `cwd` without
  recreating it; after the integration branch gains a commit, `recut(task)` then `acquire(task)`
  returns the same `cwd` whose worktree `HEAD` is the new integration head and which no longer
  holds a file the task had written there, and a further `acquire` does not recreate it again;
  after the project tree gains a file, a new task's worktree has it (refresh);
  `.sky-tower/lanes/` is in `info/exclude` exactly once and `git status --porcelain` of the project
  does not list it; a non-repo folder raises `WorktreeUnavailable`; the project's `HEAD`, index and
  branch are unchanged throughout; `lane_git` merges a clean branch with `--no-ff --no-commit`,
  reports the conflicting paths of a planted conflict and leaves the tree as before after
  `merge --abort`; `update-ref` sets and `-d` deletes `refs/tower/<goal>/base`; the branch list
  of a goal returns its `tower/<goal>/...` branches and not another goal's; and a `diff --binary` patch passes `apply --check` on a clean tree and fails it
  on a tree that changed the same line.
- `python -m pytest tests/runner_supervisor/test_isolation.py -q -p no:cacheprovider` passes, each of
  its `TestWorktreeIsolation` stub tests rewritten in place to assert the real behaviour (none
  deleted: the floor guard fails a deleted test).
- `python scripts/check_file_size.py` passes.

```check
$ python -m pytest tests/runner_supervisor/test_worktree_isolation.py -q -p no:cacheprovider
exit 0
prints passed
$ python -m pytest tests/runner_supervisor/test_isolation.py -q -p no:cacheprovider
exit 0
$ python scripts/check_file_size.py
exit 0
```

## Reference

- spec.md § Design, § Decisions ("Integration head", "Ignoring `.sky-tower/lanes/`"), § Interfaces
- map.md § Decisions so far (the git docs relied on)
- `src/sky_tower_orchestrator/proof/tree.py` (`snapshot`, `_git_run`, `_is_top`)

## Answer
