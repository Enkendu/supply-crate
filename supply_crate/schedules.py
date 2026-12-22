"""Schedules, update restarts and the crash guard for Supply Crate: the rules, and the restart job.

The scheduler itself (supply_crate/scheduler/) runs inside the manager, a background thread that looks at every
server every 30 seconds, and follows the rules and settings kept here:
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
import secrets
import signal
import sys
import threading
import time
from pathlib import Path
from typing import Any, NotRequired, TypedDict

from . import StrPath, control, discordapi, launchline, presets, resources, workshop
from . import rcon as rconlib
from .dockercli import check_game_update
from .interfaces import Rcon
from .jsonfiles import read_json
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
MESSAGE_EVERY_CHOICES = (5, 10, 15, 30, 60, 120, 240)  # minutes between timed in-game messages
MAX_MESSAGES = 20  # timed messages per server
MAX_MESSAGE = 400  # characters in one in-game message (as the page's "Message everyone")
MAX_UNDO_KEEP = 50  # the most undo points the clean-up can be set to keep
MAX_PRESET_PLANS = 10  # preset calendar entries per server
WARN_POINTS = {60, 45, 30, 20, 15, 10, 5, 4, 3, 2, 1}


# ---------------------------------------------------------------- settings and state files
def config_path() -> Path:
    """Path of the schedule settings file."""
    return load_settings().config_dir / "schedules.json"


def state_path() -> Path:
    """Path of the scheduler's state file (pending restarts, last checks, events)."""
    return load_settings().config_dir / "schedules-state.json"


class RestartSettings(TypedDict):
    """The daily restart: on or off, its time ("05:00") and its days (0 = Monday)."""

    on: bool
    time: str
    days: list[int]


class UpdateSettings(TypedDict):
    """The automatic update check: on or off, and every how many minutes."""

    on: bool
    every: int


class MessageSettings(TypedDict):
    """Timed in-game messages: on or off, every how many minutes, and the messages (one is sent each time)."""

    on: bool
    every: int
    lines: list[str]


class CleanupSettings(TypedDict):
    """The undo-point clean-up: on or off (off unless switched on), and how many of the newest to keep (1 or more)."""

    on: bool
    keep: int


class PlanTime(TypedDict):
    """When a preset plan switches: the day (0 = Monday) of a weekly plan, or the date of a one-off, and the time."""

    day: int  # weekly plans
    date: str  # one-off plans: "2026-12-24" ("" for weekly ones)
    time: str  # "18:00"


class PresetPlan(TypedDict):
    """A preset calendar entry: switch to PRESET at START and back at END, every week or once.

    apply: "next" (the settings apply at the next restart) or "restart" (restart at each switch, the scheduled way).
    """

    id: str
    preset: str
    repeat: str  # "weekly" or "once"
    start: PlanTime
    end: PlanTime
    apply: str


class ServerSchedule(TypedDict):
    """One server's schedule settings (settings saved before timed messages existed have no "messages")."""

    restart: RestartSettings
    updates: UpdateSettings
    warn: int  # countdown minutes before a scheduled restart
    players: str  # with players online: "countdown" (restart after it) or "wait" (until they leave)
    crashGuard: bool
    messages: NotRequired[MessageSettings]
    cleanup: NotRequired[CleanupSettings]
    presetPlans: NotRequired[list[PresetPlan]]


class Alerts(TypedDict):
    """Where alerts go (a Discord channel ID, "" for the bot's channel) and which kinds are on."""

    channelId: str
    crashes: bool
    restarts: bool
    updates: bool
    starts: bool
    stops: bool
    manualRestarts: bool
    lowDisk: bool  # off until switched on
    presets: bool  # preset calendar switches (off until switched on)
    players: bool  # players joining and leaving (off until switched on)
    diskGb: int  # warn when less than this many GB are free on the servers' drive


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


class PresetOn(TypedDict):
    """A preset calendar switch in effect: the plan, the preset, when to switch back and what the switch wrote."""

    plan: str
    preset: str
    end: float
    apply: str
    applied: list[presets.PresetSetting]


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
    lastMessage: float  # when the last timed message was sent (or the server was first seen running)
    messageIndex: int  # the timed message to send next
    presetOn: PresetOn  # a preset calendar switch in effect
    presetLast: dict[str, float]  # plan id -> start of the last switch it made (or skipped)


class Event(TypedDict):
    """One line of the Schedules page's event list; a crash also has the end of the server log."""

    t: float
    sid: str
    name: str
    kind: str
    text: str
    log: NotRequired[list[str]]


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
        "messages": {"on": False, "every": 30, "lines": []},
        "cleanup": {"on": False, "keep": 3},
    }


def message_settings(s: ServerSchedule) -> MessageSettings:
    """A server's timed-message settings (off with none for settings saved before they existed)."""
    return s.get("messages") or {"on": False, "every": 30, "lines": []}


