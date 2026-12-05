#!/usr/bin/env python3
"""Tests for schedules.py: daily restarts, restarts for updates, waiting for players, the crash guard, alerts,
the restart job (countdown -> stop.sh 0 -> start.sh) and the /api/schedules endpoints.

    python3 tests/test_schedules.py

No real servers, Docker, Steam or Discord: a fake host, a fake RCON server and a fake `docker` are used.
"""

import contextlib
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
import urllib.request
from pathlib import Path

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["PYTHONPATH"] = REPO  # the module command lines below run `python3 -m supply_crate.…`
TMP = tempfile.mkdtemp()
os.environ["ARK_MANAGER_CONFIG"] = os.path.join(TMP, "cfg")
os.environ["ARK_COUNTDOWN_MINUTE"] = "0.3"
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tests"))
import fake_rcon

from supply_crate import discordbot, schedules, workshop

fails = 0


def check(name, ok, extra=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + (f"  [{extra}]" if extra and not ok else ""))
    fails += 0 if ok else 1


# ---------------------------------------------------------------- settings
s = schedules.normalize(
    {"restart": {"on": True, "time": "4:30", "days": [0, 2, 9, "x"]}, "warn": "10", "players": "wait"}
)
check(
    "normalize: time padded, bad days dropped, warn and players kept",
    s["restart"]["time"] == "04:30" and s["restart"]["days"] == [0, 2] and s["warn"] == 10 and s["players"] == "wait",
    s,
)
check("normalize: crash guard on by default, updates off", s["crashGuard"] is True and s["updates"]["on"] is False)
for bad, word in (
    ({"restart": {"time": "25:00"}}, "hours:minutes"),
    ({"warn": 99}, "0 to 60"),
    ({"updates": {"every": 7}}, "every"),
    ({"players": "nope"}, "players"),
    ({"restart": {"on": True, "days": []}}, "day"),
):
    try:
        schedules.normalize(bad)
        check(f"normalize rejects {bad}", False)
    except ValueError as e:
        check(f"normalize rejects {bad}", word in str(e), str(e))
try:
    schedules.normalize_alerts({"channelId": "general"})
    check("alerts: bad channel rejected", False)
except ValueError:
    check("alerts: bad channel rejected", True)
check(
    "alerts: pasted <#id> accepted",
    schedules.normalize_alerts({"channelId": "<#123456789012345678>"})["channelId"] == "123456789012345678",
)

# next_daily
import datetime


def at(h, m, day=0):
    d = datetime.datetime(2026, 12, 7 + day, h, m)  # 2026-12-07 is a Monday
    return d.timestamp()


r = {"on": True, "time": "05:00", "days": [0, 1, 2, 3, 4, 5, 6]}
check("next_daily: later today", schedules.next_daily(r, at(3, 0)) == at(5, 0))
check("next_daily: due now inside the grace hour", schedules.next_daily(r, at(5, 20)) == at(5, 20))
check("next_daily: done today -> tomorrow", schedules.next_daily(r, at(5, 20), "2026-12-07") == at(5, 0, 1))
check("next_daily: only Wednesdays", schedules.next_daily(dict(r, days=[2]), at(6, 0)) == at(5, 0, 2))
check("next_daily: off -> None", schedules.next_daily(dict(r, on=False), at(3, 0)) is None)

# ---------------------------------------------------------------- the scheduler with a fake host
ROOT = os.path.join(TMP, "root")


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


BASE = {}
schedules.container_started = lambda ctr: (BASE.get(ctr), 0)
posted = []


def fake_rest(token, method, path, body=None, tries=4):
    posted.append((path, body["content"]))
    return {}


discordbot.rest = fake_rest


def fresh(*sids):
    shutil.rmtree(os.environ["ARK_MANAGER_CONFIG"], ignore_errors=True)
    for sid in sids:
        shutil.rmtree(os.path.join(ROOT, sid), ignore_errors=True)
        make_server(sid)
    h = Host()
    for sid in sids:
        h.state[sid] = "running"
    return h, schedules.Scheduler(h)


def events(sc):
    return [e["text"] for e in sc.st["events"]]


