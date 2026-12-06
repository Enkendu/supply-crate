"""The small interfaces between Supply Crate and the outside world: Docker, RCON, Discord, Steam and the clock.

The scheduler, the Discord bot and the manager's player list depend only on these. The real classes live next to
the code that talks to each service (schedules.DockerCli, rcon.RconConnector, discordbot.DiscordRest,
workshop.SteamWorkshop, SystemClock below); the tests hand in fakes that have the same methods.
"""

import time
from pathlib import Path
from typing import Any, Protocol

from . import StrPath


class Clock(Protocol):
    """The time now."""

    def time(self) -> float:
        """Seconds since the epoch, like time.time()."""
        ...


class SystemClock:
    """The computer's clock."""

    def time(self) -> float:
        """Seconds since the epoch."""
        return time.time()


class Docker(Protocol):
    """What the scheduler asks Docker about a server's container."""

    def container_started(self, ctr: str) -> tuple[float | None, int]:
        """(when the container last started, as epoch seconds or None; Docker's restart count)."""
        ...

    def check_game_update(self, ctr: str) -> tuple[bool | None, str]:
        """(True if a game update is out, False if not, None if it couldn't tell; a line saying so)."""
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

    def server_mods(self, folder: StrPath, ids: list[str] | None = None, refresh: bool = False) -> dict[str, Any]:
        """{"mods": [...], "error": ...} for the server's mods (see workshop.server_mods)."""
        ...
