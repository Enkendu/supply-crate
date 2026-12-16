"""Scheduled restarts: starting one (now, or once the players have left) and the daily restart."""

import time

from .. import module_command
from ..schedules import DAILY_GRACE, WAIT_MAX, RestartSettings, ServerState
from .alerts import Alerter
from .protocol import SchedulerHost
from .store import ScheduleStore


class RestartLauncher:
    """Starts a scheduled restart as a manager job, or keeps it waiting until the players have left.

    Args:
        store: the servers' settings and state.
        alerts: where each step is reported.
        host: the manager: players online, jobs.
    """

    def __init__(self, store: ScheduleStore, alerts: Alerter, host: SchedulerHost) -> None:
        self.store = store
        self.alerts = alerts
        self.host = host

    def trigger(self, sid: str, reason: str, chat: str, now: float) -> None:
        """Restart now, or wait for players to leave when the server's setting says so."""
        s, ss = self.store.settings(sid), self.store.sst(sid)
        online, n = self.host.players(sid)
        if s["players"] == "wait" and online and n > 0:
            ss["pending"] = {"reason": reason, "chat": chat, "since": now, "players": n}
            self.alerts.alert(
                sid,
                "restart",
                "⏳",
                f"{{name}}: {reason} is waiting for {n} player{'s' if n != 1 else ''} "
                f"to leave (at most {WAIT_MAX // 3600} hours, then it restarts with the countdown).",
            )
            return
        self.launch_restart(sid, reason, chat, now, players=n if online else None)

    def launch_restart(
        self, sid: str, reason: str, chat: str, now: float, note: str = "", players: int | str | None = "ask"
    ) -> None:
        """players: how many are online (None = the server doesn't answer RCON), or "ask"."""
        s, ss = self.store.settings(sid), self.store.sst(sid)
        if players == "ask":
            online, n = self.host.players(sid)
            players = n if online else None
        warn = s["warn"]
        cmd = [
            *module_command("schedules"),
            "restart",
            ".",
            "--warn",
            str(warn),
            "--reason",
            chat,
        ]
        try:
            job = self.host.launch(
                sid, "restart", cmd, f"scheduled: {reason}" + (f" ({note})" if note else ""), {"scheduled": reason}
            )
        except RuntimeError as e:
            self.alerts.alert(sid, "restart", "🔴", f"Couldn't restart {{name}} ({reason}): {e}")
            return
        ss["active"] = {"started": job["started"], "reason": reason, "at": now}
        if warn and players:
            how = f"{warn}-minute countdown in game ({players} player{'s' if players != 1 else ''} online)"
        elif players == 0 or not warn:
            how = "nobody is online, so right away" if players == 0 else "right away (no countdown set)"
        else:
            how = "the server isn't answering RCON, so no countdown"
        self.alerts.alert(sid, "restart", "🔄", f"Restarting {{name}} ({reason}): {how}.")

    def follow_pending(self, sid: str, ss: ServerState, state: str | None, busy: bool, now: float) -> None:
        """A restart waiting for players to leave: drop it when the server stopped, run it when it's empty or late."""
        if state != "running" and ss.get("pending"):  # someone stopped the server by hand: drop what was waiting
            p = ss.pop("pending")
            self.alerts.alert(
                sid, "restart", "⏹️", f"{{name}} was stopped, so the waiting restart ({p['reason']}) is dropped."
            )
        p = ss.get("pending")
        if not p or state != "running" or busy:
            return
        online, n = self.host.players(sid)
        if online and n == 0:
            ss.pop("pending")
            self.launch_restart(sid, p["reason"], p.get("chat", ""), now, note="everyone left", players=0)
        elif now - p["since"] > WAIT_MAX:
            ss.pop("pending")
            self.launch_restart(sid, p["reason"], p.get("chat", ""), now, note=f"waited {WAIT_MAX // 3600} hours")

    def cancel(self, sid: str) -> str | None:
        """Drop a restart that waits for players, or stop a countdown that is still running."""
        with self.store.lock:
            ss = self.store.sst(sid)
            if ss.pop("pending", None):
                self.store.save_state()
                self.alerts.alert(sid, "restart", "✋", "The waiting restart of {name} was cancelled.")
                return "cancelled"
        job = self.host.job(sid)
        if job and job.get("running") and job.get("scheduled") and self.host.cancel(sid):
            return "cancelling"
        return None


class DailyRestarts:
    """The daily restart at its time, on its days (see RestartSettings)."""

    def __init__(self, alerts: Alerter, launcher: RestartLauncher) -> None:
        self.alerts = alerts
        self.launcher = launcher

    def check(self, sid: str, r: RestartSettings, ss: ServerState, state: str | None, busy: bool, now: float) -> None:
        """The daily restart R: once a day, within DAILY_GRACE of its time on one of its days."""
        if not r["on"]:
            return
        lt = time.localtime(now)
        today = time.strftime("%Y-%m-%d", lt)
        h, m = map(int, r["time"].split(":"))
        slot = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, h, m, 0, 0, 0, -1))
        if lt.tm_wday not in r["days"] or not slot <= now < slot + DAILY_GRACE or ss.get("lastDaily") == today:
            return
        if state != "running":
            ss["lastDaily"] = today
            self.alerts.alert(sid, "info", "", "Daily restart skipped: {name} isn't running.")
        elif ss.get("pending"):
            ss["lastDaily"] = today  # a restart is already waiting for players to leave
        elif not busy and not ss.get("active"):
            ss["lastDaily"] = today
            self.launcher.trigger(sid, "daily restart", "(daily restart)", now)
