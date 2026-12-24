"""In-memory file-claim registry — keeps goals that edit the same files apart.

A goal run claims the set of files/dir-globs its tasks will touch, under a key (the goal id:
``supervisor/goal_claims.py``), so two goals of one feature check each other and the end of one
never drops the other's claim. A claim that OVERLAPS another key's active claim is refused
(serialized); a DISJOINT claim runs in parallel. A goal that declared no files claims the
WILDCARD, which overlaps everything — so un-annotated goals serialize conservatively. Purely
in-process (mirrors board_lock). Cleared on server restart.
"""

from __future__ import annotations

import threading

# key (a goal id) -> set of file/dir tokens it is actively claiming.
_claims: dict[str, set[str]] = {}
_lock = threading.Lock()

# A claim that declared NO files is this → overlaps every other claim.
WILDCARD = "*"


def _token(entry: str) -> str:
    """``entry`` as a POSIX path without leading ``./`` or a trailing ``/``."""
    path = entry.strip().replace("\\", "/")
    while path.startswith("./"):
        path = path[2:].lstrip("/")
    return path.rstrip("/")


def _norm(files) -> set[str]:
    """Normalize a file list to a token set; empty → {WILDCARD}, and so is an entry that
    names the root (``/``, ``./``, ``.``)."""
    tokens = (_token(str(f)) for f in (files or []) if str(f).strip())
    out = {WILDCARD if t in ("", ".") else t for t in tokens}
    return out or {WILDCARD}


def claims_everything(files) -> bool:
    """True when a claim of ``files`` overlaps every other claim: no file is declared (absent,
    empty or blank), or an entry names the root or is the WILDCARD."""
    return WILDCARD in _norm(files)


def _pair_overlap(a: str, b: str) -> bool:
    if a == WILDCARD or b == WILDCARD or a == b:
        return True
    # directory containment: "src/api" claims cover "src/api/routes.py"
    return a.startswith(b + "/") or b.startswith(a + "/")


def overlaps(a, b) -> bool:
    """True if any token in claim `a` touches any token in claim `b`."""
    sa, sb = _norm(a), _norm(b)
    return any(_pair_overlap(x, y) for x in sa for y in sb)


def try_claim(key: str, files) -> str | None:
    """Register ``key``'s claim (a key is a goal id) iff it overlaps no other key's claim.

    Returns None on success (claim registered), or the FIRST overlapping key on conflict
    (nothing registered). Atomic. Re-claiming the same key refreshes its file set.
    """
    want = _norm(files)
    with _lock:
        for other, ofiles in _claims.items():
            if other == key:
                continue
            if any(_pair_overlap(x, y) for x in want for y in ofiles):
                return other
        _claims[key] = want
        return None


def register(key: str, files) -> None:
    """Record ``key``'s claim (a key is a goal id) WITHOUT the overlap check.

    For a goal that never waits for overlap (a ``loop`` goal: its overlapping tasks build in
    worktrees) but whose claim others must still see. Same normalisation as ``try_claim``;
    re-registering the same key refreshes its file set.
    """
    want = _norm(files)
    with _lock:
        _claims[key] = want


def claim_if_absent(key: str, files, *, check_overlap: bool) -> tuple[bool, str | None]:
    """:func:`try_claim` (``check_overlap``) or :func:`register` for a ``key`` that holds no
    claim yet, as one step: of two simultaneous starts of one goal only one gets ``True``.

    ``(True, None)`` the claim is registered; ``(False, None)`` ``key`` already holds one,
    which is left as it is; ``(False, holder)`` ``holder``'s claim overlaps.
    """
    want = _norm(files)
    with _lock:
        if key in _claims:
            return False, None
        if check_overlap:
            for other, ofiles in _claims.items():
                if any(_pair_overlap(x, y) for x in want for y in ofiles):
                    return False, other
        _claims[key] = want
        return True, None


def ahead_of(key: str) -> list[list[str]]:
    """The files of each claim registered before ``key``'s (of every claim when ``key`` holds
    none). Waiting only for these keeps two goals from waiting on each other."""
    with _lock:
        found: list[list[str]] = []
        for other, files in _claims.items():
            if other == key:
                break
            found.append(sorted(files))
        return found


def release(key: str) -> None:
    """Drop ``key``'s claim (a key is a goal id; idempotent)."""
    with _lock:
        _claims.pop(key, None)


def active(exclude_key: str | None = None) -> dict[str, list[str]]:
    """Snapshot of current claims as {key: [files]} (a key is a goal id), optionally
    excluding one key."""
    with _lock:
        return {k: sorted(fs) for k, fs in _claims.items() if k != exclude_key}
