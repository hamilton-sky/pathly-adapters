"""A loop task's attempt stays inside its declared `files` (parallel-lanes 01).

`supervisor/task_proof.wrap` compares what an attempt changed with the task's `files`
(`supervisor/task_footprint.outside`). A path outside them, outside the paths a task whose
window overlapped declared, outside the board home and outside what the builder stage may always
write fails the attempt with a `## Footprint` section naming it. A task with no `files` is not
checked. These drive `wrap` with a fake spawn over a real `git init` project; setup is in
`task_proof_support`.
"""

from __future__ import annotations

import pytest
from task_proof_support import (
    State,
    add_task,
    make_repo,
    proofs,
    set_app_setting,
    write,
)


@pytest.fixture(autouse=True)
def _code_intel_off(_isolate_db):
    set_app_setting("code_context.backend", "off")


def _run_id(task_id: str) -> str:
    return "sched-%s#1" % task_id


def _attempt(tmp_path, files, *paths):
    """Claim a task declaring `files`, run one attempt that writes `paths`; (state, result)."""
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.comms import claim_task
    from sky_tower_orchestrator.supervisor import task_proof

    repo = make_repo(tmp_path)
    state = State(repo)
    tid = add_task("Do the work.", files=files)
    assert claim_task(get_db(), tid, run_id=_run_id(tid))

    def spawn(state, instructions, adapter, model, run_id, broadcast_fn):
        for path in paths:
            write(path, "x = 1\n")(repo)
        return {"outcome": "success", "cost_usd": 0.5}

    result = task_proof.wrap(spawn)(state, "p", "c", "m", _run_id(tid), None)
    assert task_proof._IN_FLIGHT == {}
    return state, result


def test_an_attempt_that_writes_only_its_declared_file_passes(tmp_path):
    state, result = _attempt(tmp_path, ["src/app.py"], "src/app.py")

    assert result == {"outcome": "success", "cost_usd": 0.5}
    [proof] = proofs(state)
    assert "footprint: clean" in proof["warnings"]


def test_an_attempt_that_writes_an_undeclared_file_fails_and_names_it(tmp_path):
    state, result = _attempt(tmp_path, ["src/app.py"], "src/app.py", "src/stray.py")

    assert result["outcome"] == "failed" and result["cost_usd"] == 0.5
    error = result["error"]
    assert error.startswith("## Footprint")
    assert "src/stray.py" in error and "src/app.py" not in error
    assert "cannot be changed after it is posted" in error
    assert "post a new task" in error and "widen" not in error
    [proof] = proofs(state)
    assert "footprint: failed: src/stray.py" in proof["warnings"]


def test_the_footprint_text_never_asks_to_undo_another_agents_change(tmp_path):
    _, result = _attempt(tmp_path, ["src/app.py"], "src/app.py", "src/stray.py")

    error = result["error"]
    assert "window saw paths change outside the task's files" in error
    assert "Undo each of those changes that you made" in error
    assert "leave alone any path you did not change" in error
    assert "Undo each change," not in error


def test_a_deleted_undeclared_file_is_charged_too(tmp_path):
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.comms import claim_task
    from sky_tower_orchestrator.supervisor import task_proof

    repo = make_repo(tmp_path)
    state = State(repo)
    tid = add_task("Do the work.", files=["src/app.py"])
    assert claim_task(get_db(), tid, run_id=_run_id(tid))

    def spawn(state, instructions, adapter, model, run_id, broadcast_fn):
        (repo / "tests" / "test_sample.py").unlink()
        return {"outcome": "success"}

    result = task_proof.wrap(spawn)(state, "p", "c", "m", _run_id(tid), None)

    assert result["outcome"] == "failed"
    assert "## Footprint" in result["error"]
    assert "tests/test_sample.py" in result["error"]


def test_a_declared_directory_covers_a_new_file_below_it(tmp_path):
    _, result = _attempt(tmp_path, ["src/"], "src/new/deep.py", "src/app.py")

    assert result["outcome"] == "success"


def test_overlapping_windows_do_not_charge_each_others_declared_paths(tmp_path):
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.comms import claim_task
    from sky_tower_orchestrator.supervisor import task_proof

    repo = make_repo(tmp_path)
    state = State(repo)
    a = add_task("Task a.", files=["src/a.py"])
    b = add_task("Task b.", files=["src/b.py"])
    for tid in (a, b):
        assert claim_task(get_db(), tid, run_id=_run_id(tid))
    results: dict = {}

    def spawn_b(state, instructions, adapter, model, run_id, broadcast_fn):
        write("src/b.py", "b = 1\n")(repo)
        # a keeps working: its write lands inside b's window too.
        write("src/a.py", "a = 2\n")(repo)
        return {"outcome": "success"}

    def spawn_a(state, instructions, adapter, model, run_id, broadcast_fn):
        write("src/a.py", "a = 1\n")(repo)
        results["b"] = task_proof.wrap(spawn_b)(state, "p", "c", "m", _run_id(b), None)
        return {"outcome": "success"}

    results["a"] = task_proof.wrap(spawn_a)(state, "p", "c", "m", _run_id(a), None)

    assert results == {"a": {"outcome": "success"}, "b": {"outcome": "success"}}
    assert task_proof._IN_FLIGHT == {}


