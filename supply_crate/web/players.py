"""Players and admin commands over RCON: one connection per server at a time, a short cache."""

import re
import threading
import time
from pathlib import Path
from typing import Any

from .. import StrPath
from .. import rcon as rconlib
from .discovery import container_name, container_state
from .jobs import job_info

RCON_LOCKS: dict[str, threading.Lock] = {}  # server id -> lock, so one server only gets one RCON connection at a time
RCON_LOCKS_GUARD = threading.Lock()
# server id -> (time, result), shared by every open browser tab
PLAYERS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
PLAYERS_TTL = 5
PLAYER_ID = re.compile(r"[0-9A-Za-z]{5,40}")  # Steam IDs are 17 digits; Epic (crossplay) IDs are 32 hex characters
# Console commands that would shut the server down without the safe save -> use Stop/Restart instead.
MAX_COMMAND = 1000  # characters in one RCON console command
MAX_BROADCAST = 400  # characters in one in-game message
BLOCKED_COMMANDS = {"doexit", "quit", "exit"}


def rcon_lock(sid: str) -> threading.Lock:
    """The lock that keeps a server to one RCON connection at a time."""
    with RCON_LOCKS_GUARD:
        return RCON_LOCKS.setdefault(sid, threading.Lock())


def rcon_run(sid: str, folder: StrPath, command: str, timeout: float = 15) -> str:
    """Run one RCON command; returns the reply text. Raises RuntimeError with a readable message."""
    try:
        port, pw, _ = rconlib.server_info(folder)
    except SystemExit as e:  # ADMIN_PASSWORD missing
        raise RuntimeError(str(e)) from e
    except OSError as e:
        raise RuntimeError(f"Can't read server.env / compose.yaml: {e}") from e
    with rcon_lock(sid):
        try:
            r = rconlib.Rcon(port, pw, timeout=5)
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


def parse_players(text: str) -> list[dict[str, Any]]:
    """ListPlayers reply -> [{"n": 0, "name": ..., "id": ...}]. Lines look like '0. Some Name, 76561198000000000'."""
    out = []
    for line in text.splitlines():
        m = re.match(r"\s*(\d+)\.\s+(.*),\s*([0-9A-Za-z]{5,40})\s*$", line)
        if m:
            out.append({"n": int(m.group(1)), "name": m.group(2).strip(), "id": m.group(3)})
    return out


def get_players(sid: str, d: Path) -> dict[str, Any]:
    """Who is online (ListPlayers over RCON), cached for PLAYERS_TTL seconds."""
    hit = PLAYERS_CACHE.get(sid)
    if hit and time.time() - hit[0] < PLAYERS_TTL:
        return hit[1]
    ctr = container_name(d)
    state = container_state(ctr) if ctr else None
    # state None means docker isn't reachable or the container doesn't exist yet; just try RCON.
    if state and state != "running":
        res = {"online": False, "players": [], "message": "The server is stopped."}
    else:
        try:
            reply = rcon_run(sid, d, "ListPlayers")
            res = {"online": True, "players": parse_players(reply), "raw": reply}
        except RuntimeError as e:
            job = job_info(sid)
            starting = job and job["running"] and job["action"] in ("start", "restart")
            res = {
                "online": False,
                "players": [],
                "message": "The server is starting. Players show up once it accepts RCON." if starting else str(e),
            }
    res["checked"] = time.time()
    PLAYERS_CACHE[sid] = (time.time(), res)
    return res
