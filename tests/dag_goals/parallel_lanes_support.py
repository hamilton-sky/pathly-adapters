"""What ``test_parallel_lanes_acceptance.py`` shares (parallel-lanes spec, "The bar").

The server runs in process and everything goes through its real routes and supervisor: tasks
and goals are posted with ``POST /comms/post``, goals start with ``POST /comms/goals/run``, and
the lanes are read back with ``GET /runs/<run_id>``. Only what is around the server is faked:

* :class:`SpawnHost` is the run's broadcaster, so it gets every ``TERMINAL_SPAWN`` payload as a
  spawn host does. Each is handled on its own thread, which runs a fake agent (a function that
  writes files in the payload's ``cwd``); ``hold()`` keeps agents running until ``release``.
* the ``lanes`` fixture points ``fsm_http_client`` at the in-process FSM, turns code
  intelligence off and stubs embeddings (a machine without the model would otherwise retry its
  download inside every first prompt), then releases and aborts whatever a test left behind.

The fake-host and git helpers follow ``tower/features/parallel-lanes/acceptance/``, which is
not on ``sys.path`` for a test here.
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
from chief_session_guard import _no_watcher_outlives_its_test

__all__ = ["_no_watcher_outlives_its_test"]

TOPIC = "lanes-demo"
WAIT = 90.0
SHARED_LINES = 20
ENDED = ("done", "parked", "error", "aborted")


def real(path) -> str:
    return os.path.realpath(str(path))


def short(message_id: str) -> str:
    return message_id[:8]


def lane_dir(root: Path, goal: str, task: str) -> str:
    return real(root / ".sky-tower" / "lanes" / short(goal) / short(task))


def integrate_dir(root: Path, goal: str) -> str:
    return real(root / ".sky-tower" / "lanes" / short(goal) / "integrate")


def wait_for(condition: Callable[[], object], what: str, timeout: float = WAIT):
    deadline = time.monotonic() + timeout
    while True:
        found = condition()
        if found:
            return found
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        time.sleep(0.02)


def git(root, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True)
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {done.stderr}")
    return done.stdout


def shared_text() -> str:
    return "".join(f"v{n:02d} = 0\n" for n in range(1, SHARED_LINES + 1))


def set_line(folder, rel: str, number: int, value: str) -> None:
    path = Path(folder) / rel
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    lines[number - 1] = f"v{number:02d} = {value}\n"
    path.write_text("".join(lines), encoding="utf-8")


def read(folder, rel: str) -> str:
    return (Path(folder) / rel).read_text(encoding="utf-8")


def append(folder, rel: str, text: str) -> None:
    path = Path(folder) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    old = path.read_text(encoding="utf-8") if path.exists() else ""
    path.write_text(old + text, encoding="utf-8")


def make_project(tmp_path: Path, ignore: str = "") -> Path:
    """A committed git repo with ``src/api.py``, ``src/shared.py`` and
    ``studio/src/app.tsx``; the board mirrors are ignored."""
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "studio" / "src").mkdir(parents=True)
    (root / "src" / "api.py").write_text("API = 0\n", encoding="utf-8")
    (root / "src" / "shared.py").write_text(shared_text(), encoding="utf-8")
    (root / "studio" / "src" / "app.tsx").write_text("const A = 0;\n", encoding="utf-8")
    (root / ".gitignore").write_text(
        "tower/**/BOARD.json\nEVENTS.jsonl\n" + ignore, encoding="utf-8"
    )
    (root / "tower" / "features" / TOPIC).mkdir(parents=True)
    git(root, "init", "-q")
    git(root, "config", "user.email", "test@example.com")
    git(root, "config", "user.name", "test")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "initial")
    return root


# -- commands the settings run --------------------------------------------------------------------


def script(tmp_path: Path, name: str, code: str, *args) -> str:
    """Write a script outside the project; the setting value that runs it."""
    folder = tmp_path / "tools"
    folder.mkdir(exist_ok=True)
    path = folder / f"{name}.py"
    path.write_text(code, encoding="utf-8")
    return json.dumps([sys.executable, str(path), *map(str, args)])


# Logs ``begin``/``end`` with the folder; red, once, while the marker file ``argv[2]`` exists.
VERIFY = """\
import os, pathlib, sys, time
cwd = os.path.realpath(os.getcwd())
def log(word):
    with open(sys.argv[1], "a", encoding="utf-8") as fh:
        fh.write(word + "\\t" + cwd + "\\n")
log("begin")
time.sleep(0.3)
log("end")
marker = pathlib.Path(sys.argv[2])
if os.path.basename(cwd).startswith("tower-build-") and marker.exists():
    marker.unlink()
    print("BUILD-RED: the marker says so")
    sys.exit(1)
"""

# Logs the folder and leaves a git-ignored marker in it.
SETUP = """\
import os, pathlib, sys
with open(sys.argv[1], "a", encoding="utf-8") as fh:
    fh.write("setup\\t" + os.path.realpath(os.getcwd()) + "\\n")