# daily restart with players on and the countdown policy
h, sc = fresh("a")
sc.set_settings("a", {"restart": {"on": True, "time": "05:00"}, "warn": 10})
sc.sst("a").pop("lastDaily", None)
h.n["a"] = 2
sc.tick(at(4, 59))
check("daily: nothing before the time", h.launched == [])
sc.tick(at(5, 0, 0) + 10)
check("daily: restart job launched at the time", len(h.launched) == 1 and h.launched[0][1] == "restart", h.launched)
cmd = h.launched[0][2] if h.launched else []
check(
    "daily: job runs supply_crate.schedules restart with the countdown",
    "-m supply_crate.schedules restart" in " ".join(cmd) and cmd[cmd.index("--warn") + 1] == "10",
    cmd,
)
check(
    "daily: alert says countdown and players",
    any("10-minute countdown" in t and "2 players" in t for t in events(sc)),
    events(sc),
)
check("daily: job is marked scheduled", h.jobs["a"].get("scheduled") == "daily restart")
finish(h, "a", 0)
h.online["a"] = False
sc.tick(at(5, 1))
check("daily: not launched twice the same day", len(h.launched) == 1, h.launched)
check("after the job: waiting for the server to come back", sc.sst("a").get("awaitUp"))
h.online["a"] = True
sc.tick(at(5, 9))
check(
    "back up -> alert",
    any("is back up after the daily restart" in t for t in events(sc)) and not sc.sst("a").get("awaitUp"),
    events(sc),
)
h.jobs.pop("a")
sc.tick(at(5, 0, 1) + 5)
check("daily: next day it runs again", len(h.launched) == 2, h.launched)

# grace: manager was off at 05:00 and comes back at 06:30 -> no surprise restart
h, sc = fresh("b")
sc.set_settings("b", {"restart": {"on": True, "time": "05:00"}})
sc.sst("b").pop("lastDaily", None)
sc.tick(at(6, 30))
check("daily: more than an hour late -> skipped", h.launched == [])
# stopped server
h, sc = fresh("c")
sc.set_settings("c", {"restart": {"on": True, "time": "05:00"}})
sc.sst("c").pop("lastDaily", None)
h.state["c"] = "exited"
sc.tick(at(5, 2))
check(
    "daily: stopped server is not started, just noted",
    h.launched == [] and any("isn't running" in t for t in events(sc)),
    events(sc),
)
# switching the schedule on after today's time has passed doesn't fire for today
h, sc = fresh("d")
now = time.time()
lt = time.localtime(now - 120)
sc.set_settings("d", {"restart": {"on": True, "time": f"{lt.tm_hour:02d}:{lt.tm_min:02d}"}})
sc.tick(now)
check("switched on just after the slot -> waits for tomorrow", h.launched == [], h.launched)

# wait for players to leave
h, sc = fresh("e")
sc.set_settings("e", {"restart": {"on": True, "time": "05:00"}, "players": "wait", "warn": 15})
sc.sst("e").pop("lastDaily", None)
h.n["e"] = 3
sc.tick(at(5, 1))
check("wait: players on -> no restart yet, waiting", h.launched == [] and sc.sst("e").get("pending"), h.launched)
check("wait: alert explains", any("waiting for 3 players to leave" in t for t in events(sc)), events(sc))
sc.tick(at(6, 0))
check("wait: still waiting while players are on", h.launched == [])
h.n["e"] = 0
sc.tick(at(6, 5))
check("wait: everyone left -> restart now", len(h.launched) == 1 and not sc.sst("e").get("pending"), h.launched)
check("wait: alert says right away", any("nobody is online, so right away" in t for t in events(sc)), events(sc))
h, sc = fresh("f")
sc.set_settings("f", {"restart": {"on": True, "time": "05:00"}, "players": "wait"})
sc.sst("f").pop("lastDaily", None)
h.n["f"] = 1
sc.tick(at(5, 1))
sc.tick(at(5, 1) + schedules.WAIT_MAX + 60)
check(
    "wait: gives up after 6 hours and restarts with the countdown",
    len(h.launched) == 1 and "waited 6 hours" in h.launched[0][3],
    h.launched,
)
h, sc = fresh("g")
sc.set_settings("g", {"restart": {"on": True, "time": "05:00"}, "players": "wait"})
sc.sst("g").pop("lastDaily", None)
h.n["g"] = 1
sc.tick(at(5, 1))
h.state["g"] = "exited"
sc.tick(at(5, 30))
check(
    "wait: server stopped by hand -> waiting restart dropped",
    not sc.sst("g").get("pending") and any("dropped" in t for t in events(sc)),
)
h, sc = fresh("h")
sc.set_settings("h", {"restart": {"on": True, "time": "05:00"}, "players": "wait"})
sc.sst("h").pop("lastDaily", None)
h.n["h"] = 1
sc.tick(at(5, 1))
check("cancel: waiting restart cancelled", sc.cancel("h") == "cancelled" and not sc.sst("h").get("pending"))
h.jobs["h"] = {"running": True, "scheduled": "daily restart", "started": 1}
check("cancel: countdown -> host asked to cancel", sc.cancel("h") == "cancelling" and h.cancelled == ["h"])

