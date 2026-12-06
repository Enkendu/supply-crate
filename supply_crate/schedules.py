"""Schedules, update restarts and the crash guard for Supply Crate. Python 3 standard library only.

Runs inside the manager (a background thread that looks at every server every 30 seconds):
  - Daily restart at a set time (and days). A restart also installs game and mod updates, because the
    container updates before every start (UPDATE_ON_START: "true" in compose.yaml).
  - Restart when an update comes out: mod updates are seen on the Steam Workshop (no key needed), game updates
    are asked from arkmanager inside the container (arkmanager checkupdate).
  - Every restart has an in-game countdown that skips ahead when nobody is online. When players are on, it can
    instead wait until everyone has left (at most WAIT_MAX, then it restarts with the countdown).
  - Crash guard: a server that keeps crashing (the game ended by itself 2+ times in 20 minutes since the
    container started, ARK couldn't load the world, or Docker keeps restarting the container) is stopped and an
    alert goes out. Without saving when the world didn't load (a save could write the fallback world over yours).
  - Alerts are listed on the manager's Schedules page and, if a Discord bot token is saved, posted in a channel.

The restart itself runs as a normal manager job (it shows up in the Server log):
    python3 -m supply_crate.schedules restart <server-folder> [--warn 15] [--reason "for a game update"]
Settings: ~/.config/ark-server-manager/schedules.json, state: schedules-state.json (both 0600).
"""

import argparse
import contextlib
import datetime
import json
import logging
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol, TypedDict

from . import StrPath, discordbot, launchline, module_command, workshop
from . import rcon as rconlib
from .interfaces import Clock, DiscordApi, Docker, Job, JobExtra, Rcon, Steam, SystemClock
from .settings import load_settings

logger = logging.getLogger(__name__)

WAIT_MAX = 6 * 3600  # longest wait for players to leave before restarting anyway
DAILY_GRACE = 60 * 60  # a daily restart still happens if the manager was busy / off for up to an hour
UP_TIMEOUT = 45 * 60  # how long to wait for a restarted server to answer again
BOOT_GRACE = 15 * 60  # no update checks in the first 15 minutes after a start (it just updated)
CRASH_WINDOW = 20 * 60
CRASH_ENDS = 2  # game ended by itself this often in the window (container start known) = crash loop
CRASH_RUNS_NO_BASE = 3  # without the container start time: rotated logs in the window (old rule)
EXIT_CANCELLED = 10  # exit code of a scheduled restart cancelled during its countdown
STOPPED_GRACE = 120  # seconds a restarted server may stay stopped before that is reported
DOCKER_RESTARTS = 2  # Docker restarted the container this often = crash loop
NAMES_SHOWN = 6  # mod names listed in one alert
CONFIRM = 50  # a crash loop must still be there this many seconds later before the guard acts
CRASH_LOG_LINES = 12  # a crash alert shows this many of the last lines of the server log ...
CRASH_LOG_CHARS = 1200  # ... at most this long in all (a Discord message holds 2,000 characters)
CRASH_LOG_LINE_CHARS = 200  # each line cut to this length
FENCE = "`" * 3  # a Discord code block
EVERY_CHOICES = (30, 60, 120, 240)
WARN_POINTS = {60, 45, 30, 20, 15, 10, 5, 4, 3, 2, 1}
ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


# ---------------------------------------------------------------- settings and state files
def config_path() -> Path:
    """Path of the schedule settings file."""
    return load_settings().config_dir / "schedules.json"


def state_path() -> Path:
    """Path of the scheduler's state file (pending restarts, last checks, events)."""
    return load_settings().config_dir / "schedules-state.json"


def _read_json(path: Path) -> dict[str, Any]:
    """A JSON object from a file ({} if missing, unreadable or not an object)."""
    try:
        with path.open(encoding="utf-8") as f:
            j = json.load(f)
        return j if isinstance(j, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path: Path, obj: object) -> None:
    """Write OBJ as JSON, atomically, readable only by the user (0600)."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)
    tmp.chmod(0o600)
    tmp.replace(path)


class RestartSettings(TypedDict):
    """The daily restart: on or off, its time ("05:00") and its days (0 = Monday)."""

    on: bool
    time: str
    days: list[int]


class UpdateSettings(TypedDict):
    """The automatic update check: on or off, and every how many minutes."""

    on: bool
    every: int


class ServerSchedule(TypedDict):
    """One server's schedule settings."""

    restart: RestartSettings
    updates: UpdateSettings
    warn: int  # countdown minutes before a scheduled restart
    players: str  # with players online: "countdown" (restart after it) or "wait" (until they leave)
    crashGuard: bool


class Alerts(TypedDict):
    """Where alerts go (a Discord channel ID, "" for the bot's channel) and which kinds are on."""

    channelId: str
    crashes: bool
    restarts: bool
    updates: bool
    starts: bool
    stops: bool
    manualRestarts: bool


class ScheduleConfig(TypedDict):
    """The settings file: every server's schedule and the alert settings."""

    servers: dict[str, ServerSchedule]
    alerts: Alerts


class CrashSignals(TypedDict):
    """Signs of a crash loop (see crash_signals)."""

    loop: bool
    runs: int  # game starts in the last CRASH_WINDOW seconds
    crashes: int  # of those, runs that ended by themselves since the container started
    ends: list[tuple[str, float]]  # rotated logs written since the container started: (name, time)
    failedLoad: bool
    lastSave: float | None
    since: float | None
    restarts: int


class ModUpdate(TypedDict):
    """A mod with an update waiting."""

    id: str
    title: str


