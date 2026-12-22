# Show a run's lanes in Studio's run detail page

Type: task
Status: parked (folded into 14)
Blocked by: 14
Test first: yes
Level: 2
Builder: frontend
Designer: accessibility
Touches: studio/src/renderer/src/components/RunDetailPage/LanesTab/ (new), studio/src/renderer/src/components/RunDetailPage/RunDetailPage.tsx, studio/src/renderer/src/components/RunDetailPage/types.ts

Brief item 13 (the Studio half). `GET /runs/<run_id>` now returns `lanes` (ticket 14). Show it.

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

## Not in this ticket

- The Monitor's engine board and run list: unchanged.

## Done when

- `npm --prefix studio run test -- LanesTab` passes and covers: running entries with both places,
  a worktree's path and branch shown, the queue states, both empty states, and the header count.
- `npm --prefix studio run typecheck` passes.
- `npm --prefix studio run test` passes (all Studio tests).
- `python scripts/check_file_size.py` passes.

```check
$ npm --prefix studio run test -- LanesTab
exit 0
$ npm --prefix studio run typecheck
exit 0
$ npm --prefix studio run test
exit 0
$ python scripts/check_file_size.py
exit 0
```

## Reference

- spec.md § Story 8, § UI, § Interfaces
- `studio/CLAUDE.md` (typecheck, component layout)
- `studio/src/renderer/src/components/RunDetailPage/CostTab/` (a tab's shape)

## Answer
