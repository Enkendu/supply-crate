"""Start and stop one ARK server folder safely. Python 3 standard library only.

Usage (scripts/start.sh and scripts/stop.sh, and so every server folder's ./start.sh and ./stop.sh, run this):
    python3 -m supply_crate.control start <server-folder>
    python3 -m supply_crate.control stop  <server-folder>           5-minute warning, save, stop
    python3 -m supply_crate.control stop  <server-folder> 0         no warning
    python3 -m supply_crate.control stop  <server-folder> --force   RCON not working (e.g. crash loop): no warning,
                                                                   NO save, stop at once
    python3 -m supply_crate.control restart <server-folder> [minutes]   stop, then start unless the stop failed

The manager's jobs and its scheduler call these too (start_folder, stop_folder, restart_folder).

A server folder holds compose.yaml (the container), server.env (passwords, session name) and, once the server has
run, data/ (the game and its saves). ServerFolder reads what starting and stopping need to know about it; Docker is
reached through interfaces.ContainerControl, so the tests hand in a fake.

Environment: ARK_SKIP_LAUNCH_CHECK=1 starts a server even when its launch line can't load the saved world.
"""

import logging
import os
import re
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import StrPath, launchline, rcon
from .dockercli import DockerCli
from .interfaces import Clock, ContainerControl, Rcon, Shown, SystemClock
from .launchline import container_name
from .newserver import compose_value
from .settings import load_settings

logger = logging.getLogger(__name__)

SAVED_ARKS = Path("data", "server", "ShooterGame", "Saved", "SavedArks")  # the world saves, inside the folder
EXIT_USAGE = 2  # wrong command line, or no such folder
EXIT_FAILED = 1
WARN_MINUTES = 5  # the stop's warning in game, unless told otherwise
MINUTE = 60  # seconds between two warnings
SAVE_QUIET = 10  # a <Map>.tmp unchanged for this many seconds is no longer being written
SAVE_CHECKS, SAVE_CHECK_EVERY = 60, 2  # look for a save in progress this often, this many seconds apart (2 minutes)
EXIT_CHECKS, EXIT_CHECK_EVERY = 30, 2  # after the game ends, wait this long for the container to exit by itself
GAME = "ShooterGameServ"  # the game's process name (cut to 15 characters, as pgrep -x sees it)
AUTORESTART_OFF = ["sh", "-c", "rm -f /app/server/ShooterGame/Saved/.autorestart*"]  # what "arkmanager stop" removes


class FolderError(Exception):
    """A server folder that can't be started or stopped: the message says why; EXIT_CODE is the program's exit code.

    TO_STDERR: the message goes to the error output (as the old scripts printed it).
    """

    def __init__(self, message: str, exit_code: int = EXIT_FAILED, to_stderr: bool = False) -> None:
        super().__init__(message)
        self.exit_code = exit_code
        self.to_stderr = to_stderr


def _session_name(env_file: Path) -> str:
    """The first SESSION_NAME=... line of server.env, as written ("" when there is none)."""
    try:
        text = env_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    m = re.search(r"^SESSION_NAME=(.*)$", text, re.M)
    return m.group(1) if m else ""


@dataclass(frozen=True)
class ServerFolder:
    """What starting and stopping need to know about a server folder (see read)."""

    path: Path  # absolute
    container: str  # compose.yaml container_name
    session: str  # server.env SESSION_NAME, else the container name
    map: str  # compose.yaml SERVER_MAP ("" when it isn't there)

    @property
    def server_env(self) -> Path:
        """The folder's server.env (passwords, session name, launch options)."""
        return self.path / "server.env"

    @property
    def save_dir(self) -> Path:
        """Where the game writes the world saves (<Map>.ark, and <Map>.tmp while a save is being written)."""
        return self.path / SAVED_ARKS

    def compose_setting(self, key: str) -> str | None:
        """The value of KEY in compose.yaml (e.g. BACKUP_ON_STOP -> "true"), or None."""
        return compose_value(self.path, key)

    @classmethod
    def read(cls, folder: StrPath) -> "ServerFolder":
        """Read the server folder FOLDER. Raises FolderError when it isn't a folder or has no container name."""
        if not str(folder) or not Path(folder).is_dir():
            raise FolderError(f"No server folder: {folder or '(none given)'}", EXIT_USAGE, to_stderr=True)
        # Like `cd FOLDER && pwd`: absolute, with "." and ".." worked out but symbolic links kept.
        path = Path(os.path.abspath(folder))  # noqa: PTH100  # Path.absolute() keeps "..", Path.resolve() follows links
        compose = path / "compose.yaml"
        if not compose.is_file():
            raise FolderError(f"No compose.yaml in {path}")
        ctr = container_name(path)
        if not ctr:
            raise FolderError(f"compose.yaml in {path} has no container_name")
        return cls(path, ctr, _session_name(path / "server.env") or ctr, compose_value(path, "SERVER_MAP") or "")


