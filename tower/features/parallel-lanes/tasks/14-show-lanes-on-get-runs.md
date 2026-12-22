# Story 8: The person and the chief see the lanes

Type: task
Status: resolved
Blocked by: 02, 09, 11
Test first: yes
Level: 2
Builder: frontend
Designer: accessibility
Acceptance: python -m pytest -p tests.conftest tower/features/parallel-lanes/acceptance/test_story_8_the_person_and_the_chief_see_the_lanes.py -q -p no:cacheprovider
Touches: src/sky_tower_orchestrator/supervisor/lane_registry.py, src/sky_tower_orchestrator/supervisor/mixed_isolation.py, src/sky_tower_orchestrator/http_server/blueprints/control/runs_read.py, tests/http_api/test_run_lanes_view.py (new), tests/INDEX.md, tests/http_api/INDEX.md, studio/src/renderer/src/components/RunDetailPage/LanesTab/ (new), studio/src/renderer/src/components/RunDetailPage/RunDetailPage.tsx, studio/src/renderer/src/components/RunDetailPage/types.ts

spec.md Story 8. Re-plan (2026-12-21, the person's decision: one ticket per story): this ticket folds the old tickets (numbers 14) (the server half, `GET /runs/<run_id>`) and 15 (Studio's run page) as Part A and Part B, kept whole and in their old order. Build the parts in order. A failing check or a review finding names its part (the `### Part` heading under Done when, the `# Part` line of its check block): fix only that part. Part A is small backend work (one registry view and one route field); the builder specialty is Part B's frontend, with Part B's accessibility designer.

## Part A: Show a run's lanes on `GET /runs/<run_id>` (was 14)

Brief item 13 (the server half). The person and the chief cannot tell which tasks run now, where,
and what waits to merge.

