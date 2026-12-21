# The chief's tab claims its secret safely and answers the trust screen right

Type: task
Status: resolved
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

Work started at `7c19789d7cb67d8e12787ce879cb9a594b1fb3f2`; test-only commit `f7ab35f`.

**Built**
- `studio/src/main/ipc/terminal/chiefSecret.ts`: `CLAIM_TIMEOUT_MS = 5000`; `claimChiefHookSecret`
  passes an `AbortController` signal aborted by a timer after `CLAIM_TIMEOUT_MS` (cleared in
  `finally`), so a silent server gives `null` and the spawn is refused like any failed claim. New
  `admitThenClaimChiefSecret(admit, release, runId, argv, interactive)`: runs `admit` (the cap gate)
  first, then `chiefSecretForSpawn`; a failed claim calls `release` and rethrows.
- `studio/src/main/ipc/terminal.ts`: the claim line before `buildEngineMeta` is gone; the gate block
  (unchanged, re-indented) is the `admit` closure of `admitThenClaimChiefSecret`, with
  `releaseEngineSlot(tabId)` (for a gated tab) as `release`, right before `pty.spawn`. 382 lines.
- `studio/src/main/ipc/terminal/promptInjector.ts`: `trustAnswerKeys` takes the last cursor option
  line (`CURSOR_OPTION_RE`: `❯`, optional number, `Yes`/`No` to the line end) and answers Down+Enter
  only when that one is on "No, exit". `ptyTimers(p)` wraps every injector timer (trust answer,
  5 s fallback, 6 s Enter fallback, the headless dismisser's 30 s stop) and clears all pending ones
  on `p.onExit`. The 5 s fallback (`FALLBACK_MS`) does not paste while a trust screen is seen and
  unanswered (it logs); the trust answer re-arms it for `FALLBACK_MS` from the answer.
- `studio/src/renderer/src/components/TerminalSpawnListener.tsx`: exported
  `toastRefusedChiefSpawn(runId, err)`: for a chief run id (`^chief-[0-9a-f]{12}$`) it strips
  Electron's "Error invoking remote method '…': Error: " prefix and pushes an `error` toast
  "The chief could not open. <reason>" (no category, 12 s); called from the spawn `.catch` after the
  existing `console.error`. Other tabs: console only, as before.
- `studio/CLAUDE.md`: the `promptInjector.ts` and `chiefSecret.ts` rows.
- Tests: `chiefSecret.test.ts` (+10: timeout constant and refusal at 5 s, admit-before-claim order,
  over-cap never claims, failed claim releases, non-chief admits without claiming, three toast
  tests), `promptInjector.test.ts` (+9, `fakePty` gains `onExit`/`exit`).

**Proof**
- `npm --prefix studio run test -- src/main/ipc/terminal`: `Test Files 3 passed (3)`, `Tests 53
  passed (53)`, exit 0. At the test-only commit: 18 failed (missing exports, the claim hanging past
  the 5 s test limit, the fallback pasting at 5 s into the 4.5 s screen, Down+Enter for a last `❯`
  on Yes, writes after exit). Covered: over-cap chief never calls the claim (`never claims for a
  chief spawn refused as over cap`); claim with no answer within the timeout refuses the spawn
  (`refuses the chief spawn when the server does not answer within the timeout`, not settled at
  4999 ms, refused at 5000 ms); refused chief spawn reaches the renderer as a toast with the reason
  (`a refused chief spawn reaches the renderer as a toast`, 3 tests: the real `chiefSecretForSpawn`
  409 refusal wrapped as Electron wraps an invoke error, over cap, non-chief none); trust screen
  first seen at 4.5 s answered at 5.5 s with no paste before (`writes` is `[]` at 5.499 s,
  `['\x1b[B\r']` at 5.5 s, then the paste on `> `, or after the re-armed fallback); last `❯`
  option "Yes" after a "No, exit" redraw gets `['\r']` (chief and headless, plus a workspace path
  holding "❯ No, exit"); after `exit()` no trust, fallback or Enter-fallback write (and
  `vi.getTimerCount()` 0 on headless).
- `npm --prefix studio run typecheck`: exit 0. `node studio/node_modules/typescript/bin/tsc --noEmit
  -p studio/tsconfig.node.json`: exit 0 (no output).
- `npm --prefix studio run test`: `Test Files 51 passed (51)`, `Tests 355 passed (355)`, exit 0.
- `python scripts/check_file_size.py`: `OK: 1084 source files checked; 16 known over 400 lines, none
  new, none grown.` exit 0.

**Decisions**
- The ordering lives in `chiefSecret.ts` (`admitThenClaimChiefSecret`) so it is unit-testable
  without electron/node-pty, and `terminal.ts` grows by one line.
- Timeout with `AbortController` + `setTimeout` (not `AbortSignal.timeout`) so fake timers drive it;
  the signal also covers reading the body.
- After a trust answer the fallback is counted again from the answer (5 s), for every non-chief tab,
  not only when it already came due: a fallback still pending at the answer could otherwise paste
  into the closing screen a moment later. A screen seen early pastes on the ready prompt, or 5 s
  after the answer instead of at 5 s from the spawn.
- The toast test sits in `chiefSecret.test.ts` (inside the ticket's `src/main/ipc/terminal` filter
  and Touches). `tsconfig.node.json` includes `src/main/**` only, so a literal import of a renderer
  file fails it (TS6307, and no `--jsx`); the test loads `toastStore.ts` and
  `TerminalSpawnListener.tsx` by a built path (`await import(join(RENDERER, …))`, typed with a
  local interface), and the web typecheck covers those files. `xtermRegistry` is mocked.
- The toast keys on the run id (the same identity `isChiefClaudeSpawn` uses), has no notification
  category so a disabled category cannot hide it, and fires for any refusal of a chief tab
  (`registerRunner` or `spawn` rejecting).

**Shortcuts taken**: none.

**For later tickets**
- `attachStartupHandling` now subscribes to `ptyProcess.onExit`; any fake PTY passed to it needs
  `onExit`.
- 29 (doc wording on who inherits the secret) edits the same `chiefSecret.ts` row in
  `studio/CLAUDE.md`, which this ticket rewrote.

