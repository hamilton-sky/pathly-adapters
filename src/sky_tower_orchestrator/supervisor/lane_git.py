"""Every git command parallel lanes run, in one place (parallel-lanes, Story 2).

Worktree tasks, their merges, the landing and the cleanup all call these functions instead of
running git themselves. Each runs ``git`` with an argv list (never a shell string) in a given
folder through ``proof.tree._git_run``, which scrubs the variables that would point git at another
repo or index and forces English messages, and returns the completed process (any exit code) or
None when git cannot run. Commands that make a commit pass a fixed identity, so a repo with no
``user.name``/``user.email`` still works.

An agent can write the repository's hooks and config, so no lane git command runs a hook
(``core.hooksPath`` is pointed at nothing), and the commands that build the supervisor's own
trees and commits (:func:`sealed`) read no repository config at all: no merge driver, filter,
fsmonitor or signing program an agent configured runs or changes their result.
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

# Every lane git command runs with this: no hook runs, whatever the repository's hooks folder
# or ``core.hooksPath`` holds (the command line's config wins over the repository's).
NO_HOOKS = ("-c", "core.hooksPath=" + os.devnull)


def run(folder: str, *args: str, stdin: bytes | None = None) -> Done:
    """``git <args>`` in ``folder``, running no hook."""
    return tree._git_run(folder, *NO_HOOKS, *args, stdin=stdin)


def git_path(folder: str, name: str) -> str | None:
    """The absolute path of ``name`` in ``folder``'s git dir (``rev-parse --git-path``)."""
    path = out(run(folder, "rev-parse", "--git-path", name))
    return os.path.join(folder, path) if path else None


def sealed(
    folder: str, *args: str, index: str | None = None, work_tree: str | None = None
) -> Done:
    """``git <args>`` on ``folder``'s objects through a scratch git dir: no repository, global
    or system config, hooks or ``info/attributes`` is read, so nothing an agent wrote there
    runs or changes the result. It names no refs: pass commit and tree ids."""
    objects = git_path(folder, "objects")
    form = out(run(folder, "rev-parse", "--show-object-format")) or "sha1"
    if not objects:
        return None
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in tree._REPO_ENV and not key.startswith("GIT_CONFIG")
    }
    config = f"[core]\n\trepositoryformatversion = 1\n[extensions]\n\tobjectformat = {form}\n"
    with tempfile.TemporaryDirectory(prefix="tower-git-") as scratch:
        os.mkdir(os.path.join(scratch, "objects"))
        os.mkdir(os.path.join(scratch, "refs"))
        for name, text in (("HEAD", "ref: refs/heads/tower\n"), ("config", config)):
            with open(os.path.join(scratch, name), "w", encoding="utf-8") as fh:
                fh.write(text)
        env.update(GIT_DIR=scratch, GIT_OBJECT_DIRECTORY=objects, LC_ALL="C")
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        if index:
            env["GIT_INDEX_FILE"] = index
        if work_tree:
            env["GIT_WORK_TREE"] = work_tree
        try:
            return subprocess.run(
                ["git", "-c", "core.quotepath=off", *args],
                cwd=work_tree or scratch,
                capture_output=True,
                timeout=tree.TIMEOUT_SECONDS,
                env=env,
            )
        except (OSError, subprocess.SubprocessError):
            return None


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


def cut_of(folder: str, integrate: str) -> str | None:
    """The integration commit the worktree ``folder`` builds on: its ``HEAD`` when that is on
    the integration worktree's ``HEAD``, else where the two meet."""
    head = out(rev_parse(folder, "HEAD"))
    target = out(rev_parse(integrate, "HEAD"))
    if not head or not target or is_ancestor(folder, head, target):
        return head
    return merge_base(folder, head, target)


def merge_trees(folder: str, a: str, b: str) -> tuple[str | None, list[str], Done]:
    """``(tree, [], run)``: the tree merging the commits ``a`` and ``b`` makes
    (``merge-tree --write-tree``, :func:`sealed`); ``(None, conflicting paths, run)`` when they
    conflict; ``(None, [], run)`` when git fails."""
    done = sealed(
        folder, "merge-tree", "--write-tree", "--name-only", "--no-messages", a, b
    )
    text = (done.stdout or b"").decode("utf-8", "surrogateescape") if done else ""
    found = [line for line in text.splitlines() if line.strip()]
    if done is not None and done.returncode == 0 and found:
        return found[0], [], done
    if done is not None and done.returncode == 1 and found:
        return None, sorted(set(found[1:])), done
    return None, [], done


