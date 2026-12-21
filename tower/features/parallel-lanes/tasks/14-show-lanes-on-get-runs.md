# Show a run's lanes on `GET /runs/<run_id>`

Type: task
Status: open
Blocked by: 10, 11, 12
Test first: yes
Level: 2
Builder: backend
Acceptance: python -m pytest -p tests.conftest tower/features/parallel-lanes/acceptance/test_story_8_the_person_and_the_chief_see_the_lanes.py -q -p no:cacheprovider
Touches: src/sky_tower_orchestrator/supervisor/lane_registry.py, src/sky_tower_orchestrator/supervisor/mixed_isolation.py, src/sky_tower_orchestrator/http_server/blueprints/control/runs_read.py, tests/http_api/test_run_lanes_view.py (new), tests/INDEX.md, tests/http_api/INDEX.md

Brief item 13 (the server half). The person and the chief cannot tell which tasks run now, where,
and what waits to merge.

1. `lane_registry.view(run_id) -> dict | None`: `None` when the run has no live placement and no
   merge queue; else `{"max_workers": int, "running": [{"task_id", "text" (first line, at most 80
   characters), "place": "shared"|"worktree", "path", "branch"}], "merge_queue": [{"task_id",
   "state": "waiting"|"merging"}]}`. `path` is relative to the project root; `branch` is `null` for
   a shared-tree task. `lane_registry` gains `set_max_workers(run_id, n)`, and `MixedIsolation`
   (ticket 08's `mixed_isolation.py`; ticket 12 changed it too, so this ticket comes after 12)
   calls it with its `max_workers` the first time it acquires for a run.
2. `runs_read.get_run_route`: add `detail["lanes"] = lane_registry.view(run_id)` (lazy import inside
   the route, per the layer rule). `GET /runs` (the list) is unchanged.
3. The chief reads it with its run token like any other `GET /runs/<run_id>` field
   (`chief_field_reads` already allows the route); check that no chief field filter drops `lanes`.

## Not in this ticket

- Studio's run page: ticket 15.

## Done when

- `python -m pytest tests/http_api/test_run_lanes_view.py -q -p no:cacheprovider` passes and
  covers: a run with two shared-tree tasks and one worktree task running and one task waiting to
  merge returns those entries under `lanes` with the right `place`, `path`, `branch` and queue
  `state`; a finished run and a single-spawn run return `lanes: null`; a chief's run token gets
  the same `lanes` through the Flask test client.
- All existing tests under `tests/http_api` still pass.

```check
$ python -m pytest tests/http_api/test_run_lanes_view.py -q -p no:cacheprovider
exit 0
prints passed
$ python -m pytest tests/http_api -q -p no:cacheprovider
exit 0
```

## Reference

- spec.md § Story 8, § Interfaces, § UI
- `src/sky_tower_orchestrator/http_server/blueprints/control/runs_read.py`
- `src/sky_tower_orchestrator/http_server/chief_field_reads.py` (`("/runs/<run_id>", "GET")`)

## Answer