ALERT_DEFAULTS: Alerts = {
    "channelId": "",
    "crashes": True,
    "restarts": True,
    "updates": True,
    "starts": True,
    "stops": True,
    "manualRestarts": True,
    "lowDisk": False,
    "presets": False,
    "players": False,
    "diskGb": resources.DISK_DEFAULT,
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


def _normalize_messages(m: dict[str, Any], base: MessageSettings) -> MessageSettings:
    """The timed-message part M of a settings change applied to BASE; ValueError with a reason."""
    out: MessageSettings = {"on": base["on"], "every": base["every"], "lines": list(base["lines"])}
    if "on" in m:
        out["on"] = bool(m["on"])
    if "every" in m:
        e = int(m["every"]) if str(m["every"]).isdigit() else 0
        if e not in MESSAGE_EVERY_CHOICES:
            raise ValueError(f"Send a message every {', '.join(map(str, MESSAGE_EVERY_CHOICES))} minutes.")
        out["every"] = e
    if "lines" in m:
        if not isinstance(m["lines"], list):
            raise ValueError("Send the messages as a list.")
        lines = [" ".join(str(x).split()) for x in m["lines"]]
        lines = [x for x in lines if x]
        if len(lines) > MAX_MESSAGES:
            raise ValueError(f"At most {MAX_MESSAGES} timed messages.")
        if any(len(x) > MAX_MESSAGE for x in lines):
            raise ValueError(f"A message can be at most {MAX_MESSAGE} characters.")
        out["lines"] = lines
    if out["on"] and not out["lines"]:
        raise ValueError("Write at least one message (or switch timed messages off).")
    return out


def preset_plans(s: ServerSchedule) -> list[PresetPlan]:
    """A server's preset calendar ([] for settings saved before it existed)."""
    return s.get("presetPlans") or []


def _clock_time(value: object) -> str:
    """The time as HH:MM from the page's value; ValueError otherwise."""
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(value or "").strip())
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        raise ValueError("Give each time as hours:minutes, for example 18:00.")
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def _plan_time(t: object, repeat: str) -> PlanTime:
    """When a plan switches, from the page: a weekday (weekly) or a date (once), and a time; ValueError."""
    t = t if isinstance(t, dict) else {}
    out: PlanTime = {"day": 0, "date": "", "time": _clock_time(t.get("time"))}
    if repeat == "weekly":
        day = t.get("day")
        if not (isinstance(day, int) and 0 <= day <= 6):
            raise ValueError("Pick a day of the week for each switch.")
        out["day"] = day
    else:
        try:
            out["date"] = datetime.date.fromisoformat(str(t.get("date") or "")).isoformat()
        except ValueError:
            raise ValueError("Pick a date for each switch.") from None
    return out


def _normalize_plan(p: object, taken: set[str]) -> PresetPlan:
    """One preset calendar entry from the page, checked (a new one gets an id); ValueError with a reason."""
    if not isinstance(p, dict):
        raise ValueError("Each plan must be an object.")
    name = " ".join(str(p.get("preset") or "").split())
    if not name or len(name) > presets.MAX_NAME:
        raise ValueError("Pick the preset to switch to.")
    repeat, apply = p.get("repeat"), p.get("apply")
    if repeat not in ("weekly", "once"):
        raise ValueError("A plan repeats every week or happens once.")
    if apply not in ("next", "restart"):
        raise ValueError("Say when the settings apply: at the next restart, or by restarting at the switch.")
    pid = str(p.get("id") or "")
    if not re.fullmatch(r"[0-9a-f]{8}", pid) or pid in taken:
        pid = secrets.token_hex(4)
    plan: PresetPlan = {
        "id": pid,
        "preset": name,
        "repeat": repeat,
        "start": _plan_time(p.get("start"), repeat),
        "end": _plan_time(p.get("end"), repeat),
        "apply": apply,
    }
    a, b = plan["start"], plan["end"]
    same = (a["day"], a["date"], a["time"]) == (b["day"], b["date"], b["time"])
    start, end = plan_window(plan, 0)
    if same or end <= start:
        raise ValueError("The switch back must come after the switch.")
    return plan


def _normalize_plans(plans: object) -> list[PresetPlan]:
    """The preset calendar from the page; ValueError with a reason."""
    if not isinstance(plans, list) or len(plans) > MAX_PRESET_PLANS:
        raise ValueError(f"At most {MAX_PRESET_PLANS} preset plans per server.")
    out: list[PresetPlan] = []
    for p in plans:
        out.append(_normalize_plan(p, {x["id"] for x in out}))
    return out


def _local(day: datetime.date, hhmm: str) -> datetime.datetime:
    """DAY at HH:MM on this PC's clock."""
    h, m = map(int, hhmm.split(":"))
    return datetime.datetime.combine(day, datetime.time(h, m))


