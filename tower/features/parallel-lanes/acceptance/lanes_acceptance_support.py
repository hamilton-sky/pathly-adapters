"""What the parallel-lanes acceptance tests share (spec.md, "The bar").

Everything runs the real server code in process: the goal executors (``start_goal_run``), the
FSM (``goal-loop`` and ``team-build``), the drain, the proof, the board and the database, on a
real temporary git repository. Only the machine around the server is faked:

* ``FakeHost`` plays the spawn host. It is the run's ``broadcast_fn``, so it sees every
  ``TERMINAL_SPAWN`` payload exactly as a spawn host gets it. For each one it starts a thread that
  reports the process started, runs a fake agent (a Python function that writes files in the
  payload's ``cwd``), then reports the process exited 0 with the agent's result.
* The ``lanes`` fixture points ``fsm_http_client`` at the in-process FSM, turns code intelligence
  off and stops embeddings, then aborts and unregisters every run a test left behind.

Agents that want to be seen running together call ``host.peers(n)``: it waits until ``n`` agents
run at once, and gives up (for the whole test) after ``PEER_WAIT`` seconds, so a drain that runs
the tasks one at a time fails its assertions quickly instead of hanging.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

import pytest
import yaml

TOPIC = "lanes-demo"
PEER_WAIT = 6.0
RUN_WAIT = 150.0
WAIT = 30.0
SHARED_LINES = 20
IGNORED = "tower/**/BOARD.json\nEVENTS.jsonl\n"
FLOWS = (
    Path(__file__).resolve().parents[4] / "src" / "sky_tower_data" / "core" / "flows"
)


# -- small things ---------------------------------------------------------------------------------


def real(path) -> str:
    return os.path.realpath(str(path))


def short(message_id: str) -> str:
    """``<goal>`` and ``<task>`` in lane names: the first 8 characters of the id."""
    return message_id[:8]


def lane_dir(root: Path, goal: str, task: str) -> str:
    return real(root / ".sky-tower" / "lanes" / short(goal) / short(task))


def integrate_dir(root: Path, goal: str) -> str:
    return real(root / ".sky-tower" / "lanes" / short(goal) / "integrate")


def lane_branch(goal: str, task: str) -> str:
    return f"tower/{short(goal)}/{short(task)}"


def integration_branch(goal: str) -> str:
    return f"tower/{short(goal)}/integration"


def wait_for(condition: Callable[[], object], what: str, timeout: float = WAIT):
    deadline = time.monotonic() + timeout
    while True:
        found = condition()
        if found:
            return found
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        time.sleep(0.02)


def git(root, *args: str, check: bool = True) -> str:
    done = subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True)
    if check and done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {done.stderr}")
    return done.stdout


def worktree_paths(root: Path) -> list[str]:
    out = git(root, "worktree", "list", "--porcelain")
    return [
        real(line.split(" ", 1)[1])
        for line in out.splitlines()
        if line.startswith("worktree ")
    ]


def lane_worktrees(root: Path) -> list[str]:
    lanes = real(root / ".sky-tower" / "lanes")
    return [p for p in worktree_paths(root) if p.startswith(lanes)]


def goal_branches(root: Path, goal: str) -> list[str]:
    out = git(
        root,
        "for-each-ref",
        "--format=%(refname:short)",
        f"refs/heads/tower/{short(goal)}/",
    )
    return [line.strip() for line in out.splitlines() if line.strip()]


def shared_text(changes: Optional[dict] = None) -> str:
    """``src/shared.py``: ``SHARED_LINES`` lines ``vNN = 0``, with ``changes`` {line: value}."""
    changes = changes or {}
    return "".join(
        f"v{n:02d} = {changes.get(n, 0)}\n" for n in range(1, SHARED_LINES + 1)
    )


def set_line(folder, rel: str, number: int, value: str) -> None:
    """Set line ``vNN`` of ``rel`` (a ``shared_text`` file) under ``folder`` to ``value``."""
    path = Path(folder) / rel
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    lines[number - 1] = f"v{number:02d} = {value}\n"
    path.write_text("".join(lines), encoding="utf-8")


def append(folder, rel: str, text: str) -> None:
    path = Path(folder) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    path.write_text(old + text, encoding="utf-8")


def make_project(
    tmp_path: Path,
    *,
    git_repo: bool = True,
    commit: bool = True,
    ignore: str = "",
    identity: bool = True,
) -> Path:
    """A project with ``src/api.py``, ``src/shared.py``, ``src/other.py`` and
    ``studio/src/app.tsx``, the feature folder of ``TOPIC``, and (by default) one commit.
    """
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "studio" / "src").mkdir(parents=True)
    (root / "src" / "api.py").write_text("API = 0\n", encoding="utf-8")
    (root / "src" / "other.py").write_text("OTHER = 0\n", encoding="utf-8")
    (root / "src" / "shared.py").write_text(shared_text(), encoding="utf-8")
    (root / "studio" / "src" / "app.tsx").write_text(
        "export const APP = 0;\n", encoding="utf-8"
    )
    (root / ".gitignore").write_text(IGNORED + ignore, encoding="utf-8")
    (root / "tower" / "features" / TOPIC).mkdir(parents=True)
    if git_repo:
        git(root, "init", "-q")
        if identity:
            git(root, "config", "user.email", "test@example.com")
            git(root, "config", "user.name", "test")
        if commit:
            git(root, "add", "-A")
            git(
                root,
                "-c",
                "user.name=test",
                "-c",
                "user.email=test@example.com",
                "commit",
                "-q",
                "-m",
                "initial",
            )
    return root


# -- the board ------------------------------------------------------------------------------------


def db():
    from sky_tower_orchestrator.db.connection import get_db

    return get_db()


def set_setting(key: str, value: str) -> None:
    from sky_tower_orchestrator.db.queries.app_settings import set_setting as _set

    _set(db(), key, value)


def post_goal(text: str = "Goal: ship the parser", scope: str = TOPIC) -> str:
    from sky_tower_orchestrator.db.queries.comms_messages import post_message

    return post_message(
        db(),
        board="feature",
        scope=scope,
        from_agent="architect",
        type="goal",
        text=text,
    )


def post_task(
    goal: str,
    text: str,
    files: Optional[list] = None,
    *,
    depends_on: Optional[list] = None,
    lane: Optional[str] = None,
    scope: str = TOPIC,
) -> str:
    from sky_tower_orchestrator.db.queries.comms_messages import post_message

    return post_message(
        db(),
        board="feature",
        scope=scope,
        from_agent="planner",
        type="task",
        text=text,
        goal_id=goal,
        files=files,
        depends_on=depends_on,
        lane=lane,
    )


def task_row(task_id: str) -> dict:
    row = db().execute(
        "SELECT task_status, attempts, fail_reason FROM comms_messages WHERE id=?",
        (task_id,),
    )
    return dict(row.fetchone())


def escalations() -> list[str]:
    rows = db().execute(
        "SELECT text FROM comms_messages WHERE type='escalation' AND deleted_at IS NULL"
    )
    return [r["text"] or "" for r in rows.fetchall()]


def section(text: str, heading: str) -> Optional[str]:
    """The ``## <heading>`` section of ``text`` (up to the next ``## ``), or None."""
    marker = f"## {heading}"
    start = (text or "").find(marker)
    if start < 0:
        return None
    rest = text[start + len(marker) :]
    end = rest.find("\n## ")
    return rest if end < 0 else rest[:end]


