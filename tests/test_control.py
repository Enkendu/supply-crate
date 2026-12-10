"""Tests for control.py: reading a server folder, starting it and stopping it safely.

Docker, RCON and the clock are fakes handed in, so nothing here touches a real container or waits.
"""

import contextlib
import io
import os
import shutil
import tempfile
import time
from pathlib import Path

from supply_crate import control, launchline
from supply_crate.control import EXIT_USAGE, SAVED_ARKS, FolderError, ServerFolder, Stopper, Tools, warnings_from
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
        line = " ".join(command)
        self.calls.append(("exec", ctr, line, shown))
        for word, code in self.exits.items():
            if word.startswith("exec:") and word[5:] in line:
                return code
        if "pkill" in line and not self.exits.get("stays_up"):
            self.running = False
        return 0

    def compose_up(self, folder):
        return self._call("compose_up", folder)

    def set_restart(self, ctr, policy, shown=Shown.ERRORS):
        return self._call("set_restart", ctr, policy, shown)

    def stop(self, ctr, timeout, shown=Shown.ERRORS):
        return self._call("stop", ctr, timeout, shown)


class FakeClock:
    """A clock that jumps ahead on sleep. Starts at the real time, so file times written now are 'just now'."""

    def __init__(self):
        self.now = time.time()
        self.slept = []

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


class FakeSession:
    def __init__(self, rcon):
        self.rcon = rcon

    def cmd(self, command, timeout=None):
        self.rcon.commands.append(command)
        if command.startswith("ServerChat") and self.rcon.chat_fails:
            raise ConnectionError("RCON connection closed")
        if command == "SaveWorld" and self.rcon.saves:
            self.rcon.save.write_bytes(b"w" * 2_000_000)
        return "World Saved" if command == "SaveWorld" else "Server received, But no response!!"

    def close(self):
        pass


class FakeRcon:
    """A fake interfaces.Rcon for one server: records every command; SaveWorld writes the save file."""

    def __init__(self, folder, refuse=None, saves=True, chat_fails=False, info_error=None):
        self.save = Path(folder, SAVED_ARKS, "LostIsland.ark")
        self.refuse, self.saves, self.chat_fails, self.info_error = refuse, saves, chat_fails, info_error
        self.commands = []
        self.connects = 0
        self.reset_at = None  # this connection (1, 2, ...) is reset

    def server_info(self, folder):
        if self.info_error:
            raise self.info_error
        return 27020, "pw", self.save

    def connect(self, port, password, timeout=10):
        self.connects += 1
        if self.refuse:
            raise self.refuse
        if self.connects == self.reset_at:
            raise ConnectionResetError(104, "Connection reset by peer")
        return FakeSession(self)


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


class StopperCase(CheckCase):
    """A running server with a world saved long ago; run() stops it with fakes."""

    def setUp(self):
        self.d = make_folder(f"stop-{self._testMethodName}", compose=COMPOSE.replace('"true"', '"false"'))
        self.saves = self.d / SAVED_ARKS
        self.saves.mkdir(parents=True)
        ark = self.saves / "LostIsland.ark"
        ark.write_bytes(b"old world")
        os.utime(ark, (1_700_000_000, 1_700_000_000))
        self.docker = FakeDocker(running=True)
        self.clock = FakeClock()
        self.rcon = FakeRcon(self.d)

    def stop(self, arg=None):
        server = ServerFolder.read(self.d)
        return output(Stopper(server, Tools(self.docker, self.rcon, self.clock)).run, arg)

    def save_in_progress(self, age):
        tmp = self.saves / "LostIsland.tmp"
        tmp.write_text("half a world")
        os.utime(tmp, (self.clock.now - age, self.clock.now - age))

    def docker_steps(self):
        return [c[0] if c[0] != "exec" else c[2].split()[0] for c in self.docker.calls if c[0] != "is_running"]


