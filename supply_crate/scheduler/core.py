"""The Scheduler: one background thread that looks at every server every few seconds, using its parts.

The parts (each in its own module here): ScheduleStore (settings and state), Alerter (events and Discord alerts),
RestartLauncher and DailyRestarts (scheduled restarts), UpdateChecker (update checks), CrashGuard (crashes and
crash loops), JobFollower (how the scheduler's jobs ended), PresetCalendar (preset switches on a plan),
TimedMessages (in-game messages), UndoCleanup (the undo-point clean-up), PlayerPoll (who is online, for the player
history), PlayerAlerts (joins and leaves) and DiskWatch (low disk space). The Scheduler builds them, calls them in a
fixed order on each tick, and is what the manager and its page talk to.
"""

import json
import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from .. import discordapi, discordbot, resources, workshop
from ..dockercli import DockerCli
from ..interfaces import Clock, DiscordApi, Docker, Steam, SystemClock
from ..resources import Space
from ..schedules import (
    Alerts,
    SchedulerState,
    ServerSchedule,
    ServerState,
    cleanup_settings,
    fmt_time,
    message_settings,
    next_daily,
    plan_window,
    preset_plans,
    update_on_start,
)
from ..settings import load_settings
from ..web.players import Player
from .alerts import Alerter
from .cleanup import UndoCleanup
from .crashguard import CrashGuard
from .diskwatch import DiskWatch
from .jobs import JobFollower
from .messages import TimedMessages
from .playeralerts import PlayerAlerts
from .playerpoll import PlayerPoll
from .presetcalendar import PresetCalendar
from .protocol import SchedulerHost, job_running
from .restarts import DailyRestarts, RestartLauncher
from .store import ScheduleStore
from .updates import UpdateChecker

logger = logging.getLogger(__name__)


def preset_switches(s: ServerSchedule, ss: ServerState, now: float) -> list[dict[str, Any]]:
    """The server's coming preset switches, soonest first: the switch back in effect, then each plan's next."""
    out: list[dict[str, Any]] = []
    on = ss.get("presetOn")
    if on:
        out.append({"at": on["end"], "atText": fmt_time(on["end"], now), "to": "", "from": on["preset"]})
    for p in preset_plans(s):
        start, end = plan_window(p, now)
        if end <= now or (on and on["plan"] == p["id"]):
            continue
        if start > now:
            out.append({"at": start, "atText": fmt_time(start, now), "to": p["preset"], "from": ""})
        out.append({"at": end, "atText": fmt_time(end, now), "to": "", "from": p["preset"]})
    return sorted(out, key=lambda x: x["at"])


