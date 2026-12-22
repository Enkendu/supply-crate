"""Tests for schedules.py: daily restarts, restarts for updates, waiting for players, the crash guard, alerts,
the restart job (countdown -> stop.sh 0 -> start.sh) and the /api/schedules endpoints.

No real servers, Docker, Steam or Discord: a fake host, a fake RCON server and a fake `docker` are used.
"""

import contextlib
import datetime
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from supply_crate import discordbot, module_command, presets, scheduler, schedules
from supply_crate.inifile import IniLines
from supply_crate.resources import Space
from supply_crate.scheduler.alerts import ALERT_SWITCHES
from supply_crate.scheduler.playeralerts import names_text

from . import fake_rcon
from .support import REPO, CheckCase, Sandbox, free_port, write_program

sandbox: Sandbox
TMP: str
ROOT: str  # the servers folder


def setUpModule():
    global sandbox, TMP, ROOT
    sandbox = Sandbox()
    os.environ["PYTHONPATH"] = REPO  # the module command lines below run `python3 -m supply_crate.…`
    TMP = tempfile.mkdtemp()
    os.environ["ARK_MANAGER_CONFIG"] = os.path.join(TMP, "cfg")
    os.environ["ARK_COUNTDOWN_MINUTE"] = "0.3"
    ROOT = os.path.join(TMP, "root")


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)
    sandbox.restore()


def at(h, m, day=0):
    d = datetime.datetime(2026, 12, 7 + day, h, m)  # 2026-12-07 is a Monday
    return d.timestamp()


class SettingsTest(CheckCase):
    def test_normalize(self):
        s = schedules.normalize(
            {"restart": {"on": True, "time": "4:30", "days": [0, 2, 9, "x"]}, "warn": "10", "players": "wait"}
        )
        self.check(
            "normalize: time padded, bad days dropped, warn and players kept",
            s["restart"]["time"] == "04:30"
            and s["restart"]["days"] == [0, 2]
            and s["warn"] == 10
            and s["players"] == "wait",
            s,
        )
        self.check(
            "normalize: crash guard on by default, updates off", s["crashGuard"] is True and s["updates"]["on"] is False
        )
        for bad, word in (
            ({"restart": {"time": "25:00"}}, "hours:minutes"),
            ({"warn": 99}, "0 to 60"),
            ({"updates": {"every": 7}}, "every"),
            ({"players": "nope"}, "players"),
            ({"restart": {"on": True, "days": []}}, "day"),
        ):
            try:
                schedules.normalize(bad)
                self.check(f"normalize rejects {bad}", False)
            except ValueError as e:
                self.check(f"normalize rejects {bad}", word in str(e), str(e))
        try:
            schedules.normalize_alerts({"channelId": "general"})
            self.check("alerts: bad channel rejected", False)
        except ValueError:
            self.check("alerts: bad channel rejected", True)
        self.check(
            "alerts: pasted <#id> accepted",
            schedules.normalize_alerts({"channelId": "<#123456789012345678>"})["channelId"] == "123456789012345678",
        )

    def test_messages(self):
        """Timed messages: tidied, checked, and off with none for settings saved before they existed."""
        s = schedules.normalize({"messages": {"on": True, "every": "15", "lines": [" Hello\n there ", "", "Bye"]}})
        self.check("kept", s["messages"] == {"on": True, "every": 15, "lines": ["Hello there", "Bye"]}, s)
        old: schedules.ServerSchedule = schedules.defaults()
        old.pop("messages")
        self.check("old settings: off", schedules.message_settings(old) == {"on": False, "every": 30, "lines": []})
        for bad, word in (
            ({"every": 7}, "every"),
            ({"lines": "Hi"}, "list"),
            ({"lines": ["x"] * 21}, "At most"),
            ({"lines": ["x" * 401]}, "characters"),
            ({"on": True, "lines": []}, "at least one"),
        ):
            with self.subTest(bad), self.assertRaises(ValueError) as e:
                schedules.normalize({"messages": bad})
            self.check(f"refused {bad}", word in str(e.exception), str(e.exception))

    def test_next_daily(self):
        r: schedules.RestartSettings = {"on": True, "time": "05:00", "days": [0, 1, 2, 3, 4, 5, 6]}
        self.check("next_daily: later today", schedules.next_daily(r, at(3, 0)) == at(5, 0))
        self.check("next_daily: due now inside the grace hour", schedules.next_daily(r, at(5, 20)) == at(5, 20))
        self.check(
            "next_daily: done today -> tomorrow", schedules.next_daily(r, at(5, 20), "2026-12-07") == at(5, 0, 1)
        )
        self.check("next_daily: only Wednesdays", schedules.next_daily({**r, "days": [2]}, at(6, 0)) == at(5, 0, 2))
        self.check("next_daily: off -> None", schedules.next_daily({**r, "on": False}, at(3, 0)) is None)


# ---------------------------------------------------------------- the scheduler with a fake host
def make_server(sid, uos=True):
    d = os.path.join(ROOT, sid)
    for p in ("config", "data/server/ShooterGame/Saved/Logs", "data/server/ShooterGame/Saved/SavedArks"):
        os.makedirs(os.path.join(d, p), exist_ok=True)
    Path(os.path.join(d, "compose.yaml")).write_text(
        f"services:\n  ark:\n    container_name: ark-{sid}\n    environment:\n      SERVER_MAP: LostIsland\n"
        f'      UPDATE_ON_START: "{"true" if uos else "false"}"\n      RCON_PORT: "1"\n'
    )
    Path(os.path.join(d, "server.env")).write_text(f"SESSION_NAME=Server {sid}\nADMIN_PASSWORD=pw\n")
    Path(os.path.join(d, "data/server/ShooterGame/Saved/SavedArks/LostIsland.ark")).write_bytes(b"x")
    return d


class Host:
    def __init__(self):
        self.state, self.online, self.n = {}, {}, {}
        self.jobs, self.launched, self.logs, self.cancelled = {}, [], [], []
        self.busy_error = None
        self.rcon_sent: list[tuple[str, str]] = []
        self.rcon_down = False

    def rcon(self, sid, command):
        if self.rcon_down:
            raise RuntimeError("RCON not reachable")
        self.rcon_sent.append((sid, command))
        return "Server received, But no response!!"

    def servers(self):
        return sorted(self.state)

    def folder(self, sid):
        return os.path.join(ROOT, sid)

    def name(self, sid):
        return f"Server {sid}"

    def container(self, sid):
        return f"ark-{sid}"

    def states(self):
        return dict(self.state)

    def job(self, sid):
        return self.jobs.get(sid)

    def launch(self, sid, action, cmd, note="", extra=None):
        if self.busy_error:
            raise RuntimeError(self.busy_error)
        j = dict(
            extra or {},
            action=action,
            started=time.time() + len(self.launched) * 0.001,
            running=True,
            exitCode=None,
            log="",
            note=note,
            cmd=cmd,
        )
        self.jobs[sid] = j
        self.launched.append((sid, action, cmd, note))
        return j

    def players(self, sid):
        return self.online.get(sid, True), self.n.get(sid, 0)

    def cancel(self, sid):
        self.cancelled.append(sid)
        return True

    def admin_log(self, sid, text):
        self.logs.append((sid, text))


def finish(h, sid, code):
    h.jobs[sid].update(running=False, exitCode=code)