class NotRunningTest(StopperCase):
    def test_not_running(self):
        self.docker.running = False
        rc, out, _ = self.stop()
        self.check("not running: says so, exit 0", rc == 0 and out == "ark-test is not running.\n", out)
        self.check("not running: nothing else done", self.docker.calls == [("is_running", "ark-test")])
        rc, out, _ = self.stop("--force")
        self.check(
            "forced: Docker is told not to restart it, quietly",
            rc == 0 and ("set_restart", "ark-test", "no", Shown.NOTHING) in self.docker.calls,
            self.docker.calls,
        )
        self.check("forced: never RCON", self.rcon.connects == 0)


class ForceStopTest(StopperCase):
    def test_game_running(self):
        rc, out, _ = self.stop("--force")
        self.check("exit 0 and says not saved", rc == 0 and "Stopped Test Island (forced, not saved)." in out, out)
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(1_700_000_000))
        self.check("shows the last save time", f"Last save: {when}. Anything since then is not saved." in out, out)
        self.check("never touches RCON (no save)", self.rcon.connects == 0)
        self.check(
            "restart policy off -> game check -> auto-restart off -> kill the game -> stop the container",
            self.docker_steps() == ["set_restart", "pgrep", "sh", "pkill", "stop"],
            self.docker.calls,
        )
        self.check(
            "kills only the game process",
            ("exec", "ark-test", "pkill -KILL -x ShooterGameServ", Shown.NOTHING) in self.docker.calls,
        )
        self.check("docker stop waits 60 s", ("stop", "ark-test", 60, Shown.ERRORS) in self.docker.calls)

    def test_waits_for_a_save_in_progress(self):
        self.save_in_progress(age=7)
        rc, out, _ = self.stop("--force")
        self.check("waits until the save file is 10 s quiet", rc == 0 and self.clock.slept == [2, 2], self.clock.slept)
        self.check("says it waits", "A save is being written; waiting for it to finish..." in out, out)

    def test_old_tmp_file_is_no_save(self):
        self.save_in_progress(age=60)
        self.stop("--force")
        self.check("a <Map>.tmp quiet for long: no wait", self.clock.slept == [], self.clock.slept)

    def test_waits_two_minutes_at_most(self):
        self.save_in_progress(age=-1000)  # keeps looking fresh
        rc, out, _ = self.stop("--force")
        self.check("gives up waiting after 60 looks", rc == 0 and self.clock.slept == [2] * 60, len(self.clock.slept))
        self.check("says it once", out.count("A save is being written") == 1, out)

    def test_game_not_running(self):
        self.docker.exits["exec:pgrep"] = 1
        rc, out, _ = self.stop("--force")
        self.check(
            "game not running: no kill, container still stopped",
            rc == 0 and self.docker_steps() == ["set_restart", "pgrep", "stop"] and "isn't running right now" in out,
            self.docker.calls,
        )

    def test_failures(self):
        self.docker.exits.update({"set_restart": 1, "exec:rm -f": 1})
        rc, out, _ = self.stop("--force")
        self.check(
            "restart policy failure is said, goes on", "Couldn't change the restart policy; continuing." in out, out
        )
        self.check("auto-restart failure is said, goes on", "stopping the container anyway" in out and rc == 0, out)
        self.docker = FakeDocker(running=True, stop=1)
        rc, out, _ = self.stop("--force")
        self.check("docker stop failure: exit 1", rc == 1 and "docker stop failed. Check: docker ps -a" in out, out)


