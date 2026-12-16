"""The schedules, game data, launch line and terminal requests, answered by the manager's handlers in this process.

The scheduler and the game data are fakes (interfaces.ScheduleControl and GameDataSource), so each test decides what
they answer and sees what the handlers asked of them.
"""

import json
import os
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, cast
from unittest import mock

from supply_crate import discordapi, launchline
from supply_crate.schedules import Alerts, ServerSchedule
from supply_crate.web.app import App

from .support import CheckCase, InProcessManager, Sandbox, write_program


class ScriptedScheduler:
    """A scheduler that answers what the test set in `fail` (method name -> exception) and records each call."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []
        self.fail: dict[str, Exception] = {}
        self.bases: dict[str, float | None] = {}
        self.started = True
        self.cancelled: str | None = "Cancelled."

    def record(self, name: str, arg: object = None) -> None:
        """Note the call, then raise what the test set for it."""
        self.calls.append((name, arg))
        if name in self.fail:
            raise self.fail[name]

    def overview(self) -> dict[str, Any]:
        """What GET /api/schedules answers."""
        return {"calls": len(self.calls)}

    def set_settings(self, sid: str, data: object) -> ServerSchedule:
        """Save a server's schedule."""
        self.record("set_settings", (sid, data))
        return cast("ServerSchedule", {})  # the handler doesn't read it

    def set_alerts(self, data: object) -> Alerts:
        """Save the alert settings."""
        self.record("set_alerts", data)
        return cast("Alerts", {})  # the handler doesn't read it

    def test_alert(self) -> None:
        """Send a test alert."""
        self.record("test_alert")

    def check_now(self, sid: str, auto: bool = False) -> bool:
        """Start an update check; False when one is already running."""
        self.record("check_now", (sid, auto))
        return self.started

    def cancel(self, sid: str) -> str | None:
        """Cancel the scheduled restart."""
        self.record("cancel", sid)
        return self.cancelled

    def action_done(self, sid: str, action: str, exit_code: int, by: str = "") -> None:
        """A manual action has ended."""
        self.record("action_done", (sid, action, exit_code, by))


class ScriptedGameData:
    """Game data that answers `result` and `err`."""

    def __init__(self) -> None:
        self.result: dict[str, Any] = {"items": []}
        self.err: str | None = None
        self.asked: list[tuple[str, bool]] = []

    def get(self, sid: str, folder: object, rescan: bool = False) -> dict[str, Any]:
        """The saved scan."""
        self.asked.append((sid, rescan))
        return self.result

    def error(self, sid: str) -> str | None:
        """The last scan error."""
        return self.err


class RequestCase(CheckCase):
    """A server folder "Alpha" (container ark-alpha) and a manager on a ScriptedScheduler and ScriptedGameData."""

    def setUp(self) -> None:
        """The folder, the fakes and the manager."""
        sandbox = Sandbox()
        self.addCleanup(sandbox.restore)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.bin = os.path.join(self.root, ".bin")
        write_program(self.bin, "docker", "#!/bin/bash\nexit 0\n")
        os.environ["PATH"] = self.bin + ":" + os.environ["PATH"]
        alpha = Path(self.root, "Alpha")
        (alpha / "config").mkdir(parents=True)
        (alpha / "compose.yaml").write_text("services:\n  ark:\n    container_name: ark-alpha\n")
        self.scheduler = ScriptedScheduler()
        self.game_data = ScriptedGameData()
        app = App(Path(self.root), scheduler=self.scheduler, game_data=self.game_data)
        self.manager = InProcessManager(app=app)
        self.addCleanup(self.manager.close)

    def call(self, method: str, path: str, body: object = None) -> tuple[int, Any]:
        """Send a request; returns (status, JSON answer)."""
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.manager.url + path, data=data, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read() or b"null")