BASE: dict[str, float] = {}
posted: list[tuple[str, str]] = []


mods_reply: dict[str, object] = {"mods": [], "error": None}
game = [False, "game is up to date"]


class FakeDocker:
    """Container start times from BASE; the game-update answer from game."""

    def container_started(self, ctr):
        return BASE.get(ctr), 0

    def check_game_update(self, ctr):
        return tuple(game)


class FakeDiscord:
    """Records the messages posted (path, text) in posted."""

    def request(self, token, method, path, body=None, tries=4):
        posted.append((path, body["content"]))
        return {}

    def gateway_url(self, token):
        raise AssertionError("the scheduler never connects to the Gateway")

    def connect(self, url):
        raise AssertionError("the scheduler never connects to the Gateway")


class FakeSteam:
    """The Workshop answer from mods_reply."""

    def server_mods(self, folder, ids=None, refresh=False):
        return mods_reply


GB = 1024**3
DISK: Space = {"free": 0, "total": 0}  # the fake servers' drive


def fresh(*sids, clock=None):
    shutil.rmtree(os.environ["ARK_MANAGER_CONFIG"], ignore_errors=True)
    for sid in sids:
        shutil.rmtree(os.path.join(ROOT, sid), ignore_errors=True)
        make_server(sid)
    h = Host()
    for sid in sids:
        h.state[sid] = "running"
    DISK["free"], DISK["total"] = 500 * GB, 1000 * GB
    return h, scheduler.Scheduler(
        h, docker=FakeDocker(), discord=FakeDiscord(), steam=FakeSteam(), clock=clock, disk=lambda: Space(**DISK)
    )


def events(sc):
    return [e["text"] for e in sc.st["events"]]


class SchedulerTest(CheckCase):
    """Daily restarts, waiting for players and job results, with a fake host."""

    def test_undo_cleanup(self):
        """Off by default; on, it keeps the newest N undo points (waiting while a job runs) and logs each deletion."""
        h, sc = fresh("a")
        aside = Path(ROOT, "a", "saves-set-aside")
        for day in (1, 2, 3):
            (aside / f"2026-12-0{day}_10.00.00").mkdir(parents=True)
            (aside / f"2026-12-0{day}_10.00.00" / "LostIsland.ark").write_bytes(b"x")
        sc.tick(at(12, 0))
        self.check("off by default", len(list(aside.glob("2026-*"))) == 3)
        sc.set_settings("a", {"cleanup": {"on": True, "keep": 2}})
        h.jobs["a"] = {"running": True, "action": "restore"}
        sc.tick(at(12, 1))
        self.check("not while a job runs", len(list(aside.glob("2026-*"))) == 3)
        h.jobs.pop("a")
        sc.tick(at(12, 2))
        left = sorted(p.name for p in aside.glob("2026-*"))
        self.check("oldest deleted", left == ["2026-12-02_10.00.00", "2026-12-03_10.00.00"], left)
        self.check("logged", any("clean-up: Deleted undo point 2026-12-01" in t for _, t in h.logs), h.logs)
        page = sc.overview()["servers"][0]["settings"]["cleanup"]
        self.check("on the page", page == {"on": True, "keep": 2}, page)
        with self.assertRaises(ValueError):
            sc.set_settings("a", {"cleanup": {"keep": 0}})

    def test_timed_messages(self):
        """One message per interval, in turn, from one interval after the server is first seen running; none while
        a job runs, while RCON doesn't answer (tried again) or while the server is stopped."""
        h, sc = fresh("a")
        sc.set_settings("a", {"messages": {"on": True, "every": 10, "lines": ["One", "Two"]}})
        t = at(12, 0)
        sc.tick(t)
        self.check("not at once", h.rcon_sent == [])
        sc.tick(t + 9 * 60)
        self.check("not before the interval", h.rcon_sent == [])
        sc.tick(t + 10 * 60)
        sc.tick(t + 15 * 60)
        sc.tick(t + 20 * 60)
        self.check("in turn", h.rcon_sent == [("a", "ServerChat One"), ("a", "ServerChat Two")], h.rcon_sent)
        self.check("logged", ("a", "timed message: One") in h.logs, h.logs)
        h.rcon_down = True
        sc.tick(t + 30 * 60)
        h.rcon_down = False
        h.jobs["a"] = {"running": True, "action": "save"}
        sc.tick(t + 31 * 60)
        self.check("none while RCON is down or a job runs", len(h.rcon_sent) == 2, h.rcon_sent)
        h.jobs.pop("a")
        sc.tick(t + 32 * 60)
        self.check("sent once it can", h.rcon_sent[-1] == ("a", "ServerChat One"), h.rcon_sent)
        h.state["a"] = "exited"
        sc.tick(t + 50 * 60)
        h.state["a"] = "running"
        sc.tick(t + 51 * 60)
        self.check("stopped: the interval starts again", len(h.rcon_sent) == 3, h.rcon_sent)
        sc.set_settings("a", {"messages": {"on": False}})
        sc.tick(t + 90 * 60)
        self.check("off", len(h.rcon_sent) == 3, h.rcon_sent)
        page = sc.overview()["servers"][0]["settings"]["messages"]
        self.check("on the page", page == {"on": False, "every": 10, "lines": ["One", "Two"]}, page)

    def test_a_failing_tick_is_logged_with_its_traceback(self):
        """The loop keeps going after a failed tick, and the journal gets the whole error."""
        h, sc = fresh("a")

        def broken():
            sc.stop_flag.set()
            raise OSError("disk gone")

        h.states = broken
        with self.assertLogs("supply_crate.scheduler", "ERROR") as logs:
            sc.run()
        out = logs.output[0]
        self.check("logged with the traceback", "schedule tick failed" in out and "OSError: disk gone" in out, out)

    def test_daily_restart_with_countdown(self):
        """Players on and the countdown policy."""
        h, sc = fresh("a")
        sc.set_settings("a", {"restart": {"on": True, "time": "05:00"}, "warn": 10})
        sc.sst("a").pop("lastDaily", None)
        h.n["a"] = 2
        sc.tick(at(4, 59))
        self.check("daily: nothing before the time", h.launched == [])
        sc.tick(at(5, 0, 0) + 10)
        self.check(
            "daily: restart job launched at the time",
            len(h.launched) == 1 and h.launched[0][1] == "restart",
            h.launched,
        )
        cmd = h.launched[0][2] if h.launched else []
        self.check(
            "daily: job runs supply_crate.schedules restart with the countdown",
            "-m supply_crate.schedules restart" in " ".join(cmd) and cmd[cmd.index("--warn") + 1] == "10",
            cmd,
        )
        self.check(
            "daily: alert says countdown and players",
            any("10-minute countdown" in t and "2 players" in t for t in events(sc)),
            events(sc),
        )
        self.check("daily: job is marked scheduled", h.jobs["a"].get("scheduled") == "daily restart")
        finish(h, "a", 0)
        h.online["a"] = False
        sc.tick(at(5, 1))
        self.check("daily: not launched twice the same day", len(h.launched) == 1, h.launched)
        self.check("after the job: waiting for the server to come back", sc.sst("a").get("awaitUp"))
        h.online["a"] = True
        sc.tick(at(5, 9))
        self.check(
            "back up -> alert",
            any("is back up after the daily restart" in t for t in events(sc)) and not sc.sst("a").get("awaitUp"),
            events(sc),
        )
        h.jobs.pop("a")
        sc.tick(at(5, 0, 1) + 5)
        self.check("daily: next day it runs again", len(h.launched) == 2, h.launched)

    def test_daily_restart_more_than_an_hour_late_is_skipped(self):
        """The manager was off at 05:00 and comes back at 06:30 -> no surprise restart."""
        h, sc = fresh("b")
        sc.set_settings("b", {"restart": {"on": True, "time": "05:00"}})
        sc.sst("b").pop("lastDaily", None)
        sc.tick(at(6, 30))
        self.check("daily: more than an hour late -> skipped", h.launched == [])

    def test_daily_restart_of_a_stopped_server(self):
        h, sc = fresh("c")
        sc.set_settings("c", {"restart": {"on": True, "time": "05:00"}})
        sc.sst("c").pop("lastDaily", None)
        h.state["c"] = "exited"
        sc.tick(at(5, 2))
        self.check(
            "daily: stopped server is not started, just noted",
            h.launched == [] and any("isn't running" in t for t in events(sc)),
            events(sc),
        )

    def test_switched_on_after_todays_time(self):
        """Switching the schedule on after today's time has passed doesn't fire for today."""
        h, sc = fresh("d")
        now = time.time()
        lt = time.localtime(now - 120)
        sc.set_settings("d", {"restart": {"on": True, "time": f"{lt.tm_hour:02d}:{lt.tm_min:02d}"}})
        sc.tick(now)
        self.check("switched on just after the slot -> waits for tomorrow", h.launched == [], h.launched)

    def test_wait_for_players_to_leave(self):
        h, sc = fresh("e")
        sc.set_settings("e", {"restart": {"on": True, "time": "05:00"}, "players": "wait", "warn": 15})
        sc.sst("e").pop("lastDaily", None)
        h.n["e"] = 3
        sc.tick(at(5, 1))
        self.check(
            "wait: players on -> no restart yet, waiting", h.launched == [] and sc.sst("e").get("pending"), h.launched
        )
        self.check("wait: alert explains", any("waiting for 3 players to leave" in t for t in events(sc)), events(sc))
        sc.tick(at(6, 0))
        self.check("wait: still waiting while players are on", h.launched == [])
        h.n["e"] = 0
        sc.tick(at(6, 5))
        self.check(
            "wait: everyone left -> restart now", len(h.launched) == 1 and not sc.sst("e").get("pending"), h.launched
        )
        self.check(
            "wait: alert says right away", any("nobody is online, so right away" in t for t in events(sc)), events(sc)
        )

    def test_wait_gives_up_after_6_hours(self):
        h, sc = fresh("f")
        sc.set_settings("f", {"restart": {"on": True, "time": "05:00"}, "players": "wait"})
        sc.sst("f").pop("lastDaily", None)
        h.n["f"] = 1
        sc.tick(at(5, 1))
        sc.tick(at(5, 1) + schedules.WAIT_MAX + 60)
        self.check(
            "wait: gives up after 6 hours and restarts with the countdown",
            len(h.launched) == 1 and "waited 6 hours" in h.launched[0][3],
            h.launched,
        )

    def test_wait_dropped_when_stopped_by_hand(self):
        h, sc = fresh("g")
        sc.set_settings("g", {"restart": {"on": True, "time": "05:00"}, "players": "wait"})
        sc.sst("g").pop("lastDaily", None)
        h.n["g"] = 1
        sc.tick(at(5, 1))
        h.state["g"] = "exited"
        sc.tick(at(5, 30))
        self.check(
            "wait: server stopped by hand -> waiting restart dropped",
            not sc.sst("g").get("pending") and any("dropped" in t for t in events(sc)),
        )

    def test_cancel(self):
        h, sc = fresh("h")
        sc.set_settings("h", {"restart": {"on": True, "time": "05:00"}, "players": "wait"})
        sc.sst("h").pop("lastDaily", None)
        h.n["h"] = 1
        sc.tick(at(5, 1))
        self.check(
            "cancel: waiting restart cancelled", sc.cancel("h") == "cancelled" and not sc.sst("h").get("pending")
        )
        h.jobs["h"] = {"running": True, "scheduled": "daily restart", "started": 1}
        self.check("cancel: countdown -> host asked to cancel", sc.cancel("h") == "cancelling" and h.cancelled == ["h"])

    def test_job_results(self):
        h, sc = fresh("i")
        sc.trigger("i", "daily restart", "", time.time())
        finish(h, "i", 10)
        sc.tick()
        self.check("job exit 10 -> cancelled alert", any("was cancelled" in t for t in events(sc)), events(sc))
        sc.trigger("i", "daily restart", "", time.time())
        h.jobs["i"]["log"] = "Saving world...\nSave did not finish cleanly. NOT stopping."
        finish(h, "i", 1)
        sc.tick()
        self.check(
            "job failed -> alert with the reason", any("failed (exit code 1)" in t for t in events(sc)), events(sc)
        )
        h.busy_error = "A backup is already running for this server."
        sc.trigger("i", "daily restart", "", time.time())
        self.check(
            "busy -> alert, nothing launched", any("Couldn't restart" in t and "backup" in t for t in events(sc))
        )