1. `lane_registry.view(run_id) -> dict | None`: `None` when the run has no live placement and no
   merge queue; else `{"max_workers": int, "running": [{"task_id", "text" (first line, at most 80
   characters), "place": "shared"|"worktree", "path", "branch"}], "merge_queue": [{"task_id",
   "state": "waiting"|"merging"}]}`. `path` is relative to the project root; `branch` is `null` for
   a shared-tree task. `lane_registry` gains `set_max_workers(run_id, n)`, and `MixedIsolation`
   (ticket 03 Part E's `mixed_isolation.py`; ticket 02 Part B changed it too, so this ticket comes after ticket 02)
   calls it with its `max_workers` the first time it acquires for a run.
2. `runs_read.get_run_route`: add `detail["lanes"] = lane_registry.view(run_id)` (lazy import inside
   the route, per the layer rule). `GET /runs` (the list) is unchanged.
3. The chief reads it with its run token like any other `GET /runs/<run_id>` field
   (`chief_field_reads` already allows the route); check that no chief field filter drops `lanes`.

### Reference (Part A)

- spec.md § Story 8, § Interfaces, § UI
- `src/sky_tower_orchestrator/http_server/blueprints/control/runs_read.py`
- `src/sky_tower_orchestrator/http_server/chief_field_reads.py` (`("/runs/<run_id>", "GET")`)

## Part B: Show a run's lanes in Studio's run detail page (was 15)

Brief item 13 (the Studio half). `GET /runs/<run_id>` now returns `lanes` (Part A). Show it.

1. `types.ts`: `RunDetailLanes` (the shape in spec Interfaces) and `lanes?: RunDetailLanes | null`
   on `RunDetail`.
2. New `LanesTab/LanesTab.tsx` (+ `LanesTab.module.css`, `LanesTab.test.tsx`): a "Running" list
   (place badge `shared` / `worktree`, the short task id, the task text; for a worktree its path and
   branch) and a "Merge queue" list (`merging` / `waiting`), a "N of M workers" header, and the empty
   states "No task is running" and "Nothing waits to merge" (spec § UI). Lists are real `<ul>`s;
   the place badge carries text, not colour alone.
3. `RunDetailPage.tsx`: a `Lanes` tab, shown only when `detail.lanes` is not null, with the running
   count; the tab's panel renders `LanesTab`.

Re-read `RunDetailPage.tsx` right before editing it: round two's cleanup thread may have changed
the Monitor.

### Reference (Part B)

- spec.md § Story 8, § UI, § Interfaces
- `studio/CLAUDE.md` (typecheck, component layout)
- `studio/src/renderer/src/components/RunDetailPage/CostTab/` (a tab's shape)

## Not in this ticket

Each part's own list. An item that names another part of this ticket is built there, not in this part.

### Part A (was 14)

- Studio's run page: Part B.

### Part B (was 15)

- The Monitor's engine board and run list: unchanged.

## Done when

Each part keeps its own items and its own check block (its first line names the part). A check that two parts share runs once, in the first part's block, and the later part's block says so.

### Part A: Show a run's lanes on `GET /runs/<run_id>` (was 14)

- `python -m pytest tests/http_api/test_run_lanes_view.py -q -p no:cacheprovider` passes and
  covers: a run with two shared-tree tasks and one worktree task running and one task waiting to
  merge returns those entries under `lanes` with the right `place`, `path`, `branch` and queue
  `state`; a finished run and a single-spawn run return `lanes: null`; a chief's run token gets
  the same `lanes` through the Flask test client.
- All existing tests under `tests/http_api` still pass.

```check
# Part A (was 14)
$ python -m pytest tests/http_api/test_run_lanes_view.py -q -p no:cacheprovider
exit 0
prints passed
$ python -m pytest tests/http_api -q -p no:cacheprovider
exit 0
```

### Part B: Show a run's lanes in Studio's run detail page (was 15)

- `npm --prefix studio run test -- LanesTab` passes and covers: running entries with both places,
  a worktree's path and branch shown, the queue states, both empty states, and the header count.
- `npm --prefix studio run typecheck` passes.
- `npm --prefix studio run test` passes (all Studio tests).
- `python scripts/check_file_size.py` passes.

```check
# Part B (was 15)
$ npm --prefix studio run test -- LanesTab
exit 0
$ npm --prefix studio run typecheck
exit 0
$ npm --prefix studio run test
exit 0
$ python scripts/check_file_size.py
exit 0
```

## Answer

### Part A

`GET /runs/<run_id>` now carries `lanes` (null unless the run has a live placement). The view is
`supervisor/lane_view.view(run_id)`, not `lane_registry.view`: the registry is at the 400-line
limit (396 now). `lane_registry` gained `set_max_workers` / `workers`, `held(key)` and a `key` on
each placement; `MixedIsolation.acquire` records its `max_workers` (on every acquire, idempotent).

To check:

- `running` omits a task that is in the merge queue (listed there instead, as in the spec's UI
  mock), one waiting its turn in the shared tree, and a refused lease: none of them runs an agent.
- `path` is `.` for a shared-tree task.
- The view reads the registry in several locked steps, not one; a poll can be a step stale.
- No chief filter drops the field (`chief_field_reads` only judges the request).

Outside Touches: `supervisor/lane_view.py` (new); `tests/http_api/test_runs_read.py` (its exact
key set of the detail gained `lanes`, and asserts it is null).

### Part B

A `Lanes` tab on the run page (`LanesTab/`), shown only when `detail.lanes` is not null, with the
running count; if the lanes end while it is open the page shows Stages. Lists are `<ul>`s named by
their headings, place and merge state are words, a worktree's path and branch are a labelled list.

To check:

- Merge queue rows show state and short id only: the API's entries carry no text (the spec's UI
  mock draws one).
- The header's N is the running count, so a task that is merging is not in it.

Outside Touches: `RunDetailPage/RunDetailPage.test.tsx` (new, for the tab).

Tests run: only the story's files. Not run: the whole `tests/http_api` folder and the whole
Studio suite, which the Done when names (the person's decision: CI runs them).

Follow-ups: merge queue entries could carry the task text; the run page's tab buttons expose the
selected tab by `data-active` only (no `aria-selected` / `aria-pressed`), for every tab; ticket 17
documents `lanes` on `GET /runs/<id>`.

Review round 1 fixes (direct, by the lead): Part A, `lane_view.view` lists in `merge_queue` only
this run's tasks (goal-less runs share the queue keyed `""`, so another project's task showed up;
test `test_two_goal_less_runs_never_show_each_others_merge_queue`). Part B, the Lanes badges keep
their words in `--text-primary` and show the theme colour as a side stripe, since light themes'
`--yellow`/`--accent` fall under 4.5:1 as small text.
