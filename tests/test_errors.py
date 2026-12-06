"""Errors and logging: a handler's error becomes its HTTP answer, and caught failures are logged, not swallowed."""

import json
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, ClassVar

from supply_crate import discordbot
from supply_crate.web import errors
from supply_crate.web.app import App, ManagerServer
from supply_crate.web.base import Route
from supply_crate.web.handlers import Handler
from supply_crate.web.jobs import JobBusyError, Jobs

from .support import CheckCase

RAISED: dict[str, errors.HttpError] = {
    "bad": errors.BadRequestError("Type a command first."),
    "missing": errors.NotFoundError("Unknown server"),
    "busy": errors.ConflictError("Not enough room.", code="preflight", checks=[1, 2]),
    "soon": errors.TooSoonError("Wait a minute."),
    "fault": errors.ServerFaultError("Can't read backups."),
    "upstream": errors.UpstreamError("Steam didn't answer.", code="network"),
    "off": errors.UnavailableError("Schedules aren't running."),
}


class RaisingHandler(Handler):
    """The manager's handler plus one route that raises the error named in the path; no request log."""

    routes: ClassVar[list[Route]] = [
        *Handler.routes,
        Route("GET", r"/api/raise/(\w+)", lambda self, name: self.raise_it(name)),
    ]

    def raise_it(self, name: str) -> None:
        """Raise RAISED[name]."""
        raise RAISED[name]

    def log_message(self, fmt: str, *args: Any) -> None:
        """Log nothing."""


class HttpErrorTest(CheckCase):
    """The error family and the router's answers."""

    def test_statuses_and_answers(self) -> None:
        want = {"bad": 400, "missing": 404, "busy": 409, "soon": 429, "fault": 500, "upstream": 502, "off": 503}
        for name, status in want.items():
            self.check(f"{name}: {status}", RAISED[name].status == status, RAISED[name].status)
        self.check(
            "extra fields next to the message",
            RAISED["busy"].answer() == {"error": "Not enough room.", "code": "preflight", "checks": [1, 2]},
            RAISED["busy"].answer(),
        )
        self.check("a busy server is a conflict", issubclass(JobBusyError, errors.ConflictError))
        self.check("and still a RuntimeError for the scheduler", issubclass(JobBusyError, RuntimeError))

    def test_the_router_answers_each_error(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            httpd = ManagerServer(("127.0.0.1", 0), RaisingHandler, App(root))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                base = f"http://127.0.0.1:{httpd.server_address[1]}"
                for name, e in RAISED.items():
                    try:
                        urllib.request.urlopen(f"{base}/api/raise/{name}", timeout=10).close()
                        got: tuple[int, object] = (200, None)
                    except urllib.error.HTTPError as answer:
                        with answer:
                            got = (answer.code, json.loads(answer.read()))
                    self.check(f"{name} answered", got == (e.status, e.answer()), got)
                try:
                    urllib.request.urlopen(f"{base}/api/servers/nope/files", timeout=10).close()
                except urllib.error.HTTPError as answer:
                    with answer:
                        got = (answer.code, json.loads(answer.read()))
                self.check("unknown server: 404", got == (404, {"error": "Unknown server"}), got)
            finally:
                httpd.shutdown()
                httpd.server_close()


class LoggedFailureTest(CheckCase):
    """Failures that must not stop the manager are logged with their traceback."""

    def test_a_failed_announcement_is_logged(self) -> None:
        def broken(sid: str, action: str, rc: int, by: str) -> None:
            raise ValueError("bad alert")

        jobs = Jobs(on_action_done=broken)
        with tempfile.TemporaryDirectory() as d, self.assertLogs("supply_crate.web.jobs", "ERROR") as logs:
            jobs.launch("alpha", Path(d), "start", ["true"], announce_as="")
            end = time.time() + 10
            while not logs.output and time.time() < end:
                time.sleep(0.05)
        self.check(
            "logged with the traceback",
            "alpha: couldn't announce the start" in logs.output[0] and "ValueError: bad alert" in logs.output[0],
            logs.output,
        )

    def test_a_token_that_is_not_base64_has_no_app_id(self) -> None:
        self.check("not base64", discordbot.app_id_from_token("!!!.abc.def") == "")
        self.check("not text", discordbot.app_id_from_token("//79.abc.def") == "")
