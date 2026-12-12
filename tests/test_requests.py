"""Tests for how the manager reads request values: the players' warning time (warnMinutes) before a stop.

A value that isn't a number is refused with 400 before anything starts; it used to crash the request.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from supply_crate.web import base as webbase
from supply_crate.web.app import App
from supply_crate.web.errors import BadRequestError
from supply_crate.web.handlers.servers import ServerHandlers

from .support import REPO, CheckCase, Sandbox, free_port, write_program


class WarnMinutesTest(CheckCase):
    def test_values(self):
        cases: list[tuple[object, str]] = [
            ({}, "5"),
            ({"warnMinutes": 7}, "7"),
            ({"warnMinutes": "7"}, "7"),
            ({"warnMinutes": 2.9}, "2"),
            ({"warnMinutes": None}, "0"),
            ({"warnMinutes": ""}, "0"),
            ({"warnMinutes": -3}, "0"),
            ({"warnMinutes": 500}, "60"),
            ([], "5"),
        ]
        for body, want in cases:
            self.check(f"{body!r} -> {want}", webbase.warn_minutes(body) == want, webbase.warn_minutes(body))
        for bad in ("abc", "7 minutes", [5], {"m": 5}, float("inf"), float("nan")):
            try:
                webbase.warn_minutes({"warnMinutes": bad})
                refused = False
            except BadRequestError:
                refused = True
            self.check(f"{bad!r} refused", refused)


class RequestedByTest(CheckCase):
    def test_values(self):
        cases: list[tuple[object, str]] = [
            ({}, ""),
            ({"by": "Sam"}, "Sam"),
            ({"by": "  **Bold** @everyone <@1>  "}, "Bold everyone 1"),
            ({"by": 5}, ""),
            ([], ""),
            ({"by": "x" * 100}, "x" * 64),
        ]
        for body, want in cases:
            self.check(f"{body!r} -> {want!r}", webbase.requested_by(body) == want, webbase.requested_by(body))


sandbox: Sandbox
tmp: str
srv: str
base: str
mgr: subprocess.Popen[bytes]
port: int
cmd: list[str]


def setUpModule():
    global sandbox, tmp, srv, base, mgr, port, cmd
    sandbox = Sandbox()
    tmp = tempfile.mkdtemp()
    bin_ = os.path.join(tmp, "bin")
    write_program(bin_, "docker", "#!/bin/bash\nexit 0\n")  # no containers
    os.environ["PATH"] = bin_ + ":" + os.environ["PATH"]
    srv = os.path.join(tmp, "root", "Alpha")
    os.makedirs(os.path.join(srv, "config"))
    Path(os.path.join(srv, "server.env")).write_text("SESSION_NAME=Alpha\n")
    Path(os.path.join(srv, "compose.yaml")).write_text("services:\n  ark:\n    container_name: ark-alpha\n")
    write_program(srv, "stop.sh", "#!/bin/bash\nexit 0\n")  # the manager stops with control.py; it needs the file
    write_program(srv, "start.sh", "#!/bin/bash\nexit 0\n")
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    cmd = [
        sys.executable,
        os.path.join(REPO, "ark-manager.py"),
        "--root",
        os.path.join(tmp, "root"),
        "--port",
        str(port),
    ]
    mgr = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            urllib.request.urlopen(base + "/api/servers", timeout=2).close()
            break
        except OSError:
            time.sleep(0.2)


def tearDownModule():
    mgr.terminate()
    mgr.wait()
    shutil.rmtree(tmp, ignore_errors=True)
    sandbox.restore()


def post(path, body):
    req = urllib.request.Request(
        base + path, json.dumps(body).encode(), {"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def wait_job():
    for _ in range(50):
        with urllib.request.urlopen(base + "/api/servers/Alpha/job", timeout=5) as r:
            job = json.loads(r.read())["job"]
        if not job or not job["running"]:
            return job
        time.sleep(0.2)
    return None


class StopRequestTest(CheckCase):
    """Stop requests on one server."""

    def test_1_bad_warning_time_refused(self):
        before = wait_job()  # the last job, if another test ran one
        st, j = post("/api/servers/Alpha/stop", {"warnMinutes": "abc"})
        self.check("stop: 'abc' -> 400", st == 400, (st, j))
        self.check("stop: the answer says what's wrong", "warnMinutes" in j.get("error", ""), j)
        st, j = post("/api/servers/Alpha/remove", {"confirm": "Alpha", "warnMinutes": "soon"})
        self.check("remove: 'soon' -> 400", st == 400, (st, j))
        self.check("no job started", wait_job() == before)
        self.check("the server folder is still there", os.path.isdir(srv))

    def test_2_number_as_text_still_works(self):
        st, j = post("/api/servers/Alpha/stop", {"warnMinutes": "7"})
        self.check("stop: '7' -> 202", st == 202, (st, j))
        job = wait_job()
        self.check(
            "the stop ran (nothing to stop: the fake docker has no containers)", job and job["exitCode"] == 0, job
        )
        handler = ServerHandlers.__new__(ServerHandlers)  # only its command, no request
        handler.server = cast(Any, SimpleNamespace(app=App(os.path.join(tmp, "root"))))  # what handler.app reads
        cmd = handler.server_action_command("Alpha", Path(srv), "stop", webbase.warn_minutes({"warnMinutes": "7"}))
        self.check("the stop gets 7 minutes", cmd[-4:] == ["supply_crate.control", "stop", srv, "7"], cmd)


class SecondManagerTest(CheckCase):
    def test_refused_on_a_used_port(self):
        """A second manager on the same port stops at once with a message, before its bot or schedules start."""
        second = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
        self.check("exit code", second.returncode == 1, second.returncode)
        self.check("says why", f"Port {port} is already in use" in second.stderr, second.stderr)
        self.check("no traceback", "Traceback" not in second.stderr, second.stderr)
