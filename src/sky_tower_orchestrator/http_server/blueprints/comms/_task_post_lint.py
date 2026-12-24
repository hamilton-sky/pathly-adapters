"""What ``POST /comms/post`` checks in a ``type: task`` post's text and refs.

**Plan lint.** Every task the server proves needs something to prove: ``task_checks`` and
``task_proof`` run the task's ```check blocks, so a task posted with none has nothing to run.
``task_check_refusal`` is the one test: a task passes when its text holds a ```check block with
at least one command, or a line that starts ``Check: none`` and gives a reason. The route asks it
only for a planner run's task (a decompose); the person, the chief and every other role post as
before. ``POST /comms/edit`` asks it too (``edit_refusal``), for a planner run's edit of a task
row, so a check block cannot be edited away after the post.

**Files lint.** A planner run's task must also declare the ``files`` it will write: a task with
none overlaps every other task, so it would serialise a ``lane`` drain and go to a worktree
under ``mixed``. ``decompose_refusal`` refuses ``files`` absent, ``null``, ``[]``, only blank
strings or holding the ``*`` wildcard (``NO_FILES``), after the check-block refusal. ``POST /comms/edit`` cannot change
``files``, so ``edit_refusal`` asks only about the check block.

**ref_warning (T3a).** A task posted with no ``context_refs`` (and no explicit ``no_refs``
justification) falls back to unverified auto-derived context. ``ref_warning`` is the
NON-BLOCKING warning the route returns so the gap is visible to the poster instead of silently
degrading context quality (ISSUE-4).
"""

from __future__ import annotations

import re

NO_CHECK = 'task has no check block and no "Check: none <why>" line'
REASON = (
    "a decompose must post each task with its check block or a 'Check: none <why>' line"
)
NO_FILES = "task declares no files"
FILES_REASON = "a decompose must post each task with the files it will write"

# ``decompose_refusal``'s default for ``files``: not given, so not judged (``edit_refusal``).
# The route always passes its ``files``, where ``None`` means the post declared none.
_NOT_JUDGED = object()

# ``Check: none``, then an optional ``-``, ``—`` or ``:``, then the reason (the rest of the line).
# Only spaces and tabs: a newline must never carry the match onto the next line.
_CHECK_NONE = re.compile(
    r"^Check: none(?:[ \t]*[-—:]|(?=[ \t])|$)(?P<why>.*)$", re.MULTILINE
)


def task_check_refusal(text: str) -> str | None:
    """None when the task has something to prove or says why not; else why it is refused."""
    from sky_tower_orchestrator.proof.checks import ParseError, checks_in

    try:
        if checks_in(text):
            return None
    except ParseError as exc:
        return str(exc)
    for found in _CHECK_NONE.finditer(text):
        if found.group("why").strip():
            return None
    return NO_CHECK


def decompose_refusal(
    identity, msg_type: str, text: str, files=_NOT_JUDGED
) -> dict | None:
    """The 422 body for a planner run's task that ``task_check_refusal`` refuses, or that
    declares no ``files`` (absent, ``None``, empty, only blank strings or a ``*``); else None.

    The check-block refusal comes first. ``files`` left out is not judged (an edit cannot
    change it). The role comes from the caller's live run token (``caller_identity``), never
    the body: a tokenless caller, a chief token and every other role are not linted.
    """
    if msg_type != "task" or identity.kind != "run" or identity.role != "planner":
        return None
    refusal = task_check_refusal(text)
    if refusal is not None:
        return {"error": refusal, "reason": REASON, "task": task_title(text)}
    if files is not _NOT_JUDGED and not _declares_files(files):
        return {"error": NO_FILES, "reason": FILES_REASON, "task": task_title(text)}
    return None


def _declares_files(files) -> bool:
    """True when ``files`` is a list that, normalised like the scheduler's claims
    (``file_claims.claims_everything``), is not everything: no non-blank string, or any ``*``
    entry, claims every file and so overlaps every other task."""
    from sky_tower_orchestrator.supervisor.file_claims import claims_everything

    return isinstance(files, list) and not claims_everything(files)


def edit_refusal(conn, identity, message_id: str, text: str) -> dict | None:
    """The 422 body for a planner run's edit of a task row to text ``task_check_refusal``
    refuses; else None (any other caller, any other row type, or no such row).

    ``POST /comms/edit`` asks it before changing anything, so a check block cannot be
    edited away after the post passed the lint.
    """
    if identity.kind != "run" or identity.role != "planner":
        return None
    row = conn.execute(
        "SELECT type FROM comms_messages WHERE id=?", (message_id,)
    ).fetchone()
    if row is None:
        return None
    return decompose_refusal(identity, row["type"], text)


def task_title(text: str) -> str:
    """The text's first line, at most 80 characters: names the refused task in the 422."""
    return text.strip().split("\n", 1)[0].strip()[:80]


def ref_warning(data: dict, context_refs) -> str | None:
    """The ref_warning of a task with no ``context_refs`` and no ``no_refs``; else None."""
    _has_refs = isinstance(context_refs, list) and len(context_refs) > 0
    if not _has_refs and not data.get("no_refs"):
        return (
            "task has no context_refs; agents will fall back to unverified "
            "auto-derived context — add context_refs or pass no_refs=<reason>"
        )
    return None