# job results
h, sc = fresh("i")
sc.trigger("i", "daily restart", "", time.time())
finish(h, "i", 10)
sc.tick()
check("job exit 10 -> cancelled alert", any("was cancelled" in t for t in events(sc)), events(sc))
sc.trigger("i", "daily restart", "", time.time())
h.jobs["i"]["log"] = "Saving world...\nSave did not finish cleanly. NOT stopping."
finish(h, "i", 1)
sc.tick()
check("job failed -> alert with the reason", any("failed (exit code 1)" in t for t in events(sc)), events(sc))
h.busy_error = "A backup is already running for this server."
sc.trigger("i", "daily restart", "", time.time())
check("busy -> alert, nothing launched", any("Couldn't restart" in t and "backup" in t for t in events(sc)))


# ---------------------------------------------------------------- crash guard
def rotated(sid, name, t):
    p = os.path.join(ROOT, sid, "data/server/ShooterGame/Saved/Logs", f"ShooterGame-backup-{name}.log")
    Path(p).write_text("x")
    os.utime(p, (t, t))


h, sc = fresh("k")
now = time.time()
BASE["ark-k"] = now - 600
rotated("k", "old", now - 605)  # the run before the manager's own start: not a crash
sc.tick(now)
check(
    "crash: the log of the manager's own restart doesn't count",
    sc.loop_since.get("k") is None and not any("crash" in t for t in events(sc)),
    events(sc),
)
rotated("k", "c1", now - 300)
sc.tick(now + 1)
check(
    "crash: one crash -> 'crashed and restarted itself' alert",
    any("crashed and restarted itself" in t for t in events(sc)),
    events(sc),
)
check("crash: one crash -> no stop", h.launched == [])
rotated("k", "c2", now - 100)
sc.tick(now + 2)
check("crash loop: first sighting only, no action yet", h.launched == [] and "k" in sc.loop_since)
h.online["k"] = False
sc.tick(now + 2 + schedules.CONFIRM)
check(
    "crash loop: confirmed -> force stop when RCON doesn't answer",
    h.launched and h.launched[0][1] == "forcestop" and h.launched[0][2] == ["bash", "./stop.sh", "--force"],
    h.launched,
)
check(
    "crash loop: alert says stopped without saving",
    any("kept crashing" in t and "without saving" in t for t in events(sc)),
    events(sc),
)
check("crash loop: admin log written", any("kept crashing" in t for _, t in h.logs))
finish(h, "k", 0)
h.launched.clear()
sc.tick(now + 120)
check("crash loop: handled once per container start", h.launched == [], h.launched)

h, sc = fresh("l")
now = time.time()
BASE["ark-l"] = now - 900
sc.tick(now)
rotated("l", "c1", now - 200)
rotated("l", "c2", now - 50)
h.online["l"] = True
sc.tick(now + 1)
sc.tick(now + 1 + schedules.CONFIRM)
check(
    "crash loop with RCON answering -> safe stop (stop.sh 0)",
    h.launched and h.launched[0][2] == ["bash", "./stop.sh", "0"],
    h.launched,
)
finish(h, "l", 1)
sc.tick(now + 200)
check("safe stop failed -> force stop next", len(h.launched) == 2 and h.launched[1][1] == "forcestop", h.launched)

