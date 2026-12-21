# Consult runs look right everywhere in Studio

Type: task
Status: open
Blocked by: 27
Test first: yes
Level: 2
Touches: studio/src/renderer/src/components/Monitor/EngineBoard/CategoryBadge/CategoryBadge.module.css, studio/src/renderer/src/components/CliMonitorBar/DockFilter/DockFilter.tsx, studio/src/renderer/src/components/CliMonitorBar/useRecentSpawns.ts, studio/src/renderer/src/components/CliMonitorBar/recentCategory.ts (new), studio/src/renderer/src/components/CliMonitorBar/recentCategory.test.ts (new), studio/CLAUDE.md

Carried from HANDOFF 10 (round two cleanup plan, ticket 28; the person said yes to 26 to 29 on
2026-12-21). Ticket 10 taught Studio the `consult` category, but three places still miss it:

1. **The badge is grey.** `CategoryBadge.module.css` has no `[data-cat='consult']` rule. Add one in
   the consult colour (`var(--orange)`, as `CATEGORY_META` uses), shaped like the other three.
2. **The dock filter has no Consult segment.** `DockFilter.tsx` lists All, Flow, Loop, Single, so a
   consult shows only under All. Add a Consult segment after Single.
3. **The dock's Recent list mislabels a finished consult.** `useRecentSpawns.ts` buckets a finished
   run by `scope_tier` (project -> single, else flow) and ignores the row's `category`. Move that
   choice into a small pure function in a new `recentCategory.ts`: it uses the row's `category`
   when it is one of `flow`, `loop`, `single`, `consult`, and falls back to the `scope_tier` rule
   only when the category is missing or unknown (as `useRecentEngines` does). If the rows the hook
   reads carry no `category`, say so in the Answer and stop; do not change the server.

Update `studio/CLAUDE.md` where it describes the dock's Recent list or filter, if it does.

## Not in this ticket

- The category union hand-copied in 8 places, the unchecked `data.category` cast in
  `TerminalSpawnListener`, the stale comment in `CliMonitorBar/types.ts`.

## Done when

- `npm --prefix studio run test -- src/renderer/src/components/CliMonitorBar/recentCategory.test.ts`
  passes and covers: a row with category `consult` (and `loop`, `single`, `flow`) gets it; a row
  with no category or an unknown one gets `single` for scope tier `project` and `flow` otherwise.
- `DockFilter.tsx` has a segment with key `consult`, `CategoryBadge.module.css` has a
  `[data-cat='consult']` rule, Studio typecheck and the whole Studio test suite pass.

```check
$ npm --prefix studio run test -- src/renderer/src/components/CliMonitorBar/recentCategory.test.ts
exit 0
prints passed
$ python -c "import sys; t=open('studio/src/renderer/src/components/CliMonitorBar/DockFilter/DockFilter.tsx',encoding='utf-8').read(); c=open('studio/src/renderer/src/components/Monitor/EngineBoard/CategoryBadge/CategoryBadge.module.css',encoding='utf-8').read(); sys.exit(0 if \"key: 'consult'\" in t and \"data-cat='consult'\" in c else 1)"
exit 0
$ npm --prefix studio run typecheck
exit 0
$ npm --prefix studio run test
exit 0
```

## Reference

- `CliMonitorBar/useRecentSpawns.ts` (line ~60), `CliMonitorBar/DockFilter/DockFilter.tsx`,
  `Monitor/EngineBoard/CategoryBadge/CategoryBadge.module.css`, `Monitor/EngineBoard/constants.ts`
  (`CATEGORY_META`), `useRecentEngines` (the category-first rule).
- HANDOFF 10 in `/mnt/project-files/chief-autopilot-round-two/handoffs.md`.

## Answer
