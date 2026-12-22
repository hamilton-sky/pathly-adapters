"""Every git command parallel lanes run, in one place (parallel-lanes, Story 2).

Worktree tasks, their merges, the landing and the cleanup all call these functions instead of
running git themselves. Each runs ``git`` with an argv list (never a shell string) in a given
folder through ``proof.tree._git_run``, which scrubs the variables that would point git at another
repo or index and forces English messages, and returns the completed process (any exit code) or
None when git cannot run. Commands that make a commit pass a fixed identity, so a repo with no
``user.name``/``user.email`` still works.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
from typing import Optional, Sequence

from sky_tower_orchestrator.proof import tree

Done = Optional["subprocess.CompletedProcess[bytes]"]

# The identity of every commit lanes make (a merge commit included).
IDENTITY = ("-c", "user.name=Sky-Tower", "-c", "user.email=tower@localhost")

# The line ``ensure_excluded`` keeps in the repository's ``info/exclude``.
EXCLUDE_LINE = ".sky-tower/lanes/"


def run(folder: str, *args: str, stdin: bytes | None = None) -> Done:
    """``git <args>`` in ``folder``."""
    return tree._git_run(folder, *args, stdin=stdin)


def out(done: Done) -> str | None:
    """A successful run's stdout without its trailing newline, else None."""
    if done is None or done.returncode != 0:
        return None
    return done.stdout.decode("utf-8", "surrogateescape").strip() or None


def lines(done: Done) -> list[str]:
    """A successful run's stdout lines (empty ones dropped), else []."""
    text = out(done)
    return [line for line in (text or "").splitlines() if line.strip()]


# ── worktrees ────────────────────────────────────────────────────────────────


def worktree_add(root: str, path: str, branch: str, commit: str) -> Done:
    """``git worktree add -B <branch> <path> <commit>`` (the branch is reset to ``commit``)."""
    return run(root, "worktree", "add", "-B", branch, path, commit)


def worktree_checkout(root: str, path: str, branch: str) -> Done:
    """``git worktree add <path> <branch>``: an existing branch, kept where it is."""
    return run(root, "worktree", "add", path, branch)


def worktree_paths(root: str) -> list[str]:
    """The real paths of the worktrees ``git worktree list --porcelain`` names."""
    prefix = "worktree "
    return [
        os.path.realpath(line[len(prefix) :])
        for line in lines(worktree_list(root))
        if line.startswith(prefix)
    ]


def worktree_remove(root: str, path: str) -> Done:
    """``git worktree remove --force <path>`` (an unlocked worktree, even with changes)."""
    return run(root, "worktree", "remove", "--force", path)


def worktree_lock(root: str, path: str) -> Done:
    return run(root, "worktree", "lock", "--reason", "sky-tower lane", path)


def worktree_unlock(root: str, path: str) -> Done:
    return run(root, "worktree", "unlock", path)


def worktree_list(root: str) -> Done:
    """``git worktree list --porcelain``."""
    return run(root, "worktree", "list", "--porcelain")


def worktree_prune(root: str) -> Done:
    return run(root, "worktree", "prune")


# ── refs and branches ────────────────────────────────────────────────────────


