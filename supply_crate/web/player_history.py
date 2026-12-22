"""Player history per server: joins and leaves, each player's last visit and playtime, hourly peaks.

Everything comes from the player polling (each look at who is online).

Kept in player-history.json in the manager's settings folder, with fixed limits so it never grows without end:
the newest MAX_PLAYERS players and MAX_EVENTS joins and leaves per server, and PEAK_DAYS days of hourly peaks.
Playtime counts only time between two looks that are at most MAX_GAP seconds apart, so time while the manager
was off isn't counted.
"""

import logging
import threading
from pathlib import Path
from typing import Any, TypedDict

from ..jsonfiles import read_json, write_json
from ..settings import load_settings
from .players import Player

logger = logging.getLogger(__name__)
MAX_PLAYERS = 1000  # players kept per server (the ones seen longest ago are dropped)
MAX_EVENTS = 200  # joins and leaves kept per server
PEAK_DAYS = 30  # days of hourly peaks kept
MAX_GAP = 600  # seconds: a longer gap between two looks isn't playtime (the manager was off, or RCON was down)
HOUR = 3600
SAVE_EVERY = 60  # seconds: playtime alone is saved at most this often (joins, leaves and new peaks at once)


class OnlineNow(TypedDict):
    """A player online at the last look: name, when they joined, when they were last seen."""

    name: str
    since: float
    seen: float


class KnownPlayer(TypedDict):
    """A player seen on the server: name, first and last seen, playtime in seconds."""

    name: str
    first: float
    last: float
    playtime: float


class ServerHistory(TypedDict):
    """One server's history: who is online, every player seen, recent joins and leaves, hourly peaks."""

    online: dict[str, OnlineNow]
    players: dict[str, KnownPlayer]
    events: list[list[Any]]  # [time, "join" | "leave", player id, name]
    peaks: list[list[int]]  # [hour start, most players online in that hour]


def history_path() -> Path:
    """Where the player history is kept."""
    return load_settings().config_dir / "player-history.json"


def _fresh() -> ServerHistory:
    """An empty history."""
    return {"online": {}, "players": {}, "events": [], "peaks": []}


def _clean(data: object) -> ServerHistory:
    """A server's history from the file; anything unreadable starts empty."""
    h = _fresh()
    if not isinstance(data, dict):
        return h
    for key, kind in (("online", dict), ("players", dict), ("events", list), ("peaks", list)):
        if isinstance(data.get(key), kind):
            h[key] = data[key]  # type: ignore[literal-required]  # key is one of the four above
    return h


def _since(h: ServerHistory, pid: str) -> float | None:
    """When player PID joined, if they are online now."""
    o = h["online"].get(pid)
    return o["since"] if o else None


class PlayerHistory:
    """Records each look at who is online (see Players.get) and answers the page.

    Args:
        path: the history file (player-history.json in the settings folder unless given).
    """

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self.lock = threading.Lock()
        self._servers: dict[str, ServerHistory] | None = None
        self._saved_at = float("-inf")

    def _all(self) -> dict[str, ServerHistory]:
        """Every server's history (read from the file the first time)."""
        if self._servers is None:
            raw = read_json(self.path or history_path()).get("servers")
            self._servers = {str(k): _clean(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
        return self._servers

    def record(self, sid: str, players: list[Player] | None, now: float) -> None:
        """Note who is online on the server now (None: it doesn't answer, so nobody is), then save."""
        with self.lock:
            h = self._all().setdefault(sid, _fresh())
            before = (len(h["events"]), list(h["peaks"][-1:]))
            current = {p["id"]: p["name"] for p in players or []}
            self._leaves(h, current, now)
            self._joins_and_playtime(h, current, now)
            if players is not None:
                self._peak(h, len(current), now)
            changed = before != (len(h["events"]), list(h["peaks"][-1:]))
            self._trim(h, now)
            if changed or now - self._saved_at >= SAVE_EVERY:
                self._save(now)

    def _save(self, now: float) -> None:
        """Write the history file (a failure is logged: the player list still works)."""
        try:
            write_json(self.path or history_path(), {"servers": self._servers})
            self._saved_at = now
        except OSError as e:
            logger.warning("couldn't save the player history: %s", e)

    def _leaves(self, h: ServerHistory, current: dict[str, str], now: float) -> None:
        """Players online before who aren't now, or whose last look was too long ago, left when last seen."""
        for pid, o in list(h["online"].items()):
            if pid not in current or now - o["seen"] > MAX_GAP:
                h["events"].append([o["seen"], "leave", pid, o["name"]])
                del h["online"][pid]

    def _joins_and_playtime(self, h: ServerHistory, current: dict[str, str], now: float) -> None:
        """New players join; everyone still online gets the time since the last look."""
        for pid, name in current.items():
            known = h["players"].setdefault(pid, {"name": name, "first": now, "last": now, "playtime": 0})
            o = h["online"].get(pid)
            if o:
                known["playtime"] += now - o["seen"]
                o["seen"] = now
            else:
                h["online"][pid] = {"name": name, "since": now, "seen": now}
                h["events"].append([now, "join", pid, name])
            known["name"], known["last"] = name, now

    def _peak(self, h: ServerHistory, count: int, now: float) -> None:
        """Raise this hour's peak to COUNT."""
        hour = int(now // HOUR * HOUR)
        if h["peaks"] and h["peaks"][-1][0] == hour:
            h["peaks"][-1][1] = max(h["peaks"][-1][1], count)
        else:
            h["peaks"].append([hour, count])

    def _trim(self, h: ServerHistory, now: float) -> None:
        """Keep the history within its limits."""
        del h["events"][:-MAX_EVENTS]
        h["peaks"] = [p for p in h["peaks"] if p[0] >= now - PEAK_DAYS * 86400]
        if len(h["players"]) > MAX_PLAYERS:
            newest = sorted(h["players"].items(), key=lambda kv: kv[1]["last"], reverse=True)[:MAX_PLAYERS]
            h["players"] = dict(newest)

    def server_view(self, sid: str) -> dict[str, Any]:
        """The page's view of a server: its players (newest first), recent joins and leaves (newest first), peaks."""
        with self.lock:
            h = self._all().get(sid) or _fresh()
            players = [
                {"id": pid, "online": pid in h["online"], "since": _since(h, pid), **p}
                for pid, p in sorted(h["players"].items(), key=lambda kv: kv[1]["last"], reverse=True)
            ]
            events = [{"t": e[0], "kind": e[1], "id": e[2], "name": e[3]} for e in reversed(h["events"][-50:])]
            return {"players": players, "events": events, "peaks": [list(p) for p in h["peaks"]]}

    def names(self, sid: str) -> dict[str, str]:
        """{player id: name} of every player seen on the server."""
        with self.lock:
            h = self._all().get(sid) or _fresh()
            return {pid: p["name"] for pid, p in h["players"].items()}