class SafeStopTest(StopperCase):
    def test_stop_without_warning(self):
        rc, out, _ = self.stop("0")
        self.check("exit 0, stopped cleanly", rc == 0 and out.endswith("Stopped cleanly.\n"), out)
        self.check(
            "chat, then save",
            self.rcon.commands == ["ServerChat Saving the world and shutting down now.", "SaveWorld"],
            self.rcon.commands,
        )
        self.check("save finished", "Save finished: 2.0 MB" in out, out)
        self.check(
            "restart policy off -> auto-restart off (shown) -> end the game",
            self.docker_steps() == ["set_restart", "sh", "pkill"]
            and ("exec", "ark-test", "sh -c rm -f /app/server/ShooterGame/Saved/.autorestart*", Shown.ALL)
            in self.docker.calls
            and ("exec", "ark-test", "pkill -KILL -f ShooterGameServer", Shown.NOTHING) in self.docker.calls,
            self.docker.calls,
        )
        self.check("no warning minutes", 60 not in self.clock.slept, self.clock.slept)

    def test_warnings(self):
        rc, out, _ = self.stop("2")
        chat = [c for c in self.rcon.commands if c.startswith("ServerChat")]
        self.check(
            "one warning a minute, then the last word",
            chat
            == [
                "ServerChat Server restarting in 2 minute(s). Find a safe spot!",
                "ServerChat Server restarting in 1 minute(s). Find a safe spot!",
                "ServerChat Saving the world and shutting down now.",
            ],
            chat,
        )
        self.check("a minute between them", self.clock.slept[:2] == [60, 60], self.clock.slept)
        self.check("says each", "Warned players: 2 minute(s) left\nWarned players: 1 minute(s) left\n" in out, out)
        self.check("then stops", rc == 0, out)

    def test_default_is_five_minutes(self):
        self.stop()
        self.check("no argument: 5 warnings", self.clock.slept[:6] == [60] * 5 + [2], self.clock.slept)

    def test_chat_failures_are_ignored(self):
        self.rcon.chat_fails = True
        rc, out, _ = self.stop("1")
        self.check("a failed warning doesn't stop the stop", rc == 0 and "Stopped cleanly." in out, out)

    def test_rcon_not_reachable(self):
        self.rcon.refuse = ConnectionRefusedError(111, "Connection refused")
        rc, out, _ = self.stop("0")
        self.check(
            "refuses and points to --force",
            rc == 1
            and "Can't reach the server over RCON: RCON not reachable on port 27020: [Errno 111] Connection refused\n"
            in out
            and "Otherwise use: ./stop.sh --force" in out,
            out,
        )
        self.check("Docker untouched", self.docker_steps() == [], self.docker.calls)

    def test_wrong_password(self):
        self.rcon.refuse = PermissionError("RCON password rejected (check ADMIN_PASSWORD in server.env)")
        rc, out, _ = self.stop("0")
        self.check("says the password was refused", rc == 1 and "RCON password rejected" in out, out)

    def test_no_admin_password(self):
        self.rcon.info_error = SystemExit("ADMIN_PASSWORD is not set in server.env")
        rc, out, err = self.stop("0")
        self.check(
            "no ADMIN_PASSWORD: said on the error output, then refused",
            rc == 1 and "ADMIN_PASSWORD is not set" in err and "Can't reach the server over RCON: \n" in out,
            (out, err),
        )
        self.rcon.info_error = FileNotFoundError(2, "No such file or directory")
        rc, out, _ = self.stop("0")
        self.check("unreadable files: RCON error", rc == 1 and "over RCON: RCON error: [Errno 2]" in out, out)

    def test_save_that_does_not_finish(self):
        self.rcon.saves = False
        rc, out, _ = self.stop("0")
        self.check("not stopped, exit 1", rc == 1 and "Save did not finish cleanly. NOT stopping." in out, out)
        self.check("the game is not ended", "pkill" not in self.docker_steps(), self.docker.calls)
        self.check(
            "Docker may restart it again",
            self.docker.calls[-1] == ("set_restart", "ark-test", "unless-stopped", Shown.ERRORS),
            self.docker.calls,
        )

    def test_save_that_fails(self):
        self.rcon.reset_at = 3  # check, chat, then the save
        rc, out, _ = self.stop("0")
        self.check(
            "RCON error during the save: said, not stopped",
            rc == 1 and "RCON error: [Errno 104] Connection reset by peer\nSave did not finish cleanly." in out,
            out,
        )

    def test_auto_restart_cannot_be_turned_off(self):
        self.docker.exits["exec:rm -f"] = 1
        rc, out, _ = self.stop("0")
        self.check("not stopped, exit 1", rc == 1 and "NOT stopping (the world is saved)." in out, out)
        self.check("restart policy put back", self.docker.calls[-1][2] == "unless-stopped", self.docker.calls)
        self.check("the game is not ended", "pkill" not in self.docker_steps(), self.docker.calls)

    def test_backup_on_stop(self):
        compose = self.d / "compose.yaml"
        compose.write_text(COMPOSE)
        rc, out, _ = self.stop("0")
        self.check("backup after the save", "Backing up the fresh save...\nBackup done.\n" in out and rc == 0, out)
        self.check("backup before the game ends", self.docker_steps() == ["set_restart", "sh", "arkmanager", "pkill"])
        self.docker = FakeDocker(running=True, **{"exec:arkmanager": 1})
        rc, out, _ = self.stop("0")
        self.check("failed backup: said, goes on", rc == 0 and "Backup failed (the save itself is fine)" in out, out)
        compose.write_text(COMPOSE.replace('"true"', '"false"'))
        self.docker = FakeDocker(running=True)
        _, out, _ = self.stop("0")
        self.check("no backup unless set", "Backing up" not in out, out)

    def test_waits_for_an_autosave(self):
        self.save_in_progress(age=-30)  # finishes writing during the save wait
        _, out, _ = self.stop("0")
        self.check("waits for an autosave before ending the game", "A save is being written" in out, out)

    def test_container_that_stays_up(self):
        self.docker = FakeDocker(running=True, stays_up=1, stop=3)
        rc, out, _ = self.stop("0")
        self.check("waits a minute for the container to exit", self.clock.slept[-30:] == [2] * 30, self.clock.slept)
        self.check(
            "then Docker stops it, and its exit code is the stop's",
            rc == 3
            and "asking Docker to stop it." in out
            and self.docker.calls[-1] == ("stop", "ark-test", 300, Shown.ALL),
            (rc, self.docker.calls[-1]),
        )


