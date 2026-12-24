"""The words of the footprint check (``task_footprint``): the ``TASK_PROOF`` note and the
``## Footprint`` section a failed attempt is told about.
"""

from __future__ import annotations

import re
from typing import Optional

# The Footprint section names at most this many paths, then a count of the rest.
_MAX_NAMED = 20

# Control characters in a path name, escaped before the name reaches a prompt or an event.
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _named(stray: list[str]) -> list[str]:
    """At most 20 paths, each with its control characters escaped (a name cannot start a new
    line of the report), then a count of the rest."""
    shown = [_CONTROL.sub(lambda m: "\\x%02x" % ord(m.group()), p) for p in stray]
    if len(shown) > _MAX_NAMED:
        shown = shown[:_MAX_NAMED] + ["... and %d more" % (len(shown) - _MAX_NAMED)]
    return shown


def footprint_note(stray: Optional[list[str]]) -> str:
    """The footprint result recorded in ``TASK_PROOF.warnings``: ``footprint: clean``,
    ``footprint: off`` (git could not diff) or ``footprint: failed: <path>, <path>``."""
    if stray is None:
        return "footprint: off"
    return (
        "footprint: failed: %s" % ", ".join(_named(stray))
        if stray
        else "footprint: clean"
    )


def footprint_body(stray: list[str]) -> str:
    """The ``## Footprint`` section's text: what to do, then each path (at most 20 named)."""
    return (
        "This attempt's window saw paths change outside the task's files. Undo each of "
        "those changes that you made. A task's files cannot be changed after it is posted, "
        "so if the task cannot be done without one of them, say so in your report: a person "
        "can post a new task that declares it. Another task may have been running in the "
        "same tree: leave alone any path you did not change, and say so in your report.\n"
        + "\n".join(_named(stray))
    )