class UpdateCheck(TypedDict):
    """What an update check found: game (None: couldn't tell) and mod updates, and whether a restart installs them."""

    at: float
    game: bool | None
    gameText: str
    mods: list[ModUpdate]
    error: str | None
    updateOnStart: bool


class Pending(TypedDict):
    """A restart waiting for the players to leave."""

    reason: str
    chat: str
    since: float
    players: int


class ActiveRestart(TypedDict):
    """A restart job this scheduler started and follows."""

    started: float
    reason: str
    at: float


class AwaitUp(TypedDict):
    """After a restart: waiting for the server to answer again."""

    since: float
    reason: str


class GuardJob(TypedDict):
    """The crash guard's stop job; FORCE: without saving."""

    started: float
    force: bool


class CrashStop(TypedDict):
    """When and why the crash guard stopped the server."""

    at: float
    force: bool
    why: str


class ServerState(TypedDict, total=False):
    """One server's scheduler state, kept in the state file across manager restarts."""

    pending: Pending
    active: ActiveRestart
    awaitUp: AwaitUp
    guardJob: GuardJob
    crashStop: CrashStop
    lastDaily: str  # the day (YYYY-MM-DD) the daily restart last ran or was skipped
    lastCheck: float
    lastCheckResult: UpdateCheck
    lastUpdateKey: str  # the update the server last restarted for
    lastUpdateAt: float
    stuckKey: str  # the update already reported as not installed by its restart
    loopHandled: str  # the crash loop already handled (container start time)


class _EventFields(TypedDict):
    """One line of the Schedules page's event list."""

    t: float
    sid: str
    name: str
    kind: str
    text: str


class Event(_EventFields, total=False):
    """One line of the Schedules page's event list; a crash also has the end of the server log."""

    log: list[str]


class SchedulerState(TypedDict):
    """The state file: every server's state and the recent events."""

    servers: dict[str, ServerState]
    events: list[Event]


def defaults() -> ServerSchedule:
    """Schedule settings for a server that has none yet (everything off except the crash guard)."""
    return {
        "restart": {"on": False, "time": "05:00", "days": [0, 1, 2, 3, 4, 5, 6]},
        "updates": {"on": False, "every": 60},
        "warn": 15,
        "players": "countdown",
        "crashGuard": True,
    }


ALERT_DEFAULTS: Alerts = {
    "channelId": "",
    "crashes": True,
    "restarts": True,
    "updates": True,
    "starts": True,
    "stops": True,
    "manualRestarts": True,
}
# Manual start / stop / restart (manager page or Discord bot): alert kind, emoji, text when done, text when it failed.
ACTION_ALERTS = {
    "start": ("start", "▶️", "{name} was started{by}. Players can join in a few minutes.", "Couldn't start {name}{by}"),
    "stop": ("stop", "⏹️", "{name} was stopped{by}.", "Couldn't stop {name}{by}"),
    "forcestop": ("stop", "⏹️", "{name} was force-stopped{by}.", "Couldn't force-stop {name}{by}"),
    "restart": (
        "manual",
        "🔄",
        "{name} was restarted{by}. Players can join again in a few minutes.",
        "Couldn't restart {name}{by}",
    ),
}


def _normalize_restart(restart: RestartSettings, r: dict[str, Any]) -> None:
    """Apply the daily-restart part R of a settings change to RESTART."""
    if "on" in r:
        restart["on"] = bool(r["on"])
    if "time" in r:
        m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(r["time"]).strip())
        if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
            raise ValueError("Give the restart time as hours:minutes, for example 05:00.")
        restart["time"] = f"{int(m.group(1)):02d}:{m.group(2)}"
    if "days" in r:
        restart["days"] = sorted({int(x) for x in (r["days"] or []) if str(x).isdigit() and 0 <= int(x) <= 6})


def _normalize_updates(updates: UpdateSettings, u: dict[str, Any]) -> None:
    """Apply the update-check part U of a settings change to UPDATES."""
    if "on" in u:
        updates["on"] = bool(u["on"])
    if "every" in u:
        e = int(u["every"]) if str(u["every"]).isdigit() else 0
        if e not in EVERY_CHOICES:
            raise ValueError(f"Check for updates every {', '.join(map(str, EVERY_CHOICES))} minutes.")
        updates["every"] = e


def _warn_minutes(value: object) -> int:
    """The countdown in minutes (0 to 60) from the page's value; ValueError otherwise."""
    try:
        w = int(value)  # type: ignore[call-overload]  # anything from the page; int() decides
    except (TypeError, ValueError):
        w = -1
    if not 0 <= w <= 60:
        raise ValueError("The countdown is 0 to 60 minutes.")
    return w


def normalize(data: object, base: ServerSchedule | None = None) -> ServerSchedule:
    """Settings for one server from the page (partial is fine); raises ValueError with a readable message."""
    s: ServerSchedule = json.loads(json.dumps(base or defaults()))
    data = data if isinstance(data, dict) else {}
    if isinstance(data.get("restart"), dict):
        _normalize_restart(s["restart"], data["restart"])
    if isinstance(data.get("updates"), dict):
        _normalize_updates(s["updates"], data["updates"])
    if "warn" in data:
        s["warn"] = _warn_minutes(data["warn"])
    if "players" in data:
        if data["players"] not in ("countdown", "wait"):
            raise ValueError("players must be 'countdown' or 'wait'")
        s["players"] = data["players"]
    if "crashGuard" in data:
        s["crashGuard"] = bool(data["crashGuard"])
    if s["restart"]["on"] and not s["restart"]["days"]:
        raise ValueError("Pick at least one day for the daily restart (or switch it off).")
    return s