def rev_parse(folder: str, rev: str) -> Done:
    """``git rev-parse --verify --quiet <rev>^{commit}``: a commit id, or a failed run."""
    return run(folder, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")


def tree_of(folder: str, rev: str) -> str | None:
    """The tree id of ``rev``, or None."""
    return out(run(folder, "rev-parse", "--verify", "--quiet", f"{rev}^{{tree}}"))


def parents(folder: str, rev: str) -> list[str]:
    """The parent commit ids of ``rev`` (``[]`` for a root commit or an unreadable one)."""
    return (out(run(folder, "rev-list", "--parents", "-n", "1", rev)) or "").split()[1:]


def is_ancestor(folder: str, ancestor: str, rev: str) -> bool:
    """True when ``ancestor`` is ``rev`` or one of its ancestors."""
    done = run(folder, "merge-base", "--is-ancestor", ancestor, rev)
    return done is not None and done.returncode == 0


def merge_base(folder: str, a: str, b: str) -> str | None:
    return out(run(folder, "merge-base", a, b))


def merge_tree(folder: str, a: str, b: str) -> str | None:
    """The tree ``git merge`` of ``a`` and ``b`` makes (``merge-tree --write-tree``), or None
    when they conflict or git cannot tell."""
    text = out(run(folder, "merge-tree", "--write-tree", a, b))
    return text.splitlines()[0] if text else None


def update_ref(root: str, ref: str, oid: str) -> Done:
    return run(root, "update-ref", ref, oid)


def delete_ref(root: str, ref: str) -> Done:
    return run(root, "update-ref", "-d", ref)


def branch_delete(root: str, branch: str) -> Done:
    return run(root, "branch", "-D", branch)


def goal_branches(root: str, goal: str) -> Done:
    """The goal's lane branches, one ``tower/<goal>/...`` name per line."""
    return run(
        root, "for-each-ref", "--format=%(refname:short)", f"refs/heads/tower/{goal}/"
    )


# ── commits ──────────────────────────────────────────────────────────────────


def commit_all(folder: str, message: str) -> Done:
    """``git add -A`` then ``git commit`` in ``folder``; "nothing to commit" is a result."""
    added = run(folder, "add", "-A")
    if added is None or added.returncode != 0:
        return added
    return run(folder, *IDENTITY, "commit", "-q", "-m", message)


def nothing_to_commit(done: Done) -> bool:
    """True when a :func:`commit_all` found nothing to commit."""
    if done is None or done.returncode == 0:
        return False
    text = (done.stdout or b"") + (done.stderr or b"")
    return b"nothing to commit" in text or b"nothing added to commit" in text


def commit_tree(root: str, tree_id: str, parents: Sequence[str], message: str) -> Done:
    """``git commit-tree <tree> -p <parent>... -m <message>``; prints the new commit id."""
    args = ["commit-tree", tree_id]
    for parent in parents:
        args += ["-p", parent]
    return run(root, *IDENTITY, *args, "-m", message)


def tree_without(
    folder: str, tree_id: str, base: str, paths: Sequence[str]
) -> str | None:
    """``tree_id`` with each of ``paths`` put back as it is in the commit ``base`` (gone when
    ``base`` has none), written through a private index; None when git fails."""
    if not paths:
        return tree_id
    with tempfile.TemporaryDirectory(prefix="tower-lane-") as scratch:
        index = os.path.join(scratch, "index")
        read = tree._git_run(folder, "read-tree", tree_id, index=index)
        specs = [":(literal)" + path for path in paths]
        reset = tree._git_run(folder, "reset", "-q", base, "--", *specs, index=index)
        if read is None or read.returncode or reset is None or reset.returncode:
            return None
        return out(tree._git_run(folder, "write-tree", index=index))


def point_branch(folder: str, branch: str, commit: str) -> Done:
    """Move ``branch`` to ``commit`` and make it the checkout of the worktree ``folder``, with
    its index read from ``commit`` (the files are not touched)."""
    ref = f"refs/heads/{branch}"
    for args in (("update-ref", ref, commit), ("symbolic-ref", "HEAD", ref)):
        done = run(folder, *args)
        if done is None or done.returncode != 0:
            return done
    return run(folder, "reset", "-q")


# ── merges ───────────────────────────────────────────────────────────────────


def merge(folder: str, ref: str, message: str, *, commit: bool = True) -> Done:
    """``git merge --no-ff [--no-commit] -m <message> <ref>`` in ``folder``."""
    extra = () if commit else ("--no-commit",)
    return run(
        folder, *IDENTITY, "merge", "--no-ff", "--no-edit", *extra, "-m", message, ref
    )


def commit_merge(folder: str, message: str) -> Done:
    """``git commit -m <message>`` in ``folder``: concludes a merge stopped by ``--no-commit``
    with what the merge staged only (nothing else is added)."""
    return run(folder, *IDENTITY, "commit", "-q", "-m", message)


def merge_abort(folder: str) -> Done:
    return run(folder, "merge", "--abort")


def conflicts(folder: str) -> Done:
    """The paths a stopped merge left unmerged, one per line."""
    return run(folder, "diff", "--name-only", "--diff-filter=U")


# ── patches ──────────────────────────────────────────────────────────────────


def diff_names(folder: str, a: str, b: str) -> Done:
    """The paths that differ between ``a`` and ``b``, one per line."""
    return run(folder, "diff", "--name-only", "--no-renames", a, b)


def diff_binary(folder: str, a: str, b: str) -> Done:
    """``git diff --binary <a> <b>``: a patch ``git apply`` can apply (stdout is bytes)."""
    return run(
        folder, "diff", "--binary", "--no-color", "--no-ext-diff", "--no-renames", a, b
    )


def apply_check(folder: str, patch: bytes) -> Done:
    """``git apply --check``: would ``patch`` apply to the working tree?"""
    return run(folder, "apply", "--check", stdin=patch)


def apply(folder: str, patch: bytes) -> Done:
    """``git apply``: change the working tree's files only, never the index or ``HEAD``."""
    return run(folder, "apply", stdin=patch)


# ── the exclude line ─────────────────────────────────────────────────────────


def ensure_excluded(root: str) -> bool:
    """Add ``.sky-tower/lanes/`` once to ``$(git rev-parse --git-common-dir)/info/exclude``."""
    common = out(run(root, "rev-parse", "--git-common-dir"))
    if not common:
        return False
    if not os.path.isabs(common):
        common = os.path.join(root, common)
    info = os.path.join(common, "info")
    path = os.path.join(info, "exclude")
    try:
        os.makedirs(info, exist_ok=True)
        text = ""
        if os.path.isfile(path):
            with open(path, encoding="utf-8", errors="surrogateescape") as fh:
                text = fh.read()
        if EXCLUDE_LINE in (line.strip() for line in text.splitlines()):
            return True
        with open(path, "a", encoding="utf-8", errors="surrogateescape") as fh:
            fh.write(
                ("" if not text or text.endswith("\n") else "\n") + EXCLUDE_LINE + "\n"
            )
    except OSError:
        return False
    return True
