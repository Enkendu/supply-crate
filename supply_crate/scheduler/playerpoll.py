"""The player polling: looks at who is online on every running server once a minute, for the player history.

Each look goes through the manager's player list (SchedulerHost.players), which records it in the history. A server
that stopped gets one more look, so its players are noted as having left.
"""

from .protocol import SchedulerHost

POLL_SECONDS = 60


class PlayerPoll:
    """Asks who is online on each running server once a minute (and once more after it stops)."""

    def __init__(self, host: SchedulerHost) -> None:
        self.host = host
        self.last: dict[str, float] = {}
        self.was_running: dict[str, bool] = {}

    def check(self, sid: str, state: str | None, now: float) -> None:
        """Look at the server's players when a minute has passed (running), or once just after it stopped."""
        running = state == "running"
        if not running and not self.was_running.get(sid):
            return
        if running and now - self.last.get(sid, float("-inf")) < POLL_SECONDS:
            return
        self.last[sid] = now
        self.was_running[sid] = running
        self.host.players(sid)
