"""Players and admin commands over RCON: one connection per server at a time, a short cache."""

import re
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import NotRequired, TypedDict

from .. import StrPath
from .. import rcon as rconlib
from ..interfaces import Rcon
from .discovery import container_name, container_state
from .jobs import Jobs

PLAYERS_TTL = 5
PLAYER_ID = re.compile(r"[0-9A-Za-z]{5,40}")  # Steam IDs are 17 digits; Epic (crossplay) IDs are 32 hex characters
# Console commands that would shut the server down without the safe save -> use Stop/Restart instead.
MAX_COMMAND = 1000  # characters in one RCON console command
MAX_BROADCAST = 400  # characters in one in-game message
_USE_STOP = "Use the Stop or Restart button instead: it warns players and waits for the save to finish."
BLOCKED_COMMANDS = {  # console commands the page refuses, and what to use instead
    "doexit": _USE_STOP,
    "quit": _USE_STOP,
    "exit": _USE_STOP,
    "saveworld": (
        "Use the Save button instead: it saves as the server's one job, so a stop, restart or backup can't start "
        "until the save has been written."
    ),
}


class Player(TypedDict):
    """A player online: their number in the list, name and Steam or Epic ID."""

    n: int
    name: str
    id: str


class Online(TypedDict):
    """Who is online, CHECKED at that time. RAW: the server's reply; MESSAGE: why there is no list."""

    online: bool
    players: list[Player]
    raw: NotRequired[str]
    message: NotRequired[str]
    checked: NotRequired[float]


def parse_players(text: str) -> list[Player]:
    """ListPlayers reply -> [{"n": 0, "name": ..., "id": ...}]. Lines look like '0. Some Name, 76561198000000000'."""
    out: list[Player] = []
    for line in text.splitlines():
        m = re.match(r"\s*(\d+)\.\s+(.*),\s*([0-9A-Za-z]{5,40})\s*$", line)
        if m:
            out.append({"n": int(m.group(1)), "name": m.group(2).strip(), "id": m.group(3)})
    return out


class Players:
    """Who is online and admin commands, over RCON: one connection per server at a time, answers cached briefly.

    The cache is shared by every open browser tab. on_look(sid, players or None, time) hears every fresh look
    (None when the server doesn't answer), for the player history.
    """

    def __init__(
        self,
        jobs: Jobs,
        rcon: Rcon | None = None,
        on_look: Callable[[str, list[Player] | None, float], object] | None = None,
    ) -> None:
        self.jobs = jobs
        self.on_look = on_look
        self.rcon: Rcon = rcon or rconlib.RconConnector()
        self._locks: dict[str, threading.Lock] = {}  # server id -> lock: one RCON connection per server at a time
        self._locks_guard = threading.Lock()
        self._cache: dict[str, tuple[float, Online]] = {}  # server id -> (time, result)

    def lock(self, sid: str) -> threading.Lock:
        """The lock that keeps a server to one RCON connection at a time."""
        with self._locks_guard:
            return self._locks.setdefault(sid, threading.Lock())

    def run(self, sid: str, folder: StrPath, command: str, timeout: float = 15) -> str:
        """Run one RCON command; returns the reply text. Raises RuntimeError with a readable message."""
        try:
            port, pw, _ = self.rcon.server_info(folder)
        except SystemExit as e:  # ADMIN_PASSWORD missing
            raise RuntimeError(str(e)) from e
        except OSError as e:
            raise RuntimeError(f"Can't read server.env / compose.yaml: {e}") from e
        with self.lock(sid):
            try:
                r = self.rcon.connect(port, pw, timeout=5)
            except PermissionError as e:
                raise RuntimeError(str(e)) from e
            except OSError as e:
                raise RuntimeError(
                    f"RCON not reachable on port {port} (is the server running and fully started?): {e}"
                ) from e
            try:
                return r.cmd(command, timeout=timeout)
            except (OSError, ConnectionError) as e:
                raise RuntimeError(f"RCON error: {e}") from e
            finally:
                r.close()

    def forget(self, sid: str) -> None:
        """Drop the cached player list, so the next one is asked fresh."""
        self._cache.pop(sid, None)

    def get(self, sid: str, d: Path) -> Online:
        """Who is online (ListPlayers over RCON), cached for PLAYERS_TTL seconds."""
        hit = self._cache.get(sid)
        if hit and time.time() - hit[0] < PLAYERS_TTL:
            return hit[1]
        ctr = container_name(d)
        state = container_state(ctr) if ctr else None
        # state None means docker isn't reachable or the container doesn't exist yet; just try RCON.
        res: Online
        if state and state != "running":
            res = {"online": False, "players": [], "message": "The server is stopped."}
        else:
            try:
                reply = self.run(sid, d, "ListPlayers")
                res = {"online": True, "players": parse_players(reply), "raw": reply}
            except RuntimeError as e:
                job = self.jobs.info(sid)
                starting = job and job["running"] and job["action"] in ("start", "restart")
                res = {
                    "online": False,
                    "players": [],
                    "message": "The server is starting. Players show up once it accepts RCON." if starting else str(e),
                }
        res["checked"] = time.time()
        self._cache[sid] = (time.time(), res)
        if self.on_look:
            self.on_look(sid, res["players"] if res["online"] else None, res["checked"])
        return res
