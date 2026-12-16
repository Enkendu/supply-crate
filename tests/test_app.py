"""The App object: the manager's web server runs here in the test's own process, on an App built with fakes.

No module attributes are patched: each test gets its own App (its own jobs, players and new-server lock), with a
fake scheduler and a fake Discord bot where it needs them.
"""

import base64
import json
import os
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from supply_crate import export_pythonpath
from supply_crate.discordbot import BotConfig
from supply_crate.schedules import Alerts, ServerSchedule
from supply_crate.web.app import App, ManagerServer
from supply_crate.web.handlers import Handler
from supply_crate.web.host import Host

from .support import CheckCase, Sandbox, write_program


class FakeScheduler:
    """Records what the handlers and the job runner tell the scheduler (an interfaces.ScheduleControl)."""

    def __init__(self) -> None:
        self.done: list[tuple[str, str, int, str]] = []
        self.bases: dict[str, float | None] = {}

    def overview(self) -> dict[str, Any]:
        """What GET /api/schedules answers."""
        return {"fake": True}

    def set_settings(self, sid: str, data: object) -> ServerSchedule:
        """Not used here."""
        raise NotImplementedError

    def set_alerts(self, data: object) -> Alerts:
        """Not used here."""
        raise NotImplementedError

    def test_alert(self) -> None:
        """Not used here."""
        raise NotImplementedError

    def check_now(self, sid: str, auto: bool = False) -> bool:
        """Not used here."""
        raise NotImplementedError

    def cancel(self, sid: str) -> str | None:
        """Not used here."""
        raise NotImplementedError

    def action_done(self, sid: str, action: str, exit_code: int, by: str = "") -> None:
        """A manual start/stop/restart has ended."""
        self.done.append((sid, action, exit_code, by))


class FakeBot:
    """A Discord bot that only reports a status and remembers the settings it was given (an interfaces.BotControl)."""

    def __init__(self) -> None:
        self.applied: list[BotConfig | None] = []

    def info(self) -> dict[str, Any]:
        """The status the Discord page shows."""
        return {"state": "fake", "message": "", "events": []}

    def apply(self, cfg: BotConfig | None = None) -> None:
        """Restart with new settings."""
        self.applied.append(cfg)


class FakeRcon:
    """An RCON whose servers all have one player online; remembers the commands."""

    def __init__(self) -> None:
        self.commands: list[str] = []

    def server_info(self, folder: object) -> tuple[int, str, Path]:
        """Any server: port 1, password "pw"."""
        return 1, "pw", Path(str(folder), "server.env")

    def connect(self, port: int, password: str, timeout: float = 10) -> "FakeRcon":
        """The connection is this object."""
        return self

    def cmd(self, command: str, timeout: float | None = None) -> str:
        """ListPlayers answers one player; other commands just echo."""
        self.commands.append(command)
        return "0. Someone, 76561198000000001\n" if command == "ListPlayers" else command

    def close(self) -> None:
        """Nothing to close."""


class QuietHandler(Handler):
    """The manager's handler without the request log on stderr."""

    def log_message(self, fmt: str, *args: Any) -> None:
        """Log nothing."""


def make_server(root: str, sid: str, start_sh: str) -> Path:
    """A server folder the manager lists: compose.yaml, config/ and the given start.sh."""
    d = Path(root, sid)
    (d / "config").mkdir(parents=True)
    (d / "compose.yaml").write_text("services: {}\n")
    (d / "start.sh").write_text(start_sh)
    return d


