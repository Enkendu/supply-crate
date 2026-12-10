"""Start and stop one ARK server folder safely. Python 3 standard library only.

Usage (scripts/start.sh and every server folder's ./start.sh run this):
    python3 -m supply_crate.control start <server-folder>

A server folder holds compose.yaml (the container), server.env (passwords, session name) and, once the server has
run, data/ (the game and its saves). ServerFolder reads what starting and stopping need to know about it; Docker is
reached through interfaces.ContainerControl, so the tests hand in a fake.

Environment: ARK_SKIP_LAUNCH_CHECK=1 starts a server even when its launch line can't load the saved world.
"""

import logging
import os
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import StrPath, launchline
from .dockercli import DockerCli
from .interfaces import ContainerControl
from .launchline import container_name
from .newserver import compose_value
from .settings import load_settings

logger = logging.getLogger(__name__)

SAVED_ARKS = Path("data", "server", "ShooterGame", "Saved", "SavedArks")  # the world saves, inside the folder
EXIT_USAGE = 2  # wrong command line, or no such folder
EXIT_FAILED = 1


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


def _start_command(server: ServerFolder, _args: list[str]) -> int:
    """`start <server-folder>`: anything after the folder is ignored, as start.sh did.

    Runs in the server's folder, like start.sh did, so every docker command sees the same working folder.
    """
    os.chdir(server.path)
    return start(server, DockerCli(), check_launch_line=not load_settings().skip_launch_check)


USAGE = {"start": "Usage: start.sh <server-folder>"}
COMMANDS: dict[str, Callable[[ServerFolder, list[str]], int]] = {"start": _start_command}


def main(argv: list[str]) -> int:
    """Command-line entry point; returns the exit code (see the module docstring)."""
    if len(argv) < 2 or argv[1] not in COMMANDS:
        print(__doc__)
        return EXIT_USAGE
    command, args = argv[1], argv[2:]
    if not args or args[0] in ("-h", "--help"):
        print(USAGE[command])
        return EXIT_USAGE
    try:
        server = ServerFolder.read(args[0])
    except FolderError as e:
        print(e, file=sys.stderr if e.to_stderr else sys.stdout)
        return e.exit_code
    return COMMANDS[command](server, args[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv))
