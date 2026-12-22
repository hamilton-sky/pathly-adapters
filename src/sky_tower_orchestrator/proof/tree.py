"""Git working-tree snapshots and the diffs between them. Stdlib only, no Sky Tower imports.

:func:`snapshot` writes a tree object for the working tree as it is right now (tracked and
untracked files, never ignored ones) without touching the repo's index or ``HEAD``: it stages
into a private copy of the index (``GIT_INDEX_FILE``) and runs ``git write-tree``. Two such
tree ids diff like two commits.

Every function fails open: it returns ``None`` (or an empty result) when ``root`` is not the top
folder of a git work tree, when a tree id is missing, or when git fails, times out or is not
installed. A project inside a larger repo counts as "not a repo", because git would name paths
from the outer folder and every ``tower/...`` prefix a caller uses would miss.

Snapshot objects are unreachable, so ``git gc`` prunes them after its grace period.

:func:`guard` reads the git state outside the tree that decides what a snapshot sees (config,
exclude files, the entries a sparse checkout keeps hidden), so a caller can tell when two
snapshots were taken under different rules.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

TIMEOUT_SECONDS = 60

# Tries of ``git add -A`` when a path vanished mid-add (see :func:`_add_all`).
ADD_ATTEMPTS = 3

# Seconds to wait between those tries, so the mirror has time to rename its temp file away.
ADD_RETRY_SECONDS = 0.2

# The wait itself, a module reference a test can replace without touching ``time.sleep``.
_sleep = time.sleep

# Variables that point git at another repo or index, or change how it reads a pathspec. One
# inherited from the caller (a git hook, say) must not override the repo that ``cwd=root``
# names, or turn ``:(exclude)tower/`` into a literal file name.
_REPO_ENV = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_COMMON_DIR",
    "GIT_LITERAL_PATHSPECS",
    "GIT_GLOB_PATHSPECS",
    "GIT_NOGLOB_PATHSPECS",
    "GIT_ICASE_PATHSPECS",
)

# Explicit diff settings, so repo config (external diff tools, textconv, no-prefix, ignored
# submodules) cannot change or hide what a diff lists.
_LISTED = ("--no-renames", "--ignore-submodules=none")
_DIFF_FLAGS = ("--no-color", "--no-ext-diff", "--no-textconv", *_LISTED)
_PREFIXES = ("--src-prefix=a/", "--dst-prefix=b/")

# One escape in a name git C-quotes: an octal byte or a single character.
_ESCAPE = re.compile(rb"\\([0-3][0-7]{2}|.)", re.DOTALL)
_C_ESCAPES = {b"a": 7, b"b": 8, b"t": 9, b"n": 10, b"v": 11, b"f": 12, b"r": 13}

# The end of a :func:`guard` name for an index entry a snapshot keeps hidden.
HIDDEN = " (skip-worktree, absent from disk)"

# The start of a :func:`guard` name for an ignored ``.gitignore`` inside the tree.
IGNORED = "ignored "
# ``ls-files`` arguments for ignored untracked ``.gitignore`` files; what marks a tool's folder.
_IGNORES = ("-z", "-o", "-i", "--directory", "--exclude-standard", "--", ".gitignore")
_TOOL_NAMES = frozenset(
    ".mypy_cache .pytest_cache .ruff_cache .tox .nox .hypothesis .import_linter_cache"
    " __pycache__ .venv venv htmlcov".split()
)

# The config sections :func:`guard` reads: they decide what ``git add -A`` stages and how
# (excludes, sparse checkout, line endings, filters). Others (``branch.*``, ``user.*``) do not.
_SEEN = (b"core.", b"filter.", b"index.", b"extensions.")


def _git_run(
    root: str | Path, *args: str, index: str | None = None, stdin: bytes | None = None
) -> subprocess.CompletedProcess[bytes] | None:
    """The finished ``git <args>`` run in ``root`` (any exit code), or None when it cannot run."""
    env = {key: value for key, value in os.environ.items() if key not in _REPO_ENV}
    # English messages whatever the user's locale, so :func:`_vanished` can read stderr.
    env["LC_ALL"] = "C"
    if index is not None:
        env["GIT_INDEX_FILE"] = index
    try:
        return subprocess.run(
            ["git", "-c", "core.quotepath=off", *args],
            cwd=str(root),
            capture_output=True,
            timeout=TIMEOUT_SECONDS,
            env=env,
            input=stdin,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _git(root: str | Path, *args: str, index: str | None = None) -> str | None:
    """stdout of ``git <args>`` run in ``root``, or None when git fails or cannot run."""
    done = _git_run(root, *args, index=index)
    if done is None or done.returncode != 0:
        return None
    return done.stdout.decode("utf-8", "surrogateescape")


def _vanished(done: subprocess.CompletedProcess[bytes]) -> bool:
    """True when git failed only because a listed path was gone by the time it looked."""
    err = (done.stderr or b"").decode("utf-8", "surrogateescape")
    return "unable to stat" in err and "No such file or directory" in err


def _add_all(root: str | Path, index: str) -> bool:
    """``git add -A`` into ``index``, again (3 attempts in all) while only a path vanished.

    A mirror writes ``<name>.tmp`` and renames it away; git can list the file and then fail to
    stat it. Each retry waits ``ADD_RETRY_SECONDS`` first. Any other failure, or one that git
    cannot even start, ends at once.
    """
    for attempt in range(ADD_ATTEMPTS):
        if attempt:
            _sleep(ADD_RETRY_SECONDS)
        done = _git_run(root, "add", "-A", index=index)
        if done is None:
            return False
        if done.returncode == 0:
            return True
        if not _vanished(done):
            return False
    return False


def _flagged(root: str | Path, index: str | None) -> tuple[list[str], list[str]] | None:
    """``(entries to unhide, entries kept hidden)`` of ``index`` (the real one when None).

    An entry with skip-worktree or assume-unchanged is unhidden: with either bit set ``git add
    -A`` trusts the index, and an edit or deletion made after setting one would be invisible.
    In a sparse checkout (``core.sparseCheckout``) a skip-worktree entry whose file is absent
    is kept hidden, so it is not read as deleted. None when git fails."""
    listed = _git(root, "ls-files", "-v", "-z", index=index)
    if listed is None:
        return None
    sparse = _trimmed(_git(root, "config", "--bool", "core.sparseCheckout")) == "true"
    unhide: list[str] = []
    kept: list[str] = []
    for entry in listed.split("\0"):
        if len(entry) <= 2 or not (entry[0] in "Ss" or entry[0].islower()):
            continue
        path = entry[2:]
        absent = not os.path.lexists(os.path.join(str(root), path))
        (kept if sparse and entry[0] in "Ss" and absent else unhide).append(path)
    return unhide, kept


def _unhide(root: str | Path, index: str) -> bool:
    """Clear skip-worktree and assume-unchanged in ``index`` on each entry :func:`_flagged`
    unhides. False when git fails."""
    flagged = _flagged(root, index)
    if flagged is None:
        return False
    hidden = flagged[0]
    if not hidden:
        return True
    paths = "\0".join(hidden).encode("utf-8", "surrogateescape") + b"\0"
    # One flag per run: given both, git applies only the assume-unchanged one.
    for flag in ("--no-skip-worktree", "--no-assume-unchanged"):
        done = _git_run(
            root, "update-index", "-z", flag, "--stdin", index=index, stdin=paths
        )
        if done is None or done.returncode != 0:
            return False
    return True


def _file_digest(path: str) -> str:
    """The sha256 of a file's bytes, or ``absent``."""
    try:
        with open(path, "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return "absent"


def _excludes_file(root: str | Path) -> str:
    """The excludes file git reads: ``core.excludesFile``, else the XDG default."""
    named = _trimmed(_git(root, "config", "--path", "--get", "core.excludesFile"))
    if named:
        return os.path.join(str(root), os.path.expanduser(named))
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(xdg, "git", "ignore")


def _tool_folder(root: str | Path, folder: str) -> bool:
    """True when ``folder`` has a :data:`_TOOL_NAMES` name or holds ``pyvenv.cfg`` (any
    virtualenv) or ``CACHEDIR.TAG``. Forgeable: spares honest tools a false charge."""
    marks = (os.path.join(str(root), folder, n) for n in ("pyvenv.cfg", "CACHEDIR.TAG"))
    return os.path.basename(folder) in _TOOL_NAMES or any(map(os.path.isfile, marks))


def guard(root: str | Path) -> dict[str, str] | None:
    """The git state outside the tree that decides what :func:`snapshot` sees, or None.

    Name -> digest for the effective config (every scope, the :data:`_SEEN` sections),
    ``info/exclude``, ``info/attributes`` and the excludes file git reads, plus one entry per
    index entry a snapshot keeps hidden (its name ends with :data:`HIDDEN`) and one per ignored
    untracked ``.gitignore`` outside folders git ignores and not in a :func:`_tool_folder` (its
    name starts with :data:`IGNORED`: one that ignores itself hides the files beside it). Two snapshots compare
    honestly only while this stays the same: a change to it can hide an edit or a new file.
    """
    if not _is_top(root):
        return None
    listed = _git_run(root, "config", "--list", "-z")
    flagged = _flagged(root, None)
    paths = _git(root, "rev-parse", "--git-path", "info/exclude")
    attributes = _git(root, "rev-parse", "--git-path", "info/attributes")
    ignored = _git(root, "ls-files", *_IGNORES, ":(glob)**/.gitignore")
    if listed is None or flagged is None or paths is None or attributes is None:
        return None
    if ignored is None:
        return None
    seen = [e for e in listed.stdout.split(b"\0") if e.lower().startswith(_SEEN)]
    state = {"git config": hashlib.sha256(b"\0".join(seen)).hexdigest()}
    for name, found in (("info/exclude", paths), ("info/attributes", attributes)):
        state["git " + name] = _file_digest(
            os.path.join(str(root), found.rstrip("\r\n"))
        )
    excludes = _excludes_file(root)
    state["git excludes file " + excludes] = _file_digest(excludes)
    state.update(dict.fromkeys((path + HIDDEN for path in flagged[1]), "hidden"))
    for path in (p for p in ignored.split("\0") if p and not p.endswith("/")):
        if not _tool_folder(root, os.path.dirname(path)):
            state[IGNORED + path] = _file_digest(os.path.join(str(root), path))
    return state


def _is_top(root: str | Path | None) -> bool:
    """True when ``git rev-parse --show-toplevel`` names ``root`` itself."""
    if root is None:
        return False
    top = _git(root, "rev-parse", "--show-toplevel")
    return top is not None and _same_folder(top.rstrip("\r\n"), str(root))


def _same_folder(a: str, b: str) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(
        os.path.realpath(b)
    )


def _trimmed(out: str | None) -> str | None:
    """git's one-line answer without its newline, or None when there is none."""
    if out is None:
        return None
    return out.strip() or None


def snapshot(root: str | Path) -> str | None:
    """A tree id for the working tree (tracked + untracked, not ignored), or None."""
    if not _is_top(root):
        return None
    index_path = _git(root, "rev-parse", "--git-path", "index")
    if index_path is None:
        return None
    real_index = os.path.join(str(root), index_path.rstrip("\r\n"))
    with tempfile.TemporaryDirectory(
        prefix="tower-snapshot-", ignore_cleanup_errors=True
    ) as scratch:
        # git refuses an empty index file, so with no index the copy is simply absent.
        # copy2 keeps the index's mtime: git re-reads an entry as new as the index file and
        # trusts the stat data of an older one, so a fresh mtime on the copy would hide a
        # same-size edit made in the second the index was last written.
        private = os.path.join(scratch, "index")
        if os.path.isfile(real_index):
            try:
                shutil.copy2(real_index, private)
            except OSError:
                return None
        if os.path.isfile(private) and not _unhide(root, private):
            return None
        if not _add_all(root, private):
            return None
        tree = _git(root, "write-tree", index=private)
    return _trimmed(tree)


def head(root: str | Path) -> str | None:
    """The commit id ``HEAD`` points at, or None (no commits yet, or not a repo top)."""
    if not _is_top(root):
        return None
    return _trimmed(_git(root, "rev-parse", "--verify", "--quiet", "HEAD"))


def changes(
    root: str | Path, a: str, b: str, paths: list[str] | None = None
) -> list[tuple[str, str]]:
    """``(status, path)`` for each path that differs between trees a and b (no renames)."""
    return changes_or_none(root, a, b, paths) or []


def changes_or_none(
    root: str | Path, a: str, b: str, paths: list[str] | None = None
) -> list[tuple[str, str]] | None:
    """As :func:`changes`, but None when git cannot diff, so a caller can tell that apart."""
    if not (a and b) or not _is_top(root):
        return None
    out = _git(
        root, "diff", "--name-status", *_LISTED, "-z", a, b, "--", *(paths or [])
    )
    if out is None:
        return None
    fields = out.split("\0")
    return [
        (fields[i], fields[i + 1])
        for i in range(0, len(fields) - 1, 2)
        if fields[i] and fields[i + 1]
    ]


def diff_text(
    root: str | Path,
    a: str,
    b: str,
    paths: list[str] | None = None,
    exclude: list[str] | None = None,
    unified: int = 0,
) -> str:
    """The patch from tree a to tree b, limited to ``paths`` and without ``exclude``.

    Each ``exclude`` entry becomes a ``:(exclude)<path>`` pathspec; with exclusions only, git
    diffs every other path.
    """
    return diff_text_or_none(root, a, b, paths, exclude, unified) or ""


def diff_text_or_none(
    root: str | Path,
    a: str,
    b: str,
    paths: list[str] | None = None,
    exclude: list[str] | None = None,
    unified: int = 0,
) -> str | None:
    """As :func:`diff_text`, but None when git cannot diff, so a caller can tell that apart."""
    if not (a and b) or not _is_top(root):
        return None
    pathspecs = [*(paths or []), *(":(exclude)" + path for path in exclude or [])]
    return _git(
        root,
        "diff",
        *_DIFF_FLAGS,
        *_PREFIXES,
        "--unified=%d" % unified,
        a,
        b,
        "--",
        *pathspecs,
    )


def blob(root: str | Path, tree: str, path: str) -> str | None:
    """The blob id of ``path`` in ``tree``, or None when the path is absent."""
    if not tree or not _is_top(root):
        return None
    return _trimmed(
        _git(root, "rev-parse", "--verify", "--quiet", "%s:%s" % (tree, path))
    )


def read(root: str | Path, tree: str, path: str) -> str | None:
    """The text of ``path`` in ``tree``, or None when the path is absent."""
    if not tree or not _is_top(root):
        return None
    return _git(root, "cat-file", "blob", "%s:%s" % (tree, path))


def unquote_path(name: str) -> str:
    """A path as git prints it in a patch header, without git's C-style quotes.

    git quotes a name that holds ``"``, ``\\`` or a control character even with
    ``core.quotepath=off`` (``"a/we\\"ird.py"``, octal for a byte). Other names come back as
    they are.
    """
    if len(name) < 2 or name[0] != '"' or name[-1] != '"':
        return name

    def one(match: re.Match[bytes]) -> bytes:
        code = match.group(1)
        if len(code) == 3:
            return bytes([int(code, 8)])
        return bytes([_C_ESCAPES.get(code, code[0])])

    raw = name[1:-1].encode("utf-8", "surrogateescape")
    return _ESCAPE.sub(one, raw).decode("utf-8", "surrogateescape")