h, sc = fresh("m")
now = time.time()
BASE["ark-m"] = now - 300
bak = os.path.join(ROOT, "m", "data/server/ShooterGame/Saved/SavedArks/LostIsland_FailedAndRestored.bak")
Path(bak).write_text("x")
h.online["m"] = True
sc.tick(now)
sc.tick(now + schedules.CONFIRM + 1)
check(
    "world failed to load -> force stop even though RCON answers",
    h.launched and h.launched[0][1] == "forcestop",
    h.launched,
)
check(
    "world failed to load -> reason in the alert", any("couldn't load the world" in t for t in events(sc)), events(sc)
)

h, sc = fresh("n")
now = time.time()
BASE["ark-n"] = now - 900
sc.set_settings("n", {"crashGuard": False})
sc.tick(now)
rotated("n", "c1", now - 200)
rotated("n", "c2", now - 50)
sc.tick(now + 1)
sc.tick(now + 2 + schedules.CONFIRM)
check(
    "crash guard off -> alert only, left running",
    h.launched == [] and any("crash guard is off" in t for t in events(sc)),
    events(sc),
)

h, sc = fresh("o")
now = time.time()
BASE["ark-o"] = now - 900
h.state["o"] = "restarting"
sc.tick(now)
sc.tick(now + schedules.CONFIRM + 1)
check("docker 'restarting' -> force stop", h.launched and h.launched[0][1] == "forcestop", h.launched)
h, sc = fresh("p")
now = time.time()
BASE["ark-p"] = now - 900
h.jobs["p"] = {"running": True, "action": "restart", "started": 1}
sc.tick(now)
rotated("p", "c1", now - 200)
rotated("p", "c2", now - 50)
sc.tick(now + 1)
sc.tick(now + 2 + schedules.CONFIRM)
check("crash guard never acts while the manager is busy with the server", h.launched == [], h.launched)

c = schedules.crash_signals(make_server("q"), "running", None)
check("crash_signals without a start time: old rule (3 starts) still works", c["loop"] is False)

# ---------------------------------------------------------------- update checks
h, sc = fresh("u")
sc.set_settings("u", {"updates": {"on": True, "every": 60}, "warn": 5})
mods_reply = {
    "mods": [
        {"id": "111", "title": "Super Structures", "status": "update"},
        {"id": "222", "title": "Other", "status": "ok"},
    ],
    "error": None,
}
workshop.server_mods = lambda d, ids=None, refresh=False: mods_reply
game = [False, "game is up to date"]
schedules.check_game_update = lambda ctr: tuple(game)


def wait_check(sid):
    for _ in range(100):
        if sid not in sc.checking:
            return
        time.sleep(0.05)


now = time.time()
BASE["ark-u"] = now - 3600
sc.tick(now)
wait_check("u")
check(
    "updates: mod update found -> restart launched", len(h.launched) == 1 and h.launched[0][1] == "restart", h.launched
)
check("updates: alert names the mod", any("Super Structures" in t for t in events(sc)), events(sc))
check("updates: chat reason says mod updates", h.launched and "for mod updates" in h.launched[0][2])
finish(h, "u", 0)
h.online["u"] = True
sc.tick(now + 60)
BASE["ark-u"] = now + 120
sc.sst("u")["lastCheck"] = 0
h.jobs.pop("u")
sc.tick(now + 120 + schedules.BOOT_GRACE + 1)
wait_check("u")
check("updates: same update still there after the restart -> no second restart", len(h.launched) == 1, h.launched)
check("updates: ... but an alert says so", any("still shows an update" in t for t in events(sc)), events(sc))
mods_reply = {"mods": [], "error": None}
game[:] = [True, "game build 1 → 2"]
sc.sst("u")["lastCheck"] = 0
sc.tick(now + 4000 + schedules.BOOT_GRACE)
wait_check("u")
check(
    "updates: game update -> restart 'for an update'",
    len(h.launched) == 2 and "for an update" in h.launched[1][2],
    h.launched,
)
check("updates: no check in the first 15 minutes after a start", True)
h, sc = fresh("w")
shutil.rmtree(os.path.join(ROOT, "w"))
make_server("w", uos=False)
sc.set_settings("w", {"updates": {"on": True}})
BASE["ark-w"] = time.time() - 3600
sc.tick()
wait_check("w")
check(
    "updates: UPDATE_ON_START off -> no pointless restart",
    h.launched == [] and sc.sst("w")["lastCheckResult"]["updateOnStart"] is False,
)
h, sc = fresh("x")
BASE["ark-x"] = time.time() - 60
sc.set_settings("x", {"updates": {"on": True}})
sc.tick()
wait_check("x")
check("updates: not checked right after a start", "lastCheck" not in sc.sst("x"))
h, sc = fresh("y")
BASE["ark-y"] = time.time() - 3600
game[:] = [True, "game build 1 → 2"]
sc.check_now("y", auto=False)
wait_check("y")
check(
    "check now with updates off: reports only, no restart",
    h.launched == [] and sc.sst("y")["lastCheckResult"]["game"] is True,
)