def flow_with(name: str, parallel: dict) -> str:
    """The packaged ``<name>.flow.yaml`` with ``parallel_states`` set to ``parallel``."""
    flow = yaml.safe_load((FLOWS / f"{name}.flow.yaml").read_text(encoding="utf-8"))
    flow["parallel_states"] = parallel
    return yaml.safe_dump(flow, sort_keys=False)


def store_project_flow(root: Path, name: str, parallel: dict) -> None:
    """A project-scoped flow definition (spec Interfaces, the team-build opt-in)."""
    from sky_tower_orchestrator.db.connection import get_db
    from sky_tower_orchestrator.db.queries.flow_defs import upsert_flow_definition

    upsert_flow_definition(
        get_db(str(root)), str(root), name, "", flow_with(name, parallel)
    )


# -- tools the settings and check blocks run ------------------------------------------------------


def tool(tmp_path: Path, name: str, code: str) -> str:
    """Write a Python script outside the project; its path."""
    folder = tmp_path / "tools"
    folder.mkdir(exist_ok=True)
    path = folder / f"{name}.py"
    path.write_text(code, encoding="utf-8")
    return str(path)


def command(*argv: str) -> str:
    """A setting's command as a JSON array (``proof.command.to_argv`` takes it verbatim)."""
    return json.dumps([sys.executable, *argv])


LOG_CWD = """\
import os, sys
with open(sys.argv[1], "a", encoding="utf-8") as fh:
    fh.write(sys.argv[2] + "\\t" + os.path.realpath(os.getcwd()) + "\\n")
"""


def log_lines(path: Path) -> list[tuple[str, str]]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        kind, _, cwd = line.partition("\t")
        out.append((kind, cwd))
    return out


# -- the fake spawn host --------------------------------------------------------------------------