class ScheduleRequestsTest(RequestCase):
    """GET/PUT /api/schedules and the check, cancel and test-alert requests."""

    def test_without_a_scheduler(self) -> None:
        """A manager without schedules answers 503 to all of them."""
        bare = InProcessManager(self.root)
        self.addCleanup(bare.close)
        for method, path in (
            ("GET", "/api/schedules"),
            ("PUT", "/api/schedules/Alpha"),
            ("POST", "/api/schedules/Alpha/check"),
        ):
            req = urllib.request.Request(bare.url + path, data=None if method == "GET" else b"{}", method=method)
            try:
                urllib.request.urlopen(req, timeout=10).close()
                status = 200
            except urllib.error.HTTPError as e:
                with e:
                    status = e.code
            self.check(f"{method} {path} -> 503", status == 503, status)

    def test_overview_and_save(self) -> None:
        """Saving passes the settings on and answers the new overview; bad values and disk errors are refused."""
        self.check("overview", self.call("GET", "/api/schedules") == (200, {"calls": 0}))
        st, j = self.call("PUT", "/api/schedules/Alpha", {"daily": "04:00"})
        self.check(
            "save a server's schedule -> 200 + overview",
            st == 200
            and j == {"calls": 1}
            and self.scheduler.calls == [("set_settings", ("Alpha", {"daily": "04:00"}))],
            (st, j, self.scheduler.calls),
        )
        st, j = self.call("PUT", "/api/schedules/alerts", {"on": True})
        self.check("save the alerts", st == 200 and self.scheduler.calls[-1] == ("set_alerts", {"on": True}), (st, j))
        st, j = self.call("PUT", "/api/schedules/Nope", {})
        self.check("unknown server -> 404", st == 404 and j["error"] == "Unknown server", (st, j))
        self.scheduler.fail["set_settings"] = ValueError("bad time")
        st, j = self.call("PUT", "/api/schedules/Alpha", {})
        self.check("bad value -> 400 with the reason", st == 400 and j["error"] == "bad time", (st, j))
        self.scheduler.fail["set_settings"] = OSError("disk full")
        st, j = self.call("PUT", "/api/schedules/Alpha", {})
        self.check("disk error -> 500", st == 500 and j["error"] == "Couldn't save the schedule: disk full", (st, j))

    def test_check_and_cancel(self) -> None:
        """Check now (started or already running), cancel (done or nothing to cancel), unknown server."""
        st, j = self.call("POST", "/api/schedules/Alpha/check", {})
        self.check(
            "check: 202, started by hand",
            (st, j) == (202, {"checking": True, "already": False})
            and ("check_now", ("Alpha", False)) in self.scheduler.calls,
            (st, j),
        )
        self.scheduler.started = False
        self.check("check while one runs", self.call("POST", "/api/schedules/Alpha/check", {})[1]["already"] is True)
        st, j = self.call("POST", "/api/schedules/Alpha/cancel", {})
        self.check("cancel -> 200 with the result", (st, j) == (200, {"result": "Cancelled."}), (st, j))
        self.scheduler.cancelled = None
        st, j = self.call("POST", "/api/schedules/Alpha/cancel", {})
        self.check("nothing to cancel -> 409", st == 409 and "no scheduled restart" in j["error"], (st, j))
        st, j = self.call("POST", "/api/schedules/Nope/check", {})
        self.check("unknown server -> 404", st == 404, (st, j))
        st, j = self.call("POST", "/api/schedules/Alpha/test", {})
        self.check("test on a server -> 404", st == 404 and j["error"] == "Not found", (st, j))

    def test_test_alert(self) -> None:
        """A test alert: sent, a setting missing, or Discord refusing (with a hint for missing permissions)."""
        self.check("sent", self.call("POST", "/api/schedules/alerts/test", {}) == (200, {"ok": True}))
        self.scheduler.fail["test_alert"] = ValueError("No alert channel set.")
        st, j = self.call("POST", "/api/schedules/alerts/test", {})
        self.check("no channel -> 400", (st, j["error"]) == (400, "No alert channel set."), (st, j))
        self.scheduler.fail["test_alert"] = discordapi.DiscordError(403, "Missing Access")
        st, j = self.call("POST", "/api/schedules/alerts/test", {})
        self.check(
            "no permission -> 400 with the hint",
            st == 400 and j["error"] == "Missing Access Give the bot View Channel and Send Messages in that channel.",
            (st, j),
        )
        self.scheduler.fail["test_alert"] = discordapi.DiscordError(0, "Discord can't be reached.")
        st, j = self.call("POST", "/api/schedules/alerts/test", {})
        self.check("unreachable -> 400 without the hint", j["error"] == "Discord can't be reached.", (st, j))


class GameDataRequestsTest(RequestCase):
    """GET .../gamedata and .../launch."""

    def test_game_data(self) -> None:
        """The scan as it is, with its error unless a scan is running; rescan=1 asks for a new scan."""
        self.check("scan", self.call("GET", "/api/servers/Alpha/gamedata") == (200, {"items": []}))
        self.call("GET", "/api/servers/Alpha/gamedata?rescan=1")
        self.check("rescan asked", self.game_data.asked == [("Alpha", False), ("Alpha", True)], self.game_data.asked)
        self.game_data.err = "Can't read the game files"
        j = self.call("GET", "/api/servers/Alpha/gamedata")[1]
        self.check("the error added", j == {"items": [], "error": "Can't read the game files"}, j)
        self.game_data.result = {"scanning": True}
        j = self.call("GET", "/api/servers/Alpha/gamedata")[1]
        self.check("no error while scanning", j == {"scanning": True}, j)

    def test_launch_line(self) -> None:
        """The report, or 500 with the reason (logged) when it can't be built."""
        st, j = self.call("GET", "/api/servers/Alpha/launch")
        self.check("report", st == 200 and "checks" in j and j["running"] is None, (st, j))
        with (
            mock.patch.object(launchline, "report", side_effect=RuntimeError("odd file")),
            self.assertLogs("supply_crate.web.handlers.gamedata", "ERROR"),
        ):
            st, j = self.call("GET", "/api/servers/Alpha/launch")
        self.check("failure -> 500", (st, j["error"]) == (500, "Can't build the launch line: odd file"), (st, j))


class TerminalRequestTest(RequestCase):
    """POST .../terminal opens the first terminal program it finds with the server log."""

    def test_terminal(self) -> None:
        """Opened in the first terminal found; none found -> 500; no container_name -> 400."""
        os.environ["PATH"] = self.bin  # only the fake programs, so no real terminal opens
        write_program(self.bin, "xterm", "#!/bin/sh\nexit 0\n")
        st, j = self.call("POST", "/api/servers/Alpha/terminal", {})
        self.check("xterm opened", (st, j) == (200, {"terminal": "xterm"}), (st, j))
        with mock.patch("shutil.which", return_value=None):
            st, j = self.call("POST", "/api/servers/Alpha/terminal", {})
        self.check("no terminal -> 500", st == 500 and "No terminal program found" in j["error"], (st, j))
        Path(self.root, "Alpha", "compose.yaml").write_text("services:\n  ark:\n    image: x\n")
        st, j = self.call("POST", "/api/servers/Alpha/terminal", {})
        self.check("no container_name -> 400", (st, j["error"]) == (400, "No container_name in compose.yaml"), (st, j))
