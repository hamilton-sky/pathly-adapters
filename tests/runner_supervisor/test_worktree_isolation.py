"""`WorktreeIsolation` and `lane_git` on a real temporary git repo (parallel-lanes, Story 2).

A worktree task gets `<root>/.sky-tower/lanes/<goal>/<task>` on branch `tower/<goal>/<task>`, cut
from the goal's integration head. The integration base is a commit of the project's working tree
(`proof.tree.snapshot` + `commit-tree -p HEAD`), so a worktree sees uncommitted and untracked
work; it is refreshed before each later new worktree. The project's `HEAD`, index and branch are
never touched.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from sky_tower_orchestrator.supervisor import lane_git
from sky_tower_orchestrator.supervisor.isolation import WorktreeIsolation as Exported
from sky_tower_orchestrator.supervisor.worktree_isolation import (
    WorktreeIsolation,
    WorktreeUnavailable,
    usable,
)

GOAL = "goal1234-aaaa-bbbb"
G = GOAL[:8]


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    (root / "tracked.txt").write_text("one\n", encoding="utf-8")
    (root / "src").mkdir()
    (root / "src" / "api.py").write_text("x = 1\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "first")
    return root


class _State:
    db_path = "/db/tower.db"
    fsm_port = 8765

    def __init__(self, root: Path) -> None:
        self.project_root = str(root)


def _project_view(root: Path) -> tuple[str, str, str, str]:
    return (
        _git(root, "rev-parse", "HEAD"),
        _git(root, "symbolic-ref", "HEAD"),
        _git(root, "ls-files", "--stage"),
        _git(root, "diff", "--cached", "--name-only"),
    )


def _task(task_id: str) -> dict:
    return {"id": task_id, "text": "t", "files": ["src/api.py"]}


def test_the_class_is_exported_from_isolation():
    assert Exported is WorktreeIsolation


def test_a_task_worktree_is_cut_from_the_integration_head(tmp_path: Path):
    root = _repo(tmp_path)
    (root / "tracked.txt").write_text("two\n", encoding="utf-8")  # uncommitted
    (root / "new.txt").write_text("untracked\n", encoding="utf-8")  # untracked
    before = _project_view(root)
    state = _State(root)
    iso = WorktreeIsolation(GOAL, str(root))

    ws = iso.acquire(_task("task0001-xyz"), state)

    lanes = root / ".sky-tower" / "lanes" / G
    integrate = lanes / "integrate"
    assert Path(ws.cwd) == lanes / "task0001"
    assert ws.lease_id == "task0001-xyz"
    assert ws.env["SKY_TOWER_DB_PATH"] == "/db/tower.db"
    assert ws.env["SKY_TOWER_FSM_HTTP_PORT"] == "8765"
    assert integrate.is_dir()
    assert _git(integrate, "rev-parse", "--abbrev-ref", "HEAD").strip() == (
        f"tower/{G}/integration"
    )
    assert _git(Path(ws.cwd), "rev-parse", "--abbrev-ref", "HEAD").strip() == (
        f"tower/{G}/task0001"
    )
    base = _git(root, "rev-parse", f"refs/tower/{G}/base").strip()
    assert _git(root, "rev-parse", f"{base}^").strip() == before[0].strip()
    for folder in (integrate, Path(ws.cwd)):
        assert (folder / "tracked.txt").read_text(encoding="utf-8") == "two\n"
        assert (folder / "new.txt").read_text(encoding="utf-8") == "untracked\n"

    listing = _git(root, "worktree", "list", "--porcelain").split("\n\n")
    record = [r for r in listing if r.startswith(f"worktree {ws.cwd}")]
    assert record and "\nlocked" in record[0]

    exclude = Path(_git(root, "rev-parse", "--git-common-dir").strip())
    if not exclude.is_absolute():
        exclude = root / exclude
    lines = (exclude / "info" / "exclude").read_text(encoding="utf-8").splitlines()
    assert lines.count(".sky-tower/lanes/") == 1
    assert ".sky-tower" not in _git(root, "status", "--porcelain")
    assert _project_view(root) == before


def test_a_retry_reuses_the_worktree_and_a_recut_cuts_it_again(tmp_path: Path):
    root = _repo(tmp_path)
    before = _project_view(root)
    state = _State(root)
    iso = WorktreeIsolation(GOAL, str(root))
    task = _task("task0002-xyz")

    ws = iso.acquire(task, state)
    (Path(ws.cwd) / "written.txt").write_text("mine\n", encoding="utf-8")
    again = iso.acquire(task, state)
    assert again.cwd == ws.cwd
    assert (Path(ws.cwd) / "written.txt").is_file(), "a retry must not recreate"
    iso.release(ws, success=False)
    assert Path(ws.cwd).is_dir(), "a failed task's worktree is kept"

    integrate = root / ".sky-tower" / "lanes" / G / "integrate"
    (integrate / "merged.txt").write_text("from a merge\n", encoding="utf-8")
    _git(integrate, "add", "-A")
    _git(integrate, "commit", "-q", "-m", "a merged task")

    iso.recut(task["id"])
    recut = iso.acquire(task, state)
    assert recut.cwd == ws.cwd
    head = _git(Path(recut.cwd), "rev-parse", "HEAD").strip()
    assert head == _git(root, "rev-parse", f"tower/{G}/integration").strip()
    assert (Path(recut.cwd) / "merged.txt").is_file()
    assert not (Path(recut.cwd) / "written.txt").exists()

    (Path(recut.cwd) / "second.txt").write_text("kept\n", encoding="utf-8")
    assert iso.acquire(task, state).cwd == ws.cwd
    assert (Path(recut.cwd) / "second.txt").is_file(), "the recut mark is cleared"
    iso.recut("no-such-task")  # a no-op
    assert _project_view(root) == before


def test_a_later_worktree_sees_the_project_trees_new_work(tmp_path: Path):
    root = _repo(tmp_path)
    state = _State(root)
    iso = WorktreeIsolation(GOAL, str(root))
    iso.acquire(_task("task0003-xyz"), state)

    (root / "later.txt").write_text("done in the shared tree\n", encoding="utf-8")
    ws = iso.acquire(_task("task0004-xyz"), state)

    assert (Path(ws.cwd) / "later.txt").read_text(encoding="utf-8") == (
        "done in the shared tree\n"
    )
    exclude = root / ".git" / "info" / "exclude"
    assert (
        exclude.read_text(encoding="utf-8").splitlines().count(".sky-tower/lanes/") == 1
    )


def test_a_second_isolation_of_the_goal_reuses_the_integration_worktree(
    tmp_path: Path,
):
    root = _repo(tmp_path)
    state = _State(root)
    WorktreeIsolation(GOAL, str(root)).acquire(_task("task0005-xyz"), state)
    integrate = root / ".sky-tower" / "lanes" / G / "integrate"
    (integrate / "kept.txt").write_text("k\n", encoding="utf-8")
    _git(integrate, "add", "-A")
    _git(integrate, "commit", "-q", "-m", "k")

    ws = WorktreeIsolation(GOAL, str(root)).acquire(_task("task0006-xyz"), state)

    assert (Path(ws.cwd) / "kept.txt").is_file()


def test_max_concurrency_is_the_configured_pool(tmp_path: Path):
    assert WorktreeIsolation(GOAL, str(tmp_path)).max_concurrency({"a"}) == 4
    assert (
        WorktreeIsolation(GOAL, str(tmp_path), max_workers=2).max_concurrency(set())
        == 2
    )


def test_a_folder_that_is_not_a_repo_is_unavailable(tmp_path: Path):
    plain = tmp_path / "plain"
    plain.mkdir()
    assert not usable(str(plain))
    with pytest.raises(WorktreeUnavailable):
        WorktreeIsolation(GOAL, str(plain)).acquire(_task("t1"), _State(plain))


def test_a_repo_with_no_commit_is_unavailable(tmp_path: Path):
    empty = tmp_path / "empty"
    empty.mkdir()
    _git(empty, "init", "-q")
    assert not usable(str(empty))
    with pytest.raises(WorktreeUnavailable):
        WorktreeIsolation(GOAL, str(empty)).acquire(_task("t1"), _State(empty))


# ── lane_git, one test per group of commands ─────────────────────────────────


def test_merge_no_ff_no_commit_conflicts_and_abort(tmp_path: Path):
    root = _repo(tmp_path)
    _git(root, "checkout", "-q", "-b", "clean")
    (root / "other.txt").write_text("o\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "clean")
    _git(root, "checkout", "-q", "-b", "side", "main")
    (root / "tracked.txt").write_text("side\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "side")
    _git(root, "checkout", "-q", "main")
    (root / "tracked.txt").write_text("main\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "main")
    head = _git(root, "rev-parse", "HEAD")

    done = lane_git.merge(str(root), "clean", "merge clean", commit=False)
    assert done is not None and done.returncode == 0
    assert (root / "other.txt").is_file()
    assert _git(root, "rev-parse", "HEAD") == head, "--no-commit made no commit"
    assert lane_git.merge_abort(str(root)).returncode == 0
    assert not (root / "other.txt").exists()

    clash = lane_git.merge(str(root), "side", "merge side")
    assert clash is not None and clash.returncode != 0
    assert lane_git.lines(lane_git.conflicts(str(root))) == ["tracked.txt"]
    assert lane_git.merge_abort(str(root)).returncode == 0
    assert (root / "tracked.txt").read_text(encoding="utf-8") == "main\n"
    assert _git(root, "status", "--porcelain") == ""

    done = lane_git.merge(str(root), "clean", "merge clean")
    assert done.returncode == 0
    parents = _git(root, "rev-list", "--parents", "-n", "1", "HEAD").split()
    assert len(parents) == 3, "--no-ff made a merge commit"


def test_refs_and_branches(tmp_path: Path):
    root = _repo(tmp_path)
    head = lane_git.out(lane_git.rev_parse(str(root), "HEAD"))
    assert head == _git(root, "rev-parse", "HEAD").strip()
    ref = f"refs/tower/{G}/base"
    assert lane_git.update_ref(str(root), ref, head).returncode == 0
    assert lane_git.out(lane_git.rev_parse(str(root), ref)) == head
    assert lane_git.delete_ref(str(root), ref).returncode == 0
    assert lane_git.out(lane_git.rev_parse(str(root), ref)) is None

    for name in (f"tower/{G}/aaaa1111", f"tower/{G}/integration", "tower/zzzz9999/x"):
        _git(root, "branch", name)
    assert sorted(lane_git.lines(lane_git.goal_branches(str(root), G))) == [
        f"tower/{G}/aaaa1111",
        f"tower/{G}/integration",
    ]
    assert lane_git.branch_delete(str(root), f"tower/{G}/aaaa1111").returncode == 0
    assert lane_git.lines(lane_git.goal_branches(str(root), G)) == [
        f"tower/{G}/integration"
    ]


def test_worktree_commands(tmp_path: Path):
    root = _repo(tmp_path)
    path = str(root / ".sky-tower" / "lanes" / G / "w")
    head = _git(root, "rev-parse", "HEAD").strip()
    assert lane_git.worktree_add(str(root), path, f"tower/{G}/w", head).returncode == 0
    assert lane_git.worktree_lock(str(root), path).returncode == 0
    assert "locked" in lane_git.out(lane_git.worktree_list(str(root)))
    assert lane_git.worktree_unlock(str(root), path).returncode == 0
    assert lane_git.worktree_remove(str(root), path).returncode == 0
    assert lane_git.run(str(root), "worktree", "prune").returncode == 0
    assert path not in lane_git.out(lane_git.worktree_list(str(root)))


def test_commits_without_an_identity(tmp_path: Path, monkeypatch):
    root = _repo(tmp_path)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-global"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    assert lane_git.nothing_to_commit(lane_git.commit_all(str(root), "nothing"))
    (root / "made.txt").write_text("m\n", encoding="utf-8")
    done = lane_git.commit_all(str(root), "made")
    assert done.returncode == 0 and not lane_git.nothing_to_commit(done)
    assert _git(root, "log", "-1", "--format=%an <%ae>").strip() == (
        "Sky-Tower <tower@localhost>"
    )
    tree = _git(root, "rev-parse", "HEAD^{tree}").strip()
    head = _git(root, "rev-parse", "HEAD").strip()
    made = lane_git.out(lane_git.commit_tree(str(root), tree, [head], "tower: base"))
    assert made and _git(root, "rev-parse", f"{made}^").strip() == head


def test_a_binary_diff_applies_only_to_a_tree_that_did_not_move(tmp_path: Path):
    root = _repo(tmp_path)
    a = _git(root, "rev-parse", "HEAD").strip()
    (root / "tracked.txt").write_text("changed\n", encoding="utf-8")
    _git(root, "commit", "-q", "-am", "change")
    b = _git(root, "rev-parse", "HEAD").strip()
    patch = lane_git.diff_binary(str(root), a, b).stdout
    assert lane_git.lines(lane_git.diff_names(str(root), a, b)) == ["tracked.txt"]

    _git(root, "checkout", "-q", a)
    assert lane_git.apply_check(str(root), patch).returncode == 0
    assert lane_git.apply(str(root), patch).returncode == 0
    assert (root / "tracked.txt").read_text(encoding="utf-8") == "changed\n"

    _git(root, "checkout", "-q", "--", "tracked.txt")
    (root / "tracked.txt").write_text("moved\n", encoding="utf-8")
    assert lane_git.apply_check(str(root), patch).returncode != 0
    assert (root / "tracked.txt").read_text(encoding="utf-8") == "moved\n"


def test_ensure_excluded_adds_the_line_once(tmp_path: Path):
    root = _repo(tmp_path)
    assert lane_git.ensure_excluded(str(root))
    assert lane_git.ensure_excluded(str(root))
    text = (root / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert text.splitlines().count(".sky-tower/lanes/") == 1


@pytest.mark.parametrize("module", ["worktree_isolation", "mixed_isolation"])
def test_each_module_imports_first_in_a_fresh_interpreter(module: str):
    from _paths import SRC

    code = f"import sky_tower_orchestrator.supervisor.{module}"
    done = subprocess.run(
        [sys.executable, "-c", code],
        env={**os.environ, "PYTHONPATH": str(SRC)},
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr


def test_a_lost_integration_folder_keeps_the_branchs_unlanded_commits(tmp_path: Path):
    root = _repo(tmp_path)
    state = _State(root)
    WorktreeIsolation(GOAL, str(root)).acquire(_task("task0005-xyz"), state)
    integrate = root / ".sky-tower" / "lanes" / G / "integrate"
    (integrate / "merged.txt").write_text("unlanded\n", encoding="utf-8")
    _git(integrate, "add", "-A")
    _git(integrate, "commit", "-q", "-m", "an unlanded merge")
    unlanded = _git(integrate, "rev-parse", "HEAD").strip()
    _git(root, "worktree", "remove", "--force", str(integrate))

    ws = WorktreeIsolation(GOAL, str(root)).acquire(_task("task0006-xyz"), state)

    branch = f"tower/{G}/integration"
    _git(root, "merge-base", "--is-ancestor", unlanded, branch)  # raises when dropped
    assert (Path(ws.cwd) / "merged.txt").is_file()


def test_a_leftover_plain_folder_is_not_handed_back_as_a_worktree(tmp_path: Path):
    root = _repo(tmp_path)
    iso = WorktreeIsolation(GOAL, str(root))
    leftover = Path(iso.path_of("task0007-xyz"))
    leftover.mkdir(parents=True)
    (leftover / "left.txt").write_text("old\n", encoding="utf-8")

    ws = iso.acquire(_task("task0007-xyz"), _State(root))

    assert _git(Path(ws.cwd), "rev-parse", "--abbrev-ref", "HEAD").strip() == (
        f"tower/{G}/task0007"
    )
    listing = _git(root, "worktree", "list", "--porcelain")
    assert f"worktree {ws.cwd}\n" in listing
    kept = [p for p in leftover.parent.rglob("left.txt") if p.parent != leftover]
    assert kept, "the leftover folder's files are kept aside, not deleted"


def test_a_symlink_at_a_lane_path_is_not_handed_back_as_a_worktree(tmp_path: Path):
    root = _repo(tmp_path)
    iso = WorktreeIsolation(GOAL, str(root))
    other = iso.acquire(_task("task0008-xyz"), _State(root))
    link = Path(iso.path_of("task0009-xyz"))
    link.symlink_to(other.cwd, target_is_directory=True)

    ws = iso.acquire(_task("task0009-xyz"), _State(root))

    assert not Path(ws.cwd).is_symlink()
    assert _git(Path(ws.cwd), "rev-parse", "--abbrev-ref", "HEAD").strip() == (
        f"tower/{G}/task0009"
    )
    assert Path(other.cwd).is_dir(), "the worktree the link pointed at is untouched"
