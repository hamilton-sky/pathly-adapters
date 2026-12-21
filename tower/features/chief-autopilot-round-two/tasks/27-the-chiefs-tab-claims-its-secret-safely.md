# The chief's tab claims its secret safely and answers the trust screen right

Type: task
Status: open
Blocked by: 26
Test first: yes
Level: 3
Touches: studio/src/main/ipc/terminal.ts, studio/src/main/ipc/terminal/chiefSecret.ts, studio/src/main/ipc/terminal/chiefSecret.test.ts, studio/src/main/ipc/terminal/promptInjector.ts, studio/src/main/ipc/terminal/promptInjector.test.ts, studio/src/renderer/src/components/TerminalSpawnListener.tsx, studio/CLAUDE.md

Carried from HANDOFF 14 and HANDOFF 18 (round two cleanup plan, ticket 27; the person said yes
to 26 to 29 on 2026-12-21). The chief's tab in Studio:

1. **The secret is claimed before the cap check.** `handleSpawn` in `terminal.ts` calls
   `chiefSecretForSpawn` before the interactive-cap check, so a chief refused as over cap has
   already spent its one-time hook secret (a later claim closes the chief). Claim it only after
   every check that can refuse the spawn, just before the process starts.
2. **The claim has no timeout.** The fetch in `chiefSecret.ts` waits forever on a server that
   does not answer. Give it a timeout (a module constant, 5 s); a claim that times out refuses the
   spawn like any other failed claim.
3. **A refused chief spawn shows only in the console.** When the spawn of a chief tab is refused
   (the claim failed, or over cap), the person sees nothing. Show a toast in the renderer
   (`TerminalSpawnListener.tsx`, through the existing toast store) that says the chief could not
   open and why, in plain words.
4. **The 5 s fallback can paste into a trust screen.** On a non-chief tab a trust screen first
   seen between 4 and 5 s is pasted into by the 5 s fallback and never answered. While a trust
   screen is seen and not yet answered, the fallback does not paste; it pastes after the answer
   (or when the ready prompt shows), as for a screen seen earlier.
5. **Down+Enter is chosen from the whole buffer.** The choice scans the whole buffer for the
   cursor on "No, exit", so a later redraw with the cursor on "Yes" (the person pressed Down during
   the 1 s wait), or a workspace path holding the text, picks wrong. Decide from the last `❯`
   option line in the buffer.
6. **Trust timers outlive the tab.** The 1 s trust timers are not cleared when the PTY exits.
   Clear every timer the injector set when the tab's process exits, so nothing is written to a
   dead PTY.

Update the `chiefSecret.ts` and `promptInjector.ts` rows in `studio/CLAUDE.md`. `terminal.ts` is
381 lines: it must stay under 400 (put new logic in the `terminal/` modules).

## Not in this ticket

- `studio/CLAUDE.md`'s wording on who inherits the secret (ticket 29).
- The ~30 s before the person can reopen a refused chief.
- Narrowing the headless trust dismisser's phrases.

## Done when

- `npm --prefix studio run test -- src/main/ipc/terminal` passes and covers: an over-cap chief
  spawn never calls the claim; a claim that does not answer within the timeout refuses the spawn;
  a refused chief spawn reaches the renderer as a toast with the reason; a non-chief trust screen
  first seen at 4.5 s is answered and the fallback does not paste before the answer; a buffer whose
  last `❯` option is "Yes" (an earlier redraw had "No, exit") gets a bare Enter; after the PTY exits
  no trust or fallback timer writes.
- Studio typecheck (`npm --prefix studio run typecheck` and the node tsconfig) and the whole Studio
  test suite pass, and `python scripts/check_file_size.py` passes.

```check
$ npm --prefix studio run test -- src/main/ipc/terminal
exit 0
prints passed
$ npm --prefix studio run typecheck
exit 0
$ node studio/node_modules/typescript/bin/tsc --noEmit -p studio/tsconfig.node.json
exit 0
$ npm --prefix studio run test
exit 0
$ python scripts/check_file_size.py
exit 0
```

## Reference

- `studio/src/main/ipc/terminal.ts` (`handleSpawn`: the claim at line ~113, the cap check at
  ~150, `pty.spawn` at ~165), `terminal/chiefSecret.ts`, `terminal/promptInjector.ts`
  (`TRUST_SCREEN_TEXT_RE`, the 5 s fallback, the Down+Enter choice), the fixture
  `terminal/__tests__/claude-trust-screen.txt`.
- `studio/src/renderer/src/components/TerminalSpawnListener.tsx` (the spawn `.catch` that only logs)
  and `store/toastStore`.
- HANDOFF 14 and HANDOFF 18 in `/mnt/project-files/chief-autopilot-round-two/handoffs.md`.

## Answer
