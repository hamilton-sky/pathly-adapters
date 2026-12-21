# Pipeline Walkthrough — {{FEATURE}}

_Generated: {{DATE}} | Rigor: {{RIGOR}} | Conversations: {{CONV_COUNT}}_

This folder is the metrics record for the **{{FEATURE}}** team pipeline run.
It documents every agent spawn, feedback loop, token cost, and artifact produced.

---

## Files in this folder

| File | What it answers |
|---|---|
| [01-PIPELINE-FLOW.md](01-PIPELINE-FLOW.md) | Every agent spawn and feedback loop, in execution order |
| [02-TOKEN-USAGE.md](02-TOKEN-USAGE.md) | Token counts per agent, totals, and cost drivers |
| [03-ARTIFACT-MAP.md](03-ARTIFACT-MAP.md) | Every file produced or consumed, its role, and who owns it |

---

## Live artifacts (primary evidence)

| Artifact | Stage | Role |
|---|---|---|
| [tower/features/{{FEATURE}}/USER_STORIES.md](../../tower/features/{{FEATURE}}/USER_STORIES.md) | Planning | Acceptance criteria |
| [tower/features/{{FEATURE}}/IMPLEMENTATION_PLAN.md](../../tower/features/{{FEATURE}}/IMPLEMENTATION_PLAN.md) | Planning | Exact code changes |
| board task DAG (goal + tasks) | Planning | Per-task builder prompts + status |
| [tower/features/{{FEATURE}}/RETRO.md](../../tower/features/{{FEATURE}}/RETRO.md) | Retro | Human retrospective |
| [lessons/LESSONS.md](../../lessons/LESSONS.md) | Lessons | Promoted patterns for next planner |

---

## Pipeline shape

```
/tower go {{FEATURE}}
    └─► director → team ({{RIGOR}} rigor)
            ├─ discovery     {{DISCOVERY_NOTE}}
            ├─ planning      {{PLANNING_NOTE}}
            ├─ build/review  {{CONV_COUNT}} conversations, {{REVIEW_LOOPS}} review loops
            ├─ test          {{TEST_RUNS}} test runs, {{TEST_LOOPS}} fix loops
            └─ retro         → this folder scaffolded
```