def say(text: str) -> None:
    """Print one line of the command's output at once (a job's log shows it while the command runs)."""
    print(text, flush=True)


def _launch_line_allows_start(folder: Path) -> bool:
    """False when the next start can't load the saved world (launchline's check); says why or that it couldn't check.

    E.g. a -newsaveformat world without the switch: ARK would fail to load it, fall back to an older save and
    crash-loop.
    """
    try:
        rc = launchline.check_before_start(folder)
    except Exception:
        logger.exception("The launch line check failed")
        rc = EXIT_FAILED
    if rc == launchline.EXIT_BLOCK:
        say(
            "Not started. Fix the launch options in server.env (ARK_EXTRA_OPTS), or run with ARK_SKIP_LAUNCH_CHECK=1 "
            "to start anyway."
        )
        return False
    if rc:
        say(f"(Launch line check couldn't run, exit {rc}; starting anyway.)")
    return True


def start(server: ServerFolder, docker: ContainerControl, check_launch_line: bool = True) -> int:
    """Start the server: create its container afresh (it updates the game and mods first), Docker restarts it.

    Refuses without server.env (compose.yaml reads it, and RCON needs its ADMIN_PASSWORD) and, with
    CHECK_LAUNCH_LINE, when the launch line can't load the saved world. Returns the exit code.
    """
    if not server.server_env.is_file():
        say(
            f"Not started: there is no server.env in {server.path}. Copy server.env.example from the repo's "
            "templates/server/ and fill it in."
        )
        return EXIT_FAILED
    if check_launch_line and not _launch_line_allows_start(server.path):
        return EXIT_FAILED
    rc = docker.compose_up(server.path)
    if rc == 0:
        rc = docker.set_restart(server.container, "unless-stopped")
    if rc:
        return rc
    say(f"Starting {server.session}. First boot after an update can take 5-15 minutes.")
    say(f"Follow along: docker logs -f {server.container}")
    return 0


@dataclass(frozen=True)
class Tools:
    """The outside world that stopping a server uses; the tests hand in fakes."""

    docker: ContainerControl
    rcon: Rcon
    clock: Clock


def real_tools() -> Tools:
    """The real Docker, RCON and clock."""
    return Tools(DockerCli(), rcon.RconConnector(), SystemClock())


def warnings_from(arg: str | None) -> int:
    """The warning minutes in stop's argument: 5 when none is given, 0 when it isn't a positive whole number."""
    if not arg:
        return WARN_MINUTES
    return int(arg) if re.fullmatch(r"\s*[+-]?[0-9]+\s*", arg) and int(arg) > 0 else 0


def _rcon_failed(e: BaseException) -> str:
    """The line RCON's command line printed for an error it stopped on ("" when it printed it on the error output).

    SystemExit (no ADMIN_PASSWORD) is said on the error output right away, as Python does for a program.
    """
    if isinstance(e, SystemExit):
        print(e, file=sys.stderr, flush=True)
        return ""
    return str(e) if isinstance(e, PermissionError) else f"RCON error: {e}"