def rotated(sid, name, t):
    p = os.path.join(ROOT, sid, "data/server/ShooterGame/Saved/Logs", f"ShooterGame-backup-{name}.log")
    Path(p).write_text("x")
    os.utime(p, (t, t))


class CrashGuardTest(CheckCase):
    def test_one_crash_then_a_crash_loop(self):
        h, sc = fresh("k")
        now = time.time()
        BASE["ark-k"] = now - 600
        rotated("k", "old", now - 605)  # the run before the manager's own start: not a crash
        sc.tick(now)
        self.check(
            "crash: the log of the manager's own restart doesn't count",
            sc.loop_since.get("k") is None and not any("crash" in t for t in events(sc)),
            events(sc),
        )
        rotated("k", "c1", now - 300)
        sc.tick(now + 1)
        self.check(
            "crash: one crash -> 'crashed and restarted itself' alert",
            any("crashed and restarted itself" in t for t in events(sc)),
            events(sc),
        )
        self.check("crash: one crash -> no stop", h.launched == [])
        rotated("k", "c2", now - 100)
        sc.tick(now + 2)
        self.check("crash loop: first sighting only, no action yet", h.launched == [] and "k" in sc.loop_since)
        h.online["k"] = False
        sc.tick(now + 2 + schedules.CONFIRM)
        self.check(
            "crash loop: confirmed -> force stop when RCON doesn't answer",
            h.launched
            and h.launched[0][1] == "forcestop"
            and h.launched[0][2] == module_command("control", "stop", h.folder("k"), "--force"),
            h.launched,
        )
        self.check(
            "crash loop: alert says stopped without saving",
            any("kept crashing" in t and "without saving" in t for t in events(sc)),
            events(sc),
        )
        self.check("crash loop: admin log written", any("kept crashing" in t for _, t in h.logs))
        finish(h, "k", 0)
        h.launched.clear()
        sc.tick(now + 120)
        self.check("crash loop: handled once per container start", h.launched == [], h.launched)

    def test_crash_alerts_carry_the_end_of_the_log(self):
        """The crashed run's last log lines go with the alert, on the page and in Discord."""
        _, sc = fresh("m")
        discordbot.save_config({**discordbot.load_config(), "token": "tok", "channelId": "111111111111111111"})
        now = time.time()
        BASE["ark-m"] = now - 600
        sc.tick(now)
        logs = os.path.join(ROOT, "m", "data/server/ShooterGame/Saved/Logs")
        crashed = os.path.join(logs, "ShooterGame-backup-c1.log")
        lines = [f"[2026.12.06-10.00.{i:02d}:000][  0]line {i}" for i in range(30)]
        Path(crashed).write_bytes(
            b"\xef\xbb\xbf" + "\r\n".join([*lines, "", "Fatal error: ``` boom \x07"]).encode() + b"\r\n"
        )
        os.utime(crashed, (now - 300, now - 300))
        posted.clear()
        sc.tick(now + 1)
        ev = sc.st["events"][-1]
        want = [*lines[-11:], "Fatal error: ``` boom"]
        self.check("crash event: the last 12 lines, cleaned", ev.get("log") == want, ev)
        time.sleep(0.3)
        msg = posted[0][1] if posted else ""
        self.check(
            "crash alert in Discord: the lines in one code block",
            "Last lines of the server log:" in msg and msg.count("```") == 2 and "line 29" in msg and "boom" in msg,
            msg,
        )
        self.check("Discord message fits", len(msg) <= 2000, len(msg))

    def test_low_disk_alert(self):
        """One alert when free space drops under the level (a Discord post only with its switch on); another only
        after it was back above the level plus 1 GB."""
        _, sc = fresh("a")
        discordbot.save_config({**discordbot.load_config(), "token": "tok", "channelId": "111111111111111111"})
        t = at(12, 0)
        sc.tick(t)
        DISK["free"] = 15 * GB
        sc.tick(t + 60)
        self.check("looks every 5 minutes", not any("disk" in e for e in events(sc)), events(sc))
        posted.clear()
        sc.tick(t + 300)
        low = [e for e in events(sc) if "Low disk space: 15.0 GB free" in e]
        self.check("event under 20 GB", len(low) == 1, events(sc))
        time.sleep(0.2)
        self.check("no Discord post while the switch is off", posted == [], posted)
        sc.set_alerts({"lowDisk": True})
        DISK["free"] = 14 * GB
        sc.tick(t + 600)
        self.check("not again while still low", sum("Low disk" in e for e in events(sc)) == 1, events(sc))
        DISK["free"] = int(20.5 * GB)
        sc.tick(t + 900)
        DISK["free"] = 10 * GB
        sc.tick(t + 1200)
        self.check("not flapping: still one", sum("Low disk" in e for e in events(sc)) == 1, events(sc))
        DISK["free"] = 22 * GB
        sc.tick(t + 1500)
        DISK["free"] = 10 * GB
        sc.tick(t + 1800)
        self.check("again after it was back above", sum("Low disk" in e for e in events(sc)) == 2, events(sc))
        time.sleep(0.3)
        self.check("posted with the switch on", any("Low disk space: 10.0 GB" in m for _, m in posted), posted)

    def test_log_tail_limits(self):
        d = os.path.join(TMP, "tail")
        os.makedirs(d, exist_ok=True)
        big = os.path.join(d, "big.log")
        Path(big).write_text("\n".join("x" * 500 for _ in range(40)))
        tail = schedules.log_tail(big)
        self.check("each line cut", all(len(x) == schedules.CRASH_LOG_LINE_CHARS for x in tail), [len(x) for x in tail])
        self.check(
            "total within the limit", sum(len(x) + 1 for x in tail) <= schedules.CRASH_LOG_CHARS, len("".join(tail))
        )
        self.check("missing log: no lines", schedules.log_tail(os.path.join(d, "none.log")) == [])
        self.check("no rotated log: the current log", schedules.crash_log(os.path.join(d, "nowhere"), []) == [])
        self.check("no lines: nothing for Discord", schedules.discord_log_block([]) == "")

    def test_crash_loop_with_rcon_answering(self):
        h, sc = fresh("l")
        now = time.time()
        BASE["ark-l"] = now - 900
        sc.tick(now)
        rotated("l", "c1", now - 200)
        rotated("l", "c2", now - 50)
        h.online["l"] = True
        sc.tick(now + 1)
        sc.tick(now + 1 + schedules.CONFIRM)
        self.check(
            "crash loop with RCON answering -> safe stop (stop without warning)",
            h.launched and h.launched[0][2] == module_command("control", "stop", h.folder("l"), "0"),
            h.launched,
        )
        finish(h, "l", 1)
        sc.tick(now + 200)
        self.check(
            "safe stop failed -> force stop next", len(h.launched) == 2 and h.launched[1][1] == "forcestop", h.launched
        )

    def test_world_failed_to_load(self):
        h, sc = fresh("m")
        now = time.time()
        BASE["ark-m"] = now - 300
        bak = os.path.join(ROOT, "m", "data/server/ShooterGame/Saved/SavedArks/LostIsland_FailedAndRestored.bak")
        Path(bak).write_text("x")
        h.online["m"] = True
        sc.tick(now)
        sc.tick(now + schedules.CONFIRM + 1)
        self.check(
            "world failed to load -> force stop even though RCON answers",
            h.launched and h.launched[0][1] == "forcestop",
            h.launched,
        )
        self.check(
            "world failed to load -> reason in the alert",
            any("couldn't load the world" in t for t in events(sc)),
            events(sc),
        )

    def test_crash_guard_off(self):
        h, sc = fresh("n")
        now = time.time()
        BASE["ark-n"] = now - 900
        sc.set_settings("n", {"crashGuard": False})
        sc.tick(now)
        rotated("n", "c1", now - 200)
        rotated("n", "c2", now - 50)
        sc.tick(now + 1)
        sc.tick(now + 2 + schedules.CONFIRM)
        self.check(
            "crash guard off -> alert only, left running",
            h.launched == [] and any("crash guard is off" in t for t in events(sc)),
            events(sc),
        )

    def test_docker_restarting(self):
        h, sc = fresh("o")
        now = time.time()
        BASE["ark-o"] = now - 900
        h.state["o"] = "restarting"
        sc.tick(now)
        sc.tick(now + schedules.CONFIRM + 1)
        self.check("docker 'restarting' -> force stop", h.launched and h.launched[0][1] == "forcestop", h.launched)

    def test_never_acts_while_the_manager_is_busy(self):
        h, sc = fresh("p")
        now = time.time()
        BASE["ark-p"] = now - 900
        h.jobs["p"] = {"running": True, "action": "restart", "started": 1}
        sc.tick(now)
        rotated("p", "c1", now - 200)
        rotated("p", "c2", now - 50)
        sc.tick(now + 1)
        sc.tick(now + 2 + schedules.CONFIRM)
        self.check("crash guard never acts while the manager is busy with the server", h.launched == [], h.launched)

    def test_crash_signals_without_a_start_time(self):
        c = schedules.crash_signals(make_server("q"), "running", None)
        self.check("crash_signals without a start time: old rule (3 starts) still works", c["loop"] is False)