class Scheduler:
    """Runs the schedules, update checks and crash guard for every server.

    Args:
        host: the manager's side (see SchedulerHost).
        log: where to write log lines (this module's logger if None).
        docker, discord, steam, clock: the outside world (see interfaces); the real ones unless given.
        disk: free and total bytes of the servers' drive (the settings' servers folder unless given).
    """

    def __init__(
        self,
        host: SchedulerHost,
        log: Callable[[str], object] | None = None,
        *,
        docker: Docker | None = None,
        discord: DiscordApi | None = None,
        steam: Steam | None = None,
        clock: Clock | None = None,
        disk: Callable[[], Space | None] | None = None,
    ) -> None:
        self.host = host
        self.clock: Clock = clock or SystemClock()
        log = log or logger.info
        self.docker: Docker = docker or DockerCli()
        self.tick_seconds = load_settings().schedule_tick
        # server id -> container start time (epoch) last seen; the manager's crash signs use it too
        self.bases: dict[str, float | None] = {}
        self.store = ScheduleStore(self.clock, log)
        self.alerts = Alerter(self.store, host, discord or discordapi.DiscordRest(), self.clock, log)
        self.launcher = RestartLauncher(self.store, self.alerts, host)
        self.daily = DailyRestarts(self.alerts, self.launcher)
        self.guard = CrashGuard(self.store, self.alerts, host, self.clock)
        self.jobs = JobFollower(self.alerts, host, self.guard)
        self.updates = UpdateChecker(
            self.store,
            self.alerts,
            host,
            self.launcher,
            docker=self.docker,
            steam=steam or workshop.SteamWorkshop(),
            clock=self.clock,
            bases=self.bases,
        )
        self.calendar = PresetCalendar(self.store, self.alerts, host, self.launcher)
        self.messages = TimedMessages(self.store, host)
        self.cleanup = UndoCleanup(host)
        self.player_poll = PlayerPoll(host)
        self.player_alerts = PlayerAlerts(self.alerts)
        self.disk = DiskWatch(
            self.store, self.alerts, disk or (lambda: resources.disk_space(load_settings().servers_root))
        )
        self.stop_flag = threading.Event()
        self.thread: threading.Thread | None = None

    # ---------- what the page and the manager use (see interfaces.ScheduleControl)
    @property
    def st(self) -> SchedulerState:
        """Every server's state and the recent events."""
        return self.store.st

    @property
    def checking(self) -> set[str]:
        """The servers whose update check is running."""
        return self.updates.checking

    @property
    def loop_since(self) -> dict[str, float]:
        """Server id -> when it was first seen in a crash loop (not yet acted on)."""
        return self.guard.loop_since

    def settings(self, sid: str) -> ServerSchedule:
        """One server's schedule settings (defaults if none are saved)."""
        return self.store.settings(sid)

    def set_settings(self, sid: str, data: object) -> ServerSchedule:
        """Check and save one server's settings from the page; returns them. Raises ValueError."""
        return self.store.set_settings(sid, data)

    def set_alerts(self, data: object) -> Alerts:
        """Check and save the alert settings; returns them. Raises ValueError."""
        return self.store.set_alerts(data)

    def sst(self, sid: str) -> ServerState:
        """One server's mutable state dict (created empty on first use)."""
        return self.store.sst(sid)

    def alert(
        self, sid: str, kind: str, emoji: str, text: str, discord_extra: str = "", log: list[str] | None = None
    ) -> None:
        """Record an event and post it in Discord if alerts of this kind are on (see Alerter.alert)."""
        self.alerts.alert(sid, kind, emoji, text, discord_extra, log)

    def action_done(self, sid: str, action: str, exit_code: int, by: str = "") -> None:
        """A manual start, stop, force stop or restart finished: alert with who asked and whether it worked."""
        self.alerts.action_done(sid, action, exit_code, by)

    def players_seen(self, sid: str, players: list[Player] | None, _when: float = 0) -> None:
        """A look at who is online on a server (the manager's player list calls this): join and leave alerts."""
        self.player_alerts.seen(sid, players)

    def test_alert(self) -> None:
        """Post a test message in the alert channel. Raises ValueError or discordapi.DiscordError."""
        self.alerts.test_alert()

    def trigger(self, sid: str, reason: str, chat: str, now: float) -> None:
        """Restart now, or wait for players to leave when the server's setting says so."""
        self.launcher.trigger(sid, reason, chat, now)

    def check_now(self, sid: str, auto: bool = False) -> bool:
        """Look for game and mod updates in the background; False if a check already runs."""
        return self.updates.check_now(sid, auto)

    def cancel(self, sid: str) -> str | None:
        """Drop a restart that waits for players, or stop a countdown that is still running."""
        return self.launcher.cancel(sid)

    # ---------- the loop
    def start(self) -> None:
        """Start the background thread."""
        self.thread = threading.Thread(target=self.run, daemon=True, name="schedules")
        self.thread.start()

    def run(self) -> None:
        """Thread body: tick every few seconds (the settings' schedule_tick) until stop_flag is set."""
        while not self.stop_flag.is_set():
            try:
                self.tick()
            except Exception:  # never let one bad tick stop the schedules
                logger.exception("schedule tick failed")
            self.stop_flag.wait(self.tick_seconds)

    def tick(self, now: float | None = None) -> None:
        """Look at every server once."""
        now = now or self.clock.time()
        states = self.host.states()
        for sid in self.host.servers():
            try:
                self.tick_server(sid, states.get(sid), now)
            except Exception:  # one server's problem must not stop the others' checks
                logger.exception("%s: schedule check failed", sid)
        self.disk.check(now)
        self.store.save_state()

    def tick_server(self, sid: str, state: str | None, now: float) -> None:
        """One server: jobs, crash guard, waits, preset calendar, daily restart, updates, messages, clean-up, players.

        Timed messages pause while a job runs (a restart's countdown sends its own warnings).
        """
        d, ctr = self.host.folder(sid), self.host.container(sid)
        s, ss = self.store.settings(sid), self.store.sst(sid)
        base, restarts = self.docker.container_started(ctr) if ctr and state in ("running", "restarting") else (None, 0)
        self.bases[sid] = base
        job = self.host.job(sid)
        busy = bool(job and job["running"])
        self.jobs.watch_jobs(sid, ss, job, state, now)
        self.guard.crash_check(sid, d, s, ss, state, base, restarts, busy, now)
        busy = job_running(self.host, sid)
        self.launcher.follow_pending(sid, ss, state, busy, now)
        busy = job_running(self.host, sid)
        self.calendar.check(sid, preset_plans(s), ss, state, busy, now)  # before the daily restart, which applies it
        busy = job_running(self.host, sid)
        self.daily.check(sid, s["restart"], ss, state, busy, now)
        if self.updates.due(sid, s["updates"], ss, state, base, now):
            self.updates.check_now(sid, auto=True)
        self.messages.check(sid, message_settings(s), ss, state, busy, now)
        self.cleanup.check(sid, cleanup_settings(s), busy)
        self.player_poll.check(sid, state, now)
        if state != "running":
            self.player_alerts.stopped(sid)

    def overview(self) -> dict[str, Any]:
        """Everything the Schedules page shows: per-server settings and state, alerts, recent events."""
        now = self.clock.time()
        token, ch = self.alerts.alert_target()
        dcfg = discordbot.load_config()
        out: dict[str, Any] = {
            "now": now,
            "tz": time.strftime("%Z"),
            "nowText": time.strftime("%H:%M"),
            "alerts": dict(self.store.cfg["alerts"]),
            "discord": {"hasToken": bool(token), "commandChannel": dcfg.get("channelId") or "", "alertChannel": ch},
            "servers": [],
            "events": [],
        }
        states = self.host.states()
        for sid in self.host.servers():
            s = self.store.settings(sid)
            with self.store.lock:
                ss = json.loads(json.dumps(self.store.sst(sid)))
            job = self.host.job(sid)
            nxt = next_daily(s["restart"], now, ss.get("lastDaily"))
            for k, f in (("pending", "since"), ("crashStop", "at"), ("awaitUp", "since")):
                if ss.get(k):
                    ss[k][f + "Text"] = fmt_time(ss[k][f], now)
            if ss.get("lastCheckResult"):
                ss["lastCheckResult"]["atText"] = fmt_time(ss["lastCheckResult"]["at"], now)
            out["servers"].append(
                {
                    "id": sid,
                    "name": self.host.name(sid),
                    "state": states.get(sid),
                    "settings": {
                        **s,
                        "messages": message_settings(s),
                        "cleanup": cleanup_settings(s),
                        "presetPlans": preset_plans(s),
                    },
                    "presetSwitches": preset_switches(s, ss, now),
                    "next": nxt,
                    "nextText": fmt_time(nxt, now),
                    "lastCheck": ss.get("lastCheck"),
                    "check": ss.get("lastCheckResult"),
                    "checking": sid in self.updates.checking,
                    "pending": ss.get("pending"),
                    "active": ss.get("active"),
                    "awaitUp": ss.get("awaitUp"),
                    "crashStop": ss.get("crashStop"),
                    "job": job if job and (job.get("scheduled") or job.get("guard")) else None,
                    "updateOnStart": update_on_start(self.host.folder(sid)),
                }
            )
        with self.store.lock:
            out["events"] = [dict(e, when=fmt_time(e["t"], now)) for e in reversed(self.store.st["events"][-150:])]
        return out