def merge_tree(folder: str, a: str, b: str) -> str | None:
    """The tree merging ``a`` and ``b`` makes, or None when they conflict or git cannot tell."""
    return merge_trees(folder, a, b)[0]


def update_ref(root: str, ref: str, oid: str) -> Done:
    return run(root, "update-ref", ref, oid)


def delete_ref(root: str, ref: str) -> Done:
    return run(root, "update-ref", "--no-deref", "-d", ref)


def branch_delete(root: str, branch: str) -> Done:
    return run(root, "branch", "-D", branch)


def goal_branches(root: str, goal: str) -> Done:
    """The goal's lane branches, one ``tower/<goal>/...`` name per line."""
    refs = f"refs/heads/tower/{goal}/"
    return run(root, "for-each-ref", "--format=%(refname:lstrip=2)", refs)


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
    """``git commit-tree <tree> -p <parent>... -m <message>`` (:func:`sealed`: never signed
    by a program the repository's config names); prints the new commit id."""
    args = ["commit-tree", tree_id]
    for parent in parents:
        args += ["-p", parent]
    return sealed(root, *IDENTITY, *args, "-m", message)


def tree_without(
    folder: str, tree_id: str, base: str, paths: Sequence[str]
) -> str | None:
    """``tree_id`` with each of ``paths`` put back as it is in the commit ``base`` (gone when
    ``base`` has none), written through a private index; None when git fails."""
    if not paths:
        return tree_id
    with tempfile.TemporaryDirectory(prefix="tower-lane-") as scratch:
        index = os.path.join(scratch, "index")
        read = sealed(folder, "read-tree", tree_id, index=index)
        specs = [":(literal)" + path for path in paths]
        reset = sealed(
            folder, "reset", "-q", base, "--", *specs, index=index, work_tree=folder
        )
        if read is None or read.returncode or reset is None or reset.returncode:
            return None
        return out(sealed(folder, "write-tree", index=index))


def checkout_tree(folder: str, tree_id: str, dest: str) -> Done:
    """Write the files of ``tree_id`` into the empty folder ``dest`` through a private index
    (:func:`sealed`): a checkout made from ``folder``'s objects alone."""
    with tempfile.TemporaryDirectory(prefix="tower-lane-") as scratch:
        index = os.path.join(scratch, "index")
        return sealed(
            folder, "read-tree", "--reset", "-u", tree_id, index=index, work_tree=dest
        )


def index_tree(folder: str) -> str | None:
    """The tree the index of the worktree ``folder`` holds (None when it has unmerged paths)."""
    index = git_path(folder, "index")
    return out(sealed(folder, "write-tree", index=index)) if index else None


def point_branch(folder: str, branch: str, commit: str) -> Done:
    """Move ``branch`` to ``commit`` and make it the checkout of the worktree ``folder``, with
    its index read from ``commit`` (the files are not touched)."""
    ref = f"refs/heads/{branch}"
    for args in (("update-ref", ref, commit), ("symbolic-ref", "HEAD", ref)):
        done = run(folder, *args)
        if done is None or done.returncode != 0:
            return done
    return sealed(folder, "read-tree", commit, index=git_path(folder, "index"))


def switch_tree(folder: str, old: str, new: str) -> Done:
    """Make the index and files of the worktree ``folder`` go from the commit or tree ``old``
    to ``new`` (``read-tree -m -u``, :func:`sealed`); its ``HEAD`` is not moved."""
    index = git_path(folder, "index")
    # Refresh stat info first, as merge does: a file re-written with the same bytes is clean.
    sealed(folder, "update-index", "-q", "--refresh", index=index, work_tree=folder)
    return sealed(
        folder, "read-tree", "-m", "-u", old, new, index=index, work_tree=folder
    )


def move_branch(folder: str, branch: str, new: str, old: str) -> Done:
    """``update-ref refs/heads/<branch> <new> <old>``: fails when the branch is not at ``old``."""
    return run(folder, "update-ref", f"refs/heads/{branch}", new, old)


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
    """``git diff --binary <a> <b>`` of two commit ids (:func:`sealed`: no textconv, diff
    driver or prefix setting from the repository's config): a patch ``git apply`` can apply
    (stdout is bytes)."""
    return sealed(
        folder,
        "diff",
        "--binary",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        "--no-renames",
        a,
        b,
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