class Spawn:
    """One ``TERMINAL_SPAWN`` and what its fake agent saw."""

    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.run_id = str(payload.get("run_id") or "")
        self.cwd = Path(str(payload.get("cwd") or ""))
        self.prompt = str(payload.get("prompt") or "")
        self.stage = payload.get("stage")
        self.task_id: Optional[str] = None
        self.attempt = 0
        if self.run_id.startswith("sched-") and "#" in self.run_id:
            tid, _, n = self.run_id[len("sched-") :].rpartition("#")
            self.task_id, self.attempt = tid, int(n) if n.isdigit() else 0
        self.started = time.monotonic()
        self.ended: Optional[float] = None
        self.notes: dict = {}

    @property
    def where(self) -> str:
        return real(self.cwd)

    def overlaps(self, other: "Spawn") -> bool:
        a_end = self.ended if self.ended is not None else float("inf")
        b_end = other.ended if other.ended is not None else float("inf")
        return self.started < b_end and other.started < a_end


class FakeHost:
    def __init__(self) -> None:
        self.spawns: list[Spawn] = []
        self.running: list[Spawn] = []
        self.max_running = 0
        self.errors: list[BaseException] = []
        self.plan: dict[str, Callable[[Spawn], Optional[dict]]] = {}
        self.stage_agent: Callable[[Spawn], Optional[dict]] = lambda s: {}
        self.release = threading.Event()
        self._gave_up = False
        self._lock = threading.Lock()

    # the run's broadcast_fn
    def broadcast(self, topic, payload) -> None:
        if not isinstance(payload, dict) or payload.get("type") != "TERMINAL_SPAWN":
            return
        threading.Thread(
            target=self._serve,
            args=(payload,),
            daemon=True,
            name=f"lanes-fake-agent-{payload.get('run_id')}",
        ).start()

    def _serve(self, payload: dict) -> None:
        from sky_tower_orchestrator.supervisor.registry import get_run

        run = None
        deadline = time.monotonic() + WAIT
        while run is None and time.monotonic() < deadline:
            run = get_run(payload.get("run_id"))
            if run is None:
                time.sleep(0.01)
        if run is None:
            self.errors.append(AssertionError(f"no run for {payload.get('run_id')}"))
            return
        spawn = Spawn(payload)
        with self._lock:
            self.spawns.append(spawn)
            self.running.append(spawn)
            self.max_running = max(self.max_running, len(self.running))
        run.mark_started()
        result: dict = {}
        try:
            agent = self.plan.get(spawn.task_id or "") if spawn.task_id else None
            result = (agent or self.stage_agent)(spawn) or {}
        except BaseException as exc:  # reported in the test's assertions
            self.errors.append(exc)
            result = {"outcome": "failed", "error": f"fake agent raised {exc!r}"}
        finally:
            with self._lock:
                spawn.ended = time.monotonic()
                if spawn in self.running:
                    self.running.remove(spawn)
        run.mark_pty_result({"result": result, "exit_code": 0})

    # what agents ask
    def peers(self, n: int, timeout: float = PEER_WAIT) -> bool:
        """Wait until ``n`` agents run at once; False (and no more waiting) on timeout."""
        deadline = time.monotonic() + timeout
        while True:
            with self._lock:
                if len(self.running) >= n:
                    return True
                if self._gave_up:
                    return False
            if time.monotonic() > deadline:
                with self._lock:
                    self._gave_up = True
                return False
            time.sleep(0.01)

    def hold(self, timeout: float = 60.0) -> None:
        """Keep the agent running until the test releases it."""
        self.release.wait(timeout)

    # what tests read
    def of(self, task_id: str) -> list[Spawn]:
        with self._lock:
            found = [s for s in self.spawns if s.task_id == task_id]
        return sorted(found, key=lambda s: s.attempt)

    def stage_spawns(self) -> list[Spawn]:
        with self._lock:
            return [s for s in self.spawns if s.task_id is None]

    def all(self) -> list[Spawn]:
        with self._lock:
            return list(self.spawns)


# -- driving goal runs ----------------------------------------------------------------------------


class Run:
    def __init__(self, out: dict) -> None:
        self.out = out
        self.run_id = str(out.get("run_id") or "")
        self.done = threading.Event()
        self.result: dict = {}

    def on_done(self, *args) -> None:
        if len(args) >= 2 and isinstance(args[1], dict):
            self.result.update(args[1])
        self.done.set()

    def wait(self, timeout: float = RUN_WAIT) -> dict:
        assert self.done.wait(timeout), f"run {self.run_id} did not end: {self.state()}"
        return self.result

    def state(self):
        import sky_tower_orchestrator.supervisor as sup

        with sup._lock:
            for state in sup._registry.values():
                if getattr(state, "run_id", None) == self.run_id:
                    return state
        return None


