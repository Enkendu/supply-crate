"""The crash guard: alert on crashes, and stop a server that stays in a crash loop."""

import time

from .. import StrPath, module_command
from ..interfaces import Clock
from ..schedules import (
    CONFIRM,
    CRASH_WINDOW,
    CrashSignals,
    ServerSchedule,
    ServerState,
    crash_log,
    crash_signals,
    loop_reasons,
)
from .alerts import Alerter
from .protocol import SchedulerHost
from .store import ScheduleStore


class CrashGuard:
    """Watches each running server's crash signs (see schedules.crash_signals).

    Args:
        store: the servers' state (the crash loop already handled, the guard's stop).
        alerts: where crashes are reported.
        host: the manager: players online, jobs.
        clock: the time of the guard's stop.
    """

    def __init__(self, store: ScheduleStore, alerts: Alerter, host: SchedulerHost, clock: Clock) -> None:
        self.store = store
        self.alerts = alerts
        self.host = host
        self.clock = clock
        # sid -> rotated logs already reported (not saved: re-learned at start)
        self.seen: dict[str, set[str]] = {}
        self.loop_since: dict[str, float] = {}

    def crash_check(
        self,
        sid: str,
        d: StrPath,
        s: ServerSchedule,
        ss: ServerState,
        state: str | None,
        base: float | None,
        restarts: int,
        busy: bool,
        now: float,
    ) -> None:
        """Alert on crashes; stop a server that stays in a crash loop for CONFIRM seconds."""
        sig = crash_signals(d, state, base, now, restarts)
        if state not in ("running", "restarting"):
            self.seen.pop(sid, None)
            self.loop_since.pop(sid, None)
            return
        self._report_new_crashes(sid, d, sig, busy)
        if not self._loop_confirmed(sid, sig, busy, now):
            return
        key = str(base) if base else f"t{int(now // CRASH_WINDOW)}"
        if ss.get("loopHandled") == key:
            return
        ss["loopHandled"] = key
        why = loop_reasons(sig, state, restarts)
        log = crash_log(d, sig["ends"])
        if not s["crashGuard"]:
            self.alerts.alert(
                sid,
                "crash",
                "🔴",
                f"{{name}} looks stuck in a crash loop ({why}). The crash guard is off "
                "for this server, so it was left running.",
                log=log,
            )
            return
        force = sig["failedLoad"] or state == "restarting"
        if not force:
            online, _ = self.host.players(sid)
            force = not online  # can't save without RCON
        self.guard_stop(sid, force, why, sig.get("lastSave"), log)

    def _report_new_crashes(self, sid: str, d: StrPath, sig: CrashSignals, busy: bool) -> None:
        """Alert on new crashes (not during a crash loop or a job), with the end of the crashed run's log."""
        names = {n for n, _ in sig["ends"]}
        if sid not in self.seen:
            self.seen[sid] = names  # first look after a (manager) start: don't report old crashes
        new = names - self.seen[sid]
        self.seen[sid] |= names
        if new and not sig["loop"] and not busy:
            self.alerts.alert(
                sid,
                "crash",
                "💥",
                "{name} crashed and restarted itself"
                + (f" ({sig['crashes']} times in the last 20 minutes)." if sig["crashes"] > 1 else "."),
                log=crash_log(d, [e for e in sig["ends"] if e[0] in new]),
            )

    def _loop_confirmed(self, sid: str, sig: CrashSignals, busy: bool, now: float) -> bool:
        """True once the server has looked stuck in a crash loop for CONFIRM seconds (and no job runs)."""
        if not sig["loop"] or busy:
            self.loop_since.pop(sid, None)
            return False
        if sid not in self.loop_since:
            self.loop_since[sid] = now
            return False
        return now - self.loop_since[sid] >= CONFIRM

    def guard_stop(
        self, sid: str, force: bool, why: str, last_save: float | None = None, log: list[str] | None = None
    ) -> None:
        """Stop a crash-looping server (FORCE: without saving) as a manager job, and alert (with LOG, its end)."""
        ss = self.store.sst(sid)
        cmd = module_command("control", "stop", self.host.folder(sid), "--force" if force else "0")
        try:
            job = self.host.launch(sid, "forcestop" if force else "stop", cmd, f"crash guard: {why}", {"guard": True})
        except RuntimeError as e:
            self.alerts.alert(
                sid,
                "crash",
                "🔴",
                f"{{name}} looks stuck in a crash loop ({why}), but the crash guard couldn't stop it: {e}",
                log=log,
            )
            return
        ss["guardJob"] = {"started": job["started"], "force": force}
        ss["crashStop"] = {"at": self.clock.time(), "force": force, "why": why}
        if force:
            when = f" Last save: {time.strftime('%Y-%m-%d %H:%M', time.localtime(last_save))}." if last_save else ""
            how = f"Stopping it without saving (a save could make things worse).{when}"
        else:
            how = "Stopping it safely (saving first)."
        self.alerts.alert(
            sid,
            "crash",
            "🛑",
            f"{{name}} kept crashing ({why}). {how} Check the Server log before starting it again.",
            log=log,
        )
