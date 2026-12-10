"""Tests for dockercli.DockerCli's start/stop commands, with a fake `docker` on PATH that records every call."""

import contextlib
import io
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from supply_crate.dockercli import DockerCli, _streams
from supply_crate.interfaces import Shown

from .support import CheckCase, Sandbox, write_program

sandbox: Sandbox
tmp: str
LOG: str


def setUpModule():
    global sandbox, tmp, LOG
    sandbox = Sandbox()
    tmp = tempfile.mkdtemp()
    LOG = os.path.join(tmp, "docker.log")
    write_program(
        os.path.join(tmp, "bin"),
        "docker",
        r"""#!/bin/bash
echo "$PWD|$*" >> "$DOCKER_LOG"
case "$1" in
  ps)   [ -n "$PS_FAIL" ] && { echo "ps failed" >&2; exit 1; }; printf 'ark-other\nark-test-2\nark-test\n';;
  *)    exit "${DOCKER_EXIT:-0}";;
esac
""",
    )
    os.environ["PATH"] = os.path.join(tmp, "bin") + ":" + os.environ["PATH"]
    os.environ["DOCKER_LOG"] = LOG


def tearDownModule():
    sandbox.restore()
    shutil.rmtree(tmp, ignore_errors=True)


def calls():
    lines = Path(LOG).read_text().splitlines() if os.path.exists(LOG) else []
    Path(LOG).unlink(missing_ok=True)
    return [line.split("|", 1)[1] for line in lines]


class DockerCliTest(CheckCase):
    def setUp(self):
        os.environ.pop("PS_FAIL", None)
        os.environ.pop("DOCKER_EXIT", None)
        calls()

    def test_is_running(self):
        d = DockerCli()
        self.check("listed container is running", d.is_running("ark-test"))
        self.check("only whole names count", not d.is_running("ark-tes") and not d.is_running("ark"))
        self.check("asks docker ps for the names", calls()[0] == "ps --format {{.Names}}")
        os.environ["PS_FAIL"] = "1"
        self.check("docker ps failing -> not running", not d.is_running("ark-test"))

    def test_commands_and_exit_codes(self):
        d = DockerCli()
        self.check("exec runs as the steam user", d.exec("ark-test", ["pgrep", "-x", "Game"]) == 0)
        self.check("set_restart", d.set_restart("ark-test", "no") == 0)
        self.check("stop with a timeout", d.stop("ark-test", 60) == 0)
        self.check(
            "the docker command lines",
            calls() == ["exec -u steam ark-test pgrep -x Game", "update --restart no ark-test", "stop -t 60 ark-test"],
        )
        Path(tmp, "srv").mkdir(exist_ok=True)
        d.compose_up(Path(tmp, "srv"))
        self.check(
            "compose up runs in the server folder",
            Path(LOG).read_text().strip() == f"{tmp}/srv|compose up -d --force-recreate",
        )
        os.environ["DOCKER_EXIT"] = "3"
        self.check("docker's exit code is returned", d.stop("ark-test", 1) == 3)

    def test_missing_docker(self):
        path = os.environ["PATH"]
        os.environ["PATH"] = os.path.join(tmp, "empty")
        err = io.StringIO()
        try:
            with contextlib.redirect_stderr(err):
                d = DockerCli()
                self.check("no docker: exit 127", d.stop("ark-test", 1) == 127)
                self.check("no docker: not running", not d.is_running("ark-test"))
                self.check("no docker, nothing shown: still 127", d.exec("ark-test", ["true"], Shown.NOTHING) == 127)
        finally:
            os.environ["PATH"] = path
        self.check("no docker: said so twice", err.getvalue().count("docker: ") == 2, err.getvalue())

    def test_what_is_shown(self):
        self.check("ALL passes both on", _streams(Shown.ALL) == (None, None))
        self.check("ERRORS hides the standard output", _streams(Shown.ERRORS) == (subprocess.DEVNULL, None))
        self.check("NOTHING hides both", _streams(Shown.NOTHING) == (subprocess.DEVNULL, subprocess.DEVNULL))
