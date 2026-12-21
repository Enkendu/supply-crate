"""All-server actions: each server's normal job in turn; busy and stopped servers skipped; each result kept."""

import json
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from supply_crate.web.all_servers import AllRun, AllServers
from supply_crate.web.app import App
from supply_crate.web.errors import ConflictError, TooSoonError
from supply_crate.web.jobs import Jobs

from .support import CheckCase, InProcessManager

STATES = {"ark-alpha": "running", "ark-beta": "exited", "ark-gamma": "running", "ark-delta": "running"}


def make_root(tmp: str) -> Path:
    """Four made-up servers: alpha, beta (stopped), gamma and delta, each with a container and a name."""
    root = Path(tmp, "root")
    for sid in ("alpha", "beta", "gamma", "delta"):
        d = root / sid
        (d / "config").mkdir(parents=True)
        (d / "compose.yaml").write_text(f"services:\n  ark:\n    container_name: ark-{sid}\n")
        (d / "server.env").write_text(f"SESSION_NAME=Server {sid}\n")
    return root


def fake_command(jobs: Jobs, sid: str, d: Path, action: str, warn: str) -> list[str]:
    """alpha's job works, gamma's fails with exit code 3, delta's can't start (a save was just made)."""
    if sid == "delta":
        raise TooSoonError("A save was just made.")
    return ["bash", "-c", f"echo {action} {warn} >> ../calls.txt; exit {3 if sid == 'gamma' else 0}"]


def wait_until_done(runner: AllServers) -> AllRun:
    """The run, once it is over (at most 20 s)."""
    for _ in range(400):
        run = runner.status()
        if run and not run["running"]:
            return run
        time.sleep(0.05)
    raise AssertionError("the all-server action didn't end")


class AllServersTest(CheckCase):
    """AllServers with a fake job command and fake container states."""

    def setUp(self) -> None:
        """The servers and a runner that doesn't wait between restarts."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = make_root(tmp.name)
        self.jobs = Jobs()
        self.runner = AllServers(self.root, self.jobs, command=fake_command, state=STATES.get)
        self.runner.wait_step = 0.02
        self.runner.stagger = 0.3
        self.addCleanup(self.runner.stop_flag.set)

    def results(self, run: AllRun) -> dict[str, tuple[str, bool | None]]:
        """{server id: (result, ok)}."""
        return {r["id"]: (r["result"], r["ok"]) for r in run["rows"]}

    def test_save_all(self) -> None:
        """Running servers saved in turn; stopped and refused servers skipped with the reason; failures shown."""
        run = self.runner.start("save", "5")
        self.check("all servers listed", run["rows"][0]["name"] == "Server alpha" and len(run["rows"]) == 4, run)
        with self.assertRaises(ConflictError):
            self.runner.start("backup", "5")
        got = self.results(wait_until_done(self.runner))
        want = {
            "alpha": ("done", True),
            "beta": ("skipped: not running", None),
            "delta": ("skipped: A save was just made.", None),
            "gamma": ("failed: exit code 3", False),
        }
        self.check("each result", got == want, got)
        calls = (self.root / "calls.txt").read_text().splitlines()
        self.check("one job each for alpha and gamma", calls == ["save 5", "save 5"], calls)

    def test_busy_server_skipped(self) -> None:
        """A server whose job is still running is skipped; a backup also takes a stopped server."""
        self.jobs.launch("gamma", self.root / "gamma", "restore", ["sleep", "3"])
        got = self.results(wait_until_done_after(self.runner, "backup", "0"))
        self.check("busy: skipped", got["gamma"] == ("skipped: a restore is running", None), got)
        self.check("stopped server backed up", got["beta"] == ("done", True), got)

    def test_restart_staggered(self) -> None:
        """Restarts one after another, with a pause after a restart (none after a skipped server or the last one).

        In order: alpha (restarted, pause), beta (stopped), delta (refused), gamma (last): one pause.
        """
        self.runner.stagger = 1.0
        t = time.monotonic()
        got = self.results(wait_until_done_after(self.runner, "restart", "0"))
        took = time.monotonic() - t
        self.check("alpha and gamma restarted", got["alpha"][0] == "done" and got["gamma"][1] is False, got)
        self.check("one pause, after alpha's restart", 1.0 <= took < 2.0, took)


def wait_until_done_after(runner: AllServers, action: str, warn: str) -> AllRun:
    """Start ACTION and wait for it to end."""
    runner.start(action, warn)
    return wait_until_done(runner)


class AllServersRequestTest(CheckCase):
    """GET /api/all-servers and POST /api/all-servers/{save|backup|restart}."""

    def test_requests(self) -> None:
        """Nothing yet; a save of all servers started (202), then its results; a bad warning time refused."""
        with tempfile.TemporaryDirectory() as tmp:
            app = App(make_root(tmp))
            app.all_servers = AllServers(app.root, app.jobs, command=fake_command, state=STATES.get)
            app.all_servers.wait_step = 0.02
            manager = InProcessManager(app=app)
            try:
                self.check("nothing yet", call(manager.url, "GET", "/api/all-servers") == (200, {"run": None}))
                status, j = call(manager.url, "POST", "/api/all-servers/save", {"warnMinutes": 2})
                self.check("started", status == 202 and j["run"]["action"] == "save", j)
                run = wait_until_done(app.all_servers)
                status, j = call(manager.url, "GET", "/api/all-servers")
                self.check("results", status == 200 and j["run"]["rows"] == run["rows"], j)
                status, j = call(manager.url, "POST", "/api/all-servers/restart", {"warnMinutes": "soon"})
                self.check("bad warning time: 400", status == 400, j)
                status, _ = call(manager.url, "POST", "/api/all-servers/delete")
                self.check("unknown action: 404", status == 404)
            finally:
                manager.close()


def call(url: str, method: str, path: str, body: object = None) -> tuple[int, Any]:
    """Send a request; (status, JSON answer)."""
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url + path, data=data, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        with e:
            return e.code, json.loads(e.read() or b"null")
