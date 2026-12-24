"""The git config settings that decide what a snapshot sees, one digest per setting.

Stdlib only, no Sky Tower imports (like ``tree``, whose :func:`tree.guard` uses it).
"""

from __future__ import annotations

import hashlib

# The config sections read: they decide what ``git add -A`` stages and how (excludes, sparse
# checkout, line endings, filters, hooks). Others (``branch.*``, ``user.*``) do not.
SEEN = (b"core.", b"filter.", b"index.", b"extensions.")

# The start of each name :func:`digests` gives.
NAME = "git config "


def digests(listed: bytes) -> dict[str, str]:
    """``git config <key>`` -> digest of its values, from ``git config --list -z`` output."""
    values: dict[bytes, list[bytes]] = {}
    for entry in listed.split(b"\0"):
        if entry.lower().startswith(SEEN):
            values.setdefault(entry.split(b"\n", 1)[0], []).append(entry)
    return {
        NAME
        + key.decode("utf-8", "surrogateescape"): hashlib.sha256(
            b"\0".join(found)
        ).hexdigest()
        for key, found in values.items()
    }
