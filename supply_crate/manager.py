"""Supply Crate - ARK server manager for Linux: tiny local web server for the settings editor.

Serves ark-settings-editor.html and lets it read/write each server's
config/GameUserSettings.ini, config/Game.ini and server.env directly, plus
start/stop the server with its start.sh / stop.sh, talk to it over RCON
(player list, broadcast, admin console, kick/ban), manage backups, show the launch line,
create new server folders, import worlds and remove servers (moved to Archive/, never deleted),
run the optional Discord bot (/status, /start, /stop; outgoing connection only, nothing exposed),
show Steam Workshop details for each server's mods, and run schedules (daily restart, restart for updates)
and the crash guard (stops a server that keeps crashing, alerts in Discord).

No installs needed: Python 3 standard library only.

Usage (from the repo folder; `python3 ark-manager.py` does the same from anywhere):
    python3 -m supply_crate                       # http://localhost:8080 (this PC only)
    python3 -m supply_crate --lan --password XYZ  # other devices, login required

Server folders are found automatically: ArkServers/Servers/<server> if a Servers folder exists next to
this repo, otherwise ArkServers/<server>. Override with --root or ARK_SERVERS_ROOT.
A server is any folder containing compose.yaml and a config/ folder.
"""

import argparse
import base64
import contextlib
import datetime
import hmac
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import (
    REPO_DIR,
    discordbot,
    export_pythonpath,
    gamedata,
    launchline,
    module,
    module_command,
    schedules,
    workshop,
    worlds,
)
from . import backups as backuplib
from . import newserver as newsrv
from . import rcon as rconlib

FILES = {  # id -> path relative to the server folder
    "G": "config/GameUserSettings.ini",
    "M": "config/Game.ini",
    "env": "server.env",
}
MAX_BODY = 5 * 1024 * 1024
JOBS: dict[str, dict[str, Any]] = {}  # server id -> {"action","started","proc","log"}
JOBS_LOCK = threading.Lock()
LAST_SAVE: dict[str, float] = {}  # server id -> time the last manual save started
SAVE_COOLDOWN = 60  # seconds between manual saves
NEW_SERVER_LOCK = threading.Lock()  # one server created at a time (ports and names are checked, then written)


GAMEDATA = gamedata.Scanner()  # item names + normal recipes read from each server's game files
BOT: discordbot.Runner | None = None  # discordbot.Runner, set in main()
SCHED: schedules.Scheduler | None = None  # schedules.Scheduler, set in main()

# Terminal colour/cursor codes (arkmanager prints e.g. ESC[0;36m[INFO]ESC[0;39m) and other control characters.
ANSI_RE = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][0-9A-Za-z]|\x1b[ -~]|[\x00-\x08\x0b-\x1f\x7f]"
)


def clean_line(text: str) -> str:
    """TEXT without terminal colour codes and control characters."""
    return ANSI_RE.sub("", text)


RCON_LOCKS: dict[str, threading.Lock] = {}  # server id -> lock, so one server only gets one RCON connection at a time
RCON_LOCKS_GUARD = threading.Lock()
# server id -> (time, result), shared by every open browser tab
PLAYERS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
PLAYERS_TTL = 5
PLAYER_ID = re.compile(r"[0-9A-Za-z]{5,40}")  # Steam IDs are 17 digits; Epic (crossplay) IDs are 32 hex characters
# Console commands that would shut the server down without the safe save -> use Stop/Restart instead.
MAX_COMMAND = 1000  # characters in one RCON console command
MAX_BROADCAST = 400  # characters in one in-game message
BLOCKED_COMMANDS = {"doexit", "quit", "exit"}


def rcon_lock(sid: str) -> threading.Lock:
    """The lock that keeps a server to one RCON connection at a time."""
    with RCON_LOCKS_GUARD:
        return RCON_LOCKS.setdefault(sid, threading.Lock())


def rcon_run(sid: str, folder: str, command: str, timeout: float = 15) -> str:
    """Run one RCON command; returns the reply text. Raises RuntimeError with a readable message."""
    try:
        port, pw, _ = rconlib.server_info(folder)
    except SystemExit as e:  # ADMIN_PASSWORD missing
        raise RuntimeError(str(e)) from e
    except OSError as e:
        raise RuntimeError(f"Can't read server.env / compose.yaml: {e}") from e
    with rcon_lock(sid):
        try:
            r = rconlib.Rcon(port, pw, timeout=5)
        except PermissionError as e:
            raise RuntimeError(str(e)) from e
        except OSError as e:
            raise RuntimeError(
                f"RCON not reachable on port {port} (is the server running and fully started?): {e}"
            ) from e
        try:
            return r.cmd(command, timeout=timeout)
        except (OSError, ConnectionError) as e:
            raise RuntimeError(f"RCON error: {e}") from e
        finally:
            r.close()


def parse_players(text: str) -> list[dict[str, Any]]:
    """ListPlayers reply -> [{"n": 0, "name": ..., "id": ...}]. Lines look like '0. Some Name, 76561198000000000'."""
    out = []
    for line in text.splitlines():
        m = re.match(r"\s*(\d+)\.\s+(.*),\s*([0-9A-Za-z]{5,40})\s*$", line)
        if m:
            out.append({"n": int(m.group(1)), "name": m.group(2).strip(), "id": m.group(3)})
    return out


def admin_log(folder: str, who: str, text: str) -> None:
    """Keep a record of admin actions (kick, ban, broadcast, console) in <server>/manager-admin.log."""
    try:
        with open(os.path.join(folder, "manager-admin.log"), "a", encoding="utf-8") as f:
            f.write(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {who} {text}\n")
    except OSError:
        pass


def default_root() -> str:
    """ARK_SERVERS_ROOT, else <parent of this repo>/Servers if it exists, else the parent of this repo.

    Works for both  ArkServers/{ark-server-manager, Servers/<server>...}
    and  ArkServers/{ark-server-manager, <server>...}.
    """
    env = os.environ.get("ARK_SERVERS_ROOT")
    if env:
        return env
    parent = os.path.dirname(REPO_DIR)
    nested = os.path.join(parent, "Servers")
    return nested if os.path.isdir(nested) else parent


def servers(root: str) -> list[str]:
    """Names of the server folders in ROOT (each has compose.yaml and a config/ folder)."""
    out = []
    for name in sorted(os.listdir(root)):
        d = os.path.join(root, name)
        if (
            os.path.isdir(d)
            and os.path.isfile(os.path.join(d, "compose.yaml"))
            and os.path.isdir(os.path.join(d, "config"))
        ):
            out.append(name)
    return out


def read_env(path: str) -> dict[str, str]:
    """KEY=value lines of an env file as a dict (values kept as written); {} if it can't be read."""
    vals = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.rstrip("\n").split("=", 1)
                    vals[k.strip()] = v
    except OSError:
        pass
    return vals


def container_name(folder: str) -> str | None:
    """container_name: from the folder's compose.yaml, or None."""
    try:
        m = re.search(
            r"^\s*container_name:\s*(\S+)", Path(os.path.join(folder, "compose.yaml")).read_text(encoding="utf-8"), re.M
        )
        return m.group(1) if m else None
    except OSError:
        return None


def docker_states() -> dict[str, dict[str, str]] | None:
    """{container_name: status text} or None if docker isn't reachable."""
    try:
        r = subprocess.run(
            ["docker", "ps", "-a", "--format", "{{.Names}}\t{{.State}}\t{{.Status}}"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if r.returncode != 0:
            return None
        out = {}
        for line in r.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) == 3:
                out[parts[0]] = {"state": parts[1], "status": parts[2]}
        return out
    except (OSError, subprocess.SubprocessError):
        return None


def container_state(ctr: str) -> str | None:
    """'running', 'exited', 'created', ... or None if it doesn't exist / docker unavailable."""
    try:
        r = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Status}}", ctr],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def atomic_write(path: str, text: str) -> None:
    """Write TEXT to PATH via a temporary file, keeping the old file's mode and owner."""
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    st = os.stat(path) if os.path.exists(path) else None
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-", text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        if st:
            os.chmod(tmp, st.st_mode & 0o7777)
            with contextlib.suppress(PermissionError):
                os.chown(tmp, st.st_uid, st.st_gid)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def crash_info(d: str, state: str | None, sid: str | None = None) -> dict[str, Any]:
    """Signs of a crash loop (see schedules.crash_signals).

    The scheduler keeps each container's start time, so restarts made with the manager don't count as crashes.
    """
    c = schedules.crash_signals(d, state, schedules.BASES.get(sid) if sid else None)
    c.pop("ends", None)
    return c