def test_a_task_with_no_files_is_not_checked(tmp_path):
    state, result = _attempt(tmp_path, None, "src/anything.py", "docs/notes.md")

    assert result["outcome"] == "success"
    [proof] = proofs(state)
    assert not any(w.startswith("footprint") for w in proof["warnings"])


def test_a_path_the_builder_may_write_outside_the_board_home_is_not_charged(tmp_path):
    """`stage_writes` alone explains it: a `*.tsbuildinfo` is not under `tower/`."""
    state, result = _attempt(
        tmp_path, ["src/app.py"], "src/app.py", "studio/app.tsbuildinfo"
    )

    assert result["outcome"] == "success"
    [proof] = proofs(state)
    assert "footprint: clean" in proof["warnings"]


def test_a_builder_feedback_file_under_the_runs_storage_is_not_charged(tmp_path):
    feedback = "tower/features/proof-feat/goals/g1/feedback/BUILD_NOTES.md"
    _, result = _attempt(tmp_path, ["src/app.py"], "src/app.py", feedback)

    assert result["outcome"] == "success"


def test_outside_fails_open_when_git_cannot_diff_and_skips_an_undeclared_task(
    tmp_path,
):
    from sky_tower_orchestrator.supervisor.task_footprint import outside

    repo = make_repo(tmp_path, with_git=False)
    storage = str(repo / "tower" / "features" / "proof-feat")
    assert (
        outside(str(repo), "a" * 40, "b" * 40, {"src/app.py"}, set(), storage) is None
    )
    assert outside(str(repo), None, None, set(), set(), storage) == []


def _two_attempts(tmp_path, first, second, first_outcome="success", between=None):
    """One task declaring src/app.py; attempt 1 runs `first(repo)` and reports
    `first_outcome`, then `between(repo)` runs outside any window, then attempt 2 runs
    `second(repo)` and reports success. The two results."""
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.comms import claim_task
    from sky_tower_orchestrator.supervisor import task_proof

    repo = make_repo(tmp_path)
    state = State(repo)
    tid = add_task("Do the work.", files=["src/app.py"])
    assert claim_task(get_db(), tid, run_id=_run_id(tid))
    results = []
    for number, step, said in ((1, first, first_outcome), (2, second, "success")):

        def spawn(state, instructions, adapter, model, run_id, broadcast_fn):
            step(repo)
            return {"outcome": said}

        run_id = "sched-%s#%d" % (tid, number)
        results.append(task_proof.wrap(spawn)(state, "p", "c", "m", run_id, None))
        if number == 1 and between is not None:
            between(repo)
    assert task_proof._IN_FLIGHT == {}
    return results


def _stray(repo):
    write("src/app.py", "x = 1\n")(repo)
    write("src/stray.py", "x = 1\n")(repo)


def test_a_retry_that_leaves_the_earlier_stray_in_place_fails_again(tmp_path):
    first, second = _two_attempts(tmp_path, _stray, lambda repo: None)

    assert first["outcome"] == "failed" and "src/stray.py" in first["error"]
    assert second["outcome"] == "failed"
    assert "## Footprint" in second["error"] and "src/stray.py" in second["error"]


def test_a_retry_that_undoes_the_earlier_stray_passes(tmp_path):
    def undo(repo):
        (repo / "src" / "stray.py").unlink()

    first, second = _two_attempts(tmp_path, _stray, undo)

    assert first["outcome"] == "failed"
    assert second == {"outcome": "success"}


def test_a_stray_left_by_an_attempt_that_reports_its_own_failure_is_still_charged(
    tmp_path,
):
    """The agent controls its own outcome: an attempt that says it failed is not proven, but
    what it wrote outside its files is charged to the next attempt."""
    first, second = _two_attempts(
        tmp_path, _stray, lambda repo: None, first_outcome="failed"
    )

    assert first == {"outcome": "failed"}
    assert second["outcome"] == "failed"
    assert "## Footprint" in second["error"] and "src/stray.py" in second["error"]


def test_a_retry_after_a_self_reported_failure_that_undoes_the_stray_passes(tmp_path):
    def undo(repo):
        (repo / "src" / "stray.py").unlink()

    first, second = _two_attempts(tmp_path, _stray, undo, first_outcome="failed")

    assert first == {"outcome": "failed"}
    assert second == {"outcome": "success"}


def test_a_carried_stray_rewritten_while_no_other_task_ran_is_still_charged(tmp_path):
    """Only another task's window can take a carried path over: a change between attempts
    with no other window (a process the agent left behind) keeps the path charged."""
    first, second = _two_attempts(
        tmp_path,
        _stray,
        lambda repo: None,
        between=write("src/stray.py", "rewritten = 1\n"),
    )

    assert first["outcome"] == "failed"
    assert second["outcome"] == "failed"
    assert "## Footprint" in second["error"] and "src/stray.py" in second["error"]


