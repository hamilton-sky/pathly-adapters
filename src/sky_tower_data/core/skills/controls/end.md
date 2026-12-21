# end

This is the canonical, tool-agnostic Sky Tower behavior for the end skill.
Adapter skills should load and follow this prompt instead of duplicating workflow logic.

## Adapter Surface

This core prompt names Sky Tower workflows, not host commands. Adapters translate
those workflow routes into their native surface.

---

You are wrapping up the current session.

## Step 1 — Find in-progress feature

Scan `tower/features/` (skip `.archive/`). For each feature folder, read `STATE.json` if present.
Look for a feature whose `current` state is active (in progress) — not `IDLE`, `DONE`, or a `*_PAUSED` state.

## Step 2 — If a feature is in progress

1. Invoke the `fsm-call` skill with:
   ```json
   {"action":"next_action","flow":"<flow>","topic":"<topic>","project_root":"<cwd>"}
   ```

2. Print the read-only summary panel using data from the next_action response.
   Check whether any `*.md` files exist in `tower/features/<feature>/feedback/`:

```
─────────────────────────────────────────────────────────
  Sky Tower  ·  <flow>  ·  <topic>
  State : <current_state>      Conv : <N>
  <If any *.md file exists in feedback/:>
  ! Open feedback — resolve before archiving.
─────────────────────────────────────────────────────────
  Conversations completed: <N>
─────────────────────────────────────────────────────────
```

3. Then ask:

```
Write a retro? (y/n):
```

- **y**: route to `retro <feature>`
- **n**: print:
  ```
  All done. Changes committed? Run git commit if not.
  ```

## Step 2b — Auto-promote lessons

After the retro completes (or is skipped), check for candidate lessons:

1. Check if `tower/lessons/LESSONS_CANDIDATE.md` exists.
2. If it exists and is non-empty, automatically invoke the `lessons` skill — no prompt needed.
3. Print the lessons report from the skill output.
4. If `tower/lessons/LESSONS_CANDIDATE.md` does not exist or is empty, skip silently.

## Step 3 — If no feature is in progress

Print:

```
Nothing in progress. All done.
```