def wait_check(sc, sid, timeout=30):
    """Wait for the background update check to end (a slow machine can take seconds); fail if it never does."""
    end = time.time() + timeout
    while sid in sc.checking:
        if time.time() >= end:
            raise AssertionError(f"the update check for {sid} didn't end in {timeout} s")
        time.sleep(0.05)


class UpdateChecksTest(CheckCase):
    """Update checks. Each test starts with a mod update waiting on the fake Workshop and the game up to date."""

    def setUp(self):
        global mods_reply
        game[:] = [False, "game is up to date"]
        mods_reply = {
            "mods": [
                {"id": "111", "title": "Super Structures", "status": "update"},
                {"id": "222", "title": "Other", "status": "ok"},
            ],
            "error": None,
        }

    def test_1_mod_and_game_updates(self):
        global mods_reply
        h, sc = fresh("u")
        sc.set_settings("u", {"updates": {"on": True, "every": 60}, "warn": 5})
        now = time.time()
        BASE["ark-u"] = now - 3600
        sc.tick(now)
        wait_check(sc, "u")
        self.check(
            "updates: mod update found -> restart launched",
            len(h.launched) == 1 and h.launched[0][1] == "restart",
            h.launched,
        )
        self.check("updates: alert names the mod", any("Super Structures" in t for t in events(sc)), events(sc))
        self.check("updates: chat reason says mod updates", h.launched and "for mod updates" in h.launched[0][2])
        finish(h, "u", 0)
        h.online["u"] = True
        sc.tick(now + 60)
        BASE["ark-u"] = now + 120
        sc.sst("u")["lastCheck"] = 0
        h.jobs.pop("u")
        sc.tick(now + 120 + schedules.BOOT_GRACE + 1)
        wait_check(sc, "u")
        self.check(
            "updates: same update still there after the restart -> no second restart", len(h.launched) == 1, h.launched
        )
        self.check(
            "updates: ... but an alert says so", any("still shows an update" in t for t in events(sc)), events(sc)
        )
        mods_reply = {"mods": [], "error": None}
        game[:] = [True, "game build 1 → 2"]
        sc.sst("u")["lastCheck"] = 0
        sc.tick(now + 4000 + schedules.BOOT_GRACE)
        wait_check(sc, "u")
        self.check(
            "updates: game update -> restart 'for an update'",
            len(h.launched) == 2 and "for an update" in h.launched[1][2],
            h.launched,
        )
        self.check("updates: no check in the first 15 minutes after a start", True)

    def test_2_update_on_start_off(self):
        h, sc = fresh("w")
        shutil.rmtree(os.path.join(ROOT, "w"))
        make_server("w", uos=False)
        game[:] = [True, "game build 1 → 2"]  # a mod and a game update waiting
        sc.set_settings("w", {"updates": {"on": True}})
        BASE["ark-w"] = time.time() - 3600
        sc.tick()
        wait_check(sc, "w")
        self.check(
            "updates: UPDATE_ON_START off -> no pointless restart",
            h.launched == [] and sc.sst("w")["lastCheckResult"]["updateOnStart"] is False,
        )

    def test_3_not_checked_right_after_a_start(self):
        _, sc = fresh("x")
        BASE["ark-x"] = time.time() - 60
        sc.set_settings("x", {"updates": {"on": True}})
        sc.tick()
        wait_check(sc, "x")
        self.check("updates: not checked right after a start", "lastCheck" not in sc.sst("x"))

    def test_4_check_now_with_updates_off(self):
        h, sc = fresh("y")
        BASE["ark-y"] = time.time() - 3600
        game[:] = [True, "game build 1 → 2"]
        sc.check_now("y", auto=False)
        wait_check(sc, "y")
        self.check(
            "check now with updates off: reports only, no restart",
            h.launched == [] and sc.sst("y")["lastCheckResult"]["game"] is True,
        )