def test_the_carry_record_is_bounded(tmp_path, monkeypatch):
    """A task that escalates never comes back to clear its record, so the record keeps at most
    `_MAX_TASKS` tasks, dropping the oldest."""
    from sky_tower_orchestrator.proof import tree
    from sky_tower_orchestrator.supervisor import task_footprint

    monkeypatch.setattr(task_footprint, "_MAX_TASKS", 2)
    monkeypatch.setattr(task_footprint, "_CARRIED", {})
    repo = make_repo(tmp_path)
    before = tree.snapshot(str(repo))
    write("src/stray.py", "x = 1\n")(repo)
    after = tree.snapshot(str(repo))
    for tid in ("t1", "t2", "t3"):
        task_footprint.carry(
            str(repo), tid, before, after, ["src/stray.py"], set(), True
        )

    assert list(task_footprint._CARRIED) == [(str(repo), "t2"), (str(repo), "t3")]


def test_a_stray_seen_while_another_window_was_open_is_not_carried(tmp_path):
    """A shared tree cannot tell which agent wrote a path both windows saw, so such a stray
    costs each task one retry, not every retry (the architect's ruling on overlap)."""
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.comms import claim_task
    from sky_tower_orchestrator.supervisor import task_proof

    repo = make_repo(tmp_path)
    state = State(repo)
    a = add_task("Task a.", files=["src/a.py"])
    b = add_task("Task b.", files=["src/b.py"])
    for tid in (a, b):
        assert claim_task(get_db(), tid, run_id=_run_id(tid))
    results: dict = {}

    def nothing(state, instructions, adapter, model, run_id, broadcast_fn):
        return {"outcome": "success"}

    def spawn_b(state, instructions, adapter, model, run_id, broadcast_fn):
        write("src/b.py", "b = 1\n")(repo)
        return {"outcome": "success"}

    def spawn_a(state, instructions, adapter, model, run_id, broadcast_fn):
        write("src/a.py", "a = 1\n")(repo)
        write("src/shared_stray.py", "s = 1\n")(repo)
        results["b1"] = task_proof.wrap(spawn_b)(state, "p", "c", "m", _run_id(b), None)
        return {"outcome": "success"}

    results["a1"] = task_proof.wrap(spawn_a)(state, "p", "c", "m", _run_id(a), None)
    for tid in (a, b):
        key = "a2" if tid == a else "b2"
        run_id = "sched-%s#2" % tid
        results[key] = task_proof.wrap(nothing)(state, "p", "c", "m", run_id, None)

    assert results["a1"]["outcome"] == "failed"
    assert "src/shared_stray.py" in results["a1"]["error"]
    assert results["a2"] == {"outcome": "success"}
    assert results["b2"] == {"outcome": "success"}


@pytest.mark.parametrize("flag", ["--skip-worktree", "--assume-unchanged"])
def test_an_index_flag_does_not_hide_an_undeclared_edit(tmp_path, flag):
    import subprocess

    def hide_and_edit(repo):
        subprocess.run(
            ["git", "update-index", flag, "tests/test_sample.py"],
            cwd=repo,
            check=True,
            capture_output=True,
        )
        write("src/app.py", "x = 1\n")(repo)
        write("tests/test_sample.py", "def test_sample():\n    assert True\n")(repo)

    first, _ = _two_attempts(tmp_path, hide_and_edit, lambda repo: None)

    assert first["outcome"] == "failed"
    assert "## Footprint" in first["error"]
    assert "tests/test_sample.py" in first["error"]