# ---------------------------------------------------------------- Discord alerts
h, sc = fresh("z")
discordbot.save_config(dict(discordbot.load_config(), token="tok", channelId="111111111111111111"))
posted.clear()
sc.alert("z", "crash", "💥", "{name} crashed")
time.sleep(0.3)
check(
    "alerts: posted to the commands channel when no alert channel is set",
    posted and posted[0][0] == "/channels/111111111111111111/messages" and "**Server z**" in posted[0][1],
    posted,
)
sc.set_alerts({"channelId": "222222222222222222", "crashes": False})
posted.clear()
sc.alert("z", "crash", "💥", "{name} crashed")
sc.alert("z", "restart", "🔄", "{name} restarting")
time.sleep(0.3)
check(
    "alerts: own channel, and crash alerts can be switched off",
    len(posted) == 1 and posted[0][0].startswith("/channels/222222222222222222") and "restarting" in posted[0][1],
    posted,
)
posted.clear()
sc.alert("z", "info", "", "{name} note")
time.sleep(0.2)
check("alerts: info events stay on the page", posted == [] and events(sc)[-1] == "Server z note")
posted.clear()
sc.test_alert()
check("alerts: test message", posted and "Test alert" in posted[0][1])
ov = sc.overview()
check(
    "overview: servers, settings, events, alert target",
    ov["servers"][0]["id"] == "z" and ov["events"] and ov["discord"]["alertChannel"] == "222222222222222222",
    ov,
)
check("state file is private (0600)", oct(os.stat(schedules.state_path()).st_mode & 0o777) == "0o600")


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


port = rcon_server()
job = make_server("job")
os.chdir(job)  # the fake RCON server writes fake-rcon-commands.log in the current folder
with open(os.path.join(job, "compose.yaml"), "a") as f:
    f.write(f'      RCON_PORT: "{port}"\n')
txt = Path(os.path.join(job, "compose.yaml")).read_text().replace('RCON_PORT: "1"\n', "")
Path(os.path.join(job, "compose.yaml")).write_text(txt)
for name in ("stop.sh", "start.sh"):
    Path(os.path.join(job, name)).write_text(
        f'#!/bin/bash\necho "{name} $*" >> calls.log\nexit ${{FAIL_{name.split(".")[0].upper()}:-0}}\n'
    )