class Stopper:
    """Stops one server: safely (warn, save, wait for the save, end the game) or forced (no save).

    Why not DoExit: arkmanager (inside the container) restarts the server whenever it exits while its .autorestart
    file exists, and only "arkmanager stop" removes that file - so DoExit looks like a crash and the server boots
    again. ARK's own shutdown also starts a second save, which arkmanager kills after 20 s (leaving a partial
    <Map>.tmp). Our save is already verified complete, so we switch auto-restart off and end the game process
    directly. A save being written is never cut off: both stops wait for it first.
    """

    def __init__(self, server: ServerFolder, tools: Tools) -> None:
        self.server = server
        self.docker = tools.docker
        self.rcon = tools.rcon
        self.clock = tools.clock

    def run(self, arg: str | None) -> int:
        """Stop as stop.sh's argument ARG says: None or minutes for the safe stop, "--force" for the forced one.

        A stopped container is left alone (forced: Docker is told not to restart it). Returns the exit code.
        """
        ctr = self.server.container
        if not self.docker.is_running(ctr):
            if arg == "--force":  # a crash-looping container can be between restarts: don't let Docker bring it back
                self.docker.set_restart(ctr, "no", Shown.NOTHING)
            say(f"{ctr} is not running.")
            return 0
        if arg == "--force":
            return self.force_stop()
        return self.stop(warnings_from(arg))

    def wait_for_save(self) -> None:
        """If a save is being written (<Map>.tmp changed in the last 10 seconds), wait until it ends (2 min at most)."""
        tmp = self.server.save_dir / f"{self.server.map}.tmp"
        for i in range(SAVE_CHECKS):
            if not self.server.map or not tmp.is_file():
                return
            try:
                written = int(tmp.stat().st_mtime)
            except OSError:
                written = 0
            if int(self.clock.time()) - written >= SAVE_QUIET:
                return
            if i == 0:
                say("A save is being written; waiting for it to finish...")
            self.clock.sleep(SAVE_CHECK_EVERY)

    def force_stop(self) -> int:
        """For a server that can't answer RCON, e.g. stuck in a crash loop: no warning and NO save.

        A crash-looping server has nothing worth saving, and a save could even write a fallback (older) world over
        the real one. Docker is told not to restart the container (that is what keeps a crash loop going), the game
        is ended (after any save in progress, with arkmanager's auto-restart off) and the container stopped.
        """
        ctr = self.server.container
        say("Force stop: no warning and no save.")
        self._say_last_save()
        if self.docker.set_restart(ctr, "no"):
            say("Couldn't change the restart policy; continuing.")
        if self.docker.exec(ctr, ["pgrep", "-x", GAME]) == 0:
            self.wait_for_save()
            if self.docker.exec(ctr, AUTORESTART_OFF):
                say("Couldn't switch off auto-restart inside the container; stopping the container anyway.")
            self.docker.exec(ctr, ["pkill", "-KILL", "-x", GAME])
            say("Game process ended.")
        else:
            say("The game isn't running right now (between crashes, updating or starting).")
        # arkmanager's shutdown finds no game to save; Docker kills the container after 60 s at most.
        if self.docker.stop(ctr, 60):
            say("docker stop failed. Check: docker ps -a")
            return EXIT_FAILED
        say(f"Stopped {self.server.session} (forced, not saved). Start it again with Start or ./start.sh")
        return 0

    def _say_last_save(self) -> None:
        """When the world was last saved (what a forced stop loses)."""
        ark = self.server.save_dir / f"{self.server.map}.ark"
        if ark.is_file():
            when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ark.stat().st_mtime))
            say(f"Last save: {when}. Anything since then is not saved.")

    def stop(self, warnings: int) -> int:
        """The safe stop: warn players for WARNINGS minutes, save, wait for the save, end the game (no second save).

        Never stops when the save didn't finish. Docker's restart policy is put back when the stop gives up.
        """
        ctr = self.server.container
        why = self._rcon_problem()
        if why is not None:
            say(f"Can't reach the server over RCON: {why}")
            say("If the server is still starting, wait and try again. Otherwise use: ./stop.sh --force")
            return EXIT_FAILED
        self.docker.set_restart(ctr, "no")  # don't let Docker restart the container when the server exits below
        self._warn_players(warnings)
        say("Saving world...")
        if not self._saved():
            return self._give_up(f"Save did not finish cleanly. NOT stopping. Check: docker logs {ctr}")
        if self.docker.exec(ctr, AUTORESTART_OFF, Shown.ALL):  # the same file "arkmanager stop" removes
            return self._give_up(f"Couldn't turn off auto-restart inside {ctr}. NOT stopping (the world is saved).")
        self._back_up_if_set()
        self.wait_for_save()  # an autosave may have started meanwhile
        self.docker.exec(ctr, ["pkill", "-KILL", "-f", "ShooterGameServer"])  # no second save, nothing to cut off
        return self._wait_for_exit()

    def _rcon_problem(self) -> str | None:
        """None when RCON answers, else what RCON's check said."""
        try:
            code, why = rcon.check(self.server.path, self.rcon)
        except (OSError, SystemExit) as e:
            return _rcon_failed(e)
        return why if code else None

    def _chat(self, text: str) -> None:
        """Say TEXT in the game's chat; a failure is ignored (the warning is a courtesy, the save is what counts)."""
        try:
            rcon.send(self.server.path, f"ServerChat {text}", self.rcon)
        except (OSError, SystemExit) as e:
            if isinstance(e, SystemExit):
                _rcon_failed(e)

    def _warn_players(self, warnings: int) -> None:
        """One chat warning a minute for WARNINGS minutes, then the last one."""
        for left in range(warnings, 0, -1):
            self._chat(f"Server restarting in {left} minute(s). Find a safe spot!")
            say(f"Warned players: {left} minute(s) left")
            self.clock.sleep(MINUTE)
        self._chat("Saving the world and shutting down now.")

    def _saved(self) -> bool:
        """Save the world and wait until the save file has been written (rcon.save_and_wait)."""
        try:
            return rcon.save_and_wait(self.server.path, rcon=self.rcon, clock=self.clock) == 0
        except (OSError, SystemExit) as e:
            why = _rcon_failed(e)
            if why:
                say(why)
            return False

    def _give_up(self, why: str) -> int:
        """Say WHY the stop gave up, let Docker restart the container again; returns the exit code."""
        say(why)
        self.docker.set_restart(self.server.container, "unless-stopped")
        return EXIT_FAILED

    def _back_up_if_set(self) -> None:
        """A backup of the fresh save when compose.yaml says BACKUP_ON_STOP: "true"."""
        if self.server.compose_setting("BACKUP_ON_STOP") != "true":
            return
        say("Backing up the fresh save...")
        if self.docker.exec(self.server.container, ["arkmanager", "backup", "@main"]) == 0:
            say("Backup done.")
        else:
            say("Backup failed (the save itself is fine); continuing.")

    def _wait_for_exit(self) -> int:
        """Wait for the container to exit by itself (auto-restart is off); else Docker stops it."""
        for _ in range(EXIT_CHECKS):
            if not self.docker.is_running(self.server.container):
                say("Stopped cleanly.")
                return 0
            self.clock.sleep(EXIT_CHECK_EVERY)
        say("Container is still up after the server ended; asking Docker to stop it.")
        return self.docker.stop(self.server.container, 300, Shown.ALL)