class AppTest(CheckCase):
    """Handlers, jobs and the scheduler's Host all work on the App they are given."""

    def setUp(self) -> None:
        """A temporary folder for the server folders."""
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def serve(self, app: App) -> str:
        """Run the manager's web server on app in a thread; returns its address."""
        httpd = ManagerServer(("127.0.0.1", 0), QuietHandler, app)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        return f"http://127.0.0.1:{httpd.server_address[1]}"

    def call(self, url: str, body: object = None, password: str | None = None) -> tuple[int, Any]:
        """GET (or POST body as JSON) and return (status, JSON answer)."""
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(url, data=data, method="GET" if body is None else "POST")
        if password is not None:
            req.add_header("Authorization", "Basic " + base64.b64encode(f"x:{password}".encode()).decode())
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read() or b"null")

    def wait_for(self, done: Any, seconds: float = 10) -> bool:
        """Poll done() until it is true or the time is up."""
        end = time.time() + seconds
        while time.time() < end:
            if done():
                return True
            time.sleep(0.05)
        return False

    def test_scheduler_and_bot_come_from_the_app(self) -> None:
        """/api/schedules and the Discord status use the App's scheduler and bot, or say they aren't there."""
        self.addCleanup(Sandbox().restore)
        os.environ["ARK_MANAGER_CONFIG"] = self.root  # discord.json is read from here (there is none)
        bare = self.serve(App(self.root))
        self.check("no scheduler: 503", self.call(bare + "/api/schedules")[0] == 503)
        self.check("no bot: off", self.call(bare + "/api/discord")[1]["status"]["state"] == "off")
        sched, bot = FakeScheduler(), FakeBot()
        app = App(self.root, scheduler=sched, bot=bot)
        url = self.serve(app)
        self.check("fake scheduler's overview", self.call(url + "/api/schedules") == (200, {"fake": True}))
        self.check("fake bot's status", self.call(url + "/api/discord")[1]["status"]["state"] == "fake")

    def test_password_comes_from_the_app(self) -> None:
        """Only the App's password lets a request in."""
        url = self.serve(App(self.root, "secret"))
        self.check("no password: 401", self.call(url + "/api/schedules")[0] == 401)
        self.check("wrong password: 401", self.call(url + "/api/schedules", password="nope")[0] == 401)
        self.check("right password: in", self.call(url + "/api/schedules", password="secret")[0] == 503)

    def test_jobs_belong_to_their_app(self) -> None:
        """A start runs as the App's job, blocks a second action, and its end reaches the App's scheduler."""
        d = make_server(self.root, "alpha", "")
        (d / "compose.yaml").write_text("services:\n  ark:\n    container_name: ark-alpha\n")
        (d / "server.env").write_text("SESSION_NAME=Alpha\n")
        self.addCleanup(Sandbox().restore)
        bin_ = write_program(
            self.root + "/bin", "docker", '#!/bin/bash\n[ "$1" = compose ] && { sleep 1; echo started; }\nexit 0\n'
        )
        os.environ["PATH"] = os.path.dirname(bin_) + os.pathsep + os.environ["PATH"]
        export_pythonpath()  # as the manager does: the job runs python3 -m supply_crate.control
        sched = FakeScheduler()
        app = App(self.root, scheduler=sched)
        url = self.serve(app)
        status, res = self.call(url + "/api/servers/alpha/start", {"by": "Tester", "warnMinutes": 0})
        self.check("start: 202", status == 202, res)
        self.check("start: running", res["job"]["action"] == "start" and res["job"]["running"], res)
        status, res = self.call(url + "/api/servers/alpha/stop", {"warnMinutes": 0})
        self.check("busy: 409", status == 409 and res["error"] == "A start is already running for this server.", res)
        other = App(self.root)
        self.check("another App has no jobs", other.jobs.info("alpha") is None)
        self.check("end announced", self.wait_for(lambda: sched.done), sched.done)
        self.check("announced as Tester", sched.done == [("alpha", "start", 0, "Tester")], sched.done)
        log = app.jobs.info("alpha")["log"]  # type: ignore[index]  # the job exists
        self.check("log has the request and the output", "start requested\nstarted\nStarting Alpha." in log, log)

    def test_host_launches_and_cancels_on_the_app(self) -> None:
        """The scheduler's Host starts jobs on the App, and cancels only scheduled ones."""
        d = make_server(self.root, "alpha", "")
        app = App(self.root)
        host = Host(app)
        self.check("host lists the server", host.servers() == ["alpha"], host.servers())
        self.check("host folder", host.folder("alpha") == d)
        host.launch("alpha", "restart", ["sleep", "5"], note="daily", extra={"scheduled": "daily"})
        job = host.job("alpha")
        self.check("scheduled job", job is not None and job["scheduled"] == "daily" and job["note"] == "daily", job)
        self.check("cancelled", host.cancel("alpha"))
        self.check("job ended", self.wait_for(lambda: not app.jobs.running("alpha")))
        app.jobs.launch("alpha", d, "backup", ["true"])
        self.wait_for(lambda: not app.jobs.running("alpha"))
        self.check("a manual job isn't cancelled", not host.cancel("alpha"))

    def test_save_cooldown(self) -> None:
        """A save starts the App's cooldown; another App has its own."""
        app = App(self.root)
        self.check("no save yet", app.jobs.save_wait("alpha") <= 0)
        app.jobs.saved_now("alpha")
        self.check("cooldown after a save", 55 < app.jobs.save_wait("alpha") <= 60)
        self.check("other App unaffected", App(self.root).jobs.save_wait("alpha") <= 0)

    def test_crash_base_from_the_scheduler(self) -> None:
        """The container start time for the crash signs comes from the App's scheduler."""
        self.check("no scheduler: None", App(self.root).container_base("alpha") is None)
        sched = FakeScheduler()
        sched.bases["alpha"] = 123.0
        app = App(self.root, scheduler=sched)
        self.check("scheduler's base", app.container_base("alpha") == 123.0)

    def test_players_use_the_apps_rcon(self) -> None:
        """The player list and the cache go through the App's RCON."""
        make_server(self.root, "alpha", "")
        rcon = FakeRcon()
        url = self.serve(App(self.root, rcon=rcon))
        status, res = self.call(url + "/api/servers/alpha/players")
        self.check("players: 200", status == 200, res)
        self.check("one player from the fake RCON", res["online"] and res["players"][0]["name"] == "Someone", res)
        self.call(url + "/api/servers/alpha/players")
        self.check("second ask answered from the cache", rcon.commands == ["ListPlayers"], rcon.commands)
