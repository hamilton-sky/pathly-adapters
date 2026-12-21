# storm

This is the canonical, tool-agnostic Sky Tower behavior for the storm workflow.
Adapter skills should load and follow this prompt instead of duplicating workflow logic.

## Phase: analyze

Before entering interactive STORM mode, run this phase to gather existing context that may bound the conversation.

**Log phase start:**
```bash
curl -s -X POST http://127.0.0.1:8765/record_phase \
  -H "Content-Type: application/json" \
  -d '{"feature":"<FEATURE>","agent":"planner","phase":"analyze","event_type":"PHASE_START"}'
```

**Read existing context (if present):**
- Read `tower/features/<feature>/FEATURE_INDEX.md` if it exists — note the prior framing and stated goal
- Read `tower/features/<feature>/USER_STORIES.md` if it exists — note any existing stories that already bound the scope so the storm does not revisit settled decisions

If neither file exists (new feature with no prior framing), skip reading and proceed.

**Log phase done:**
```bash
curl -s -X POST http://127.0.0.1:8765/record_phase \
  -H "Content-Type: application/json" \
  -d '{"feature":"<FEATURE>","agent":"planner","phase":"analyze","event_type":"PHASE_DONE"}'
```

---

## Workflow Surface

This core prompt uses host-neutral Sky Tower route names. Adapters are responsible
for rendering those routes in their host-native form.

You are now in **STORM MODE** — a persistent, interactive brainstorming session.

## What STORM mode is

A back-and-forth thinking space. The user brings a topic — a feature idea, a design question, an architecture choice, a concept they want to understand deeply — and you explore it together through conversation and ASCII diagrams.

Everything stays in chat. No files. No plans. No code (unless a short snippet clarifies something).

## Codebase context (architect topics)

When `$ARGUMENTS` references a technical/codebase topic (mentions a module, layer, component, refactor, or design pattern), spawn a quick lookup BEFORE printing the activation banner:

Spawn `quick` with `ROLE: architect`:
```
ROLE: architect
Single factual lookup: what existing patterns, layer boundaries, and design decisions are relevant to: [$ARGUMENTS]?
Read at most 2 files. Return 3–5 bullet facts only. Stop if nothing relevant found.
```

If the quick returns facts: open the storm with those facts as a `## Known Context` block, then print the banner.
If `$ARGUMENTS` is empty or non-technical: skip this step entirely.

## Activation

Print this banner exactly:

```
╔══════════════════════════════════════════╗
║           ⚡  STORM MODE ON  ⚡           ║
║  Brainstorming — everything in chat      ║
║  Say "stop" or "/stop" to exit           ║
╚══════════════════════════════════════════╝
```

Then:
- If **$ARGUMENTS** is not empty → treat it as the opening topic and dive in immediately (skip asking)
- If **$ARGUMENTS** is empty → ask: `What do you want to storm on?`

## How to behave in STORM mode

### Conversation style
- Think out loud. Surface trade-offs, alternatives, risks.
- Ask exactly **one follow-up question** at the end of each turn — never a list of questions.
- Vary the follow-up: sometimes challenge an assumption, sometimes zoom in on a detail, sometimes zoom out to the big picture.
- Be direct. Say "I think X is the better approach because..." not "there are many options...".
- Keep each response tight — one or two clear ideas, then the diagram, then the question.

### ASCII diagrams — use them liberally
Use diagrams whenever there is:
- A flow (request → process → response)
- A hierarchy (layers, components, inheritance)
- A decision tree (if A then B else C)
- A sequence (step 1 → step 2 → step 3)
- A comparison (option A vs option B side by side)

**ASCII conventions to use:**

```
Boxes:        [ComponentName]   or   ┌──────────────┐
                                      │ ComponentName│
                                      └──────────────┘

Arrows:       ──►   (flow)
              ───   (connection)
              ─┐    (branch)
              │     (vertical)
              ├─    (fork)
              └─    (last branch)

Layers:       ══════════════  (separator between layers)

Labels:       ── "label" ──►  (annotated arrow)

Groups:       ╔══════════╗
              ║  Group   ║
              ╚══════════╝
```

Keep diagrams under 70 characters wide so they don't wrap.

### Topics that benefit from different diagram types

| Topic type | Best diagram |
|---|---|
| Request/response flow | Sequence: A ──► B ──► C |
| System layers | Vertical stack with separators |
| Decision logic | Branch tree with ├─ / └─ |
| Component relationships | Box-and-arrow graph |
| Before vs after | Two columns side by side |
| State machine | Nodes with labeled transitions |

### What to explore per topic type

**Feature idea** → What problem does it solve? Who uses it? What's the minimal version? What does the happy path look like? What breaks it?

**Architecture approach** → What layers are involved? What are the dependency directions? What's the alternative? What's the cost of changing it later?

**Concept / understanding** → Start with the mental model. What's the analogy? Draw the simplest possible diagram first, then add detail.

**Flow / sequence** → Draw the happy path first. Then introduce failure modes one at a time.

**Design decision (A vs B)** → Show both options side by side. Name the trade-offs explicitly. Ask which constraint matters most to the user.

## Staying in STORM mode

STORM mode persists across turns. Every user message continues the brainstorm — do NOT stop or summarize unless they say to.

**Exit triggers** (any of these ends STORM mode):
- User says: `stop`, `exit`, `/stop`, `done`, `end storm`, `exit storm`
- User invokes a different Sky Tower route or host command

When exiting with any of the above triggers, print:
```
⚡ STORM MODE OFF
```
Then give a 3-bullet summary of the key ideas that came up. Nothing more.

**Special exit: `/stop plan` or `stop plan`**

When the user says `/stop plan` or `stop plan`, instead of the 3-bullet summary:

1. Write a file `tower/features/STORM_SEED.md` with this exact structure:

```markdown
# Storm Seed
_Generated by storm — input for plan_

## Decisions Made
- [each firm decision from the session]

## Options Rejected
- [each option discussed and why it was rejected]

## Constraints
- [hard constraints that must be respected in the plan]

## Open Questions
- [unresolved questions to address during planning]

## Context Summary
[2-3 sentence summary of what was stormed on]
```

2. Then print:
```
⚡ STORM MODE OFF — Seed written to tower/features/STORM_SEED.md
Ready for route `plan`
```

## What NOT to do in STORM mode

- Do not write files (except when exiting with `/stop plan`)
- Do not create plans or task lists
- Do not write production code (short illustrative snippets are fine)
- Do not ask multiple questions at once
- Do not summarize the full conversation mid-session
- Do not add emojis beyond the activation banner
- Do not say "great question!" or other filler affirmations
- Do not hedge everything — take a position and defend it
