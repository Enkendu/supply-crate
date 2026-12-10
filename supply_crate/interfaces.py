"""The small interfaces between Supply Crate and the outside world: Docker, RCON, Discord, Steam and the clock.

The scheduler, the Discord bot, the manager's player list and the server start and stop (control.py) depend only on
these. The real classes live next to the code that talks to each service (dockercli.DockerCli, rcon.RconConnector,
discordbot.DiscordRest, workshop.SteamWorkshop, SystemClock below); the tests hand in fakes that have the same
methods.
"""

import enum
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol, TypedDict

from . import StrPath


class JobExtra(TypedDict, total=False):
    """What the scheduler notes on a job it starts: a scheduled restart's reason, or that the crash guard started it."""

    scheduled: str
    guard: bool


class Job(TypedDict):
    """A server's current or last job (start, stop, backup ...) as the page and the scheduler see it."""

    action: str
    started: float
    running: bool
    exitCode: int | None
    log: str  # the end of its log
    note: str
    scheduled: str | None
    guard: bool


class ModRow(TypedDict):
    """One mod of a server as the Mods page shows it. POSITION: its 1-based place in the list (None: not in it)."""

    id: str
    position: int | None
    url: str
    title: str | None
    preview: str | None
    size: int | None
    updated: int | None
    installed: bool
    installedVersion: int | None
    status: str  # ok, update, not-installed, missing, wrong-game or unknown
    statusText: str


class ServerMods(TypedDict):
    """A server's mods: the list, the installed ones not in it, a Steam error, and how many need attention."""

    mods: list[ModRow]
    extra: list[ModRow]
    error: str | None
    updates: int
    problems: int


class Clock(Protocol):
    """The time now, and waiting."""

    def time(self) -> float:
        """Seconds since the epoch, like time.time()."""
        ...

    def sleep(self, seconds: float) -> None:
        """Wait SECONDS, like time.sleep()."""
        ...


class SystemClock:
    """The computer's clock."""

    def time(self) -> float:
        """Seconds since the epoch."""
        return time.time()

    def sleep(self, seconds: float) -> None:
        """Wait SECONDS."""
        time.sleep(seconds)


class Docker(Protocol):
    """What the scheduler asks Docker about a server's container."""

    def container_started(self, ctr: str) -> tuple[float | None, int]:
        """(when the container last started, as epoch seconds or None; Docker's restart count)."""
        ...

    def check_game_update(self, ctr: str) -> tuple[bool | None, str]:
        """(True if a game update is out, False if not, None if it couldn't tell; a line saying so)."""
        ...


class Shown(enum.Enum):
    """Which output of a docker command reaches the terminal (or the job's log); the rest is thrown away."""

    ALL = "all"  # standard output and errors
    ERRORS = "errors"  # only the error output
    NOTHING = "nothing"


class ContainerControl(Protocol):
    """What starting and stopping a server asks of Docker (control.py). Each call returns docker's exit code."""

    def is_running(self, ctr: str) -> bool:
        """True when the container is running (False also when Docker can't be asked)."""
        ...

    def exec(self, ctr: str, command: Sequence[str], shown: Shown = Shown.NOTHING) -> int:
        """Run COMMAND inside the container as the steam user."""
        ...

    def compose_up(self, folder: Path) -> int:
        """Create the server's container afresh from its compose.yaml and start it (docker compose up)."""
        ...

    def set_restart(self, ctr: str, policy: str, shown: Shown = Shown.ERRORS) -> int:
        """Set the container's restart policy ("no", "unless-stopped")."""
        ...

    def stop(self, ctr: str, timeout: int, shown: Shown = Shown.ERRORS) -> int:
        """Stop the container; Docker kills it after TIMEOUT seconds."""
        ...


class RconSession(Protocol):
    """One open RCON connection."""

    def cmd(self, command: str, timeout: float | None = None) -> str:
        """Run a console command; returns the reply text."""
        ...

    def close(self) -> None:
        """Close the connection."""
        ...


class Rcon(Protocol):
    """Opens RCON connections to a server."""

    def server_info(self, folder: StrPath) -> tuple[int, str, Path]:
        """(RCON port, admin password, the file the port came from) for a server folder."""
        ...

    def connect(self, port: int, password: str, timeout: float = 10) -> RconSession:
        """Open a connection; raises OSError (PermissionError for a wrong password)."""
        ...


class GatewaySocket(Protocol):
    """The Discord Gateway's WebSocket connection."""

    def send(self, text: str) -> None:
        """Send one text message."""
        ...

    def recv(self) -> str:
        """Wait for the next text message."""
        ...

    def close(self, code: int = 1000) -> None:
        """Close the connection."""
        ...


class DiscordApi(Protocol):
    """Discord's REST API and its Gateway."""

    def request(self, token: str, method: str, path: str, body: object = None, tries: int = 4) -> Any:
        """Call the REST API; returns the JSON answer. Raises discordbot.DiscordError."""
        ...

    def gateway_url(self, token: str) -> str:
        """The Gateway's WebSocket address."""
        ...

    def connect(self, url: str) -> GatewaySocket:
        """Open the Gateway connection."""
        ...


class Steam(Protocol):
    """The Steam Workshop details of a server's mods."""

    def server_mods(self, folder: StrPath, ids: list[str] | None = None, refresh: bool = False) -> ServerMods:
        """The server's mods with their Workshop details (see workshop.server_mods)."""
        ...
