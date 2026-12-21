# Consult runs look right everywhere in Studio

Type: task
Status: resolved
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

Work started at `d7aed4f4ba90423a721368b70fac6a9825a31943`; test-only commit `730ddf2`.

**Built**
- `studio/src/renderer/src/components/CliMonitorBar/recentCategory.ts` (new): pure
  `recentCategory(category, scopeTier)`: the row's `category` when it is one of
  `flow`/`loop`/`single`/`consult`, else `single` for scope tier `project` and `flow` otherwise.
- `recentCategory.test.ts` (new, 7 tests): each of the four stamped categories kept (both tiers);
  null/undefined/empty category -> single for project, flow otherwise; unknown values
  (`<run_category>`, `board`, `CONSULT`) treated like a missing one.
- `CliMonitorBar/useRecentSpawns.ts`: `DbRecent` gains `category?: string | null`; the bucket line
  calls `recentCategory(r.category, r.scope_tier)`.
- `CliMonitorBar/DockFilter/DockFilter.tsx`: `{ key: 'consult', label: 'Consult' }` after Single
  (its dot colour comes from the existing `categoryColor`, already orange for consult).
- `Monitor/EngineBoard/CategoryBadge/CategoryBadge.module.css`: `.badge[data-cat='consult']` in
  `var(--orange)`, shaped like the other three; the colour comment above names consult.
- `studio/CLAUDE.md`: the CliMonitorBar dock paragraph names the filter's segments and how a Recent
  row is bucketed.

**Proof**
- `npm --prefix studio run test -- src/renderer/src/components/CliMonitorBar/recentCategory.test.ts`:
  exit 0, `Test Files 1 passed (1)`, `Tests 7 passed (7)`. At `730ddf2` it failed (the module did
  not exist: `Test Files 1 failed`).
- The check block's python one-liner: exit 0. `npm --prefix studio run typecheck`: exit 0.
  `npm --prefix studio run test`: exit 0, `Test Files 52 passed (52)`, `Tests 362 passed (362)`.

**Decisions**
- `/db/recent` already returns `category` (the projection keeps only flow/single/loop/consult, else
  NULL), so the stop condition did not apply; the server is unchanged.
- Label `Consult` (singular, like the other segments), not `Consults` (the Monitor section title).
- The known-set check is stricter than `useRecentEngines` (which trusts any truthy category), as the
  ticket asks; `useRecentEngines` is left as it is.

**Shortcuts taken**: none.

**For later tickets**: the category union is still hand-copied (now also in `recentCategory.ts`'s
`KNOWN` list): a new category needs adding there too.
