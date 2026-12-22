"""Join and leave alerts: who joined or left a server since the last look at its players, posted in Discord."""

import threading

from ..web.players import Player
from .alerts import Alerter

NAMES_SHOWN = 10  # names in one alert


def names_text(names: list[str]) -> str:
    """'Alice', 'Alice and Bob', 'Alice, Bob and Carol', with 'and N more' past NAMES_SHOWN."""
    shown = names[:NAMES_SHOWN]
    if len(names) > NAMES_SHOWN:
        return ", ".join(shown) + f" and {len(names) - NAMES_SHOWN} more"
    return shown[0] if len(shown) == 1 else ", ".join(shown[:-1]) + " and " + shown[-1]


class PlayerAlerts:
    """Compares each look at a server's players with the last one, and posts who joined or left.

    Only a Discord post (when its switch is on): the joins and leaves are already in the player history, so they
    don't fill the Schedules page's recent activity. The first look after the manager starts only notes who is on;
    a look where the server didn't answer changes nothing (RCON can be slow while saving), and a stopped server
    starts again from nobody, without an alert for the players it had.
    """

    def __init__(self, alerts: Alerter) -> None:
        self.alerts = alerts
        self.lock = threading.Lock()
        self.online: dict[str, dict[str, str]] = {}  # server id -> {player id: name} at the last look

    def seen(self, sid: str, players: list[Player] | None) -> None:
        """A look at server SID's players (None: it didn't answer)."""
        if players is None:
            return
        now = {p["id"]: p["name"] for p in players}
        with self.lock:
            before = self.online.get(sid)
            self.online[sid] = now
        if before is None:
            return
        joined = [n for pid, n in now.items() if pid not in before]
        left = [n for pid, n in before.items() if pid not in now]
        parts = []
        if joined:
            parts.append(f"{names_text(joined)} joined.")
        if left:
            parts.append(f"{names_text(left)} left.")
        if parts:
            self.alerts.post("players", sid, "👋", "{name}: " + " ".join(parts))

    def stopped(self, sid: str) -> None:
        """The server isn't running: the next look starts from nobody online."""
        with self.lock:
            if self.online.get(sid):
                self.online[sid] = {}