class FakeClock:
    """A clock that stands still at T."""

    def __init__(self, t):
        self.t = t

    def time(self):
        return self.t


class FakeRconTest(CheckCase):
    """The restart job's player count and chat go through the RCON they are given."""

    def test_count_and_chat(self):
        sent = []

        class Session:
            def cmd(self, command, timeout=None):
                sent.append(command)
                return "0. A, 76561198000000001\n1. B, 76561198000000002\n" if command == "ListPlayers" else ""

            def close(self):
                pass

        class Rcon:
            def server_info(self, folder):
                return 1, "pw", Path(folder)

            def connect(self, port, password, timeout=10):
                return Session()

        class Down(Rcon):
            def connect(self, port, password, timeout=10):
                raise ConnectionRefusedError("down")

        self.check("two players", schedules.count_players(TMP, Rcon()) == 2)
        self.check("chat sent", schedules.chat(TMP, "hello", Rcon()) and sent[-1] == "ServerChat hello", sent)
        self.check("no answer: None", schedules.count_players(TMP, Down()) is None)
        self.check("no answer: chat False", schedules.chat(TMP, "hello", Down()) is False)


class PartsTest(CheckCase):
    """The Scheduler's parts share one store, alerter, clock and container start times."""

    def test_parts_share_their_state(self):
        clock = FakeClock(5.0)
        _, sc = fresh("p1", clock=clock)
        self.check("one store", sc.alerts.store is sc.launcher.store is sc.guard.store is sc.updates.store is sc.store)
        self.check("one alerter", sc.launcher.alerts is sc.daily.alerts is sc.guard.alerts is sc.jobs.alerts)
        self.check("the updates restart through the launcher", sc.updates.launcher is sc.daily.launcher is sc.launcher)
        self.check("the job follower forces stops through the guard", sc.jobs.guard is sc.guard)
        self.check("one clock", sc.store.clock is sc.alerts.clock is sc.guard.clock is sc.updates.clock is clock)
        self.check("the update checks see the bases", sc.updates.bases is sc.bases)
        self.check(
            "st, checking and loop_since are the parts'",
            sc.st is sc.store.st and sc.checking is sc.updates.checking and sc.loop_since is sc.guard.loop_since,
        )


class ClockTest(CheckCase):
    """The scheduler takes the time from its clock."""

    def test_event_time(self):
        _, sc = fresh("t1", clock=FakeClock(1234.5))
        sc.alert("t1", "info", "", "{name} note")
        self.check("event at the clock's time", sc.st["events"][-1]["t"] == 1234.5, sc.st["events"][-1])