class WarningMinutesTest(CheckCase):
    def test_parsing(self):
        for arg, want in (
            (None, 5),
            ("", 5),
            ("0", 0),
            ("3", 3),
            ("+2", 2),
            (" 4 ", 4),
            ("-3", 0),
            ("abc", 0),
            ("1.5", 0),
        ):
            self.check(f"{arg!r} -> {want}", warnings_from(arg) == want, warnings_from(arg))

    def test_stop_usage(self):
        rc, out, _ = output(control.main, ["control", "stop", "--help"])
        self.check(
            "stop --help: stop.sh's usage",
            rc == 2 and out == "Usage: stop.sh <server-folder> [<warning minutes, default 5> | --force]\n",
            out,
        )


class FolderCommandsTest(CheckCase):
    """start_folder / stop_folder / restart_folder: what the manager's jobs and the scheduler call."""

    def test_unusable_folder(self):
        for fn in (control.start_folder, control.stop_folder, control.restart_folder):
            rc, _, err = output(fn, os.path.join(tmp, "gone"))
            self.check(f"{fn.__name__}: no folder -> exit 2, said", rc == 2 and "No server folder" in err, err)

    def test_restart_starts_only_after_a_good_stop(self):
        calls = []
        stop_rc = [0]

        def fake_stop(folder, arg=None):
            calls.append(("stop", arg))
            return stop_rc[0]

        def fake_start(folder):
            calls.append(("start", None))
            return 0

        sandbox.setattr(control, "stop_folder", fake_stop)
        sandbox.setattr(control, "start_folder", fake_start)
        self.addCleanup(sandbox.restore)
        rc = control.main(["control", "restart", "/srv", "3"])
        self.check("stop with the warning, then start", rc == 0 and calls == [("stop", "3"), ("start", None)], calls)
        calls.clear()
        stop_rc[0] = 1
        rc = control.main(["control", "restart", "/srv"])
        self.check("a failed stop: not started, its exit code", rc == 1 and calls == [("stop", None)], calls)
        rc, out, _ = output(control.main, ["control", "restart", "-h"])
        self.check("restart usage", rc == 2 and "restart <server-folder>" in out, out)

    def test_stop_folder_uses_the_real_tools(self):
        d = make_folder("realtools")
        seen = []

        def fake_run(stopper, arg):
            seen.append((stopper.server.path, arg, type(stopper.docker).__name__))
            return 0

        sandbox.setattr(control.Stopper, "run", fake_run)
        self.addCleanup(sandbox.restore)
        self.check("exit code of the stop", control.stop_folder(d, "--force") == 0)
        self.check("the folder, the argument, the real docker", seen == [(d, "--force", "DockerCli")], seen)
