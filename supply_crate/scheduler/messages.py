"""Timed in-game messages: one of a server's messages sent to the game chat every so many minutes, in turn."""

from ..schedules import MessageSettings, ServerState
from .protocol import SchedulerHost
from .store import ScheduleStore


class TimedMessages:
    """Sends each server's timed messages while it runs and RCON answers.

    The interval starts when the server is first seen running, so the first message comes one interval after a
    start, never at once. A message that RCON doesn't take is tried again on the next tick.
    """

    def __init__(self, store: ScheduleStore, host: SchedulerHost) -> None:
        self.store = store
        self.host = host

    def check(self, sid: str, m: MessageSettings, ss: ServerState, state: str | None, busy: bool, now: float) -> None:
        """Send the server's next message if it is due (not while a job runs: it waits until the job ends)."""
        if not (m["on"] and m["lines"]) or state != "running":
            with self.store.lock:
                ss.pop("lastMessage", None)
            return
        last = ss.get("lastMessage")
        if busy:
            return
        if last is None:
            with self.store.lock:
                ss["lastMessage"] = now
            return
        if now - last < m["every"] * 60:
            return
        i = ss.get("messageIndex", 0) % len(m["lines"])
        line = m["lines"][i]
        try:
            self.host.rcon(sid, f"ServerChat {line}")
        except RuntimeError:
            return  # not answering (starting, saving ...): next tick
        with self.store.lock:
            ss["lastMessage"] = now
            ss["messageIndex"] = (i + 1) % len(m["lines"])
        self.host.admin_log(sid, f"timed message: {line}")
