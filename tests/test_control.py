"""Tests for control.py: reading a server folder, starting it and stopping it safely.

Docker, RCON and the clock are fakes handed in, so nothing here touches a real container or waits.
"""

import contextlib
import io
import os
import shutil
import tempfile
from pathlib import Path

from supply_crate import control, launchline
from supply_crate.control import EXIT_USAGE, FolderError, ServerFolder
from supply_crate.interfaces import Shown

from .support import CheckCase, Sandbox

COMPOSE = """services:
  ark:
    image: hermsi/ark-server:latest
    container_name: "ark-test"
    env_file: server.env
    environment:
      SERVER_MAP: "LostIsland"
      BACKUP_ON_STOP: "true"
"""

tmp: str
sandbox: Sandbox


def setUpModule():
    global tmp, sandbox
    sandbox = Sandbox()
    tmp = tempfile.mkdtemp()


def tearDownModule():
    sandbox.restore()
    shutil.rmtree(tmp, ignore_errors=True)


class FakeDocker:
    """A fake interfaces.ContainerControl: records every call; EXITS gives a call's exit code by its name."""

    def __init__(self, running=False, **exits):
        self.running = running
        self.exits = exits
        self.calls = []

    def _call(self, name, *args):
        self.calls.append((name, *args))
        return self.exits.get(name, 0)

    def is_running(self, ctr):
        self.calls.append(("is_running", ctr))
        return self.running

    def exec(self, ctr, command, shown=Shown.NOTHING):
        return self._call("exec", ctr, " ".join(command), shown)

    def compose_up(self, folder):
        return self._call("compose_up", folder)

    def set_restart(self, ctr, policy, shown=Shown.ERRORS):
        return self._call("set_restart", ctr, policy, shown)

    def stop(self, ctr, timeout, shown=Shown.ERRORS):
        return self._call("stop", ctr, timeout, shown)