def discord_info() -> dict[str, Any]:
    """The Discord bot settings and status for the page (the token itself is never sent)."""
    cfg = discordbot.load_config()
    app = discordbot.app_id_from_token(cfg["token"]) if cfg["token"] else ""
    return {
        "enabled": cfg["enabled"],
        "hasToken": bool(cfg["token"]),
        "tokenEnd": cfg["token"][-4:] if cfg["token"] else "",
        "access": cfg["access"],
        "allowedUsers": cfg["allowedUsers"],
        "allowedRoles": cfg["allowedRoles"],
        "channelId": cfg["channelId"],
        "appId": app,
        "invite": discordbot.invite_url(app),
        "configFile": discordbot.config_path(),
        "status": BOT.info() if BOT else {"state": "off", "message": "", "events": []},
    }


def job_info(sid: str) -> dict[str, Any] | None:
    """The server's current or last job: action, start time, running, exit code, log tail; or None."""
    with JOBS_LOCK:
        j = JOBS.get(sid)
        if not j:
            return None
        rc = j["proc"].poll()
        try:
            tail = Path(j["log"]).read_text(encoding="utf-8", errors="replace")[-4000:]
        except OSError:
            tail = ""
        return {
            "action": j["action"],
            "started": j["started"],
            "running": rc is None,
            "exitCode": rc,
            "log": tail,
            "note": j.get("note", ""),
            "scheduled": j.get("scheduled"),
            "guard": bool(j.get("guard")),
        }


ANNOUNCED_ACTIONS = ("start", "stop", "forcestop", "restart")


def requested_by(data: object) -> str:
    """Who asked for a start/stop/restart: the Discord bot sends {"by": name}; "" means the manager page."""
    by = data.get("by") if isinstance(data, dict) else None
    if not isinstance(by, str):
        return ""
    return re.sub(r"[\x00-\x1f*_`~|<>@\\]", "", by).strip()[:64]


def announce_when_done(sid: str, action: str, proc: subprocess.Popen[bytes], by: str) -> None:
    """Thread body: wait for a manual start/stop/restart job, then let the scheduler post it (if alerts are on)."""
    rc = proc.wait()
    if SCHED:
        with contextlib.suppress(Exception):
            SCHED.action_done(sid, action, rc, by)


class JobBusyError(RuntimeError):
    """The server already has a job running (start, stop, backup ...)."""

    pass