folder = pathlib.Path(".lanes_setup")
folder.mkdir(exist_ok=True)
(folder / "marker").write_text("installed\\n", encoding="utf-8")
"""

FAILING_SETUP = """\
import sys
print("SETUP-BOOM: could not install")
sys.exit(3)
"""


def log_lines(path: Path) -> list[tuple[str, str]]:
    if not path.exists():
        return []
    pairs = (line.partition("\t") for line in path.read_text("utf-8").splitlines())
    return [(word, cwd) for word, _, cwd in pairs]


# -- the board and the runs, through the routes ---------------------------------------------------


def db():
    from sky_tower_orchestrator.db.connection import get_db

    return get_db()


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


class Spawn:
    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.run_id = str(payload.get("run_id") or "")
        self.cwd = Path(str(payload.get("cwd") or ""))
        self.where = real(self.cwd)
        self.prompt = str(payload.get("prompt") or "")
        self.task_id: Optional[str] = None
        self.attempt = 0
        if self.run_id.startswith("sched-") and "#" in self.run_id:
            self.task_id, _, n = self.run_id[len("sched-") :].rpartition("#")
            self.attempt = int(n)
        self.notes: dict = {}


class SpawnHost:
    def __init__(self) -> None:
        self.spawns: list[Spawn] = []
        self.running: list[Spawn] = []
        self.errors: list[BaseException] = []
        self.agents: dict[str, Callable[[Spawn], None]] = {}
        self.release = threading.Event()
        self._lock = threading.Lock()

    def broadcast(self, topic, payload) -> None:
        if isinstance(payload, dict) and payload.get("type") == "TERMINAL_SPAWN":
            threading.Thread(
                target=self._serve,
                args=(payload,),
                daemon=True,
                name=f"fake-spawn-host-{payload.get('run_id')}",
            ).start()

    def _serve(self, payload: dict) -> None:
        from sky_tower_orchestrator.supervisor.registry import get_run

        run = wait_for(lambda: get_run(payload.get("run_id")), "the spawn's run")
        spawn = Spawn(payload)
        with self._lock:
            self.spawns.append(spawn)
            self.running.append(spawn)
        run.mark_started()
        result: dict = {}
        try:
            agent = self.agents.get(spawn.task_id or "")
            if agent:
                agent(spawn)
        except BaseException as exc:  # reported by the test
            self.errors.append(exc)
            result = {"outcome": "failed", "error": f"fake agent raised {exc!r}"}
        finally:
            with self._lock:
                self.running.remove(spawn)
        run.mark_pty_result({"result": result, "exit_code": 0})

    def hold(self) -> None:
        assert self.release.wait(WAIT), "the test never released the agents"

    def of(self, task_id: str) -> list[Spawn]:
        with self._lock:
            found = [s for s in self.spawns if s.task_id == task_id]
        return sorted(found, key=lambda s: s.attempt)


class Lanes:
    def __init__(self, client) -> None:
        self.client = client
        self.host = SpawnHost()
        self.goals: list[str] = []
        self.run_ids: list[str] = []

    def setting(self, key: str, value: str) -> None:
        resp = self.client.put(f"/db/settings/{key}", json={"value": value})
        assert resp.status_code == 200, resp.get_data(as_text=True)

    def _post(self, **body) -> str:
        body = {"feature": TOPIC, "from": "human", **body}
        resp = self.client.post("/comms/post", json=body)
        assert resp.status_code == 200, resp.get_data(as_text=True)
        return resp.get_json()["message_id"]

    def goal(self, text: str = "Goal: ship it") -> str:
        self.goals.append(self._post(type="goal", text=text))
        return self.goals[-1]

    def task(self, goal: str, text: str, files: Optional[list] = None, **kw) -> str:
        return self._post(type="task", text=text, goal_id=goal, files=files, **kw)

    def start(self, goal: str, root: Path, executor: str = "loop"):
        body = {"goal_id": goal, "executor": executor, "project_root": str(root)}
        resp = self.client.post("/comms/goals/run", json=body)
        out = resp.get_json()
        if out.get("ok"):
            self.run_ids.append(out["run_id"])
        return out

    def get_run(self, run_id: str) -> dict:
        resp = self.client.get(f"/runs/{run_id}")
        assert resp.status_code == 200, resp.get_data(as_text=True)
        return resp.get_json()

    def state(self, run_id: str):
        import sky_tower_orchestrator.supervisor as sup

        with sup._lock:
            for state in sup._registry.values():
                if getattr(state, "run_id", None) == run_id:
                    return state
        return None

    def finish(self, goal: str, out: dict):
        """Wait until the goal run has ended and dropped its file claim; return its state."""
        from sky_tower_orchestrator.supervisor import file_claims

        assert out.get("ok"), out
        state = self.state(out["run_id"])
        wait_for(
            lambda: state.status in ENDED and goal not in file_claims.active(),
            f"run {out['run_id']} to end (status {state.status})",
        )
        assert self.host.errors == [], self.host.errors
        return state

    def close(self) -> None:
        import sky_tower_orchestrator.supervisor as sup

        self.host.release.set()
        for run_id in self.run_ids:
            state = self.state(run_id)
            if state is None:
                continue
            if state.status not in ENDED:
                sup.abort_run(state.topic)
                wait_for(lambda: state.status in ENDED, "an aborted run to end")
            with sup._lock:
                for topic, found in list(sup._registry.items()):
                    if found is state:
                        sup._registry.pop(topic)


@pytest.fixture()
def lanes(monkeypatch):
    import sky_tower_orchestrator.runner.embeddings as emb
    from sky_tower_orchestrator import fsm_http_client as fhc
    from sky_tower_orchestrator.fsm_ops import next_action
    from sky_tower_orchestrator.fsm_ops_complete import complete_stage
    from sky_tower_orchestrator.http_server import app
    from sky_tower_orchestrator.http_server.blueprints.comms import goals

    monkeypatch.setattr(emb, "embed", lambda *a, **k: None)
    monkeypatch.setattr(emb, "embed_async", lambda *a, **k: None)
    monkeypatch.setattr(fhc, "next_action", next_action)
    monkeypatch.setattr(fhc, "complete_stage", complete_stage)
    app.config["TESTING"] = True
    with app.test_client() as client:
        harness = Lanes(client)
        monkeypatch.setattr(goals, "_broadcast_runner", harness.host.broadcast)
        harness.setting("code_context.backend", "off")
        try:
            yield harness
        finally:
            harness.close()