def normalize_alerts(data: object, base: Alerts | None = None) -> Alerts:
    """Alert settings from the page merged into BASE; raises ValueError for a bad channel ID."""
    a = Alerts(**(base or ALERT_DEFAULTS))
    data = data if isinstance(data, dict) else {}
    if "channelId" in data:
        ch = re.sub(r"[<#>]", "", str(data["channelId"] or "")).strip()
        if ch and not discordbot.SNOWFLAKE.fullmatch(ch):
            raise ValueError(
                "That isn't a Discord channel ID (a long number, 17 to 20 digits). "
                "Right-click the channel → Copy Channel ID."
            )
        a["channelId"] = ch
    for k in ("crashes", "restarts", "updates", "starts", "stops", "manualRestarts"):
        if k in data:
            a[k] = bool(data[k])
    return a


def load() -> ScheduleConfig:
    """All schedule settings: {"servers": {sid: settings}, "alerts": {...}}; bad entries fall back to defaults."""
    j = _read_json(config_path())
    out: ScheduleConfig = {"servers": {}, "alerts": Alerts(**ALERT_DEFAULTS)}
    for sid, s in (j.get("servers") or {}).items():
        try:
            out["servers"][sid] = normalize(s)
        except (ValueError, TypeError):
            out["servers"][sid] = defaults()
    with contextlib.suppress(ValueError):
        out["alerts"] = normalize_alerts(j.get("alerts"))
    return out


# ---------------------------------------------------------------- facts about a server
def container_started(ctr: str) -> tuple[float | None, int]:
    """(container start time as epoch or None, Docker restart count)."""
    try:
        r = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.StartedAt}} {{.RestartCount}}", ctr],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None, 0
    parts = r.stdout.split() if r.returncode == 0 else []
    if len(parts) != 2:
        return None, 0
    m = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?Z", parts[0])
    if not m or parts[0].startswith("0001"):
        return None, 0
    t = datetime.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc).timestamp()
    t += float("0" + (m.group(2) or ".0")[:7])
    return t, int(parts[1]) if parts[1].isdigit() else 0


def crash_signals(
    d: StrPath, state: str | None, base: float | None = None, now: float | None = None, restarts: int = 0
) -> CrashSignals:
    """Signs of a crash loop.

    ARK renames ShooterGame.log at every game start, keeping the file time, so a rotated
    log written after the container started = a game run that ended by itself (a crash; arkmanager restarted it).
    A fresh <Map>_FailedAndRestored.bak = ARK couldn't load the world.
    """
    now = now or time.time()
    out: CrashSignals = {
        "loop": False,
        "runs": 0,
        "crashes": 0,
        "ends": [],
        "failedLoad": False,
        "lastSave": None,
        "since": base,
        "restarts": restarts,
    }
    saved = Path(d, "data", "server", "ShooterGame", "Saved")
    mp = launchline.map_name(d)
    with contextlib.suppress(OSError):
        out["lastSave"] = (saved / "SavedArks" / f"{mp}.ark").stat().st_mtime
    if state not in ("running", "restarting"):
        return out
    start = now - CRASH_WINDOW
    try:
        for log in (saved / "Logs").iterdir():
            n = log.name
            if not n.startswith("ShooterGame-backup-"):
                continue
            t = log.stat().st_mtime
            if t >= start:
                out["runs"] += 1
            if base and t > base + 5:
                out["ends"].append((n, t))
    except OSError:
        pass
    out["crashes"] = sum(1 for _, t in out["ends"] if t >= start)
    try:
        t = (saved / "SavedArks" / f"{mp}_FailedAndRestored.bak").stat().st_mtime
        out["failedLoad"] = t >= start and (not base or t > base)
    except OSError:
        pass
    loop = out["crashes"] >= CRASH_ENDS if base else out["runs"] >= CRASH_RUNS_NO_BASE
    out["loop"] = bool(
        loop
        or out["failedLoad"]
        or state == "restarting"
        or (restarts >= DOCKER_RESTARTS and base and now - base < CRASH_WINDOW)
    )
    return out