class AlertsTest(CheckCase):
    """Discord alerts."""

    def test_alerts(self):
        _, sc = fresh("z")
        discordbot.save_config({**discordbot.load_config(), "token": "tok", "channelId": "111111111111111111"})
        posted.clear()
        sc.alert("z", "crash", "💥", "{name} crashed")
        time.sleep(0.3)
        self.check(
            "alerts: posted to the commands channel when no alert channel is set",
            posted and posted[0][0] == "/channels/111111111111111111/messages" and "**Server z**" in posted[0][1],
            posted,
        )
        sc.set_alerts({"channelId": "222222222222222222", "crashes": False})
        posted.clear()
        sc.alert("z", "crash", "💥", "{name} crashed")
        sc.alert("z", "restart", "🔄", "{name} restarting")
        time.sleep(0.3)
        self.check(
            "alerts: own channel, and crash alerts can be switched off",
            len(posted) == 1
            and posted[0][0].startswith("/channels/222222222222222222")
            and "restarting" in posted[0][1],
            posted,
        )
        posted.clear()
        sc.alert("z", "info", "", "{name} note")
        time.sleep(0.2)
        self.check("alerts: info events stay on the page", posted == [] and events(sc)[-1] == "Server z note")
        posted.clear()
        sc.set_alerts({"crashes": True})
        sc.action_done("z", "start", 0, "Sam")
        sc.action_done("z", "stop", 0)
        sc.action_done("z", "forcestop", 0)
        sc.action_done("z", "restart", 1)
        sc.action_done("z", "save", 0)
        time.sleep(0.3)
        msgs = sorted(m for _, m in posted)
        self.check(
            "manual actions: started / stopped / force-stopped / failed restart, with who asked; saves aren't posted",
            len(msgs) == 4
            and "▶️ **Server z** was started by Sam in Discord. Players can join in a few minutes." in msgs
            and "⏹️ **Server z** was stopped from the manager." in msgs
            and "⏹️ **Server z** was force-stopped from the manager." in msgs
            and any(m.startswith("🔴 Couldn't restart **Server z** from the manager (exit code 1)") for m in msgs),
            msgs,
        )
        sc.set_alerts({"starts": False, "stops": False, "manualRestarts": False})
        posted.clear()
        for act in ("start", "stop", "restart"):
            sc.action_done("z", act, 0)
        time.sleep(0.3)
        self.check(
            "manual actions: each can be switched off, and they still show on the page",
            posted == []
            and events(sc)[-1] == "Server z was restarted from the manager. Players can join again in a few minutes.",
            posted,
        )
        self.check(
            "alert settings: the new switches are on by default",
            all(schedules.normalize_alerts({})[k] is True for k in ("starts", "stops", "manualRestarts")),
        )
        posted.clear()
        sc.test_alert()
        self.check("alerts: test message", posted and "Test alert" in posted[0][1])
        ov = sc.overview()
        self.check(
            "overview: servers, settings, events, alert target",
            ov["servers"][0]["id"] == "z" and ov["events"] and ov["discord"]["alertChannel"] == "222222222222222222",
            ov,
        )
        self.check("state file is private (0600)", oct(os.stat(schedules.state_path()).st_mode & 0o777) == "0o600")


# ---------------------------------------------------------------- the restart job itself
def rcon_server():
    sk = socket.socket()
    sk.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sk.bind(("127.0.0.1", 0))
    sk.listen()

    def loop():
        while True:
            c, _ = sk.accept()
            threading.Thread(target=fake_rcon.handle, args=(c, "pw", None), daemon=True).start()

    threading.Thread(target=loop, daemon=True).start()
    return sk.getsockname()[1]


job: str  # the server folder the restart job runs in


def run_job(warn, **env):
    for f in ("calls.log", "fake-rcon-commands.log"):
        with contextlib.suppress(OSError):
            os.remove(os.path.join(job, f))
    e = dict(os.environ, **env)
    return subprocess.Popen(
        [
            sys.executable,
            "-m",
            "supply_crate.schedules",
            "restart",
            ".",
            "--warn",
            str(warn),
            "--reason",
            "(daily restart)",
        ],
        cwd=job,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=e,
    )


def read(f):
    try:
        return Path(os.path.join(job, f)).read_text()
    except OSError:
        return ""


class RestartJobTest(CheckCase):
    @classmethod
    def setUpClass(cls):
        global job
        port = rcon_server()
        job = make_server("job")
        os.chdir(job)  # the fake RCON server writes fake-rcon-commands.log in the current folder
        with open(os.path.join(job, "compose.yaml"), "a") as f:
            f.write(f'      RCON_PORT: "{port}"\n')
        txt = Path(os.path.join(job, "compose.yaml")).read_text().replace('RCON_PORT: "1"\n', "")
        Path(os.path.join(job, "compose.yaml")).write_text(txt)
        # The restart job stops and starts the server with control.py, which asks this fake docker. The container
        # isn't running (the stop has nothing to do) unless RUNNING is set; `ps` takes a moment, so a SIGTERM can
        # arrive while the stop runs.
        write_program(
            os.path.join(job, "bin"),
            "docker",
            f'#!/bin/bash\necho "$*" >> {job}/calls.log\n'
            'case "$1" in ps) sleep 0.5; [ -n "$RUNNING" ] && echo ark-job;; esac\nexit 0\n',
        )
        os.environ["PATH"] = os.path.join(job, "bin") + os.pathsep + os.environ["PATH"]

    def test_countdown_then_stop_and_start(self):
        fake_rcon.PLAYERS[:] = [["Rex", "76561198000000001"]]
        p = run_job(3)
        out = p.communicate(timeout=60)[0]
        chat = [line for line in read("fake-rcon-commands.log").splitlines() if line.startswith("ServerChat")]
        self.check(
            "job: warns at 3, 2, 1 minutes",
            [c.split(" in ")[1].split(" (")[0] for c in chat] == ["3 minutes", "2 minutes", "1 minute"],
            chat,
        )
        self.check("job: chat says why", chat and "(daily restart)" in chat[0], chat)
        self.check(
            "job: then the stop (nothing to stop) and the start",
            read("calls.log").splitlines()
            == ["ps --format {{.Names}}", "compose up -d --force-recreate", "update --restart unless-stopped ark-job"]
            and p.returncode == 0,
            (read("calls.log"), out),
        )

    def test_nobody_online_no_countdown(self):
        fake_rcon.PLAYERS[:] = []
        t = time.time()
        p = run_job(10)
        out = p.communicate(timeout=60)[0]
        self.check(
            "job: nobody online -> no countdown",
            time.time() - t < 5 and "Nobody is online" in out and "ServerChat" not in read("fake-rcon-commands.log"),
            out,
        )

    def test_sigterm_during_countdown_cancels(self):
        fake_rcon.PLAYERS[:] = [["Rex", "76561198000000001"]]
        p = run_job(10)
        time.sleep(1.0)
        p.send_signal(signal.SIGTERM)
        out = p.communicate(timeout=60)[0]
        self.check(
            "job: SIGTERM during the countdown cancels (exit 10), no stop",
            p.returncode == 10 and read("calls.log") == "" and "cancelled" in read("fake-rcon-commands.log"),
            (p.returncode, out),
        )

    def test_stop_failed_not_started_again(self):
        env = Path(job, "server.env")
        kept = env.read_text()
        env.write_text(kept.replace("ADMIN_PASSWORD=pw", "ADMIN_PASSWORD=wrong"))  # RCON refuses: the stop fails
        try:
            p = run_job(1, RUNNING="1")
            out = p.communicate(timeout=60)[0]
        finally:
            env.write_text(kept)
        self.check(
            "job: stop failed -> not started again",
            p.returncode == 1 and "compose" not in read("calls.log") and "not starting again" in out,
            (read("calls.log"), out),
        )

    def test_sigterm_once_stopping_began_is_ignored(self):
        fake_rcon.PLAYERS[:] = [["Rex", "76561198000000001"]]
        p = run_job(1)
        for _ in range(100):
            if "ps" in read("calls.log"):
                break
            time.sleep(0.05)
        p.send_signal(signal.SIGTERM)
        p.communicate(timeout=60)
        self.check(
            "job: SIGTERM once stopping began is ignored (save is never cut off)",
            p.returncode == 0 and "compose up" in read("calls.log"),
            read("calls.log"),
        )


mport: int
mgr: subprocess.Popen[bytes]