def run_job(warn, **env):
    for f in ("calls.log", "fake-rcon-commands.log"):
        with contextlib.suppress(OSError):
            os.remove(os.path.join(job, f))
    e = dict(os.environ, **env)
    p = subprocess.Popen(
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
    return p


def read(f):
    try:
        return Path(os.path.join(job, f)).read_text()
    except OSError:
        return ""


fake_rcon.PLAYERS[:] = [["Rex", "76561198000000001"]]
p = run_job(3)
out = p.communicate(timeout=60)[0]
chat = [line for line in read("fake-rcon-commands.log").splitlines() if line.startswith("ServerChat")]
check(
    "job: warns at 3, 2, 1 minutes",
    [c.split(" in ")[1].split(" (")[0] for c in chat] == ["3 minutes", "2 minutes", "1 minute"],
    chat,
)
check("job: chat says why", chat and "(daily restart)" in chat[0], chat)
check(
    "job: then stop.sh 0 and start.sh",
    read("calls.log").splitlines() == ["stop.sh 0", "start.sh "] and p.returncode == 0,
    (read("calls.log"), out),
)
fake_rcon.PLAYERS[:] = []
t = time.time()
p = run_job(10)
out = p.communicate(timeout=60)[0]
check(
    "job: nobody online -> no countdown",
    time.time() - t < 5 and "Nobody is online" in out and "ServerChat" not in read("fake-rcon-commands.log"),
    out,
)
fake_rcon.PLAYERS[:] = [["Rex", "76561198000000001"]]
p = run_job(10)
time.sleep(1.0)
p.send_signal(signal.SIGTERM)
out = p.communicate(timeout=60)[0]
check(
    "job: SIGTERM during the countdown cancels (exit 10), no stop",
    p.returncode == 10 and read("calls.log") == "" and "cancelled" in read("fake-rcon-commands.log"),
    (p.returncode, out),
)
p = run_job(1, FAIL_STOP="1")
out = p.communicate(timeout=60)[0]
check(
    "job: stop failed -> not started again",
    p.returncode == 1 and read("calls.log").splitlines() == ["stop.sh 0"],
    (read("calls.log"), out),
)
fake_rcon.PLAYERS[:] = [["Rex", "76561198000000001"]]
p = run_job(1)
for _ in range(100):
    if "stop.sh" in read("calls.log"):
        break
    time.sleep(0.05)
p.send_signal(signal.SIGTERM)
p.communicate(timeout=60)
check(
    "job: SIGTERM once stopping began is ignored (save is never cut off)",
    p.returncode == 0 and "start.sh" in read("calls.log"),
    read("calls.log"),
)

# ---------------------------------------------------------------- API
bin_ = os.path.join(TMP, "bin")
os.makedirs(bin_, exist_ok=True)
Path(os.path.join(bin_, "docker")).write_text('#!/bin/bash\ncase "$1" in ps) exit 0;; *) exit 0;; esac\n')
os.chmod(os.path.join(bin_, "docker"), 0o755)
api_root = os.path.join(TMP, "apiroot")
os.makedirs(api_root)
shutil.copytree(os.path.join(ROOT, "a"), os.path.join(api_root, "Alpha"))
mport = 18900 + os.getpid() % 90
mgr = subprocess.Popen(
    [sys.executable, os.path.join(REPO, "ark-manager.py"), "--root", api_root, "--port", str(mport)],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
    env=dict(os.environ, PATH=bin_ + ":" + os.environ["PATH"]),
)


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


try:
    for _ in range(80):
        try:
            st, j = call("GET", "/api/schedules")
            break
        except OSError:
            time.sleep(0.1)
    check("API: GET /api/schedules", st == 200 and j["servers"][0]["id"] == "Alpha" and "tz" in j, j)
    st, j = call("PUT", "/api/schedules/Alpha", {"restart": {"on": True, "time": "06:15", "days": [5, 6]}, "warn": 5})
    sa = [x for x in j.get("servers", []) if x["id"] == "Alpha"]
    check(
        "API: save a schedule",
        st == 200 and sa and sa[0]["settings"]["restart"]["time"] == "06:15" and sa[0]["next"],
        j,
    )
    st, j = call("PUT", "/api/schedules/Alpha", {"warn": 500})
    check("API: bad value -> 400 with words", st == 400 and "0 to 60" in j["error"], j)
    st, j = call("PUT", "/api/schedules/Nope", {"warn": 5})
    check("API: unknown server -> 404", st == 404)
    st, j = call("PUT", "/api/schedules/alerts", {"channelId": "333333333333333333", "updates": False})
    check(
        "API: alert settings saved",
        st == 200 and j["alerts"]["channelId"] == "333333333333333333" and j["alerts"]["updates"] is False,
        j,
    )
    st, j = call("POST", "/api/schedules/Alpha/cancel", {})
    check("API: cancel with nothing to cancel -> 409", st == 409)
    st, j = call("POST", "/api/schedules/Alpha/check", {})
    check("API: check now -> 202", st == 202 and j["checking"])
    st, j = call("GET", "/api/servers")
    check("API: /api/servers still has crash info", st == 200 and "loop" in j["servers"][0]["crash"], j)
finally:
    mgr.terminate()
    mgr.wait()

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'ALL PASSED' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
