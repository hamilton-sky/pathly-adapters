## Posting the task DAG to the Comms Board

This is the single canonical mechanism for posting task children to an existing goal.
`$GOAL_ID` must be set before you invoke this step.

**Idempotency guard — skip if this goal already has tasks:**

```bash
curl -s -H "X-Tower-Run-Token: $SKY_TOWER_RUN_TOKEN" "http://127.0.0.1:8765/comms/tasks?goal_id=$GOAL_ID"
```

If the response has a non-empty `tasks` array, skip all task POSTs below.

For each task, POST this exact shape:

```bash
curl -s -X POST http://127.0.0.1:8765/comms/post \
  -H "X-Tower-Run-Token: $SKY_TOWER_RUN_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "feature": "$FEATURE",
    "from": "planner",
    "type": "task",
    "text": "<self-contained task description>",
    "board": "feature",
    "scope": "$FEATURE",
    "stage": "BUILDING",
    "conv": <int — omit if not known>,
    "depends_on": ["<message_id_of_dependency>"],
    "goal_id": "$GOAL_ID",
    "context_refs": [...],
    "lane": "<lane name>",
    "files": ["<path/this/task/writes.py>", "<another/path.py>"]
  }'
```

### `text` carries the phase's check block

Put the phase's ```check block (its `Check:` field in `IMPLEMENTATION_PLAN.md`) at the end of
the task `text`, verbatim. After the task reports success the supervisor runs the block and
fails the task if a command does not give the result the block asks for. It runs the block
from the `text` as it was when the task was claimed, so an edit made after the claim does not
count: the block must be right before you post. A phase marked `Check: none - <why>` posts no
block: it puts that line, `Check: none - <why>` with its reason, at the end of the task `text`
instead. The board refuses a task with neither (HTTP 422, nothing stored, the `error` says what
is missing): post it again with its block or its `Check: none - <why>` line.

The block is one `$ <command>` line per command, each with optional `exit <N>` (or
`exit nonzero`) and `prints <text>` lines. Commands are read-only, run from the repo root and
use no shell features (no `&&` or pipes):

```check
$ python -m pytest tests/test_widget.py -q
exit 0
prints passed
```

The curl body holds the text as one JSON string, so its newlines are written `\n` (and a `"`
inside a command is written `\"`):

```json
"text": "Phase 2: add the widget parser.\nFile: src/widget.py\nDone when: parse() returns a list.\n\n```check\n$ python -m pytest tests/test_widget.py -q\nexit 0\nprints passed\n```"
```

### `files` and `lane` — what the scheduler may run at once

These two fields are what let a build run tasks in parallel safely. Get them wrong and two
agents edit the same file at the same time, so declare them honestly:

- **`files`** (required) — every path this task will CREATE or MODIFY. A directory
  (`src/api`) covers everything beneath it, which is the right choice when you cannot name
  exact files yet. Declare what you will WRITE, not what you will merely read. The board
  refuses a task without `files` (absent, `null`, `[]`, only blank strings, or a `*` entry,
  which claims every file): HTTP 422,
  nothing stored, `error` `task declares no files`. Post it again with its `files`.
- **`lane`** (optional) — the server derives lanes from `files`: tasks whose files overlap
  never run side by side (they wait for each other, or each gets its own worktree), and tasks
  with disjoint files may run at once. Set the same `lane` only to keep tasks with disjoint
  files one at a time anyway; name it after the area it owns (`backend`, `docs`).

`files` also sets the task's scope for `scope_gate`, which sends the builder back when it
changes a path no task declared, so list every path the task writes. What is unsafe is
declaring a footprint you then write outside of.

Note: `executor` is NOT on the task — it lives on the goal message only.
Record the `"message_id"` from each response to use in later tasks' `depends_on` array.

**Skip-if-down (advisory):** If the comms server is unreachable, record in your completion
report that DAG seeding did not complete. Do NOT retry in a loop or fail the run.