def launch_job(
    sid: str,
    d: str,
    action: str,
    cmd: list[str],
    note: str = "",
    log: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run cmd in the server folder as the server's one job; returns job_info. Raises JobBusyError."""
    with JOBS_LOCK:
        j = JOBS.get(sid)
        if j and j["proc"].poll() is None:
            raise JobBusyError(f"A {j['action']} is already running for this server.")
        log = log or os.path.join(d, "manager-last-action.log")
        with open(log, "w", encoding="utf-8") as lf:
            lf.write(
                f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {action} requested"
                + (f": {note}" if note else "")
                + "\n"
            )
            lf.flush()
            proc = subprocess.Popen(
                cmd, cwd=d, stdout=lf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True
            )
        JOBS[sid] = dict(extra or {}, action=action, started=time.time(), proc=proc, log=log, note=note)
    return job_info(sid)  # type: ignore[return-value]  # the job was just added


def cancel_scheduled(sid: str) -> bool:
    """SIGTERM a scheduled restart: it cancels during the countdown and ignores it once stopping has begun."""
    with JOBS_LOCK:
        j = JOBS.get(sid)
        if not j or j["proc"].poll() is not None or not j.get("scheduled"):
            return False
        try:
            j["proc"].send_signal(signal.SIGTERM)
        except OSError:
            return False
        return True


def get_players(sid: str, d: str) -> dict[str, Any]:
    """Who is online (ListPlayers over RCON), cached for PLAYERS_TTL seconds."""
    hit = PLAYERS_CACHE.get(sid)
    if hit and time.time() - hit[0] < PLAYERS_TTL:
        return hit[1]
    ctr = container_name(d)
    state = container_state(ctr) if ctr else None
    # state None means docker isn't reachable or the container doesn't exist yet; just try RCON.
    if state and state != "running":
        res = {"online": False, "players": [], "message": "The server is stopped."}
    else:
        try:
            reply = rcon_run(sid, d, "ListPlayers")
            res = {"online": True, "players": parse_players(reply), "raw": reply}
        except RuntimeError as e:
            job = job_info(sid)
            starting = job and job["running"] and job["action"] in ("start", "restart")
            res = {
                "online": False,
                "players": [],
                "message": "The server is starting. Players show up once it accepts RCON." if starting else str(e),
            }
    res["checked"] = time.time()
    PLAYERS_CACHE[sid] = (time.time(), res)
    return res


class Host:
    """What the scheduler needs from the manager."""

    def __init__(self, root: str) -> None:
        self.root = root

    def servers(self) -> list[str]:
        """The server ids (folder names)."""
        return servers(self.root)

    def folder(self, sid: str) -> str:
        """A server's folder."""
        return os.path.join(self.root, sid)

    def name(self, sid: str) -> str:
        """A server's session name (or its id)."""
        return read_env(os.path.join(self.folder(sid), "server.env")).get("SESSION_NAME") or sid

    def container(self, sid: str) -> str | None:
        """A server's container name, or None."""
        return container_name(self.folder(sid))

    def states(self) -> dict[str, str | None]:
        """{server id: container state}, None for each when Docker can't be asked."""
        ds = docker_states()
        out = {}
        for sid in self.servers():
            c = self.container(sid)
            out[sid] = ((ds or {}).get(c) or {}).get("state") if ds is not None else None  # type: ignore[arg-type]  # get(None) is just a miss
        return out

    def job(self, sid: str) -> dict[str, Any] | None:
        """The server's job (see job_info)."""
        return job_info(sid)

    def launch(
        self, sid: str, action: str, cmd: list[str], note: str = "", extra: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Start a job for the server (see launch_job); raises JobBusyError."""
        return launch_job(sid, self.folder(sid), action, cmd, note=note, extra=extra)

    def players(self, sid: str) -> tuple[bool, int]:
        """(answers RCON, players online), asked fresh."""
        PLAYERS_CACHE.pop(sid, None)
        res = get_players(sid, self.folder(sid))
        return bool(res.get("online")), len(res.get("players") or [])

    def cancel(self, sid: str) -> bool:
        """Cancel a scheduled restart's countdown (see cancel_scheduled)."""
        return cancel_scheduled(sid)

    def admin_log(self, sid: str, text: str) -> None:
        """Add a line to the server's admin log, as "schedules"."""
        admin_log(self.folder(sid), "schedules", text)


def warn_minutes(data: object) -> str:
    """The players' warning time before a stop, from a request body: 0 to 60 minutes, 5 if not given.

    Raises BadRequestError (answered with 400, before anything is started) when it isn't a number.
    """
    value = data.get("warnMinutes", 5) if isinstance(data, dict) else 5
    try:
        minutes = int(value or 0)
    except (TypeError, ValueError, OverflowError):
        raise BadRequestError("warnMinutes must be a number of minutes (0 to 60).") from None
    return str(max(0, min(60, minutes)))


def server_summary(root: str, sid: str, states: dict[str, dict[str, str]] | None) -> dict[str, Any]:
    """One server's line in /api/servers: name, container state, running job, save cooldown, crash signs."""
    d = os.path.join(root, sid)
    env = read_env(os.path.join(d, "server.env"))
    ctr = container_name(d)
    st = (states or {}).get(ctr) if ctr else None
    return {
        "id": sid,
        "name": env.get("SESSION_NAME") or sid,
        "container": ctr,
        "state": st["state"] if st else ("unknown" if states is None else "not created"),
        "status": st["status"] if st else "",
        "job": job_info(sid),
        "canStart": os.path.isfile(os.path.join(d, "start.sh")),
        "canStop": os.path.isfile(os.path.join(d, "stop.sh")),
        "saveCooldown": max(0, int(SAVE_COOLDOWN - (time.time() - LAST_SAVE.get(sid, 0)) + 0.999)),
        "crash": crash_info(d, st["state"] if st else None, sid),
    }


# server.env settings that compose.yaml must not set itself (it would override server.env).
ENV_SETTINGS = (
    "ARK_EXTRA_OPTS",
    "DISABLE_BATTLEYE",
    "SESSION_NAME",
    "SERVER_PASSWORD",
    "ADMIN_PASSWORD",
    "MAX_PLAYERS",
    "GAME_MOD_IDS",
)


def compose_override_warnings(d: str) -> list[str]:
    """Warnings for each server.env setting that the server's compose.yaml overrides."""
    warnings: list[str] = []
    try:
        comp = Path(os.path.join(d, "compose.yaml")).read_text(encoding="utf-8")
    except OSError:
        return warnings
    warnings.extend(
        f"compose.yaml sets {var} itself, which overrides server.env. Remove that line from "
        "compose.yaml so changes here take effect."
        for var in ENV_SETTINGS
        if re.search(r"^\s+" + var + r"\s*[:=]", comp, re.M)
    )
    return warnings


def discord_ids(value: object, what: str) -> list[str]:
    """Discord IDs from a list or a comma/space separated text; pasted mentions like <@123> or <@&456> are fine.

    Raises ValueError naming the first entry that isn't a Discord ID.
    """
    items = value if isinstance(value, list) else re.split(r"[\s,]+", str(value or ""))
    out = []
    for item in items:
        x = re.sub(r"[<@&#!>]", "", str(item)).strip()
        if not x:
            continue
        if not discordbot.SNOWFLAKE.fullmatch(x):
            raise ValueError(f"“{x}” isn't a Discord ID ({what} IDs are long numbers, 17 to 20 digits).")
        if x not in out:
            out.append(x)
    return out


# What the new-server wizard shows back about the server it planned or created.
NEW_SERVER_SUMMARY = (
    "name",
    "folder",
    "map",
    "mapModId",
    "mods",
    "copyFrom",
    "game",
    "raw",
    "query",
    "rcon",
    "container",
    "world",
    "worldLabel",
)


class LogStream:
    """What the live log panel shows for one server folder.

    The container's `docker logs -f` (kind "server", plus "info" notes) and the manager's action log (kind
    "manager"), queued by two background threads.

    Following the container survives stops, starts and re-creation. `close()` stops both threads.
    """

    def __init__(self, folder: str) -> None:
        self.folder = folder
        self.ctr = container_name(folder)
        self.queue: queue.Queue[tuple[str, str]] = queue.Queue(maxsize=20000)
        self.stop = threading.Event()
        self.procs: list[subprocess.Popen[bytes]] = []

    def start(self) -> None:
        """Start following the container and the action log."""
        for fn in (self.follow_server, self.follow_action_log):
            threading.Thread(target=fn, daemon=True).start()

    def close(self) -> None:
        """Stop following; kill any `docker logs` still running."""
        self.stop.set()
        for p in self.procs:
            if p.poll() is None:
                p.kill()

    def put(self, kind: str, text: str) -> None:
        """Queue one line for the browser (dropped if the queue is full)."""
        with contextlib.suppress(queue.Full):
            self.queue.put_nowait((kind, clean_line(text)))

    def next_batch(self, wait: float = 15, most: int = 300) -> list[tuple[str, str]]:
        """Up to MOST queued lines, waiting up to WAIT seconds for the first one; [] if none came."""
        try:
            items = [self.queue.get(timeout=wait)]
        except queue.Empty:
            return []
        while len(items) < most:
            try:
                items.append(self.queue.get_nowait())
            except queue.Empty:
                break
        return items

    def follow_server(self) -> None:
        """Thread body: follow `docker logs -f` across stops and restarts, with a note while it isn't running."""
        ctr = self.ctr
        if not ctr:
            self.put("info", "compose.yaml has no container_name, so there are no server logs to show.")
            return
        first, since, last_note = True, None, None
        while not self.stop.is_set():
            state = container_state(ctr)
            if not first and state != "running":
                note = waiting_note(state)
                if note != last_note:
                    self.put("info", note)
                    last_note = note
                self.stop.wait(3)
                continue
            if first and state is None:
                first = False
                continue
            first, last_note = False, None
            if not self.read_docker_logs(ctr, since):
                return
            since = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            if not self.stop.is_set():
                self.put("info", "— server output ended (stopped or restarting) —")
                self.stop.wait(2)

    def read_docker_logs(self, ctr: str, since: str | None) -> bool:
        """Queue `docker logs -f` until it ends. False if docker can't be run.

        Output since SINCE, or the last 500 lines if there was no earlier read (e.g. the container didn't exist
        when the panel opened).
        """
        args = ["docker", "logs", "-f"] + (["--tail", "500"] if since is None else ["--since", since]) + [ctr]
        try:
            p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        except OSError as e:
            self.put("info", f"Can't run docker: {e}")
            return False
        self.procs.append(p)
        for raw in iter(p.stdout.readline, b""):  # type: ignore[union-attr]  # stdout=PIPE
            if self.stop.is_set():
                break
            self.put("server", raw.decode("utf-8", "replace").rstrip("\r\n"))
        p.wait()
        return True

    def follow_action_log(self) -> None:
        """Thread body: follow manager-last-action.log (rewritten by each job); starts with its last 20 lines."""
        path = os.path.join(self.folder, "manager-last-action.log")
        pos, head, buf = None, b"", b""
        while not self.stop.is_set():
            try:
                data = Path(path).read_bytes()
            except OSError:
                self.stop.wait(1)
                continue
            if pos is None:
                for line in data.decode("utf-8", "replace").splitlines()[-20:]:
                    self.put("manager", line)
                pos, head = len(data), data[:40]
            elif not data.startswith(head) or len(data) < pos:
                pos, head, buf = 0, data[:40], b""  # a new action rewrote the log
            else:
                head = data[:40]  # the first line may still have been growing when we last looked
            if len(data) > pos:
                buf += data[pos:]
                pos = len(data)
                *lines, buf = buf.split(b"\n")
                for line in lines:
                    self.put("manager", line.decode("utf-8", "replace").rstrip("\r"))
            self.stop.wait(1)


def waiting_note(state: str | None) -> str:
    """The log panel's note while the container isn't running."""
    return {
        None: "Server container doesn't exist yet. Waiting for it to start…",
        "exited": "Server is stopped. Waiting for it to start…",
        "created": "Server container created. Waiting for it to start…",
    }.get(state, f"Server container is {state}. Waiting…")


class BadRequestError(Exception):
    """The request body is too large or isn't JSON. The router answers 400 with this message."""


class Handler(BaseHTTPRequestHandler):
    """Answers the settings editor: the page itself and the JSON API.

    Which method answers which request is listed in ROUTES below the class.
    """

    server_version = "ArkManager/1"
    root = "."
    password: str | None = None

    # ---------- helpers ----------
    def log_message(self, fmt: str, *args: Any) -> None:
        """Log each request to stderr (the journal when run as a service)."""
        sys.stderr.write(f"{self.address_string()} {fmt % args}\n")

    def send_json(self, code: int, obj: object) -> None:
        """Answer with status CODE and OBJ as JSON."""
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def authed(self) -> bool:
        """True if no password is set or the request has it; otherwise answer 401 and return False."""
        if not self.password:
            return True
        h = self.headers.get("Authorization", "")
        if h.startswith("Basic "):
            # A malformed header (bad base64, not UTF-8, non-ASCII password) is a wrong password.
            with contextlib.suppress(ValueError, TypeError):
                _user, _, pw = base64.b64decode(h[6:]).decode().partition(":")
                if hmac.compare_digest(pw, self.password):
                    return True
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="Supply Crate"')
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def same_origin(self) -> bool:
        """False when the request comes from another website's page (cross-origin)."""
        # Block other websites from posting to this server from your browser.
        origin = self.headers.get("Origin")
        if not origin:
            return True
        host = self.headers.get("Host", "")
        return urlparse(origin).netloc == host

    def server_dir(self, sid: str) -> str | None:
        """The server's folder, or None after answering 404 for an unknown server."""
        if sid not in servers(self.root):
            self.send_json(404, {"error": "Unknown server"})
            return None
        return os.path.join(self.root, sid)

    def body_json(self) -> Any:
        """The request body parsed as JSON ({} when empty). Raises ValueError if too large or not JSON."""
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ValueError("Request too large")
        return json.loads(self.rfile.read(n) or b"{}")

    def request_json(self) -> Any:
        """The request body as JSON. Raises BadRequestError (answered with 400) if it is too large or not JSON."""
        try:
            return self.body_json()
        except (ValueError, json.JSONDecodeError) as e:
            raise BadRequestError(str(e)) from e

    def query(self, keep_blank_values: bool = False) -> dict[str, list[str]]:
        """The URL's query string, parsed: {name: [values]}."""
        return parse_qs(urlparse(self.path).query, keep_blank_values=keep_blank_values)

    def query_value(self, name: str, default: str | None = "") -> str | None:
        """The first value of one query string parameter, or default if it's missing or empty."""
        return (self.query().get(name) or [default])[0]  # type: ignore[list-item]  # default may be None on purpose

    def start_job(self, sid: str, d: str, action: str, cmd: list[str], note: str = "", log: str | None = None) -> None:
        """Start a job and answer 202 with it, or 409 if the server is busy."""
        try:
            return self.send_json(202, {"job": launch_job(sid, d, action, cmd, note=note, log=log)})
        except JobBusyError as e:
            return self.send_json(409, {"error": str(e)})

    # ---------- routing ----------
    def do_GET(self) -> None:
        """Answer a GET request (after the password check)."""
        if not self.authed():
            return
        self.dispatch("GET")

    def do_PUT(self) -> None:
        """Answer a PUT request (after the password and same-origin checks)."""
        if not self.authed():
            return None
        if not self.same_origin():
            return self.send_json(403, {"error": "Cross-origin request blocked"})
        self.dispatch("PUT")
        return None

    def do_POST(self) -> None:
        """Answer a POST request (after the password and same-origin checks)."""
        if not self.authed():
            return None
        if not self.same_origin():
            return self.send_json(403, {"error": "Cross-origin request blocked"})
        self.dispatch("POST")
        return None

    def dispatch(self, method: str) -> None:
        """Find the request's route in ROUTES and call its handler; 404 if there is none.

        A route for one server gets the server id and its folder (unknown servers get a 404 here), then the
        rest of the path's groups. A BadRequestError from reading the body is answered with 400.
        """
        path = urlparse(self.path).path
        for route in ROUTES:
            m = re.fullmatch(route.path, path) if route.method == method else None
            if not m:
                continue
            args = m.groups()
            try:
                if route.server:
                    d = self.server_dir(args[0])
                    if d:
                        route.handler(self, args[0], d, *args[1:])
                else:
                    route.handler(self, *args)
            except BadRequestError as e:
                self.send_json(400, {"error": str(e)})
            return
        self.send_json(404, {"error": "Not found"})

    # ---------- the page ----------
    def send_page(self) -> None:
        """The settings editor page."""
        try:
            body = Path(os.path.join(REPO_DIR, "ark-settings-editor.html")).read_bytes()
        except OSError:
            return self.send_json(500, {"error": "ark-settings-editor.html not found in the repo folder"})
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        return None

    # ---------- servers and their jobs (start, stop, restart, save, force stop) ----------
    def list_servers(self) -> None:
        """GET /api/servers: every server's summary, and whether Docker answers."""
        states = docker_states()
        out = [server_summary(self.root, sid, states) for sid in servers(self.root)]
        return self.send_json(200, {"servers": out, "docker": states is not None})

    def job_status(self, sid: str) -> None:
        """Also works after a server was removed (its folder is gone)."""
        return self.send_json(200, {"job": job_info(sid)})

    def server_job(self, sid: str, _d: str) -> None:
        """GET …/job: the server's job."""
        return self.send_json(200, {"job": job_info(sid)})

    def server_action(self, sid: str, d: str, action: str) -> None:
        """POST …/start|stop|restart|save|forcestop: run it as the server's job."""
        try:
            data = self.body_json()
        except (ValueError, json.JSONDecodeError):
            data = {}
        warn = warn_minutes(data)
        with JOBS_LOCK:
            j = JOBS.get(sid)
            if j and j["proc"].poll() is None:
                return self.send_json(409, {"error": f"A {j['action']} is already running for this server."})
            cmd = self.server_action_command(sid, d, action, warn)
            if not cmd:
                return None
            log = os.path.join(d, "manager-last-action.log")
            with open(log, "w", encoding="utf-8") as lf:
                lf.write(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {action} requested\n")
                lf.flush()
                proc = subprocess.Popen(
                    cmd, cwd=d, stdout=lf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True
                )
            JOBS[sid] = {"action": action, "started": time.time(), "proc": proc, "log": log}
        if action in ANNOUNCED_ACTIONS:
            threading.Thread(
                target=announce_when_done, args=(sid, action, proc, requested_by(data)), daemon=True
            ).start()
        return self.send_json(202, {"job": job_info(sid)})

    def server_action_command(self, sid: str, d: str, action: str, warn: str) -> list[str] | None:
        """The command for start/stop/forcestop/save/restart, or None after answering why it can't run."""
        if action == "start":
            cmd = ["bash", "./start.sh"]
        elif action == "stop":
            cmd = ["bash", "./stop.sh", warn]
        elif action == "forcestop":
            cmd = ["bash", "./stop.sh", "--force"]
        elif action == "save":
            wait = SAVE_COOLDOWN - (time.time() - LAST_SAVE.get(sid, 0))
            if wait > 0:
                self.send_json(429, {"error": f"A save was just made. You can save again in {int(wait) + 1} seconds."})
                return None
            cmd = module_command("rcon", d, "--save-and-wait")
            LAST_SAVE[sid] = time.time()
        else:
            cmd = ["bash", "-c", f"bash ./stop.sh {warn} && bash ./start.sh"]
        for s in ("start.sh", "stop.sh"):
            if s in " ".join(cmd) and not os.path.isfile(os.path.join(d, s)):
                self.send_json(400, {"error": f"{s} not found in {sid}"})
                return None
        return cmd

    # ---------- settings files (GameUserSettings.ini, Game.ini, server.env) ----------
    def read_files(self, _sid: str, d: str) -> None:
        """GET …/files: the settings files' text, plus compose.yaml override warnings."""
        files = {}
        for fid, rel in FILES.items():
            p = os.path.join(d, rel)
            files[fid] = Path(p).read_text(encoding="utf-8-sig", errors="replace") if os.path.isfile(p) else None
        return self.send_json(
            200,
            {
                "files": files,
                "warnings": compose_override_warnings(d),
                "names": {k: os.path.basename(v) for k, v in FILES.items()},
            },
        )

    def save_files(self, _sid: str, d: str) -> None:
        """PUT …/files: back up and write changed settings files (refused if changed on disk meanwhile)."""
        data = self.request_json()
        changes = {k: v for k, v in (data.get("files") or {}).items() if k in FILES and isinstance(v, str)}
        base = data.get("base") or {}
        if not changes:
            return self.send_json(400, {"error": "Nothing to save"})
        changed = changed_on_disk(d, changes, base)
        if changed:
            return self.send_json(
                409,
                {
                    "error": (
                        f"{changed} was changed on disk since you opened it. Reload the server "
                        "to get the latest version."
                    )
                },
            )
        # Never let a save make the world unloadable (a -newsaveformat world without -newsaveformat crash-loops).
        if "env" in changes and not data.get("allowSaveFormat"):
            problem = launchline.env_text_blocks_world(d, changes["env"])
            if problem:
                return self.send_json(409, {"error": problem, "code": "newsaveformat"})
        stamp = back_up_and_write(d, changes)
        return self.send_json(
            200, {"saved": [os.path.basename(FILES[f]) for f in changes], "backup": f"config-backups/{stamp}"}
        )

    # ---------- server log and terminal ----------
    def stream_logs(self, _sid: str, d: str) -> None:
        """Server-Sent Events: live `docker logs -f` plus the manager's action log (see LogStream).

        Ends when the browser disconnects.
        """
        stream = LogStream(d)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        stream.start()
        try:
            self.wfile.write(b"retry: 3000\n\n")
            self.wfile.flush()
            while True:
                items = stream.next_batch()
                if items:
                    payload = json.dumps([{"k": k, "t": t} for k, t in items])
                    self.wfile.write(b"data: " + payload.encode() + b"\n\n")
                else:
                    self.wfile.write(b": ping\n\n")  # keeps the connection alive and detects closed tabs
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            stream.close()

    def open_terminal(self, _sid: str, d: str) -> None:
        """POST …/terminal: open a terminal window with the server log (only from this PC)."""
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            return self.send_json(400, {"error": "“Open in terminal” only works in a browser on the server PC itself."})
        ctr = container_name(d)
        if not ctr:
            return self.send_json(400, {"error": "No container_name in compose.yaml"})
        cmd = f"docker logs -f --tail 200 {ctr}; echo; read -rp 'Log ended. Press Enter to close.'"
        env = dict(os.environ)
        env.setdefault("DISPLAY", ":0")
        for term, args in (
            ("x-terminal-emulator", ["-e", "bash", "-c", cmd]),
            ("gnome-terminal", ["--", "bash", "-c", cmd]),
            ("konsole", ["-e", "bash", "-c", cmd]),
            ("xfce4-terminal", ["-x", "bash", "-c", cmd]),
            ("mate-terminal", ["-x", "bash", "-c", cmd]),
            ("xterm", ["-e", "bash", "-c", cmd]),
        ):
            exe = shutil.which(term)
            if exe:
                try:
                    subprocess.Popen(
                        [exe, *args],
                        env=env,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                    return self.send_json(200, {"terminal": term})
                except OSError:
                    continue
        return self.send_json(
            500,
            {
                "error": (
                    "No terminal program found (tried x-terminal-emulator, gnome-terminal, konsole, "
                    "xfce4-terminal, mate-terminal, xterm)."
                )
            },
        )

    # ---------- players and admin commands over RCON ----------
    def player_list(self, sid: str, d: str) -> None:
        """GET …/players: who is online."""
        return self.send_json(200, get_players(sid, d))

    def admin_action(self, sid: str, d: str, kind: str) -> None:
        """POST …/rcon|broadcast|kick|ban|unban: one admin command over RCON, logged."""
        data = self.request_json()
        who = self.client_address[0]
        if kind == "rcon":
            command = " ".join(str(data.get("command") or "").split("\n")).strip()
            if not command:
                return self.send_json(400, {"error": "Type a command first."})
            if len(command) > MAX_COMMAND:
                return self.send_json(400, {"error": "Command is too long."})
            if command.split()[0].lower() in BLOCKED_COMMANDS:
                return self.send_json(
                    400,
                    {
                        "error": (
                            "Use the Stop or Restart button instead: it warns players and waits for the save to finish."
                        )
                    },
                )
            log_text = f"console: {command}"
        elif kind == "broadcast":
            msg = " ".join(str(data.get("message") or "").split())
            if not msg:
                return self.send_json(400, {"error": "Type a message first."})
            if len(msg) > MAX_BROADCAST:
                return self.send_json(400, {"error": f"Message is too long ({MAX_BROADCAST} characters max)."})
            command, log_text = f"ServerChat {msg}", f"broadcast: {msg}"
        else:  # kick / ban / unban
            pid = str(data.get("id") or "").strip()
            if not PLAYER_ID.fullmatch(pid):
                return self.send_json(400, {"error": "That doesn't look like a player ID (Steam or Epic)."})
            name = str(data.get("name") or "")[:80]
            command = {"kick": "KickPlayer", "ban": "BanPlayer", "unban": "UnbanPlayer"}[kind] + " " + pid
            log_text = f"{kind}: {pid}" + (f" ({name})" if name else "")
        try:
            reply = rcon_run(sid, d, command, timeout=30)
        except RuntimeError as e:
            admin_log(d, who, f"{log_text}  -> FAILED: {e}")
            return self.send_json(502, {"error": str(e)})
        admin_log(d, who, log_text)
        if kind in ("kick", "ban"):
            PLAYERS_CACHE.pop(sid, None)
        return self.send_json(200, {"reply": reply, "command": command})

    # ---------- backups and undo points ----------
    def list_backups(self, sid: str, d: str) -> None:
        """GET …/backups: the current world and everything that can be restored."""
        ctr = container_name(d)
        try:
            items = backuplib.list_items(d)
        except OSError as e:
            return self.send_json(500, {"error": f"Can't read backups: {e}"})
        return self.send_json(
            200,
            {
                "current": backuplib.current_world(d),
                "items": items,
                "state": container_state(ctr) if ctr else None,
                "job": job_info(sid),
            },
        )

    def backup_format(self, _sid: str, d: str) -> None:
        """GET …/backups/format?id=: does the backup's save format fit the launch options?"""
        try:
            return self.send_json(200, backuplib.format_check(d, self.query_value("id")))  # type: ignore[arg-type]  # str default: never None
        except backuplib.BackupError as e:
            return self.send_json(404, {"error": str(e)})
        except Exception as e:  # never block a restore over a diagnostic
            return self.send_json(
                200, {"match": True, "format": "unknown", "text": f"Couldn't check the save format: {e}"}
            )

    def download_backup(self, sid: str, d: str) -> None:
        """GET …/backups/download?id=: the backup file, or a folder as .tar.gz."""
        try:
            it = backuplib.find(d, self.query_value("id"))  # type: ignore[arg-type]  # str default: never None
        except backuplib.BackupError as e:
            return self.send_json(404, {"error": str(e)})
        path = backuplib.item_path(d, it)
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", f"{sid}_{it['name']}")
        if os.path.isfile(path):
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(os.path.getsize(path)))
            self.send_header("Content-Disposition", f'attachment; filename="{safe}"')
            self.end_headers()
            with open(path, "rb") as f:
                shutil.copyfileobj(f, self.wfile, 1024 * 1024)
            return None
        # A folder (set-aside world, settings backup): stream it as .tar.gz
        self.send_response(200)
        self.send_header("Content-Type", "application/gzip")
        self.send_header("Content-Disposition", f'attachment; filename="{safe}.tar.gz"')
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            with tarfile.open(fileobj=self.wfile, mode="w|gz") as tar:
                tar.add(path, arcname=it["name"])
        except (BrokenPipeError, ConnectionResetError):
            pass
        self.close_connection = True
        return None

    def backup_action(self, sid: str, d: str, action: str) -> None:
        """POST …/backups/create|restore|delete."""
        data = self.request_json()
        if action == "delete":
            return self.delete_undo_points(sid, d, data)
        if action == "restore":
            return self.restore_backup(sid, d, data)
        return self.create_backup(sid, d)

    def delete_undo_points(self, sid: str, d: str, data: dict[str, Any]) -> None:
        """Undo points only; never while a restore/import may be writing one."""
        job = job_info(sid)
        if job and job["running"]:
            return self.send_json(409, {"error": f"Wait until the {job['action']} has finished."})
        ids = data.get("ids") or []
        if not isinstance(ids, list) or not ids:
            return self.send_json(400, {"error": "Nothing to delete."})
        lines: list[str] = []
        try:
            res = backuplib.delete_undo_points(d, [str(i) for i in ids], log=lines.append)
        except backuplib.BackupError as e:
            return self.send_json(400, {"error": str(e)})
        except OSError as e:
            return self.send_json(500, {"error": f"Couldn't delete everything: {e}"})
        for line in lines:
            admin_log(d, "backups", line)
        return self.send_json(200, res)

    def restore_backup(self, sid: str, d: str, data: dict[str, Any]) -> None:
        """Settings: a quick file copy. World: stop (with warning) -> restore -> optional start, as a job."""
        try:
            it = backuplib.find(d, str(data.get("id") or ""))
        except backuplib.BackupError as e:
            return self.send_json(404, {"error": str(e)})
        if not it["restorable"]:
            return self.send_json(400, {"error": f"{it['name']} can't be restored: {it['note']}"})
        if it["scope"] == "settings":  # quick file copy, no server stop needed
            try:
                res = backuplib.restore(d, it["id"], log=lambda *_: None)
            except (backuplib.BackupError, OSError) as e:
                return self.send_json(400, {"error": str(e)})
            return self.send_json(200, {"settings": res})
        if not os.path.isfile(os.path.join(d, "stop.sh")) or not os.path.isfile(os.path.join(d, "start.sh")):
            return self.send_json(400, {"error": f"stop.sh / start.sh not found in {sid}"})
        start_after = "1" if data.get("startAfter") else "0"
        match = "--match-format" if data.get("matchFormat") else ""
        # stop.sh does nothing if the server is already stopped; it refuses to stop if the save fails.
        script = (
            'set -e; bash ./stop.sh "$1"; "$2" -m "$3" restore . "$4" $6; '
            'if [ "$5" = 1 ]; then bash ./start.sh; else echo "Restore finished. The server stays stopped."; fi'
        )
        bpy = module("backups")
        cmd = ["bash", "-c", script, "restore", warn_minutes(data), sys.executable, bpy, it["id"], start_after, match]
        note = f"{it['name']}" + (" (launch options matched to its save format)" if match else "")
        return self.start_job(sid, d, "restore", cmd, note=note)

    def create_backup(self, sid: str, d: str) -> None:
        """Save first if the server is running, then write the archive."""
        bpy, rcon = module("backups"), module("rcon")
        ctr = container_name(d)
        if (container_state(ctr) if ctr else None) == "running":
            script = 'set -e; "$1" -m "$2" . --save-and-wait; "$1" -m "$3" create .'
            cmd = ["bash", "-c", script, "backup", sys.executable, rcon, bpy]
            LAST_SAVE[sid] = time.time()
        else:
            cmd = module_command("backups", "create", ".")
        return self.start_job(sid, d, "backup", cmd)

    # ---------- worlds, new servers, removing servers ----------
    def list_worlds(self) -> None:
        """GET /api/worlds: every world that can be imported."""
        try:
            return self.send_json(
                200, {"sources": worlds.sources(self.root, exclude=self.query_value("exclude", None))}
            )
        except OSError as e:
            return self.send_json(500, {"error": f"Can't look for worlds: {e}"})

    def import_world(self, sid: str, d: str) -> None:
        """Stop (with warning) -> import a world (current one moved aside as an undo point) -> optional start."""
        data = self.request_json()
        src = str(data.get("source") or "")
        probs, _ = worlds.check(self.root, d, src)
        if probs:
            return self.send_json(400, {"error": "\n".join(probs)})
        for s in ("stop.sh", "start.sh"):
            if not os.path.isfile(os.path.join(d, s)):
                return self.send_json(400, {"error": f"{s} not found in {sid}"})
        script = (
            'set -e; bash ./stop.sh "$1"; "$2" -m "$3" import . "$4" --root "$5" $6; '
            'if [ "$7" = 1 ]; then bash ./start.sh; else echo "Import finished. The server stays stopped."; fi'
        )
        cmd = [
            "bash",
            "-c",
            script,
            "import",
            warn_minutes(data),
            sys.executable,
            module("worlds"),
            src,
            self.root,
            "--mods" if data.get("copyMods") else "",
            "1" if data.get("startAfter") else "0",
        ]
        admin_log(d, self.client_address[0], f"imported a world: {src}")
        return self.start_job(sid, d, "import", cmd, note=src)

    def new_server_defaults(self) -> None:
        """GET /api/new-server: what the new-server wizard starts with."""
        try:
            return self.send_json(200, newsrv.defaults(self.root))
        except (OSError, newsrv.NewServerError) as e:
            return self.send_json(500, {"error": f"Can't prepare a new server: {e}"})

    def new_server(self) -> None:
        """Wizard: {..., dryRun} -> problems only; otherwise create the folder (and optionally start it)."""
        data = self.request_json()
        if not isinstance(data, dict):
            return self.send_json(400, {"error": "Bad request"})
        with NEW_SERVER_LOCK:
            try:
                p, problems = newsrv.plan(self.root, data)
            except OSError as e:
                return self.send_json(500, {"error": str(e)})
            summary = {k: p[k] for k in NEW_SERVER_SUMMARY}
            if data.get("dryRun"):
                return self.send_json(200, {"plan": summary, "problems": problems})
            if problems:
                return self.send_json(400, {"error": "\n".join(problems), "problems": problems})
            start = bool(data.get("start"))
            if start and not data.get("startAnyway"):
                pre = newsrv.preflight(self.root)
                if not pre["ok"]:
                    return self.send_json(
                        409,
                        {
                            "error": "Not enough room to start a new server right now.",
                            "code": "preflight",
                            "checks": pre["checks"],
                        },
                    )
            try:
                p = newsrv.create(self.root, data, log=lambda *_: None)
            except newsrv.NewServerError as e:
                return self.send_json(400, {"error": str(e), "problems": str(e).split("\n")})
            except OSError as e:
                return self.send_json(500, {"error": f"Couldn't write the server folder: {e}"})
        admin_log(
            p["path"],
            self.client_address[0],
            "created this server" + (f" (settings copied from {p['copyFrom']})" if p["copyFrom"] else ""),
        )
        out = {"server": p["folder"], "path": p["path"], "plan": summary, "notes": p.get("notes", []), "job": None}
        out["job"] = self.first_job(p, start)
        return self.send_json(201, out)

    def first_job(self, p: dict[str, Any], start: bool) -> dict[str, Any] | None:
        """After creating a server: copy its world in (then start if asked), or just start it. Returns the job."""
        sid = p["folder"]
        if p.get("world"):  # copy the world in (can take a while: a job), then start if asked
            script = (
                'set -e; "$1" -m "$2" import . "$3" --root "$4"; '
                'if [ "$5" = 1 ]; then bash ./start.sh; else echo "World imported. Start the server when you are '
                'ready."; fi'
            )
            cmd = [
                "bash",
                "-c",
                script,
                "import",
                sys.executable,
                module("worlds"),
                p["world"],
                self.root,
                "1" if start else "0",
            ]
            first_line = f"import requested: {p['world']}" + (" (then first start)" if start else "")
            action = "import"
        elif start:
            cmd = ["bash", "./start.sh"]
            first_line = "start requested (first start: downloads the game and mods)"
            action = "start"
        else:
            return None
        with JOBS_LOCK:
            log = os.path.join(p["path"], "manager-last-action.log")
            with open(log, "w", encoding="utf-8") as lf:
                lf.write(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {first_line}\n")
                lf.flush()
                proc = subprocess.Popen(
                    cmd,
                    cwd=p["path"],
                    stdout=lf,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    start_new_session=True,
                )
            JOBS[sid] = {"action": action, "started": time.time(), "proc": proc, "log": log}
        return job_info(sid)

    def remove_server(self, sid: str, d: str) -> None:
        """Stop (with warning) -> remove the stopped container -> move the folder to Archive/. Nothing deleted."""
        data = self.request_json()
        name = read_env(os.path.join(d, "server.env")).get("SESSION_NAME") or sid
        if str(data.get("confirm") or "").strip() not in (name, sid):
            return self.send_json(400, {"error": f"Type the server's name ({name}) to confirm."})
        if not os.path.isfile(os.path.join(d, "stop.sh")):
            return self.send_json(400, {"error": f"stop.sh not found in {sid}"})
        warn = warn_minutes(data)
        log = os.path.join(tempfile.gettempdir(), f"ark-manager-remove-{re.sub(r'[^A-Za-z0-9._-]', '_', sid)}.log")
        script = 'set -e; bash ./stop.sh "$1"; "$2" -m "$3" remove "$4" --server "$5"'
        cmd = ["bash", "-c", script, "remove", warn, sys.executable, module("newserver"), self.root, sid]
        admin_log(d, self.client_address[0], "removed this server (moved to Archive)")
        return self.start_job(sid, d, "remove", cmd, log=log)

    # ---------- launch line and game data ----------
    def launch_line(self, _sid: str, d: str) -> None:
        """GET …/launch: the launch line report."""
        ctr = container_name(d)
        try:
            rep = launchline.report(d, container_state(ctr) if ctr else None)
        except Exception as e:  # never break the page over a diagnostic view
            return self.send_json(500, {"error": f"Can't build the launch line: {e}"})
        return self.send_json(200, rep)

    def game_data(self, sid: str, d: str) -> None:
        """GET …/gamedata[?rescan=1]: item names, recipes and stack sizes (scanned in the background)."""
        res = GAMEDATA.get(sid, d, rescan=self.query_value("rescan") == "1")
        err = GAMEDATA.error(sid)
        if err and not res.get("scanning"):
            res = dict(res or {}, error=err)
        return self.send_json(200, res)

    # ---------- mods and the Steam Workshop ----------
    def steam_key(self) -> None:
        """GET /api/steamkey: whether a Steam Web API key is saved (only its last 4 characters)."""
        k = workshop.load_key()
        return self.send_json(200, {"hasKey": bool(k), "keyEnd": k[-4:] if k else "", "file": workshop.key_path()})

    def save_steam_key(self) -> None:
        """PUT /api/steamkey: check the key with Steam and save it, or clear it."""
        data = self.request_json()
        if data.get("clear"):
            with contextlib.suppress(FileNotFoundError):
                os.remove(workshop.key_path())
            return self.send_json(200, {"hasKey": False, "keyEnd": ""})
        key = str(data.get("key") or "").strip()
        if not workshop.KEY_RE.fullmatch(key):
            return self.send_json(
                400,
                {
                    "error": (
                        "That doesn't look like a Steam Web API key: it is 32 letters and numbers (0-9, A-F), "
                        "shown on steamcommunity.com/dev/apikey."
                    )
                },
            )
        try:
            workshop.check_key(key)
        except workshop.SearchError as e:
            if e.code == "badkey":
                return self.send_json(400, {"error": str(e), "code": e.code})
            return self.send_json(
                502, {"error": f"{e} The key was not saved; try again when Steam can be reached.", "code": e.code}
            )
        try:
            workshop.save_key(key)
        except OSError as e:
            return self.send_json(500, {"error": f"Couldn't save the key: {e}"})
        return self.send_json(200, {"hasKey": True, "keyEnd": key[-4:]})

    def workshop_search(self) -> None:
        """GET /api/workshop/search?q=&sort=&cursor=: search the Workshop."""
        try:
            found = workshop.search(
                self.query_value("q"),
                self.query_value("sort", "relevance"),  # type: ignore[arg-type]  # str default: never None
                self.query_value("cursor", "*"),
            )
        except workshop.SearchError as e:
            return self.send_json(400 if e.code in ("nokey", "badkey") else 502, {"error": str(e), "code": e.code})
        return self.send_json(200, found)

    def workshop_details(self) -> None:
        """GET /api/workshop?ids=: Workshop details for mod IDs."""
        try:
            ids = workshop.parse_ids(self.query_value("ids"))
        except ValueError as e:
            return self.send_json(400, {"error": str(e)})
        det, err = workshop.details(ids[:200], refresh=bool(self.query().get("refresh")))
        return self.send_json(200, {"items": det, "error": err})

    def server_mods(self, _sid: str, d: str) -> None:
        """GET …/mods[?ids=]: the server's mods with Workshop details and status."""
        q = self.query(keep_blank_values=True)
        try:
            ids = workshop.parse_ids(q["ids"][0]) if "ids" in q else None
        except ValueError as e:
            return self.send_json(400, {"error": str(e)})
        return self.send_json(200, workshop.server_mods(d, ids, refresh=bool(q.get("refresh"))))

    # ---------- Discord bot ----------
    def discord_settings(self) -> None:
        """GET /api/discord: bot settings and status."""
        return self.send_json(200, discord_info())

    def discord_save(self) -> None:
        """PUT /api/discord: check and save bot settings, then restart the bot."""
        data = self.request_json()
        cfg = discordbot.load_config()
        try:
            if "allowedUsers" in data:
                cfg["allowedUsers"] = discord_ids(data["allowedUsers"], "user")
            if "allowedRoles" in data:
                cfg["allowedRoles"] = discord_ids(data["allowedRoles"], "role")
            if "channelId" in data:
                ch = discord_ids(data["channelId"], "channel")
                if len(ch) > 1:
                    raise ValueError("Give one channel ID (or leave it empty for any channel).")
                cfg["channelId"] = ch[0] if ch else ""
        except ValueError as e:
            return self.send_json(400, {"error": str(e)})
        if "access" in data:
            if data["access"] not in ("list", "discord"):
                return self.send_json(400, {"error": "access must be 'list' or 'discord'"})
            cfg["access"] = data["access"]
        warning = None
        token = str(data.get("token") or "").strip()
        if token.lower().startswith("bot "):
            token = token[4:].strip()
        if token:
            problem, warning = discord_token_problem(token)
            if problem:
                return self.send_json(400, {"error": problem})
            cfg["token"] = token
        if data.get("clearToken"):
            cfg["token"], cfg["enabled"] = "", False
        if "enabled" in data:
            cfg["enabled"] = bool(data["enabled"]) and bool(cfg["token"])
        try:
            discordbot.save_config(cfg)
        except OSError as e:
            return self.send_json(500, {"error": f"Couldn't save the Discord settings: {e}"})
        if BOT:
            BOT.apply(cfg)
        out = discord_info()
        out["warning"] = warning
        return self.send_json(200, out)

    def discord_test(self) -> None:
        """POST /api/discord/test: check the saved token with Discord."""
        cfg = discordbot.load_config()
        if not cfg["token"]:
            return self.send_json(400, {"error": "Paste the bot token first."})
        try:
            return self.send_json(200, discordbot.check_token(cfg["token"]))
        except discordbot.DiscordError as e:
            return self.send_json(400, {"error": str(e)})

    # ---------- schedules and crash alerts ----------
    def schedules_overview(self) -> None:
        """GET /api/schedules: the Schedules page."""
        if not SCHED:
            return self.send_json(503, {"error": "Schedules aren't running."})
        return self.send_json(200, SCHED.overview())

    def schedules_save(self, what: str) -> None:
        """PUT /api/schedules/<server id or "alerts">: save schedule or alert settings."""
        if not SCHED:
            return self.send_json(503, {"error": "Schedules aren't running."})
        data = self.request_json()
        try:
            if what == "alerts":
                SCHED.set_alerts(data)
            else:
                if what not in servers(self.root):
                    return self.send_json(404, {"error": "Unknown server"})
                SCHED.set_settings(what, data)
        except ValueError as e:
            return self.send_json(400, {"error": str(e)})
        except OSError as e:
            return self.send_json(500, {"error": f"Couldn't save the schedule: {e}"})
        return self.send_json(200, SCHED.overview())

    def schedules_post(self, sid: str, action: str) -> None:
        """POST /api/schedules/<id>/check|cancel|test: check for updates, cancel, test alert."""
        if not SCHED:
            return self.send_json(503, {"error": "Schedules aren't running."})
        if sid == "alerts" and action == "test":
            try:
                SCHED.test_alert()
            except ValueError as e:
                return self.send_json(400, {"error": str(e)})
            except discordbot.DiscordError as e:
                hint = " Give the bot View Channel and Send Messages in that channel." if e.status in (403, 404) else ""
                return self.send_json(400, {"error": f"{e}{hint}"})
            return self.send_json(200, {"ok": True})
        if sid not in servers(self.root):
            return self.send_json(404, {"error": "Unknown server"})
        if action == "check":
            started = SCHED.check_now(sid, auto=False)
            return self.send_json(202, {"checking": True, "already": not started})
        if action == "cancel":
            r = SCHED.cancel(sid)
            if not r:
                return self.send_json(
                    409, {"error": "There's no scheduled restart to cancel (stopping may already have begun)."}
                )
            return self.send_json(200, {"result": r})
        return self.send_json(404, {"error": "Not found"})


def changed_on_disk(d: str, changes: dict[str, str], base: dict[str, str | None]) -> str | None:
    """The name of the first file in changes that differs on disk from what the editor loaded (base), if any."""
    for fid in changes:
        p = os.path.join(d, FILES[fid])
        cur = Path(p).read_text(encoding="utf-8-sig", errors="replace") if os.path.isfile(p) else None
        if (
            fid in base
            and base[fid] is not None
            and cur is not None
            and cur.replace("\r\n", "\n") != base[fid].replace("\r\n", "\n")  # type: ignore[union-attr]  # checked for None above
        ):
            return os.path.basename(p)
    return None


def back_up_and_write(d: str, changes: dict[str, str]) -> str:
    """Copy the files about to change into config-backups/<stamp>/, then write the new text. Returns the stamp."""
    stamp = datetime.datetime.now().strftime("%Y-%m-%d-%H-%M-%S")
    bdir = os.path.join(d, "config-backups", stamp)
    os.makedirs(bdir, exist_ok=True)
    for fid in changes:
        p = os.path.join(d, FILES[fid])
        if os.path.isfile(p):
            with open(p, "rb") as src, open(os.path.join(bdir, os.path.basename(p)), "wb") as dst:
                dst.write(src.read())
    for fid, text in changes.items():
        atomic_write(os.path.join(d, FILES[fid]), text)
    return stamp


def discord_token_problem(token: str) -> tuple[str | None, str | None]:
    """Check a pasted bot token: (error to show instead of saving, warning to show after saving)."""
    if not re.fullmatch(r"[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{4,}\.[A-Za-z0-9_\-]{20,}", token):
        return (
            "That doesn't look like a bot token. In the Developer Portal open your app → Bot → "
            "Reset Token, and copy the whole token."
        ), None
    try:
        discordbot.check_token(token)
    except discordbot.DiscordError as e:
        if e.status in (401, 403):
            return "Discord says this token is wrong. Copy it again (Bot → Reset Token).", None
        return None, f"Couldn't check the token with Discord right now ({e}). Saved it anyway."
    return None, None


@dataclass(frozen=True)
class Route:
    """One kind of request: its method, its path and the Handler method that answers it.

    The path is a regular expression that must match the whole path.

    server=True: the path's first group is a server id. Unknown servers get a 404 before the handler is called;
    the handler gets (server id, server folder, the path's other groups).
    """

    method: str
    path: str
    handler: Callable[..., None]
    server: bool = False


SERVER = r"/api/servers/([^/]+)"  # a path below one server; the group is the server id
ROUTES = [
    # the page
    Route("GET", r"/(?:index\.html)?", Handler.send_page),
    # servers and their jobs
    Route("GET", r"/api/servers", Handler.list_servers),
    Route("GET", r"/api/jobs/([^/]+)", Handler.job_status),
    Route("GET", SERVER + r"/job", Handler.server_job, server=True),
    Route("POST", SERVER + r"/(start|stop|restart|save|forcestop)", Handler.server_action, server=True),
    # settings files
    Route("GET", SERVER + r"/files", Handler.read_files, server=True),
    Route("PUT", SERVER + r"/files", Handler.save_files, server=True),
    # server log and terminal
    Route("GET", SERVER + r"/logs", Handler.stream_logs, server=True),
    Route("POST", SERVER + r"/terminal", Handler.open_terminal, server=True),
    # players and admin commands
    Route("GET", SERVER + r"/players", Handler.player_list, server=True),
    Route("POST", SERVER + r"/(rcon|broadcast|kick|ban|unban)", Handler.admin_action, server=True),
    # backups
    Route("GET", SERVER + r"/backups", Handler.list_backups, server=True),
    Route("GET", SERVER + r"/backups/format", Handler.backup_format, server=True),
    Route("GET", SERVER + r"/backups/download", Handler.download_backup, server=True),
    Route("POST", SERVER + r"/backups/(create|restore|delete)", Handler.backup_action, server=True),
    # worlds, new servers, removing servers
    Route("GET", r"/api/worlds", Handler.list_worlds),
    Route("POST", SERVER + r"/import", Handler.import_world, server=True),
    Route("GET", r"/api/new-server", Handler.new_server_defaults),
    Route("POST", r"/api/new-server", Handler.new_server),
    Route("POST", SERVER + r"/remove", Handler.remove_server, server=True),
    # launch line and game data
    Route("GET", SERVER + r"/launch", Handler.launch_line, server=True),
    Route("GET", SERVER + r"/gamedata", Handler.game_data, server=True),
    # mods and the Steam Workshop
    Route("GET", r"/api/steamkey", Handler.steam_key),
    Route("PUT", r"/api/steamkey", Handler.save_steam_key),
    Route("GET", r"/api/workshop/search", Handler.workshop_search),
    Route("GET", r"/api/workshop", Handler.workshop_details),
    Route("GET", SERVER + r"/mods", Handler.server_mods, server=True),
    # Discord bot
    Route("GET", r"/api/discord", Handler.discord_settings),
    Route("PUT", r"/api/discord", Handler.discord_save),
    Route("POST", r"/api/discord/test", Handler.discord_test),
    # schedules and crash alerts
    Route("GET", r"/api/schedules", Handler.schedules_overview),
    Route("PUT", r"/api/schedules/([^/]+)", Handler.schedules_save),
    Route("POST", r"/api/schedules/([^/]+)/(check|cancel|test)", Handler.schedules_post),
]


def main() -> None:
    """Parse the command line, start the Discord bot and the scheduler, and serve until stopped."""
    ap = argparse.ArgumentParser(description="Supply Crate web UI")
    ap.add_argument(
        "--root",
        default=default_root(),
        help="Folder that contains the server folders (default: ../Servers if it exists, else ..)",
    )
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--lan", action="store_true", help="Listen on all network interfaces (requires --password)")
    ap.add_argument(
        "--password", default=os.environ.get("ARK_MANAGER_PASSWORD"), help="Require this password (any username)"
    )
    a = ap.parse_args()
    if a.lan and not a.password:
        sys.exit(
            "--lan needs --password (or ARK_MANAGER_PASSWORD) so others on your network can't change your servers."
        )
    Handler.root = os.path.abspath(a.root)
    Handler.password = a.password
    export_pythonpath()  # jobs run the package's command-line tools as `python3 -m supply_crate.…`
    host = "0.0.0.0" if a.lan else "127.0.0.1"  # noqa: S104  # --lan asks for this and needs a password
    found = servers(Handler.root)
    print(f"Supply Crate: {len(found)} server(s) in {Handler.root}: {', '.join(found) or '-'}")
    print(f"Open http://{'<this-pc-ip>' if a.lan else 'localhost'}:{a.port}   (Ctrl+C to quit)")
    httpd = ThreadingHTTPServer((host, a.port), Handler)
    global BOT  # noqa: PLW0603  # goes in ROADMAP step D19
    BOT = discordbot.Runner(
        f"http://127.0.0.1:{a.port}", a.password, log=lambda msg: print("discord: " + msg, flush=True)
    )
    BOT.apply()  # starts the bot if it's set up and switched on
    global SCHED  # noqa: PLW0603  # goes in ROADMAP step D19
    SCHED = schedules.Scheduler(Host(Handler.root), log=lambda msg: print("schedules: " + msg, flush=True))
    SCHED.start()
    httpd.serve_forever()