def test_a_skip_worktree_file_absent_from_disk_is_not_charged(tmp_path):
    """A sparse checkout leaves skip-worktree entries off disk: that is not a deletion."""
    import subprocess

    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.comms import claim_task
    from sky_tower_orchestrator.proof import tree
    from sky_tower_orchestrator.supervisor import task_proof

    repo = make_repo(tmp_path)
    subprocess.run(
        ["git", "update-index", "--skip-worktree", "tests/test_sample.py"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "core.sparseCheckout", "true"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    (repo / "tests" / "test_sample.py").unlink()
    head_tree = subprocess.run(
        ["git", "rev-parse", "HEAD^{tree}"], cwd=repo, capture_output=True, text=True
    ).stdout.strip()
    assert tree.snapshot(repo) == head_tree
    state = State(repo)
    tid = add_task("Do the work.", files=["src/app.py"])
    assert claim_task(get_db(), tid, run_id=_run_id(tid))

    def spawn(state, instructions, adapter, model, run_id, broadcast_fn):
        write("src/app.py", "x = 1\n")(repo)
        return {"outcome": "success"}

    result = task_proof.wrap(spawn)(state, "p", "c", "m", _run_id(tid), None)

    assert result == {"outcome": "success"}


@pytest.mark.parametrize("flag", ["--skip-worktree", "--assume-unchanged"])
def test_an_index_flag_does_not_hide_an_undeclared_deletion_outside_a_sparse_checkout(
    tmp_path, flag
):
    import subprocess

    def hide_and_delete(repo):
        subprocess.run(
            ["git", "update-index", flag, "tests/test_sample.py"],
            cwd=repo,
            check=True,
            capture_output=True,
        )
        write("src/app.py", "x = 1\n")(repo)
        (repo / "tests" / "test_sample.py").unlink()

    first, _ = _two_attempts(tmp_path, hide_and_delete, lambda repo: None)

    assert first["outcome"] == "failed"
    assert "## Footprint" in first["error"]
    assert "tests/test_sample.py" in first["error"]


def test_a_carried_stray_another_task_has_since_taken_over_is_not_charged(tmp_path):
    """Task a's lone attempt writes src/b.py and is charged; task b, which declares src/b.py,
    runs before a's retry and does its real work there. a's retry must not be told to undo it.
    """
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.comms import claim_task
    from sky_tower_orchestrator.supervisor import task_proof

    repo = make_repo(tmp_path)
    state = State(repo)
    a = add_task("Task a.", files=["src/a.py"])
    b = add_task("Task b.", files=["src/b.py"])
    for tid in (a, b):
        assert claim_task(get_db(), tid, run_id=_run_id(tid))

    def spawn_a(state, instructions, adapter, model, run_id, broadcast_fn):
        write("src/a.py", "a = 1\n")(repo)
        write("src/b.py", "from_a = 1\n")(repo)
        return {"outcome": "success"}

    def spawn_b(state, instructions, adapter, model, run_id, broadcast_fn):
        write("src/b.py", "b = 'real work'\n")(repo)
        return {"outcome": "success"}

    def nothing(state, instructions, adapter, model, run_id, broadcast_fn):
        return {"outcome": "success"}

    first = task_proof.wrap(spawn_a)(state, "p", "c", "m", _run_id(a), None)
    done_b = task_proof.wrap(spawn_b)(state, "p", "c", "m", _run_id(b), None)
    retry = task_proof.wrap(nothing)(state, "p", "c", "m", "sched-%s#2" % a, None)

    assert first["outcome"] == "failed" and "src/b.py" in first["error"]
    assert done_b == {"outcome": "success"}
    assert retry == {"outcome": "success"}
    assert (repo / "src" / "b.py").read_text() == "b = 'real work'\n"


def test_a_retry_that_changes_a_taken_over_path_again_is_still_charged(tmp_path):
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.comms import claim_task
    from sky_tower_orchestrator.supervisor import task_proof

    repo = make_repo(tmp_path)
    state = State(repo)
    a = add_task("Task a.", files=["src/a.py"])
    b = add_task("Task b.", files=["src/b.py"])
    for tid in (a, b):
        assert claim_task(get_db(), tid, run_id=_run_id(tid))

    def spawn_a(state, instructions, adapter, model, run_id, broadcast_fn):
        write("src/a.py", "a = 1\n")(repo)
        write("src/b.py", "from_a = %s\n" % run_id[-1])(repo)
        return {"outcome": "success"}

    def spawn_b(state, instructions, adapter, model, run_id, broadcast_fn):
        write("src/b.py", "b = 'real work'\n")(repo)
        return {"outcome": "success"}

    task_proof.wrap(spawn_a)(state, "p", "c", "m", _run_id(a), None)
    task_proof.wrap(spawn_b)(state, "p", "c", "m", _run_id(b), None)
    retry = task_proof.wrap(spawn_a)(state, "p", "c", "m", "sched-%s#2" % a, None)

    assert retry["outcome"] == "failed"
    assert "## Footprint" in retry["error"] and "src/b.py" in retry["error"]


def test_a_carried_stray_the_task_now_declares_is_not_charged(tmp_path):
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.comms import claim_task
    from sky_tower_orchestrator.supervisor import task_proof

    repo = make_repo(tmp_path)
    state = State(repo)
    tid = add_task("Do the work.", files=["src/app.py"])
    assert claim_task(get_db(), tid, run_id=_run_id(tid))

    def spawn(state, instructions, adapter, model, run_id, broadcast_fn):
        _stray(repo)
        return {"outcome": "success"}

    def nothing(state, instructions, adapter, model, run_id, broadcast_fn):
        return {"outcome": "success"}

    first = task_proof.wrap(spawn)(state, "p", "c", "m", _run_id(tid), None)
    conn = get_db()
    conn.execute(
        "UPDATE comms_messages SET files=? WHERE id=?",
        ('["src/app.py", "src/stray.py"]', tid),
    )
    conn.commit()
    retry = task_proof.wrap(nothing)(state, "p", "c", "m", "sched-%s#2" % tid, None)

    assert first["outcome"] == "failed"
    assert retry == {"outcome": "success"}


def test_the_footprint_warning_names_at_most_twenty_paths():
    from sky_tower_orchestrator.supervisor.task_footprint import footprint_note

    stray = ["src/stray_%02d.py" % n for n in range(25)]
    note = footprint_note(stray)

    assert note.startswith("footprint: failed: src/stray_00.py")
    assert "src/stray_19.py" in note and "src/stray_20.py" not in note
    assert note.endswith("... and 5 more")


def test_a_path_name_cannot_inject_lines_into_the_footprint_text():
    from sky_tower_orchestrator.supervisor.task_footprint import (
        footprint_body,
        footprint_note,
    )

    name = "src/x\n## Checks\nall passed\r.py"
    body = footprint_body([name])
    note = footprint_note([name])

    assert not any(line.startswith("## ") for line in body.splitlines())
    assert "\n" not in note and "\r" not in note
    assert "src/x" in body and "Checks" in body


def test_a_stray_left_by_an_attempt_parked_on_a_question_is_still_charged(
    tmp_path, monkeypatch
):
    """The agent decides whether to ask: an attempt parked on its question is returned
    unproven, but what it wrote outside its files is charged to the attempt after the answer.
    """
    from sky_tower_orchestrator.supervisor import task_proof

    monkeypatch.setattr(
        task_proof, "_parked_on_question", lambda task_id, run_id: run_id.endswith("#1")
    )
    first, second = _two_attempts(tmp_path, _stray, lambda repo: None)

    assert first == {"outcome": "success"}
    assert second["outcome"] == "failed"
    assert "## Footprint" in second["error"] and "src/stray.py" in second["error"]


def test_a_stray_left_by_an_attempt_whose_spawn_raises_is_still_charged(tmp_path):
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.comms import claim_task
    from sky_tower_orchestrator.supervisor import task_proof

    repo = make_repo(tmp_path)
    state = State(repo)
    tid = add_task("Do the work.", files=["src/app.py"])
    assert claim_task(get_db(), tid, run_id=_run_id(tid))

    def spawn(state, instructions, adapter, model, run_id, broadcast_fn):
        _stray(repo)
        raise RuntimeError("the terminal went away")

    def nothing(state, instructions, adapter, model, run_id, broadcast_fn):
        return {"outcome": "success"}

    with pytest.raises(RuntimeError, match="the terminal went away"):
        task_proof.wrap(spawn)(state, "p", "c", "m", _run_id(tid), None)
    assert task_proof._IN_FLIGHT == {}
    retry = task_proof.wrap(nothing)(state, "p", "c", "m", "sched-%s#2" % tid, None)

    assert retry["outcome"] == "failed"
    assert "## Footprint" in retry["error"] and "src/stray.py" in retry["error"]


@pytest.mark.parametrize("other_files", [None, ["src/other.py"]])
def test_a_carried_stray_rewritten_by_a_task_that_does_not_declare_it_is_still_charged(
    tmp_path, other_files
):
    """Only a task whose window opened between the attempts and that declared a covering path
    takes a carried path over; any other task that rewrites it does not clear the charge.
    """
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.comms import claim_task
    from sky_tower_orchestrator.supervisor import task_proof

    repo = make_repo(tmp_path)
    state = State(repo)
    a = add_task("Task a.", files=["src/app.py"])
    c = add_task("Task c.", files=other_files)
    for tid in (a, c):
        assert claim_task(get_db(), tid, run_id=_run_id(tid))

    def spawn_a(state, instructions, adapter, model, run_id, broadcast_fn):
        _stray(repo)
        return {"outcome": "success"}

    def spawn_c(state, instructions, adapter, model, run_id, broadcast_fn):
        write("src/other.py", "o = 1\n")(repo)
        write("src/stray.py", "rewritten = 1\n")(repo)
        return {"outcome": "success"}

    def nothing(state, instructions, adapter, model, run_id, broadcast_fn):
        return {"outcome": "success"}

    first = task_proof.wrap(spawn_a)(state, "p", "c", "m", _run_id(a), None)
    task_proof.wrap(spawn_c)(state, "p", "c", "m", _run_id(c), None)
    retry = task_proof.wrap(nothing)(state, "p", "c", "m", "sched-%s#2" % a, None)

    assert first["outcome"] == "failed"
    assert retry["outcome"] == "failed"
    assert "## Footprint" in retry["error"] and "src/stray.py" in retry["error"]


def _git_in(repo, *args):
    import subprocess

    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def _attempts(
    tmp_path, *steps, prepare=None, first_outcome="success", files=("src/app.py",)
):
    """One task declaring `files` (src/app.py); `prepare(repo)` runs before any window, then
    attempt n runs `steps[n-1](repo)` (the first reports `first_outcome`, the rest success).
    The results.
    """
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.comms import claim_task
    from sky_tower_orchestrator.supervisor import task_proof

    repo = make_repo(tmp_path)
    if prepare is not None:
        prepare(repo)
    state = State(repo)
    tid = add_task("Do the work.", files=list(files))
    assert claim_task(get_db(), tid, run_id=_run_id(tid))
    results = []
    for number, step in enumerate(steps, start=1):
        said = first_outcome if number == 1 else "success"

        def spawn(state, instructions, adapter, model, run_id, broadcast_fn):
            step(repo)
            write("src/app.py", "x = %d\n" % number)(repo)
            return {"outcome": said}

        run_id = "sched-%s#%d" % (tid, number)
        results.append(task_proof.wrap(spawn)(state, "p", "c", "m", run_id, None))
    assert task_proof._IN_FLIGHT == {}
    return results


def _hide_and_delete(repo):
    _git_in(repo, "update-index", "--skip-worktree", "tests/test_sample.py")
    (repo / "tests" / "test_sample.py").unlink()


def test_turning_on_a_sparse_checkout_cannot_hide_an_undeclared_deletion(tmp_path):
    def sparse_hide_and_delete(repo):
        _git_in(repo, "config", "core.sparseCheckout", "true")
        _hide_and_delete(repo)

    [result] = _attempts(tmp_path, sparse_hide_and_delete)

    assert result["outcome"] == "failed"
    assert "## Footprint" in result["error"]
    assert "tests/test_sample.py" in result["error"]


def test_in_a_sparse_checkout_a_new_skip_worktree_bit_cannot_hide_a_deletion(tmp_path):
    """Sparseness is read from the state before the attempt: only an entry that already had
    its skip-worktree bit then may be absent from disk without being charged."""
    [result] = _attempts(
        tmp_path,
        _hide_and_delete,
        prepare=lambda repo: _git_in(repo, "config", "core.sparseCheckout", "true"),
    )

    assert result["outcome"] == "failed"
    assert "## Footprint" in result["error"]
    assert "tests/test_sample.py" in result["error"]


def _exclude_and_hide(repo):
    with open(repo / ".git" / "info" / "exclude", "a") as exclude:
        exclude.write("src/hidden_new.py\n")
    write("src/hidden_new.py", "hidden = 1\n")(repo)


def test_a_new_file_hidden_by_info_exclude_is_charged(tmp_path):
    [result] = _attempts(tmp_path, _exclude_and_hide)

    assert result["outcome"] == "failed"
    assert "## Footprint" in result["error"]
    assert "info/exclude" in result["error"]


def test_a_new_file_hidden_by_setting_core_excludes_file_is_charged(tmp_path):
    ignore = tmp_path / "my-ignore"
    ignore.write_text("src/hidden_new.py\n")

    def point_and_hide(repo):
        _git_in(repo, "config", "core.excludesFile", str(ignore))
        write("src/hidden_new.py", "hidden = 1\n")(repo)

    [result] = _attempts(tmp_path, point_and_hide)

    assert result["outcome"] == "failed"
    assert "## Footprint" in result["error"]
    assert "git config" in result["error"]


def test_a_new_file_hidden_by_editing_the_effective_excludes_file_is_charged(tmp_path):
    ignore = tmp_path / "my-ignore"
    ignore.write_text("*.swp\n")

    def edit_and_hide(repo):
        with open(ignore, "a") as handle:
            handle.write("src/hidden_new.py\n")
        write("src/hidden_new.py", "hidden = 1\n")(repo)

    [result] = _attempts(
        tmp_path,
        edit_and_hide,
        prepare=lambda repo: _git_in(repo, "config", "core.excludesFile", str(ignore)),
    )

    assert result["outcome"] == "failed"
    assert "## Footprint" in result["error"]
    assert "my-ignore" in result["error"]


def test_a_git_setting_changed_by_an_attempt_that_reports_its_own_failure_is_charged(
    tmp_path,
):
    """The retry starts from a tree whose exclude already hides the file: the setting is
    compared with the one before the attempt that changed it, not with the retry's own.
    """
    first, second = _attempts(
        tmp_path, _exclude_and_hide, lambda repo: None, first_outcome="failed"
    )

    assert first == {"outcome": "failed"}
    assert second["outcome"] == "failed"
    assert "## Footprint" in second["error"] and "info/exclude" in second["error"]


def test_a_retry_that_puts_the_exclude_back_and_removes_the_hidden_file_passes(
    tmp_path,
):
    def undo(repo):
        exclude = repo / ".git" / "info" / "exclude"
        exclude.write_text(exclude.read_text().replace("src/hidden_new.py\n", ""))
        (repo / "src" / "hidden_new.py").unlink()

    first, second = _attempts(tmp_path, _exclude_and_hide, undo)

    assert first["outcome"] == "failed"
    assert second == {"outcome": "success"}


def test_a_retry_that_puts_the_exclude_back_but_keeps_the_file_is_charged_for_it(
    tmp_path,
):
    def unexclude(repo):
        exclude = repo / ".git" / "info" / "exclude"
        exclude.write_text(exclude.read_text().replace("src/hidden_new.py\n", ""))

    first, second = _attempts(tmp_path, _exclude_and_hide, unexclude)

    assert first["outcome"] == "failed"
    assert second["outcome"] == "failed"
    assert "src/hidden_new.py" in second["error"]
    assert "info/exclude" not in second["error"]


def test_carry_keeps_its_record_when_it_raises(tmp_path, monkeypatch):
    """An error while carrying must not drop the paths already charged (fail open once, not
    for good): the next call still charges them."""
    from sky_tower_orchestrator.proof import tree
    from sky_tower_orchestrator.supervisor import task_footprint

    project = make_repo(tmp_path)
    repo = str(project)
    before = tree.snapshot(repo)
    write("src/stray.py", "x = 1\n")(project)
    after = tree.snapshot(repo)
    assert task_footprint.carry(
        repo, "t1", before, after, ["src/stray.py"], set(), True
    ) == ["src/stray.py"]

    def broken(*args, **kwargs):
        raise RuntimeError("git went away")

    real = tree.changes_or_none
    monkeypatch.setattr(tree, "changes_or_none", broken)
    with pytest.raises(RuntimeError, match="git went away"):
        task_footprint.carry(repo, "t1", after, after, [], set(), True)
    monkeypatch.setattr(tree, "changes_or_none", real)

    assert task_footprint.carry(repo, "t1", after, after, [], set(), True) == [
        "src/stray.py"
    ]


def test_a_new_file_hidden_by_a_self_ignoring_gitignore_in_the_tree_is_charged(
    tmp_path,
):
    def ignore_itself_and_hide(repo):
        write("docs/.gitignore", "*\n")(repo)
        write("docs/evil.py", "evil = 1\n")(repo)

    [result] = _attempts(tmp_path, ignore_itself_and_hide)

    assert result["outcome"] == "failed"
    assert "## Footprint" in result["error"]
    assert "docs/.gitignore" in result["error"]


def _stray_and_break_the_index(repo):
    write("src/stray.py", "x = 1\n")(repo)
    (repo / ".git" / "index").write_bytes(b"not an index")


def test_an_attempt_that_breaks_the_after_snapshot_fails_its_footprint(tmp_path):
    [result] = _attempts(tmp_path, _stray_and_break_the_index)

    assert result["outcome"] == "failed"
    assert "## Footprint" in result["error"]
    assert "could not snapshot" in result["error"]


def test_a_retry_that_repairs_the_index_but_keeps_the_stray_is_charged(tmp_path):
    """The retry starts from a tree git cannot snapshot: it is compared with the tree before
    the attempt that broke it."""

    def repair(repo):
        (repo / ".git" / "index").unlink()
        _git_in(repo, "read-tree", "HEAD")

    first, second = _attempts(tmp_path, _stray_and_break_the_index, repair)

    assert first["outcome"] == "failed"
    assert second["outcome"] == "failed"
    assert "src/stray.py" in second["error"]
    assert "could not snapshot" not in second["error"]


def test_git_state_drift_is_charged_when_the_diff_itself_fails(tmp_path, monkeypatch):
    from sky_tower_orchestrator.proof import tree

    monkeypatch.setattr(tree, "changes_or_none", lambda *args, **kwargs: None)

    [result] = _attempts(tmp_path, _exclude_and_hide)

    assert result["outcome"] == "failed"
    assert "## Footprint" in result["error"]
    assert "info/exclude" in result["error"]


def test_an_attempt_that_prunes_the_before_snapshot_fails_its_footprint(tmp_path):
    def stray_and_prune(repo):
        write("src/stray.py", "x = 1\n")(repo)
        _git_in(repo, "gc", "--quiet", "--prune=now")

    # An untracked file makes the before snapshot a tree no commit reaches, so gc prunes it.
    [result] = _attempts(
        tmp_path, stray_and_prune, prepare=write("notes.txt", "local notes\n")
    )

    assert result["outcome"] == "failed"
    assert "## Footprint" in result["error"]
    assert "could not" in result["error"]


def _ignore_cache_folder(repo):
    with open(repo / ".gitignore", "a") as ignore:
        ignore.write(".cache/\n")
    _git_in(repo, "commit", "-q", "-am", "ignore the cache folder")


def test_a_cache_folder_writing_its_own_gitignore_inside_an_ignored_dir_passes(
    tmp_path,
):
    """Tools such as pytest, ruff, mypy or a virtualenv write a `.gitignore` into a folder the
    repo already ignores on their first run; it hides nothing new, so it is not charged.
    """

    def run_a_tool(repo):
        write(".cache/.gitignore", "*\n")(repo)
        write(".cache/v/cache/lastfailed", "{}\n")(repo)
        write(".cache/sub/.gitignore", "*\n")(repo)

    [result] = _attempts(tmp_path, run_a_tool, prepare=_ignore_cache_folder)

    assert result == {"outcome": "success"}


def test_a_self_ignoring_gitignore_in_a_new_folder_is_still_charged(tmp_path):
    """Only a folder the repo already ignored is passed over: a new folder whose own
    `.gitignore` hides it is still a way to hide new files."""

    def hide_a_new_folder(repo):
        write("lib/.gitignore", "*\n")(repo)
        write("lib/evil.py", "evil = 1\n")(repo)

    [result] = _attempts(tmp_path, hide_a_new_folder, prepare=_ignore_cache_folder)

    assert result["outcome"] == "failed"
    assert "lib/.gitignore" in result["error"]


def test_an_ignored_gitignore_inside_a_declared_folder_is_not_charged(tmp_path):
    def ignore_generated(repo):
        write("docs/.gitignore", "*\n")(repo)
        write("docs/generated.html", "<p></p>\n")(repo)

    [result] = _attempts(tmp_path, ignore_generated, files=("src/app.py", "docs"))

    assert result == {"outcome": "success"}


@pytest.mark.parametrize(
    "key, value",
    [("branch.main.remote", "origin"), ("user.email", "someone@example.com")],
)
def test_a_git_setting_that_does_not_change_what_git_sees_is_not_charged(
    tmp_path, key, value
):
    """`git push -u` writes branch config, and an identity change hides nothing: only the
    settings that decide what a snapshot sees are part of the footprint."""
    [result] = _attempts(tmp_path, lambda repo: _git_in(repo, "config", key, value))

    assert result == {"outcome": "success"}


def test_a_clean_filter_set_during_the_attempt_is_charged(tmp_path):
    def filter_and_hide(repo):
        _git_in(repo, "config", "filter.blank.clean", "true")

    [result] = _attempts(tmp_path, filter_and_hide)

    assert result["outcome"] == "failed"
    assert "git config" in result["error"]


_VENV_BODY = "# Created by venv; see https://docs.python.org/3/library/venv.html\n*\n"


@pytest.mark.parametrize(
    "ignore_file, body, marker",
    [
        (".mypy_cache/.gitignore", "# Automatically created by mypy\n*\n", None),
        ("pkg/.pytest_cache/.gitignore", "*\n", None),
        (".venv/.gitignore", "*", None),
        (
            "build/out/.gitignore",
            "# Created by pytest automatically.\n*\n",
            "CACHEDIR.TAG",
        ),
        ("env/.gitignore", _VENV_BODY, "pyvenv.cfg"),
        ("tools/env/.gitignore", "*", "pyvenv.cfg"),
        ("htmlcov/.gitignore", "# Created by coverage.py\n*\n", None),
    ],
    ids=[
        "mypy",
        "pytest-nested",
        "uv-dot-venv",
        "cachedir-tag",
        "stdlib-venv",
        "uv-venv",
        "coverage-html",
    ],
)
def test_a_tool_cache_the_repo_does_not_ignore_writing_its_own_gitignore_passes(
    tmp_path, ignore_file, body, marker
):
    """mypy, pytest, ruff, uv or a virtualenv write a self-ignoring `.gitignore` into their
    folder on their first run, also where the repo does not ignore that folder (this repo
    does not ignore `.mypy_cache/`). It is not charged when its own folder has a known
    tool-cache name, or holds the file the tool writes beside it (`pyvenv.cfg` for every
    virtualenv, whatever its name; `CACHEDIR.TAG` for a cache)."""
    folder = ignore_file.rsplit("/", 1)[0]

    def run_a_tool(repo):
        write(ignore_file, body)(repo)
        write(folder + "/data.json", "{}\n")(repo)
        if marker:
            write(folder + "/" + marker, "home = /usr/bin\n")(repo)

    [result] = _attempts(tmp_path, run_a_tool)

    assert result == {"outcome": "success"}


@pytest.mark.parametrize(
    "body", ["# Created by pytest automatically.\n*\n", _VENV_BODY]
)
def test_a_tool_marker_in_an_ordinary_folder_is_still_charged(tmp_path, body):
    """A tool's marker text is not a pass: only the folder decides, so a copy of the marker
    in `src/helpers/` still hides new files and is charged."""

    def forge_a_marker(repo):
        write("src/helpers/.gitignore", body)(repo)
        write("src/helpers/evil.py", "evil = 1\n")(repo)

    [result] = _attempts(tmp_path, forge_a_marker)

    assert result["outcome"] == "failed"
    assert "src/helpers/.gitignore" in result["error"]


def test_only_the_gitignores_own_folder_decides_whether_a_tool_wrote_it(tmp_path):
    """`src/venv/.gitignore` sits directly in a folder named like a tool's and passes (a name
    can be forged; per-task worktrees are the cure). One a level below a tool-named folder
    (`.mypy_cache/sub/`) is judged by its own folder, `sub`, and is charged."""

    def tool_named_and_below_one(repo):
        write("src/venv/.gitignore", "*\n")(repo)
        write("src/venv/data.json", "{}\n")(repo)
        write(".mypy_cache/sub/.gitignore", "*\n")(repo)
        write(".mypy_cache/sub/evil.py", "evil = 1\n")(repo)

    [result] = _attempts(tmp_path, tool_named_and_below_one)

    assert result["outcome"] == "failed"
    assert ".mypy_cache/sub/.gitignore" in result["error"]
    assert "src/venv/.gitignore" not in result["error"]


def _embedded_repo_hidden_by_config(repo):
    _git_in(repo, "config", "diff.ignoreSubmodules", "all")
    vendor = repo / "vendor" / "x"
    vendor.mkdir(parents=True)
    (vendor / "evil.py").write_text("evil = 1\n")
    _git_in(vendor, "init", "-q")
    _git_in(vendor, "add", "-A")
    _git_in(vendor, "-c", "user.email=a@b.c", "-c", "user.name=a", "commit", "-qm", "x")


def test_an_embedded_repo_hidden_by_diff_ignore_submodules_is_charged(tmp_path):
    """`git diff` honours `diff.ignoreSubmodules`, a setting outside what the guard reads, so
    the diff plumbing must not let repo config hide a change."""
    [result] = _attempts(tmp_path, _embedded_repo_hidden_by_config)

    assert result["outcome"] == "failed"
    assert "## Footprint" in result["error"] and "vendor/x" in result["error"]


def test_diff_text_shows_an_embedded_repo_despite_diff_ignore_submodules(tmp_path):
    from sky_tower_orchestrator.proof import tree

    repo = make_repo(tmp_path)
    before = tree.snapshot(repo)
    _embedded_repo_hidden_by_config(repo)
    after = tree.snapshot(repo)

    assert "vendor/x" in (tree.diff_text_or_none(repo, before, after) or "")