def output(fn, *args, **kwargs):
    """(what FN returned, its printed output, its error output)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = fn(*args, **kwargs)
    return rc, out.getvalue(), err.getvalue()


def make_folder(name, compose=COMPOSE, env="SESSION_NAME=Test Island\nADMIN_PASSWORD=x\n"):
    d = Path(tmp, name)
    d.mkdir()
    if compose is not None:
        (d / "compose.yaml").write_text(compose)
    if env is not None:
        (d / "server.env").write_text(env)
    return d


def folder_error(folder):
    try:
        ServerFolder.read(folder)
    except FolderError as e:
        return e
    return None


class ServerFolderTest(CheckCase):
    def test_reads_what_start_and_stop_need(self):
        d = make_folder("full")
        f = ServerFolder.read(d)
        self.check("container name without quotes", f.container == "ark-test", f)
        self.check("session name from server.env", f.session == "Test Island", f)
        self.check("map from compose.yaml", f.map == "LostIsland", f)
        self.check("compose setting", f.compose_setting("BACKUP_ON_STOP") == "true", f)
        self.check("missing compose setting is None", f.compose_setting("NOT_THERE") is None)
        self.check("save folder", f.save_dir == d / "data/server/ShooterGame/Saved/SavedArks", f.save_dir)
        self.check("server.env", f.server_env == d / "server.env")

    def test_path_like_cd_and_pwd(self):
        d = make_folder("pwd")
        os.makedirs(Path(tmp, "other"), exist_ok=True)
        f = ServerFolder.read(f"{tmp}/other/../pwd/")
        self.check("'..' and the trailing slash are worked out", f.path == d, f.path)
        link = Path(tmp, "link")
        link.symlink_to(d)
        self.check("a symbolic link is kept", ServerFolder.read(link).path == link)
        cwd = os.getcwd()
        os.chdir(tmp)
        try:
            self.check("a relative folder becomes absolute", ServerFolder.read("pwd").path == d)
        finally:
            os.chdir(cwd)

    def test_session_name_falls_back_to_the_container(self):
        no_env = ServerFolder.read(make_folder("noenv", env=None))
        self.check("no server.env -> container name", no_env.session == "ark-test", no_env)
        empty = ServerFolder.read(make_folder("emptyname", env="SESSION_NAME=\n"))
        self.check("empty SESSION_NAME -> container name", empty.session == "ark-test", empty)
        first = ServerFolder.read(make_folder("twice", env="# SESSION_NAME=no\nSESSION_NAME=One  \nSESSION_NAME=Two\n"))
        self.check("the first SESSION_NAME line counts, as written", first.session == "One  ", first)

    def test_no_map(self):
        f = ServerFolder.read(make_folder("nomap", compose="services:\n  ark:\n    container_name: ark-nomap\n"))
        self.check("no SERVER_MAP -> empty map", f.map == "" and f.container == "ark-nomap", f)

    def test_refuses_what_is_not_a_server_folder(self):
        e = folder_error(os.path.join(tmp, "missing"))
        self.check(
            "no folder: exit 2 on the error output",
            e and e.exit_code == EXIT_USAGE and e.to_stderr and str(e).startswith("No server folder: "),
            e,
        )
        e = folder_error("")
        self.check("no folder given", e and str(e) == "No server folder: (none given)", e)
        d = make_folder("nocompose", compose=None)
        e = folder_error(d)
        self.check("no compose.yaml: exit 1", e and e.exit_code == 1 and str(e) == f"No compose.yaml in {d}", e)
        d = make_folder("noname", compose="services:\n  ark:\n    image: x\n")
        e = folder_error(d)
        self.check("no container_name", e and str(e) == f"compose.yaml in {d} has no container_name", e)


class StartTest(CheckCase):
    def setUp(self):
        self.d = make_folder(f"start-{self._testMethodName}")
        self.server = ServerFolder.read(self.d)

    def launch_check(self, rc=0, fails=False):
        def check(folder):
            self.checked = folder
            if fails:
                raise ValueError("unreadable world")
            print("Note: a note from the check")
            return rc

        self.checked = None
        sandbox.setattr(launchline, "check_before_start", check)
        self.addCleanup(sandbox.restore)

    def test_starts(self):
        self.launch_check()
        docker = FakeDocker()
        rc, out, _ = output(control.start, self.server, docker)
        self.check("exit 0", rc == 0, out)
        self.check("the launch line was checked first", self.checked == self.d and out.startswith("Note:"), out)
        self.check(
            "container made afresh, then Docker restarts it",
            docker.calls == [("compose_up", self.d), ("set_restart", "ark-test", "unless-stopped", Shown.ERRORS)],
            docker.calls,
        )
        self.check(
            "says it is starting and how to follow",
            "Starting Test Island. First boot after an update can take 5-15 minutes.\n"
            "Follow along: docker logs -f ark-test\n" in out,
            out,
        )

    def test_refuses_an_unloadable_world(self):
        self.launch_check(launchline.EXIT_BLOCK)
        docker = FakeDocker()
        rc, out, _ = output(control.start, self.server, docker)
        self.check("exit 1, Docker untouched", rc == 1 and docker.calls == [], docker.calls)
        self.check("says how to fix or override", "ARK_SKIP_LAUNCH_CHECK=1" in out and "Not started." in out, out)

    def test_skipping_the_check(self):
        self.launch_check(launchline.EXIT_BLOCK)
        rc, _, _ = output(control.start, self.server, FakeDocker(), check_launch_line=False)
        self.check("check_launch_line=False starts anyway", rc == 0 and self.checked is None)

    def test_check_that_cannot_run(self):
        self.launch_check(fails=True)
        docker = FakeDocker()
        with self.assertLogs("supply_crate.control", "ERROR") as logged:
            rc, out, _ = output(control.start, self.server, docker)
        self.check(
            "a failing check is reported and the start goes on",
            rc == 0 and "(Launch line check couldn't run, exit 1; starting anyway.)" in out and len(docker.calls) == 2,
            out,
        )
        self.check(
            "the failure is logged with its cause", "unreadable world" in "\n".join(logged.output), logged.output
        )
        self.launch_check(rc=7)
        rc, out, _ = output(control.start, self.server, FakeDocker())
        self.check("another exit code: starting anyway", rc == 0 and "exit 7;" in out, out)

    def test_no_server_env(self):
        self.server.server_env.unlink()
        docker = FakeDocker()
        rc, out, _ = output(control.start, self.server, docker)
        self.check(
            "no server.env: exit 1, says what to do, Docker untouched",
            rc == 1 and f"there is no server.env in {self.d}" in out and docker.calls == [],
            out,
        )

    def test_docker_failures(self):
        self.launch_check()
        docker = FakeDocker(compose_up=5)
        rc, out, _ = output(control.start, self.server, docker)
        self.check("compose up fails: its exit code, nothing more", rc == 5 and len(docker.calls) == 1, docker.calls)
        self.check("compose up fails: no 'Starting'", "Starting" not in out, out)
        rc, out, _ = output(control.start, self.server, FakeDocker(set_restart=4))
        self.check("restart policy fails: its exit code", rc == 4 and "Starting" not in out, out)


class CommandLineTest(CheckCase):
    def test_usage(self):
        for argv in (["control"], ["control", "launch", "x"]):
            rc, out, _ = output(control.main, argv)
            self.check(f"{argv}: exit 2 with the module's help", rc == 2 and "Usage" in out, out)
        for args in ([], ["-h"], ["--help"]):
            rc, out, _ = output(control.main, ["control", "start", *args])
            self.check(f"start {args}: start.sh's usage", rc == 2 and out == "Usage: start.sh <server-folder>\n", out)

    def test_folder_errors(self):
        rc, out, err = output(control.main, ["control", "start", os.path.join(tmp, "nowhere")])
        self.check("no folder: exit 2, error output", rc == 2 and out == "" and "No server folder" in err, err)
        d = make_folder("cli-nocompose", compose=None)
        rc, out, err = output(control.main, ["control", "start", str(d)])
        self.check("no compose.yaml: exit 1, standard output", rc == 1 and "No compose.yaml" in out and err == "", out)

    def test_start_runs_in_the_folder(self):
        d = make_folder("cli-start")
        seen = []

        def fake_start(server, docker, check_launch_line):
            seen.append((os.getcwd(), check_launch_line))
            return 0

        sandbox.setattr(control, "start", fake_start)
        self.addCleanup(sandbox.restore)
        os.environ["ARK_SKIP_LAUNCH_CHECK"] = "1"
        rc = control.main(["control", "start", str(d), "ignored"])
        self.check(
            "start: in the server's folder, ARK_SKIP_LAUNCH_CHECK=1 skips the check",
            rc == 0 and seen == [(str(d), False)],
            seen,
        )