def call(method, path, body=None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{mport}{path}",
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


class ApiTest(CheckCase):
    @classmethod
    def setUpClass(cls):
        global mport, mgr
        bin_ = os.path.join(TMP, "bin")
        os.makedirs(bin_, exist_ok=True)
        Path(os.path.join(bin_, "docker")).write_text('#!/bin/bash\ncase "$1" in ps) exit 0;; *) exit 0;; esac\n')
        os.chmod(os.path.join(bin_, "docker"), 0o755)
        api_root = os.path.join(TMP, "apiroot")
        os.makedirs(api_root)
        shutil.copytree(make_server("a"), os.path.join(api_root, "Alpha"))
        mport = free_port()
        mgr = subprocess.Popen(
            [sys.executable, os.path.join(REPO, "ark-manager.py"), "--root", api_root, "--port", str(mport)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=dict(os.environ, PATH=bin_ + ":" + os.environ["PATH"]),
        )

    @classmethod
    def tearDownClass(cls):
        mgr.terminate()
        mgr.wait()

    def test_api(self):
        for _ in range(80):
            try:
                st, j = call("GET", "/api/schedules")
                break
            except OSError:
                time.sleep(0.1)
        self.check("API: GET /api/schedules", st == 200 and j["servers"][0]["id"] == "Alpha" and "tz" in j, j)
        st, j = call(
            "PUT", "/api/schedules/Alpha", {"restart": {"on": True, "time": "06:15", "days": [5, 6]}, "warn": 5}
        )
        sa = [x for x in j.get("servers", []) if x["id"] == "Alpha"]
        self.check(
            "API: save a schedule",
            st == 200 and sa and sa[0]["settings"]["restart"]["time"] == "06:15" and sa[0]["next"],
            j,
        )
        st, j = call("PUT", "/api/schedules/Alpha", {"warn": 500})
        self.check("API: bad value -> 400 with words", st == 400 and "0 to 60" in j["error"], j)
        st, j = call("PUT", "/api/schedules/Nope", {"warn": 5})
        self.check("API: unknown server -> 404", st == 404)
        st, j = call("PUT", "/api/schedules/alerts", {"channelId": "333333333333333333", "updates": False})
        self.check(
            "API: alert settings saved",
            st == 200 and j["alerts"]["channelId"] == "333333333333333333" and j["alerts"]["updates"] is False,
            j,
        )
        st, j = call("POST", "/api/schedules/Alpha/cancel", {})
        self.check("API: cancel with nothing to cancel -> 409", st == 409)
        st, j = call("POST", "/api/schedules/Alpha/check", {})
        self.check("API: check now -> 202", st == 202 and j["checking"])
        st, j = call("GET", "/api/servers")
        self.check("API: /api/servers still has crash info", st == 200 and "loop" in j["servers"][0]["crash"], j)


# ---------------------------------------------------------------- the preset calendar
GUS = "; my notes\n[ServerSettings]\nXPMultiplier=1.0\nDifficultyOffset=1\n\n[MessageOfTheDay]\nMessage=Hi\n"
GAME = "[/script/shootergame.shootergamemode]\nMatingIntervalMultiplier=1.0\n"
WEEKEND = {
    "preset": "Breeding weekend",
    "repeat": "weekly",
    "start": {"day": 4, "time": "18:00"},
    "end": {"day": 0, "time": "06:00"},
    "apply": "next",
}


class PresetCalendarTest(CheckCase):
    """Switching to a preset and back on a plan's times, through the scheduler with a fake host."""

    def calendar(self, sid="a", **plan):
        h, sc = fresh(sid)
        d = Path(ROOT, sid)
        (d / "config" / "GameUserSettings.ini").write_text(GUS)
        (d / "config" / "Game.ini").write_text(GAME)
        presets.save_preset(
            {
                "name": "Breeding weekend",
                "settings": [
                    {"file": "G", "section": "ServerSettings", "key": "XPMultiplier", "values": ["3.0"]},
                    {
                        "file": "M",
                        "section": "/script/shootergame.shootergamemode",
                        "key": "MatingIntervalMultiplier",
                        "values": ["0.1"],
                    },
                    {
                        "file": "M",
                        "section": "/script/shootergame.shootergamemode",
                        "key": "BabyMatureSpeedMultiplier",
                        "values": ["20"],
                    },
                ],
            }
        )
        sc.set_settings(sid, {"presetPlans": [{**WEEKEND, **plan}]})
        return h, sc, d

    def files(self, d):
        return (d / "config" / "GameUserSettings.ini").read_text(), (d / "config" / "Game.ini").read_text()

    def test_ini_lines(self):
        ini = IniLines("\ufeff; c\r\n[A]\r\nk=1\r\nK=2\r\n\r\n[B]\r\nx=1\r\n")
        self.check("values in file order, keys without case", ini.get_all("a", "K") == ["1", "2"])
        ini.put("A", "k", ["5"])
        self.check("one value: first line changed, the rest dropped", ini.get_all("A", "k") == ["5"], ini.lines)
        ini.put("A", "list", ["a", "b"])
        self.check(
            "a list is added before the blank line", ini.lines[2:6] == ["k=5", "list=a", "list=b", ""], ini.lines
        )
        ini.put("C", "new", ["1"])
        self.check("a new section at the end", ini.lines[-3:] == ["", "[C]", "new=1"], ini.lines)
        ini.put("A", "list", [])
        self.check("[] drops the key", ini.get_all("A", "list") == [], ini.lines)
        ini.put("D", "none", [])
        self.check("[] for a missing section adds nothing", "[D]" not in ini.lines)
        self.check(
            "comment kept, one line end", ini.text().startswith("; c\n[A]\nk=5\n") and ini.text().endswith("new=1\n")
        )

    def test_plan_window(self):
        plan = schedules.normalize({"presetPlans": [WEEKEND]})["presetPlans"][0]
        self.check(
            "weekly: in effect on Saturday", schedules.plan_window(plan, at(12, 0, 5)) == (at(18, 0, 4), at(6, 0, 7))
        )
        self.check(
            "weekly: on Monday morning, the next one",
            schedules.plan_window(plan, at(7, 0)) == (at(18, 0, 4), at(6, 0, 7)),
        )
        self.check(
            "weekly: after it ended, next week's",
            schedules.plan_window(plan, at(6, 0, 7)) == (at(18, 0, 11), at(6, 0, 14)),
        )
        once = {
            **WEEKEND,
            "repeat": "once",
            "start": {"date": "2026-12-24", "time": "12:00"},
            "end": {"date": "2026-12-26", "time": "12:00"},
        }
        plan = schedules.normalize({"presetPlans": [once]})["presetPlans"][0]
        self.check("once: its dates", schedules.plan_window(plan, at(0, 0)) == (at(12, 0, 17), at(12, 0, 19)))
        self.check("a new plan gets an id", len(plan["id"]) == 8)
        for bad, word in (
            ({"repeat": "daily"}, "every week"),
            ({"apply": "now"}, "apply"),
            ({"preset": ""}, "preset"),
            ({"start": {"day": 7, "time": "18:00"}}, "day of the week"),
            ({"start": {"day": 4, "time": "25:00"}}, "hours:minutes"),
            ({"end": {"day": 4, "time": "18:00"}}, "after"),
            (
                {
                    "repeat": "once",
                    "start": {"date": "2026-12-26", "time": "12:00"},
                    "end": {"date": "2026-12-24", "time": "12:00"},
                },
                "after",
            ),
            (
                {
                    "repeat": "once",
                    "start": {"date": "soon", "time": "12:00"},
                    "end": {"date": "2026-12-24", "time": "12:00"},
                },
                "date",
            ),
        ):
            with self.subTest(bad), self.assertRaises(ValueError) as e:
                schedules.normalize({"presetPlans": [{**WEEKEND, **bad}]})
            self.check(f"refused {bad}", word in str(e.exception), str(e.exception))
        with self.assertRaises(ValueError):
            schedules.normalize({"presetPlans": [WEEKEND] * 11})

    def test_switch_and_back(self):
        """At the start the preset's settings are written (backed up first) and remembered; at the end they go back."""
        h, sc, d = self.calendar()
        before = self.files(d)
        sc.tick(at(17, 59, 4))
        self.check("nothing before the time", self.files(d) == before)
        sc.tick(at(18, 0, 4))
        gus, game = self.files(d)
        self.check(
            "switched",
            "XPMultiplier=3.0" in gus
            and "MatingIntervalMultiplier=0.1" in game
            and "BabyMatureSpeedMultiplier=20" in game,
            (gus, game),
        )
        self.check("other lines kept", gus.startswith("; my notes\n") and "Message=Hi" in gus)
        self.check("backed up first", len(list((d / "config-backups").iterdir())) == 1)
        active = presets.load_active()["a"]
        self.check(
            "the page sees the preset", active["preset"] == "Breeding weekend" and len(active["previous"]) == 3, active
        )
        self.check("no restart: applies at the next one", h.launched == [], h.launched)
        self.check(
            "alert",
            any("Switched Server a to Breeding weekend (3 settings)" in e and "next restart" in e for e in events(sc)),
            events(sc),
        )
        nxt = sc.overview()["servers"][0]["presetSwitches"]
        self.check(
            "the switch back is listed",
            [x["from"] for x in nxt] == ["Breeding weekend"] and nxt[0]["at"] == at(6, 0, 7),
            nxt,
        )
        sc.tick(at(12, 0, 5))
        self.check("only once", len(list((d / "config-backups").iterdir())) == 1)
        sc.tick(at(6, 0, 7))
        self.check("switched back to the same text", self.files(d) == before, self.files(d))
        self.check("switch forgotten", "a" not in presets.load_active())
        self.check(
            "alert for the switch back",
            any("Switched Server a back from Breeding weekend" in e for e in events(sc)),
            events(sc),
        )
        sc.tick(at(18, 0, 11))
        self.check("again the next week", "XPMultiplier=3.0" in self.files(d)[0])

    def test_restart_and_stopped(self):
        """apply "restart": a running server restarts at the switch (the scheduled way); a stopped one doesn't."""
        h, sc, d = self.calendar(apply="restart")
        sc.tick(at(18, 0, 4))
        self.check(
            "restart at the switch",
            [x[1] for x in h.launched] == ["restart"] and "switch to Breeding weekend" in h.launched[0][3],
            h.launched,
        )
        finish(h, "a", 0)
        h.state["a"] = "exited"
        sc.tick(at(6, 0, 7))
        self.check(
            "stopped: switched back, no restart",
            len(h.launched) == 1 and "XPMultiplier=1.0" in self.files(d)[0],
            h.launched,
        )
        self.check("applies when it starts", any("when it next starts" in e for e in events(sc)), events(sc))

    def test_waits_and_skips(self):
        """A switch waits for a running job; it is skipped when the server is already on a preset; the switch back
        is skipped when the settings were edited since."""
        h, sc, d = self.calendar()
        h.jobs["a"] = {"running": True, "action": "restart"}
        sc.tick(at(18, 0, 4))
        self.check("waits while a job runs", "XPMultiplier=1.0" in self.files(d)[0])
        h.jobs.pop("a")
        sc.tick(at(18, 1, 4))
        self.check("then switches", "XPMultiplier=3.0" in self.files(d)[0])
        p = d / "config" / "GameUserSettings.ini"
        p.write_text(p.read_text().replace("XPMultiplier=3.0", "XPMultiplier=2.5"))
        sc.tick(at(6, 0, 7))
        self.check(
            "edited: not switched back",
            "XPMultiplier=2.5" in self.files(d)[0] and "MatingIntervalMultiplier=0.1" in self.files(d)[1],
        )
        self.check(
            "edited: alert names the setting",
            any("wasn't switched back" in e and "XPMultiplier" in e for e in events(sc)),
            events(sc),
        )
        self.check("edited: Switch back on the page still works", "a" in presets.load_active())
        sc.tick(at(18, 0, 11))
        self.check(
            "on a preset: skipped", any("it is on the preset Breeding weekend" in e for e in events(sc)), events(sc)
        )
        presets.clear_active("a")
        presets.delete_preset("Breeding weekend")
        sc.tick(at(18, 0, 18))
        self.check("preset gone: skipped", any("no preset of that name" in e for e in events(sc)), events(sc))


class PlayerAlertsTest(CheckCase):
    def test_join_and_leave_alerts(self):
        """Posted only with the switch on, not for the first look, a look without an answer, or a stopped server's
        players; not listed under Recent activity."""
        h, sc = fresh("a")
        discordbot.save_config({**discordbot.load_config(), "token": "tok", "channelId": "111111111111111111"})

        def look(*names):
            sc.players_seen("a", [{"n": i, "name": n, "id": f"id{n}"} for i, n in enumerate(names)], 0)
            time.sleep(0.2)

        posted.clear()
        look("Ann")
        sc.set_alerts({"players": False})
        look("Ann", "Bob")
        self.check("switch off: nothing posted", posted == [], posted)
        sc.set_alerts({"players": True})
        look("Ann", "Bob")
        self.check("no change: nothing", posted == [], posted)
        look("Bob", "Cy", "Di")
        self.check(
            "joins and leaves in one post",
            [m for _, m in posted] == ["👋 **Server a**: Cy and Di joined. Ann left."],
            posted,
        )
        sc.players_seen("a", None, 0)
        look("Bob", "Cy", "Di")
        self.check("no answer: changes nothing", len(posted) == 1, posted)
        h.state["a"] = "exited"
        sc.tick(at(12, 0))
        h.state["a"] = "running"
        look("Ed")
        self.check("after a stop: only who joined", [m for _, m in posted][-1] == "👋 **Server a**: Ed joined.", posted)
        self.check("not in Recent activity", not any("joined" in e for e in events(sc)), events(sc))

    def test_every_alert_kind_has_a_switch(self):
        switches = {k for k, v in schedules.ALERT_DEFAULTS.items() if isinstance(v, bool)}
        self.check("each switch belongs to a kind and back", set(ALERT_SWITCHES.values()) == switches, switches)
        self.check(
            "new kinds start off", not any(schedules.ALERT_DEFAULTS[k] for k in ("lowDisk", "presets", "players"))
        )

    def test_names_text(self):
        self.check("one", names_text(["A"]) == "A")
        self.check("three", names_text(["A", "B", "C"]) == "A, B and C")
        self.check("many", names_text([str(i) for i in range(12)]) == "0, 1, 2, 3, 4, 5, 6, 7, 8, 9 and 2 more")
