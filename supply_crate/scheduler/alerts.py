"""Alerts: each one is an event on the Schedules page, and a Discord post when alerts of its kind are on."""

import threading
from collections.abc import Callable

from .. import discordapi, discordbot
from ..interfaces import Clock, DiscordApi
from ..schedules import ACTION_ALERTS, Event, discord_log_block
from .protocol import SchedulerHost
from .store import ScheduleStore

ALERT_SWITCHES = {  # alert kind -> its switch in the alert settings (an "info" event is never posted)
    "crash": "crashes",
    "restart": "restarts",
    "update": "updates",
    "start": "starts",
    "stop": "stops",
    "manual": "manualRestarts",
    "disk": "lowDisk",
    "preset": "presets",
    "players": "players",
}


class Alerter:
    """Records events and posts alerts in the alert channel.

    Args:
        store: where the events and the alert settings are kept.
        host: the servers' names, and their admin logs (every alert is noted there).
        discord: the Discord the alerts are posted to.
        clock: the events' times.
        log: where each event is also written.
    """

    def __init__(
        self,
        store: ScheduleStore,
        host: SchedulerHost,
        discord: DiscordApi,
        clock: Clock,
        log: Callable[[str], object],
    ) -> None:
        self.store = store
        self.host = host
        self.discord = discord
        self.clock = clock
        self._log = log

    def alert_target(self) -> tuple[str, str]:
        """(bot token, alert channel ID): the alert channel, else the bot's command channel."""
        cfg = discordbot.load_config()
        return cfg["token"], self.store.cfg["alerts"].get("channelId") or cfg.get("channelId") or ""

    def alert(
        self, sid: str, kind: str, emoji: str, text: str, discord_extra: str = "", log: list[str] | None = None
    ) -> None:
        """Record an event (shown on the page) and post it in Discord if alerts of this kind are on.

        kind: one of ALERT_SWITCHES, or info (shown on the page only).
        text uses {name} for the server's name.
        log: the last lines of the server log (a crash), shown with the event and in Discord.
        """
        name = self.host.name(sid) if sid else ""
        plain = text.replace("{name}", name)
        event: Event = {"t": self.clock.time(), "sid": sid, "name": name, "kind": kind, "text": plain}
        if log:
            event["log"] = log
            discord_extra += discord_log_block(log)
        with self.store.lock:
            self.store.st["events"].append(event)
        self.store.save_state()
        self._log(f"{sid}: {plain}")
        if sid:
            self.host.admin_log(sid, plain)
        self.post(kind, sid, emoji, text, discord_extra)

    def post(self, kind: str, sid: str, emoji: str, text: str, discord_extra: str = "") -> None:
        """Post an alert of KIND in Discord when alerts of that kind are on (no event: see alert)."""
        want = ALERT_SWITCHES.get(kind)
        if not want or not self.store.cfg["alerts"].get(want):
            return
        token, ch = self.alert_target()
        if not token or not ch:
            return
        name = self.host.name(sid) if sid else ""
        msg = f"{emoji} " + text.replace("{name}", f"**{name}**") + discord_extra
        threading.Thread(target=self._post, args=(token, ch, msg), daemon=True).start()

    def action_done(self, sid: str, action: str, exit_code: int, by: str = "") -> None:
        """A manual start, stop, force stop or restart finished: alert with who asked and whether it worked.

        BY: a Discord name, or "" for the manager page.
        """
        if action not in ACTION_ALERTS:
            return
        kind, emoji, ok, failed = ACTION_ALERTS[action]
        who = f" by {by} in Discord" if by else " from the manager"
        if exit_code == 0:
            self.alert(sid, kind, emoji, ok.replace("{by}", who))
        else:
            self.alert(
                sid, kind, "🔴", failed.replace("{by}", who) + f" (exit code {exit_code}). Check it in the manager."
            )

    def _post(self, token: str, ch: str, msg: str) -> None:
        """Thread body: post one alert in Discord; a failure becomes an event on the page."""
        try:
            self.discord.request(
                token, "POST", f"/channels/{ch}/messages", {"content": msg[:2000], "allowed_mentions": {"parse": []}}
            )
        except discordapi.DiscordError as e:
            with self.store.lock:
                self.store.st["events"].append(
                    {
                        "t": self.clock.time(),
                        "sid": "",
                        "name": "",
                        "kind": "info",
                        "text": f"Couldn't post an alert in Discord: {e}",
                    }
                )
            self.store.save_state()

    def test_alert(self) -> None:
        """Post a test message in the alert channel. Raises ValueError or discordapi.DiscordError."""
        token, ch = self.alert_target()
        if not token:
            raise ValueError("Set up the Discord bot first (Discord bot page): alerts are posted by the bot.")
        if not ch:
            raise ValueError("Give the channel ID for alerts first.")
        self.discord.request(
            token,
            "POST",
            f"/channels/{ch}/messages",
            {
                "content": "🔔 Test alert from Supply Crate. Crash and restart alerts will show up here.",
                "allowed_mentions": {"parse": []},
            },
            tries=2,
        )