def _read(folder: StrPath) -> ServerFolder | int:
    """The server folder FOLDER, or the exit code after saying why it can't be used."""
    try:
        return ServerFolder.read(folder)
    except FolderError as e:
        print(e, file=sys.stderr if e.to_stderr else sys.stdout, flush=True)
        return e.exit_code


def stop_folder(folder: StrPath, arg: str | None = None) -> int:
    """Stop the server in FOLDER as stop.sh did: ARG is the warning minutes (default 5) or "--force"."""
    server = _read(folder)
    if isinstance(server, int):
        return server
    return Stopper(server, real_tools()).run(arg)


def start_folder(folder: StrPath) -> int:
    """Start the server in FOLDER as start.sh did (ARK_SKIP_LAUNCH_CHECK=1 skips the launch line check).

    Runs in the server's folder, like start.sh did, so every docker command sees the same working folder.
    """
    server = _read(folder)
    if isinstance(server, int):
        return server
    os.chdir(server.path)
    return start(server, DockerCli(), check_launch_line=not load_settings().skip_launch_check)


def restart_folder(folder: StrPath, arg: str | None = None) -> int:
    """Stop the server in FOLDER (ARG as for stop_folder), then start it again unless the stop failed."""
    rc = stop_folder(folder, arg)
    return rc if rc else start_folder(folder)


USAGE = {
    "start": "Usage: start.sh <server-folder>",
    "stop": "Usage: stop.sh <server-folder> [<warning minutes, default 5> | --force]",
    "restart": "Usage: python3 -m supply_crate.control restart <server-folder> [<warning minutes, default 5>]",
}
COMMANDS: dict[str, Callable[[str, list[str]], int]] = {
    "start": lambda folder, _args: start_folder(folder),  # anything after the folder is ignored, as start.sh did
    "stop": lambda folder, args: stop_folder(folder, args[0] if args else None),
    "restart": lambda folder, args: restart_folder(folder, args[0] if args else None),
}


def main(argv: list[str]) -> int:
    """Command-line entry point; returns the exit code (see the module docstring)."""
    if len(argv) < 2 or argv[1] not in COMMANDS:
        print(__doc__)
        return EXIT_USAGE
    command, args = argv[1], argv[2:]
    if not args or args[0] in ("-h", "--help"):
        print(USAGE[command])
        return EXIT_USAGE
    return COMMANDS[command](args[0], args[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
