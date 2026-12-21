"""The scheduler's saved settings (schedules.json) and state (schedules-state.json), behind one lock."""

import datetime
import threading
from collections.abc import Callable

from ..interfaces import Clock
from ..jsonfiles import read_json, write_json
from ..schedules import (
    Alerts,
    SchedulerState,
    ServerSchedule,
    ServerState,
    config_path,
    defaults,
    load,
    next_daily,
    normalize,
    normalize_alerts,
    state_path,
)


class ScheduleStore:
    """Every server's schedule settings, the alert settings, every server's state and the recent events.

    Args:
        clock: for the time a daily restart is switched on.
        log: where a failed save of the state is reported.

    LOCK guards all of it (re-entrant: the scheduler's parts take it around several steps).
    """

    def __init__(self, clock: Clock, log: Callable[[str], object]) -> None:
        self.clock = clock
        self._log = log
        self.lock = threading.RLock()
        self.cfg = load()
        st = read_json(state_path())
        servers, events = st.get("servers"), st.get("events")
        self.st: SchedulerState = {
            "servers": servers if isinstance(servers, dict) else {},
            "events": events if isinstance(events, list) else [],
        }

    def settings(self, sid: str) -> ServerSchedule:
        """One server's schedule settings (defaults if none are saved)."""
        return self.cfg["servers"].get(sid) or defaults()

    def set_settings(self, sid: str, data: object) -> ServerSchedule:
        """Check and save one server's settings from the page; returns them. Raises ValueError."""
        with self.lock:
            s = normalize(data, self.settings(sid))
            self.cfg["servers"][sid] = s
            write_json(config_path(), self.cfg)
            ss = self.sst(sid)
            if not s["restart"]["on"]:
                ss.pop("lastDaily", None)
            elif ss.get("lastDaily") is None:
                # Switched on (or time changed) after today's slot: don't fire for a slot that's already past.
                now = self.clock.time()
                if next_daily(s["restart"], now) == now:
                    ss["lastDaily"] = str(datetime.date.fromtimestamp(now))
            self.save_state()
            return s

    def set_alerts(self, data: object) -> Alerts:
        """Check and save the alert settings; returns them. Raises ValueError."""
        with self.lock:
            self.cfg["alerts"] = normalize_alerts(data, self.cfg["alerts"])
            write_json(config_path(), self.cfg)
            return self.cfg["alerts"]

    def sst(self, sid: str) -> ServerState:
        """One server's mutable state dict (created empty on first use)."""
        return self.st["servers"].setdefault(sid, {})

    def save_state(self) -> None:
        """Write the state file (keeping the last 150 events); errors are logged, not raised."""
        with self.lock:
            self.st["events"] = self.st["events"][-150:]
            try:
                write_json(state_path(), self.st)
            except OSError as e:
                self._log(f"Couldn't save the schedule state: {e}")
