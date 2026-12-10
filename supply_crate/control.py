"""Start and stop one ARK server folder safely.

A server folder holds compose.yaml (the container), server.env (passwords, session name) and, once the server has
run, data/ (the game and its saves). ServerFolder reads what starting and stopping need to know about it.
"""

import os
import re
from dataclasses import dataclass
from pathlib import Path

from . import StrPath
from .launchline import container_name
from .newserver import compose_value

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