def log_tail(path: StrPath, lines: int = CRASH_LOG_LINES) -> list[str]:
    """The last LINES lines of a game log, each at most CRASH_LOG_LINE_CHARS long and CRASH_LOG_CHARS in all.

    Empty lines and control characters are left out; [] when the log can't be read.
    """
    try:
        with Path(path).open("rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 64 * 1024))
            raw = f.read()
    except OSError:
        return []
    text = raw.decode("utf-8", errors="replace").lstrip("\ufeff")
    clean = [re.sub(r"[\x00-\x1f\x7f]", "", line).strip() for line in text.splitlines()]
    out = [line[:CRASH_LOG_LINE_CHARS] for line in clean if line][-lines:]
    while out and sum(len(line) + 1 for line in out) > CRASH_LOG_CHARS:
        out.pop(0)
    return out


def crash_log(d: StrPath, ends: list[tuple[str, float]]) -> list[str]:
    """The end of the log of the newest game run that ended by itself (ENDS), else of the current log."""
    logs = Path(d, "data", "server", "ShooterGame", "Saved", "Logs")
    name = max(ends, key=lambda e: e[1])[0] if ends else "ShooterGame.log"
    return log_tail(logs / name)


def discord_log_block(lines: list[str]) -> str:
    """Log lines as a code block for a Discord message ("" without lines)."""
    if not lines:
        return ""
    body = "\n".join(lines).replace(FENCE, "'" * 3)
    return f"\nLast lines of the server log:\n{FENCE}\n{body}\n{FENCE}"


def check_game_update(ctr: str) -> tuple[bool | None, str]:
    """(True/False/None, words): asks arkmanager inside the running container. None = couldn't tell."""
    try:
        r = subprocess.run(
            ["docker", "exec", "-u", "steam", ctr, "arkmanager", "checkupdate", "@main"],
            check=False,
            capture_output=True,
            text=True,
            timeout=300,
        )
    except subprocess.TimeoutExpired:
        return None, "arkmanager took too long to answer"
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"Couldn't ask arkmanager: {e}"
    out = ANSI.sub("", r.stdout + r.stderr)
    cur = re.search(r"Current version:\s*(\S+)", out)
    av = re.search(r"Available version:\s*(\S+)", out)
    if re.search(r"needs to be restarted in order to receive", out, re.I):
        return True, (f"game build {cur.group(1)} → {av.group(1)}" if cur and av else "a game update")
    if re.search(r"up to date", out, re.I):
        return False, "game is up to date"
    last = [line.strip() for line in out.splitlines() if line.strip()]
    return None, (last[-1][:200] if last else f"arkmanager exited with {r.returncode}")


def _loop_reasons(sig: CrashSignals, state: str | None, restarts: int) -> str:
    """Why the server looks stuck in a crash loop, for the alert."""
    why = []
    if state == "restarting" or restarts >= DOCKER_RESTARTS:
        why.append("Docker keeps restarting the container")
    if sig["crashes"]:
        why.append(f"the game crashed {sig['crashes']} times in 20 minutes")
    elif sig["runs"] >= CRASH_RUNS_NO_BASE:
        why.append(f"the game started {sig['runs']} times in 20 minutes")
    if sig["failedLoad"]:
        why.append("ARK couldn't load the world (it wrote a FailedAndRestored.bak)")
    return "; ".join(why) or "it keeps crashing"


def _update_text(res: UpdateCheck) -> str:
    """What an update check RES found, for the alert: the game's text and the updated mods' names."""
    what = []
    if res["game"]:
        what.append(res["gameText"])
    if res["mods"]:
        names = [m["title"] for m in res["mods"]]
        what.append(
            ("mod update: " if len(names) == 1 else "mod updates: ")
            + ", ".join(names[:NAMES_SHOWN])
            + (f" and {len(names) - NAMES_SHOWN} more" if len(names) > NAMES_SHOWN else "")
        )
    return "; ".join(what)


class DockerCli:
    """The real Docker, asked with the docker command (see interfaces.Docker)."""

    def container_started(self, ctr: str) -> tuple[float | None, int]:
        """(container start time as epoch or None, Docker restart count)."""
        return container_started(ctr)

    def check_game_update(self, ctr: str) -> tuple[bool | None, str]:
        """Whether a game update is out (see check_game_update)."""
        return check_game_update(ctr)


def update_on_start(d: StrPath) -> bool:
    """True when the container updates the game before every start (compose.yaml UPDATE_ON_START)."""
    try:
        comp = Path(d, "compose.yaml").read_text(encoding="utf-8")
    except OSError:
        return False
    m = re.search(r"^\s*UPDATE_ON_START:\s*\"?(\w+)", comp, re.M)
    return bool(m and m.group(1).lower() == "true")


def next_daily(r: RestartSettings, now: float, last_daily: str | None = None) -> float | None:
    """Epoch of the next daily restart, or None."""
    if not r.get("on") or not r.get("days"):
        return None
    h, m = map(int, r["time"].split(":"))
    here = datetime.datetime.fromtimestamp(now)
    for i in range(8):
        day = (here + datetime.timedelta(days=i)).date()
        if day.weekday() not in r["days"]:
            continue
        slot = datetime.datetime.combine(day, datetime.time(h, m)).timestamp()
        if i == 0 and (str(day) == last_daily or now >= slot + DAILY_GRACE):
            continue
        return max(slot, now) if i == 0 else slot
    return None


def fmt_time(t: float | None, now: float | None = None) -> str:
    """This PC's clock: '05:00' today, otherwise 'Sat 7 Dec 05:00'."""
    if not t:
        return ""
    now = now or time.time()
    lt = time.localtime(t)
    if time.strftime("%Y-%m-%d", lt) == time.strftime("%Y-%m-%d", time.localtime(now)):
        return time.strftime("%H:%M", lt)
    return time.strftime("%a ", lt) + str(lt.tm_mday) + time.strftime(" %b %H:%M", lt)


# ---------------------------------------------------------------- the scheduler thread
class SchedulerHost(Protocol):
    """What the Scheduler needs from the manager (web/host.py's Host; fakes in the tests)."""

    def servers(self) -> list[str]:
        """Ids of all servers."""

    def folder(self, sid: str) -> Path:
        """The server's folder."""

    def name(self, sid: str) -> str:
        """The server's name, as shown on the page and in alerts."""

    def container(self, sid: str) -> str | None:
        """The server's Docker container name, or None."""

    def states(self) -> dict[str, str | None]:
        """{sid: container state} for every server."""

    def job(self, sid: str) -> Job | None:
        """The server's running job, or None."""

    def launch(self, sid: str, action: str, cmd: list[str], note: str, extra: JobExtra) -> Job:
        """Start a job for the server and return it; raises RuntimeError if it can't start."""

    def players(self, sid: str) -> tuple[bool, int]:
        """(whether the server answered, how many players are online)."""

    def cancel(self, sid: str) -> bool:
        """Cancel the server's running job; False if there was none."""

    def admin_log(self, sid: str, text: str) -> object:
        """Add a line to the server's admin log."""


class Scheduler:
    """Runs the schedules, update checks and crash guard for every server.

    Args:
        host: the manager's side (see SchedulerHost).
        log: where to write log lines (this module's logger if None).
        docker, discord, steam, clock: the outside world (see interfaces); the real ones unless given.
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
    ) -> None:
        self.host = host
        self.docker: Docker = docker or DockerCli()
        self.discord: DiscordApi = discord or discordbot.DiscordRest()
        self.steam: Steam = steam or workshop.SteamWorkshop()
        self.clock: Clock = clock or SystemClock()
        self._log = log or logger.info
        self.tick_seconds = load_settings().schedule_tick
        self.lock = threading.RLock()
        # server id -> container start time (epoch) last seen; the manager's crash signs use it too
        self.bases: dict[str, float | None] = {}
        self.cfg = load()
        st = _read_json(state_path())
        servers, events = st.get("servers"), st.get("events")
        self.st: SchedulerState = {
            "servers": servers if isinstance(servers, dict) else {},
            "events": events if isinstance(events, list) else [],
        }
        # sid -> rotated logs already reported (not saved: re-learned at start)
        self.seen: dict[str, set[str]] = {}
        self.loop_since: dict[str, float] = {}
        self.checking: set[str] = set()
        self.stop_flag = threading.Event()
        self.thread: threading.Thread | None = None

    # ---------- settings
    def settings(self, sid: str) -> ServerSchedule:
        """One server's schedule settings (defaults if none are saved)."""
        return self.cfg["servers"].get(sid) or defaults()

    def set_settings(self, sid: str, data: object) -> ServerSchedule:
        """Check and save one server's settings from the page; returns them. Raises ValueError."""
        with self.lock:
            s = normalize(data, self.settings(sid))
            self.cfg["servers"][sid] = s
            _write_json(config_path(), self.cfg)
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
            _write_json(config_path(), self.cfg)
            return self.cfg["alerts"]

    def sst(self, sid: str) -> ServerState:
        """One server's mutable state dict (created empty on first use)."""
        return self.st["servers"].setdefault(sid, {})

    def save_state(self) -> None:
        """Write the state file (keeping the last 150 events); errors are logged, not raised."""
        with self.lock:
            self.st["events"] = self.st["events"][-150:]
            try:
                _write_json(state_path(), self.st)
            except OSError as e:
                self._log(f"Couldn't save the schedule state: {e}")

    # ---------- alerts
    def alert_target(self) -> tuple[str, str]:
        """(bot token, alert channel ID): the alert channel, else the bot's command channel."""
        cfg = discordbot.load_config()
        return cfg["token"], self.cfg["alerts"].get("channelId") or cfg.get("channelId") or ""

    def alert(
        self, sid: str, kind: str, emoji: str, text: str, discord_extra: str = "", log: list[str] | None = None
    ) -> None:
        """Record an event (shown on the page) and post it in Discord if alerts of this kind are on.

        kind: crash, restart, update, start, stop, manual (restart), info. text uses {name} for the server's name.
        log: the last lines of the server log (a crash), shown with the event and in Discord.
        """
        name = self.host.name(sid) if sid else ""
        plain = text.replace("{name}", name)
        event: Event = {"t": self.clock.time(), "sid": sid, "name": name, "kind": kind, "text": plain}
        if log:
            event["log"] = log
            discord_extra += discord_log_block(log)
        with self.lock:
            self.st["events"].append(event)
        self.save_state()
        self._log(f"{sid}: {plain}")
        if sid:
            self.host.admin_log(sid, plain)
        want = {
            "crash": "crashes",
            "restart": "restarts",
            "update": "updates",
            "start": "starts",
            "stop": "stops",
            "manual": "manualRestarts",
        }.get(kind)
        if not want or not self.cfg["alerts"].get(want):
            return
        token, ch = self.alert_target()
        if not token or not ch:
            return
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
        except discordbot.DiscordError as e:
            with self.lock:
                self.st["events"].append(
                    {
                        "t": self.clock.time(),
                        "sid": "",
                        "name": "",
                        "kind": "info",
                        "text": f"Couldn't post an alert in Discord: {e}",
                    }
                )
            self.save_state()

    def test_alert(self) -> None:
        """Post a test message in the alert channel. Raises ValueError or discordbot.DiscordError."""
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

    # ---------- loop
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
        self.save_state()

    def tick_server(self, sid: str, state: str | None, now: float) -> None:
        """One server: follow jobs, crash guard, players-left waits, daily restart, update checks."""
        d, ctr = self.host.folder(sid), self.host.container(sid)
        s, ss = self.settings(sid), self.sst(sid)
        base, restarts = self.docker.container_started(ctr) if ctr and state in ("running", "restarting") else (None, 0)
        self.bases[sid] = base
        job = self.host.job(sid)
        busy = bool(job and job["running"])
        self.watch_jobs(sid, ss, job, state, now)
        self.crash_check(sid, d, s, ss, state, base, restarts, busy, now)
        busy = self._busy(sid)
        self._follow_pending(sid, ss, state, busy, now)
        self._daily_restart(sid, s["restart"], ss, state, busy, now)
        if self._update_check_due(sid, s["updates"], ss, state, base, now):
            self.check_now(sid, auto=True)

    def _busy(self, sid: str) -> bool:
        """True while a job (start, stop, restart, ...) runs for the server."""
        job = self.host.job(sid)
        return bool(job and job["running"])

    def _follow_pending(self, sid: str, ss: ServerState, state: str | None, busy: bool, now: float) -> None:
        """A restart waiting for players to leave: drop it when the server stopped, run it when it's empty or late."""
        if state != "running" and ss.get("pending"):  # someone stopped the server by hand: drop what was waiting
            p = ss.pop("pending")
            self.alert(sid, "restart", "⏹️", f"{{name}} was stopped, so the waiting restart ({p['reason']}) is dropped.")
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

    def _daily_restart(
        self, sid: str, r: RestartSettings, ss: ServerState, state: str | None, busy: bool, now: float
    ) -> None:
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
            self.alert(sid, "info", "", "Daily restart skipped: {name} isn't running.")
        elif ss.get("pending"):
            ss["lastDaily"] = today  # a restart is already waiting for players to leave
        elif not busy and not ss.get("active"):
            ss["lastDaily"] = today
            self.trigger(sid, "daily restart", "(daily restart)", now)

    def _update_check_due(
        self, sid: str, u: UpdateSettings, ss: ServerState, state: str | None, base: float | None, now: float
    ) -> bool:
        """True when the automatic update check U is due: running, nothing else going on, and its time has come."""
        return bool(
            u["on"]
            and state == "running"
            and not self._busy(sid)
            and not ss.get("pending")
            and not ss.get("active")
            and not ss.get("awaitUp")
            and sid not in self.checking
            and not (base and now - base < BOOT_GRACE)
            and now - ss.get("lastCheck", 0) >= u["every"] * 60
        )

    # ---------- restarts
    def trigger(self, sid: str, reason: str, chat: str, now: float) -> None:
        """Restart now, or wait for players to leave when the server's setting says so."""
        s, ss = self.settings(sid), self.sst(sid)
        online, n = self.host.players(sid)
        if s["players"] == "wait" and online and n > 0:
            ss["pending"] = {"reason": reason, "chat": chat, "since": now, "players": n}
            self.alert(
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
        s, ss = self.settings(sid), self.sst(sid)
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
            self.alert(sid, "restart", "🔴", f"Couldn't restart {{name}} ({reason}): {e}")
            return
        ss["active"] = {"started": job["started"], "reason": reason, "at": now}
        if warn and players:
            how = f"{warn}-minute countdown in game ({players} player{'s' if players != 1 else ''} online)"
        elif players == 0 or not warn:
            how = "nobody is online, so right away" if players == 0 else "right away (no countdown set)"
        else:
            how = "the server isn't answering RCON, so no countdown"
        self.alert(sid, "restart", "🔄", f"Restarting {{name}} ({reason}): {how}.")

    def watch_jobs(self, sid: str, ss: ServerState, job: Job | None, state: str | None, now: float) -> None:
        """Follow restart and crash-guard jobs this scheduler launched, and alert on how they ended."""
        self._follow_restart_job(sid, ss, job, now)
        self._await_up(sid, ss, state, now)
        self._follow_guard_job(sid, ss, job)

    def _follow_restart_job(self, sid: str, ss: ServerState, job: Job | None, now: float) -> None:
        """The restart this scheduler launched: when it ends, wait for the server to come up, or alert."""
        a = ss.get("active")
        if not a:
            return
        if not job or job.get("started") != a["started"]:
            ss.pop("active")  # the manager was restarted meanwhile; nothing left to follow
            return
        if job.get("running"):
            return
        ss.pop("active")
        code = job.get("exitCode")
        if code == 0:
            ss["awaitUp"] = {"since": now, "reason": a["reason"]}
        elif code == EXIT_CANCELLED:
            self.alert(sid, "restart", "✋", f"The restart of {{name}} ({a['reason']}) was cancelled.")
        else:
            tail = "\n".join((job.get("log") or "").strip().splitlines()[-4:])
            self.alert(
                sid,
                "restart",
                "🔴",
                f"Restarting {{name}} failed (exit code {code}). "
                "It may still be running or stopped; check it in the manager.",
                f"\n```\n{tail[-1500:]}\n```" if tail else "",
            )

    def _await_up(self, sid: str, ss: ServerState, state: str | None, now: float) -> None:
        """After a restart: alert when the server answers again, or when it doesn't come back."""
        w = ss.get("awaitUp")
        if not w:
            return
        online, _count = self.host.players(sid) if state == "running" else (False, 0)
        if online:
            ss.pop("awaitUp")
            mins = max(1, round((now - w["since"]) / 60))
            self.alert(
                sid,
                "restart",
                "🟢",
                f"{{name}} is back up after the {w['reason']} (took about {mins} min to start).",
            )
        elif now - w["since"] > UP_TIMEOUT:
            ss.pop("awaitUp")
            self.alert(
                sid,
                "restart",
                "🟡",
                f"{{name}} still isn't answering {UP_TIMEOUT // 60} minutes after the "
                f"{w['reason']}. It may still be updating; check it in the manager.",
            )
        elif state not in ("running", "restarting") and now - w["since"] > STOPPED_GRACE:
            ss.pop("awaitUp")
            self.alert(sid, "restart", "🔴", f"{{name}} didn't come back after the {w['reason']}: it is stopped.")

    def _follow_guard_job(self, sid: str, ss: ServerState, job: Job | None) -> None:
        """The crash guard's stop: if a safe stop failed, force it; if a forced stop failed, alert."""
        g = ss.get("guardJob")
        if not (g and job and job.get("started") == g["started"] and not job.get("running")):
            return
        ss.pop("guardJob")
        if job.get("exitCode") != 0 and not g["force"]:
            self.guard_stop(sid, True, "the normal stop failed")
        elif job.get("exitCode") != 0:
            self.alert(sid, "crash", "🔴", "Couldn't stop {name} after it kept crashing. Check it in the manager.")

    # ---------- crash guard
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
        why = _loop_reasons(sig, state, restarts)
        log = crash_log(d, sig["ends"])
        if not s["crashGuard"]:
            self.alert(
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
            self.alert(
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
        ss = self.sst(sid)
        cmd = ["bash", "./stop.sh", "--force"] if force else ["bash", "./stop.sh", "0"]
        try:
            job = self.host.launch(sid, "forcestop" if force else "stop", cmd, f"crash guard: {why}", {"guard": True})
        except RuntimeError as e:
            self.alert(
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
        self.alert(
            sid,
            "crash",
            "🛑",
            f"{{name}} kept crashing ({why}). {how} Check the Server log before starting it again.",
            log=log,
        )

    # ---------- update checks
    def check_now(self, sid: str, auto: bool = False) -> bool:
        """Look for game and mod updates in the background. auto: restart if found (and switched on)."""
        with self.lock:
            if sid in self.checking:
                return False
            self.checking.add(sid)
        threading.Thread(target=self._check, args=(sid, auto), daemon=True).start()
        return True

    def _check(self, sid: str, auto: bool) -> None:
        """Thread body of check_now: check mods (Workshop) and game (arkmanager), maybe restart."""
        try:
            res, running = self._look_for_updates(sid)
            found_game = bool(res["game"])
            if not res["updateOnStart"] or not (found_game or res["mods"]) or not running:
                self.save_state()  # a restart wouldn't install it
                return
            if not (auto or self.settings(sid)["updates"]["on"]):
                self.save_state()
                return
            key = ("game:" + res["gameText"] + ";" if found_game else "") + ",".join(
                sorted(m["id"] for m in res["mods"])
            )
            what = _update_text(res)
            if not self._new_update(sid, key, what):
                return
            self.alert(sid, "update", "⬆️", f"Update for {{name}}: {what}.")
            self.trigger(sid, "update", "for an update" if found_game else "for mod updates", self.clock.time())
            self.save_state()
        except Exception:  # a failed check is tried again at the next one
            logger.exception("%s: update check failed", sid)
        finally:
            with self.lock:
                self.checking.discard(sid)

    def _look_for_updates(self, sid: str) -> tuple[UpdateCheck, bool]:
        """(the check's result, saved as the server's last check; whether the server is running)."""
        d, ctr = self.host.folder(sid), self.host.container(sid)
        at = self.clock.time()
        mods: list[ModUpdate] = []
        try:
            found = self.steam.server_mods(d, refresh=True)
            mods = [
                {"id": m["id"], "title": m.get("title") or m["id"]} for m in found["mods"] if m["status"] == "update"
            ]
            error = found.get("error")
        except Exception as e:  # shown with the check's result; the game is still checked
            logger.exception("%s: mod update check failed", sid)
            error = f"Couldn't check the mods: {e}"
        running = self.host.states().get(sid) == "running"
        game: bool | None = None
        if running and ctr:
            game, game_text = self.docker.check_game_update(ctr)
        else:
            game_text = "The game can only be checked while the server is running."
        res: UpdateCheck = {
            "at": at,
            "game": game,
            "gameText": game_text,
            "mods": mods,
            "error": error,
            "updateOnStart": update_on_start(d),
        }
        with self.lock:
            ss = self.sst(sid)
            ss["lastCheck"] = res["at"]
            ss["lastCheckResult"] = res
        return res, running

    def _new_update(self, sid: str, key: str, what: str) -> bool:
        """True (and remembered) when the update KEY should restart the server now.

        False for the update it already restarted for (alerting once if that restart didn't install it), or while
        a restart is waiting or a job runs.
        """
        with self.lock:
            ss = self.sst(sid)
            base = self.bases.get(sid)
            if key == ss.get("lastUpdateKey"):
                if base and base > ss.get("lastUpdateAt", 0) and ss.get("stuckKey") != key:
                    ss["stuckKey"] = key
                    self.alert(
                        sid,
                        "update",
                        "🟡",
                        f"{{name}} still shows an update after restarting for it ({what}). "
                        "Not restarting again for the same update; check the Mods page.",
                    )
                self.save_state()
                return False
            if ss.get("pending") or ss.get("active") or self._busy(sid):
                return False
            ss["lastUpdateKey"], ss["lastUpdateAt"] = key, self.clock.time()
            return True

    def cancel(self, sid: str) -> str | None:
        """Drop a restart that waits for players, or stop a countdown that is still running."""
        with self.lock:
            ss = self.sst(sid)
            if ss.pop("pending", None):
                self.save_state()
                self.alert(sid, "restart", "✋", "The waiting restart of {name} was cancelled.")
                return "cancelled"
        job = self.host.job(sid)
        if job and job.get("running") and job.get("scheduled") and self.host.cancel(sid):
            return "cancelling"
        return None

    # ---------- for the page
    def overview(self) -> dict[str, Any]:
        """Everything the Schedules page shows: per-server settings and state, alerts, recent events."""
        now = self.clock.time()
        token, ch = self.alert_target()
        dcfg = discordbot.load_config()
        out: dict[str, Any] = {
            "now": now,
            "tz": time.strftime("%Z"),
            "nowText": time.strftime("%H:%M"),
            "alerts": dict(self.cfg["alerts"]),
            "discord": {"hasToken": bool(token), "commandChannel": dcfg.get("channelId") or "", "alertChannel": ch},
            "servers": [],
            "events": [],
        }
        states = self.host.states()
        for sid in self.host.servers():
            s = self.settings(sid)
            with self.lock:
                ss = json.loads(json.dumps(self.sst(sid)))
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
                    "settings": s,
                    "next": nxt,
                    "nextText": fmt_time(nxt, now),
                    "lastCheck": ss.get("lastCheck"),
                    "check": ss.get("lastCheckResult"),
                    "checking": sid in self.checking,
                    "pending": ss.get("pending"),
                    "active": ss.get("active"),
                    "awaitUp": ss.get("awaitUp"),
                    "crashStop": ss.get("crashStop"),
                    "job": job if job and (job.get("scheduled") or job.get("guard")) else None,
                    "updateOnStart": update_on_start(self.host.folder(sid)),
                }
            )
        with self.lock:
            out["events"] = [dict(e, when=fmt_time(e["t"], now)) for e in reversed(self.st["events"][-150:])]
        return out


# ---------------------------------------------------------------- the restart job (runs in the server folder)
def count_players(folder: StrPath, rcon: Rcon | None = None) -> int | None:
    """Players online, or None when the server doesn't answer RCON (asked through rcon, the real one if None)."""
    rcon = rcon or rconlib.RconConnector()
    try:
        port, pw, _ = rcon.server_info(folder)
        r = rcon.connect(port, pw, timeout=5)
    except (OSError, SystemExit):
        return None
    try:
        txt = r.cmd("ListPlayers", timeout=15)
    except (OSError, ConnectionError):
        return None
    finally:
        r.close()
    return sum(1 for line in txt.splitlines() if re.match(r"\s*\d+\.\s+.*,\s*[0-9A-Za-z]{5,40}\s*$", line))


def chat(folder: StrPath, text: str, rcon: Rcon | None = None) -> bool:
    """Send an in-game chat message over RCON (rcon, the real one if None); False if the server doesn't answer."""
    rcon = rcon or rconlib.RconConnector()
    try:
        port, pw, _ = rcon.server_info(folder)
        r = rcon.connect(port, pw, timeout=5)
        try:
            r.cmd("ServerChat " + text, timeout=15)
        finally:
            r.close()
        return True
    except (OSError, ConnectionError, SystemExit):
        return False


def run_restart(folder: StrPath, warn: int, reason: str = "") -> int:
    """In-game countdown (skips ahead when nobody is online), then stop.sh 0 (save) and start.sh (updates first).

    SIGTERM during the countdown cancels (exit 10); once stopping has begun it is ignored.
    """
    cancelled = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: cancelled.set())
    why = f" {reason}" if reason else ""
    print(f"Scheduled restart{why}: {warn}-minute countdown in game (skipped when nobody is online).", flush=True)
    left = warn
    while left > 0 and not cancelled.is_set():
        n = count_players(folder)
        if n == 0:
            print("Nobody is online: restarting now.", flush=True)
            break
        if n is None:
            print("The server isn't answering RCON right now; skipping the countdown.", flush=True)
            break
        if left == warn or left in WARN_POINTS:
            chat(folder, f"Server restarting in {left} minute{'s' if left != 1 else ''}{why}. Find a safe spot!")
            print(f"Warned players ({n} online): {left} minute{'s' if left != 1 else ''} left", flush=True)
        end = time.time() + load_settings().countdown_minute
        while time.time() < end and not cancelled.is_set():
            time.sleep(min(1.0, max(0.05, end - time.time())))
        left -= 1
    if cancelled.is_set():
        chat(folder, "The server restart was cancelled.")
        print("Cancelled. The server keeps running.", flush=True)
        return EXIT_CANCELLED
    signal.signal(signal.SIGTERM, signal.SIG_IGN)  # never cut off the save from here on
    print("Stopping (the world is saved first)…", flush=True)
    rc = subprocess.call(["bash", "./stop.sh", "0"], cwd=folder)
    if rc != 0:
        print(f"The stop failed (exit {rc}); not starting again.", flush=True)
        return rc
    print("Starting again (game and mod updates are installed first)…", flush=True)
    return subprocess.call(["bash", "./start.sh"], cwd=folder)


def main(argv: list[str]) -> int:
    """Command-line entry point; returns the exit code (see the module docstring)."""
    ap = argparse.ArgumentParser(description="Supply Crate schedules")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("restart", help="countdown, safe stop, start (what a scheduled restart runs)")
    r.add_argument("folder")
    r.add_argument("--warn", type=int, default=15)
    r.add_argument("--reason", default="")
    c = sub.add_parser("check", help="look for game and mod updates for one server folder")
    c.add_argument("folder")
    a = ap.parse_args(argv[1:])
    if a.cmd == "restart":
        return run_restart(a.folder, max(0, min(60, a.warn)), a.reason)
    mods = workshop.server_mods(a.folder, refresh=True)
    ups = [m for m in mods["mods"] if m["status"] == "update"]
    print(f"Mods: {len(ups)} update(s)" + (": " + ", ".join(m.get("title") or m["id"] for m in ups) if ups else ""))
    if mods.get("error"):
        print(mods["error"])
    try:
        ctr = re.search(  # type: ignore[union-attr]  # no match: AttributeError, caught below
            r"^\s*container_name:\s*(\S+)", Path(a.folder, "compose.yaml").read_text(), re.M
        ).group(1)
    except (OSError, AttributeError):
        ctr = None
    if ctr:
        _, text = check_game_update(ctr)
        print(f"Game: {text}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