def plan_window(plan: PresetPlan, now: float) -> tuple[float, float]:
    """(switch, switch back) of PLAN: the one in effect at NOW, else the next (a one-off's only one, even if past)."""
    a, b = plan["start"], plan["end"]
    if plan["repeat"] == "once":
        start = _local(datetime.date.fromisoformat(a["date"]), a["time"])
        return start.timestamp(), _local(datetime.date.fromisoformat(b["date"]), b["time"]).timestamp()
    length = ((b["day"] - a["day"]) * 1440 + _minutes(b["time"]) - _minutes(a["time"])) % (7 * 1440) or 7 * 1440
    here = datetime.datetime.fromtimestamp(now)
    back = (here.weekday() - a["day"]) % 7
    start = _local(here.date() - datetime.timedelta(days=back), a["time"])
    if start.timestamp() > now:
        start -= datetime.timedelta(days=7)
    end = start + datetime.timedelta(minutes=length)
    if end.timestamp() <= now:
        start += datetime.timedelta(days=7)
        end += datetime.timedelta(days=7)
    return start.timestamp(), end.timestamp()


def _minutes(hhmm: str) -> int:
    """Minutes after midnight of "HH:MM"."""
    h, m = map(int, hhmm.split(":"))
    return h * 60 + m


def cleanup_settings(s: ServerSchedule) -> CleanupSettings:
    """A server's undo-point clean-up settings (off for settings saved before it existed)."""
    return s.get("cleanup") or {"on": False, "keep": 3}


def _normalize_cleanup(c: dict[str, Any], base: CleanupSettings) -> CleanupSettings:
    """The clean-up part C of a settings change applied to BASE; ValueError with a reason."""
    out: CleanupSettings = {"on": base["on"], "keep": base["keep"]}
    if "on" in c:
        out["on"] = bool(c["on"])
    if "keep" in c:
        k = int(c["keep"]) if str(c["keep"]).isdigit() else 0
        if not 1 <= k <= MAX_UNDO_KEEP:
            raise ValueError(f"Keep 1 to {MAX_UNDO_KEEP} undo points (the newest one is always kept).")
        out["keep"] = k
    return out


def _warn_minutes(value: object) -> int:
    """The countdown in minutes (0 to 60) from the page's value; ValueError otherwise."""
    try:
        w = int(value)  # type: ignore[call-overload]  # anything from the page; int() decides
    except (TypeError, ValueError):
        w = -1
    if not 0 <= w <= 60:
        raise ValueError("The countdown is 0 to 60 minutes.")
    return w


def _normalize_extras(s: ServerSchedule, data: dict[str, Any]) -> None:
    """Apply the timed messages, undo-point clean-up and preset calendar parts of a settings change DATA to S."""
    if isinstance(data.get("messages"), dict):
        s["messages"] = _normalize_messages(data["messages"], message_settings(s))
    if isinstance(data.get("cleanup"), dict):
        s["cleanup"] = _normalize_cleanup(data["cleanup"], cleanup_settings(s))
    if "presetPlans" in data:
        s["presetPlans"] = _normalize_plans(data["presetPlans"])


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
    _normalize_extras(s, data)
    if s["restart"]["on"] and not s["restart"]["days"]:
        raise ValueError("Pick at least one day for the daily restart (or switch it off).")
    return s


def normalize_alerts(data: object, base: Alerts | None = None) -> Alerts:
    """Alert settings from the page merged into BASE; raises ValueError for a bad channel ID."""
    a = Alerts(**(base or ALERT_DEFAULTS))
    data = data if isinstance(data, dict) else {}
    if "channelId" in data:
        ch = re.sub(r"[<#>]", "", str(data["channelId"] or "")).strip()
        if ch and not discordapi.SNOWFLAKE.fullmatch(ch):
            raise ValueError(
                "That isn't a Discord channel ID (a long number, 17 to 20 digits). "
                "Right-click the channel → Copy Channel ID."
            )
        a["channelId"] = ch
    for k in ("crashes", "restarts", "updates", "starts", "stops", "manualRestarts", "lowDisk", "presets", "players"):
        if k in data:
            a[k] = bool(data[k])
    if "diskGb" in data:
        a["diskGb"] = resources.disk_threshold(data["diskGb"])
    return a


def load() -> ScheduleConfig:
    """All schedule settings: {"servers": {sid: settings}, "alerts": {...}}; bad entries fall back to defaults."""
    j = read_json(config_path())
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


def loop_reasons(sig: CrashSignals, state: str | None, restarts: int) -> str:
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


def update_text(res: UpdateCheck) -> str:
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
    """In-game countdown (skips ahead when nobody is online), then a stop without warning (save) and a start.

    The start updates the game and mods first.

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
    rc = control.stop_folder(folder, "0")
    if rc != 0:
        print(f"The stop failed (exit {rc}); not starting again.", flush=True)
        return rc
    print("Starting again (game and mod updates are installed first)…", flush=True)
    return control.start_folder(folder)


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