class Lanes:
    def __init__(self) -> None:
        self.host = FakeHost()
        self.runs: list[Run] = []

    def start(self, goal: str, root: Path, executor: str = "loop", **kw) -> Run:
        from sky_tower_orchestrator.supervisor.goal_executor import start_goal_run

        holder: dict = {}

        def on_done(*args):
            holder["run"].on_done(*args)

        run = Run({})
        holder["run"] = run
        out = start_goal_run(
            goal,
            executor_override=executor,
            project_root=str(root),
            broadcast_fn=self.host.broadcast,
            on_done=on_done,
            **kw,
        )
        run.out = out
        run.run_id = str(out.get("run_id") or "")
        if not out.get("ok"):
            run.done.set()
        self.runs.append(run)
        return run

    def abort(self, run: Run) -> None:
        import sky_tower_orchestrator.supervisor as sup

        state = run.state()
        if state is not None and not run.done.is_set():
            sup.abort_run(state.topic)

    def close(self) -> None:
        import sky_tower_orchestrator.supervisor as sup

        self.host.release.set()
        for run in self.runs:
            if not run.done.is_set():
                self.abort(run)
                run.done.wait(WAIT)
        with sup._lock:
            for topic, state in list(sup._registry.items()):
                if any(getattr(state, "run_id", None) == r.run_id for r in self.runs):
                    sup._registry.pop(topic, None)


@pytest.fixture()
def lanes(monkeypatch):
    """A goal-run harness on the in-process FSM (chief-autopilot learnings 12 and 14)."""
    import sky_tower_orchestrator.runner.embeddings as emb
    from sky_tower_orchestrator import fsm_http_client as fhc
    from sky_tower_orchestrator.fsm_ops import next_action
    from sky_tower_orchestrator.fsm_ops_complete import complete_stage

    monkeypatch.setattr(emb, "embed_async", lambda *a, **k: None)
    monkeypatch.setattr(fhc, "next_action", next_action)
    monkeypatch.setattr(fhc, "complete_stage", complete_stage)
    set_setting("code_context.backend", "off")
    harness = Lanes()
    try:
        yield harness
    finally:
        harness.close()


@pytest.fixture()
def client():
    from sky_tower_orchestrator.http_server import app

    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


# -- the happy path's goal (spec "Happy path") ----------------------------------------------------

A_LINE = "A_DONE = True\n"
B_LINE = "export const B_DONE = true;\n"
C_VALUE = "'C'"
D_VALUE = "'D'"


def four_tasks(goal: str) -> dict[str, str]:
    """A writes ``src/api.py``, B ``studio/src/app.tsx``, C and D both ``src/shared.py``."""
    return {
        "A": post_task(goal, "A: add the parser endpoint", ["src/api.py"]),
        "B": post_task(goal, "B: show the parser page", ["studio/src/app.tsx"]),
        "C": post_task(goal, "C: rename the shared helpers", ["src/shared.py"]),
        "D": post_task(goal, "D: move the shared constants", ["src/shared.py"]),
    }


def note_place(spawn: Spawn) -> None:
    """Record the branch checked out in the agent's folder and what it holds now."""
    spawn.notes["branch"] = git(
        spawn.cwd, "branch", "--show-current", check=False
    ).strip()
    shared = spawn.cwd / "src" / "shared.py"
    spawn.notes["shared"] = (
        shared.read_text(encoding="utf-8") if shared.exists() else ""
    )


def four_agents(host: FakeHost, ids: dict[str, str], peers: int = 4) -> None:
    """The four tasks' agents: each waits to see ``peers`` agents running, then does its work.
    C changes line 2 of ``src/shared.py``, D line 18: the two merge cleanly."""

    def agent_a(spawn: Spawn):
        host.peers(peers)
        note_place(spawn)
        append(spawn.cwd, "src/api.py", A_LINE)

    def agent_b(spawn: Spawn):
        host.peers(peers)
        note_place(spawn)
        append(spawn.cwd, "studio/src/app.tsx", B_LINE)

    def agent_c(spawn: Spawn):
        host.peers(peers)
        note_place(spawn)
        set_line(spawn.cwd, "src/shared.py", 2, C_VALUE)

    def agent_d(spawn: Spawn):
        host.peers(peers)
        note_place(spawn)
        set_line(spawn.cwd, "src/shared.py", 18, D_VALUE)

    host.plan.update(
        {ids["A"]: agent_a, ids["B"]: agent_b, ids["C"]: agent_c, ids["D"]: agent_d}
    )


def landed_everything(root: Path) -> bool:
    shared = (root / "src" / "shared.py").read_text(encoding="utf-8")
    return (
        A_LINE in (root / "src" / "api.py").read_text(encoding="utf-8")
        and B_LINE in (root / "studio" / "src" / "app.tsx").read_text(encoding="utf-8")
        and f"v02 = {C_VALUE}\n" in shared
        and f"v18 = {D_VALUE}\n" in shared
    )
