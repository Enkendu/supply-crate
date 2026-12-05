#!/usr/bin/env python3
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

Usage:
    python3 ark-manager.py                       # http://localhost:8080 (this PC only)
    python3 ark-manager.py --lan --password XYZ  # other devices, login required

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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

FILES = {  # id -> path relative to the server folder
    "G": "config/GameUserSettings.ini",
    "M": "config/Game.ini",
    "env": "server.env",
}
MAX_BODY = 5 * 1024 * 1024
JOBS = {}  # server id -> {"action","started","proc","log"}
JOBS_LOCK = threading.Lock()
LAST_SAVE = {}  # server id -> time the last manual save started
SAVE_COOLDOWN = 60  # seconds between manual saves
NEW_SERVER_LOCK = threading.Lock()  # one server created at a time (ports and names are checked, then written)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import backups as backuplib  # noqa: E402
import discordbot  # noqa: E402
import gamedata  # noqa: E402
import launchline  # noqa: E402
import newserver as newsrv  # noqa: E402
import rcon as rconlib  # noqa: E402
import schedules  # noqa: E402
import workshop  # noqa: E402
import worlds  # noqa: E402

GAMEDATA = gamedata.Scanner()  # item names + normal recipes read from each server's game files
BOT = None  # discordbot.Runner, set in main()
SCHED = None  # schedules.Scheduler, set in main()

# Terminal colour/cursor codes (arkmanager prints e.g. ESC[0;36m[INFO]ESC[0;39m) and other control characters.
ANSI_RE = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][0-9A-Za-z]|\x1b[ -~]|[\x00-\x08\x0b-\x1f\x7f]"
)


def clean_line(text):
    return ANSI_RE.sub("", text)


RCON_LOCKS = {}  # server id -> lock, so one server only gets one RCON connection at a time
RCON_LOCKS_GUARD = threading.Lock()
PLAYERS_CACHE = {}  # server id -> (time, result), shared by every open browser tab
PLAYERS_TTL = 5
PLAYER_ID = re.compile(r"[0-9A-Za-z]{5,40}")  # Steam IDs are 17 digits; Epic (crossplay) IDs are 32 hex characters
# Console commands that would shut the server down without the safe save -> use Stop/Restart instead.
BLOCKED_COMMANDS = {"doexit", "quit", "exit"}


def rcon_lock(sid):
    with RCON_LOCKS_GUARD:
        return RCON_LOCKS.setdefault(sid, threading.Lock())


def rcon_run(sid, folder, command, timeout=15):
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


def parse_players(text):
    """ListPlayers reply -> [{"n": 0, "name": ..., "id": ...}]. Lines look like '0. Some Name, 76561198000000000'."""
    out = []
    for line in text.splitlines():
        m = re.match(r"\s*(\d+)\.\s+(.*),\s*([0-9A-Za-z]{5,40})\s*$", line)
        if m:
            out.append({"n": int(m.group(1)), "name": m.group(2).strip(), "id": m.group(3)})
    return out


def admin_log(folder, who, text):
    """Keep a record of admin actions (kick, ban, broadcast, console) in <server>/manager-admin.log."""
    try:
        with open(os.path.join(folder, "manager-admin.log"), "a", encoding="utf-8") as f:
            f.write(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {who} {text}\n")
    except OSError:
        pass


def default_root():
    """ARK_SERVERS_ROOT, else <parent of this repo>/Servers if it exists, else the parent of this repo.

    Works for both  ArkServers/{ark-server-manager, Servers/<server>...}
    and  ArkServers/{ark-server-manager, <server>...}.
    """
    env = os.environ.get("ARK_SERVERS_ROOT")
    if env:
        return env
    parent = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    nested = os.path.join(parent, "Servers")
    return nested if os.path.isdir(nested) else parent


def servers(root):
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


def read_env(path):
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


def container_name(folder):
    try:
        m = re.search(
            r"^\s*container_name:\s*(\S+)", Path(os.path.join(folder, "compose.yaml")).read_text(encoding="utf-8"), re.M
        )
        return m.group(1) if m else None
    except OSError:
        return None


def docker_states():
    """{container_name: status text} or None if docker isn't reachable."""
    try:
        r = subprocess.run(
            ["docker", "ps", "-a", "--format", "{{.Names}}\t{{.State}}\t{{.Status}}"],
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


def container_state(ctr):
    """'running', 'exited', 'created', ... or None if it doesn't exist / docker unavailable."""
    try:
        r = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Status}}", ctr], capture_output=True, text=True, timeout=10
        )
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def atomic_write(path, text):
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


def crash_info(d, state, sid=None):
    """Signs of a crash loop (see schedules.crash_signals). The scheduler keeps each container's start time, so
    restarts made with the manager don't count as crashes."""
    c = schedules.crash_signals(d, state, schedules.BASES.get(sid) if sid else None)
    c.pop("ends", None)
    return c


def discord_info():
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


def job_info(sid):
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


class JobBusy(RuntimeError):
    pass


def launch_job(sid, d, action, cmd, note="", log=None, extra=None):
    """Run cmd in the server folder as the server's one job; returns job_info. Raises JobBusy."""
    with JOBS_LOCK:
        j = JOBS.get(sid)
        if j and j["proc"].poll() is None:
            raise JobBusy(f"A {j['action']} is already running for this server.")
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
    return job_info(sid)


def cancel_scheduled(sid):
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


def get_players(sid, d):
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

    def __init__(self, root):
        self.root = root

    def servers(self):
        return servers(self.root)

    def folder(self, sid):
        return os.path.join(self.root, sid)

    def name(self, sid):
        return read_env(os.path.join(self.folder(sid), "server.env")).get("SESSION_NAME") or sid

    def container(self, sid):
        return container_name(self.folder(sid))

    def states(self):
        ds = docker_states()
        out = {}
        for sid in self.servers():
            c = self.container(sid)
            out[sid] = ((ds or {}).get(c) or {}).get("state") if ds is not None else None
        return out

    def job(self, sid):
        return job_info(sid)

    def launch(self, sid, action, cmd, note="", extra=None):
        return launch_job(sid, self.folder(sid), action, cmd, note=note, extra=extra)

    def players(self, sid):
        PLAYERS_CACHE.pop(sid, None)
        res = get_players(sid, self.folder(sid))
        return bool(res.get("online")), len(res.get("players") or [])

    def cancel(self, sid):
        return cancel_scheduled(sid)

    def admin_log(self, sid, text):
        admin_log(self.folder(sid), "schedules", text)


class Handler(BaseHTTPRequestHandler):
    server_version = "ArkManager/1"
    root = "."
    password = None

    # ---------- helpers ----------
    def log_message(self, fmt, *args):
        sys.stderr.write(f"{self.address_string()} {fmt % args}\n")

    def send_json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def authed(self):
        if not self.password:
            return True
        h = self.headers.get("Authorization", "")
        if h.startswith("Basic "):
            try:
                _user, _, pw = base64.b64decode(h[6:]).decode().partition(":")
                if hmac.compare_digest(pw, self.password):
                    return True
            except Exception:
                pass
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="Supply Crate"')
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def same_origin(self):
        # Block other websites from posting to this server from your browser.
        origin = self.headers.get("Origin")
        if not origin:
            return True
        host = self.headers.get("Host", "")
        return urlparse(origin).netloc == host

    def server_dir(self, sid):
        if sid not in servers(self.root):
            self.send_json(404, {"error": "Unknown server"})
            return None
        return os.path.join(self.root, sid)

    def body_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ValueError("Request too large")
        return json.loads(self.rfile.read(n) or b"{}")

    # ---------- routes ----------
    def do_GET(self):
        if not self.authed():
            return
        path = urlparse(self.path).path
        if path in ("/", "/index.html"):
            f = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ark-settings-editor.html")
            try:
                body = Path(f).read_bytes()
            except OSError:
                return self.send_json(500, {"error": "ark-settings-editor.html not found next to ark-manager.py"})
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/servers":
            states = docker_states()
            out = []
            for sid in servers(self.root):
                d = os.path.join(self.root, sid)
                env = read_env(os.path.join(d, "server.env"))
                ctr = container_name(d)
                st = (states or {}).get(ctr) if ctr else None
                out.append(
                    {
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
                )
            return self.send_json(200, {"servers": out, "docker": states is not None})
        if path == "/api/discord":
            return self.send_json(200, discord_info())
        if path == "/api/schedules":
            if not SCHED:
                return self.send_json(503, {"error": "Schedules aren't running."})
            return self.send_json(200, SCHED.overview())
        if path == "/api/steamkey":
            k = workshop.load_key()
            return self.send_json(200, {"hasKey": bool(k), "keyEnd": k[-4:] if k else "", "file": workshop.key_path()})
        if path == "/api/workshop/search":
            q = parse_qs(urlparse(self.path).query)
            try:
                return self.send_json(
                    200,
                    workshop.search(
                        (q.get("q") or [""])[0], (q.get("sort") or ["relevance"])[0], (q.get("cursor") or ["*"])[0]
                    ),
                )
            except workshop.SearchError as e:
                return self.send_json(400 if e.code in ("nokey", "badkey") else 502, {"error": str(e), "code": e.code})
        if path == "/api/workshop":
            q = parse_qs(urlparse(self.path).query)
            try:
                ids = workshop.parse_ids((q.get("ids") or [""])[0])
            except ValueError as e:
                return self.send_json(400, {"error": str(e)})
            det, err = workshop.details(ids[:200], refresh=bool(q.get("refresh")))
            return self.send_json(200, {"items": det, "error": err})
        m = re.fullmatch(r"/api/servers/([^/]+)/mods", path)
        if m:
            d = self.server_dir(m.group(1))
            if not d:
                return
            q = parse_qs(urlparse(self.path).query, keep_blank_values=True)
            try:
                ids = workshop.parse_ids(q["ids"][0]) if "ids" in q else None
            except ValueError as e:
                return self.send_json(400, {"error": str(e)})
            return self.send_json(200, workshop.server_mods(d, ids, refresh=bool(q.get("refresh"))))
        if path == "/api/worlds":
            ex = (parse_qs(urlparse(self.path).query).get("exclude") or [None])[0]
            try:
                return self.send_json(200, {"sources": worlds.sources(self.root, exclude=ex)})
            except OSError as e:
                return self.send_json(500, {"error": f"Can't look for worlds: {e}"})
        m = re.fullmatch(r"/api/jobs/([^/]+)", path)
        if m:  # also works after a server was removed (its folder is gone)
            return self.send_json(200, {"job": job_info(m.group(1))})
        if path == "/api/new-server":
            try:
                return self.send_json(200, newsrv.defaults(self.root))
            except (OSError, newsrv.NewServerError) as e:
                return self.send_json(500, {"error": f"Can't prepare a new server: {e}"})
        m = re.fullmatch(r"/api/servers/([^/]+)/files", path)
        if m:
            d = self.server_dir(m.group(1))
            if not d:
                return
            files = {}
            for fid, rel in FILES.items():
                p = os.path.join(d, rel)
                files[fid] = Path(p).read_text(encoding="utf-8-sig", errors="replace") if os.path.isfile(p) else None
            warnings = []
            try:
                comp = Path(os.path.join(d, "compose.yaml")).read_text(encoding="utf-8")
                for var in (
                    "ARK_EXTRA_OPTS",
                    "DISABLE_BATTLEYE",
                    "SESSION_NAME",
                    "SERVER_PASSWORD",
                    "ADMIN_PASSWORD",
                    "MAX_PLAYERS",
                    "GAME_MOD_IDS",
                ):
                    if re.search(r"^\s+" + var + r"\s*[:=]", comp, re.M):
                        warnings.append(
                            f"compose.yaml sets {var} itself, which overrides server.env. Remove that line from "
                            "compose.yaml so changes here take effect."
                        )
            except OSError:
                pass
            return self.send_json(
                200, {"files": files, "warnings": warnings, "names": {k: os.path.basename(v) for k, v in FILES.items()}}
            )
        m = re.fullmatch(r"/api/servers/([^/]+)/logs", path)
        if m:
            d = self.server_dir(m.group(1))
            if not d:
                return
            return self.stream_logs(d)
        m = re.fullmatch(r"/api/servers/([^/]+)/players", path)
        if m:
            d = self.server_dir(m.group(1))
            if not d:
                return
            return self.send_json(200, self.players(m.group(1), d))
        m = re.fullmatch(r"/api/servers/([^/]+)/backups", path)
        if m:
            d = self.server_dir(m.group(1))
            if not d:
                return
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
                    "job": job_info(m.group(1)),
                },
            )
        m = re.fullmatch(r"/api/servers/([^/]+)/launch", path)
        if m:
            d = self.server_dir(m.group(1))
            if not d:
                return
            ctr = container_name(d)
            try:
                rep = launchline.report(d, container_state(ctr) if ctr else None)
            except Exception as e:  # never break the page over a diagnostic view
                return self.send_json(500, {"error": f"Can't build the launch line: {e}"})
            return self.send_json(200, rep)
        m = re.fullmatch(r"/api/servers/([^/]+)/gamedata", path)
        if m:
            d = self.server_dir(m.group(1))
            if not d:
                return
            q = parse_qs(urlparse(self.path).query)
            res = GAMEDATA.get(m.group(1), d, rescan=(q.get("rescan") or [""])[0] == "1")
            err = GAMEDATA.error(m.group(1))
            if err and not res.get("scanning"):
                res = dict(res or {}, error=err)
            return self.send_json(200, res)
        m = re.fullmatch(r"/api/servers/([^/]+)/backups/format", path)
        if m:
            d = self.server_dir(m.group(1))
            if not d:
                return
            try:
                return self.send_json(
                    200, backuplib.format_check(d, (parse_qs(urlparse(self.path).query).get("id") or [""])[0])
                )
            except backuplib.BackupError as e:
                return self.send_json(404, {"error": str(e)})
            except Exception as e:  # never block a restore over a diagnostic
                return self.send_json(
                    200, {"match": True, "format": "unknown", "text": f"Couldn't check the save format: {e}"}
                )
        m = re.fullmatch(r"/api/servers/([^/]+)/backups/download", path)
        if m:
            d = self.server_dir(m.group(1))
            return self.download_backup(m.group(1), d) if d else None
        m = re.fullmatch(r"/api/servers/([^/]+)/job", path)
        if m:
            if not self.server_dir(m.group(1)):
                return
            return self.send_json(200, {"job": job_info(m.group(1))})
        self.send_json(404, {"error": "Not found"})

    def stream_logs(self, d):
        """Server-Sent Events: live `docker logs -f` plus the manager's action log.
        Survives container stop/start/recreate; ends when the browser disconnects."""
        ctr = container_name(d)
        q = queue.Queue(maxsize=20000)
        stop = threading.Event()
        procs = []

        def put(kind, text):
            with contextlib.suppress(queue.Full):
                q.put_nowait((kind, clean_line(text)))

        def docker_reader():
            if not ctr:
                put("info", "compose.yaml has no container_name, so there are no server logs to show.")
                return
            first, since, last_note = True, None, None
            while not stop.is_set():
                state = container_state(ctr)
                if not first and state != "running":
                    note = {
                        None: "Server container doesn't exist yet. Waiting for it to start…",
                        "exited": "Server is stopped. Waiting for it to start…",
                        "created": "Server container created. Waiting for it to start…",
                    }.get(state, f"Server container is {state}. Waiting…")
                    if note != last_note:
                        put("info", note)
                        last_note = note
                    stop.wait(3)
                    continue
                if first and state is None:
                    first = False
                    continue
                last_note = None
                # No earlier read (e.g. the container didn't exist when the panel opened): show recent output.
                args = ["docker", "logs", "-f"] + (["--tail", "500"] if since is None else ["--since", since]) + [ctr]
                first = False
                try:
                    p = subprocess.Popen(
                        args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL
                    )
                except OSError as e:
                    put("info", f"Can't run docker: {e}")
                    return
                procs.append(p)
                for raw in iter(p.stdout.readline, b""):
                    if stop.is_set():
                        break
                    put("server", raw.decode("utf-8", "replace").rstrip("\r\n"))
                p.wait()
                since = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                if not stop.is_set():
                    put("info", "— server output ended (stopped or restarting) —")
                    stop.wait(2)

        def action_reader():
            path = os.path.join(d, "manager-last-action.log")
            pos, head, buf = None, b"", b""
            while not stop.is_set():
                try:
                    data = Path(path).read_bytes()
                except OSError:
                    stop.wait(1)
                    continue
                if pos is None:
                    for line in data.decode("utf-8", "replace").splitlines()[-20:]:
                        put("manager", line)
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
                        put("manager", line.decode("utf-8", "replace").rstrip("\r"))
                stop.wait(1)

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        for fn in (docker_reader, action_reader):
            threading.Thread(target=fn, daemon=True).start()
        try:
            self.wfile.write(b"retry: 3000\n\n")
            self.wfile.flush()
            while True:
                try:
                    items = [q.get(timeout=15)]
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")  # keeps the connection alive and detects closed tabs
                    self.wfile.flush()
                    continue
                while len(items) < 300:
                    try:
                        items.append(q.get_nowait())
                    except queue.Empty:
                        break
                payload = json.dumps([{"k": k, "t": t} for k, t in items])
                self.wfile.write(b"data: " + payload.encode() + b"\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            stop.set()
            for p in procs:
                if p.poll() is None:
                    p.kill()

    def download_backup(self, sid, d):
        qs = parse_qs(urlparse(self.path).query)
        try:
            it = backuplib.find(d, (qs.get("id") or [""])[0])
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
            return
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

    def backup_action(self, sid, d, action):
        try:
            data = self.body_json()
        except (ValueError, json.JSONDecodeError) as e:
            return self.send_json(400, {"error": str(e)})
        here = os.path.dirname(os.path.abspath(__file__))
        bpy, rcon = os.path.join(here, "backups.py"), os.path.join(here, "rcon.py")
        ctr = container_name(d)
        state = container_state(ctr) if ctr else None
        if action == "delete":  # undo points only; never while a restore/import may be writing one
            job = job_info(sid)
            if job and job["running"]:
                return self.send_json(409, {"error": f"Wait until the {job['action']} has finished."})
            ids = data.get("ids") or []
            if not isinstance(ids, list) or not ids:
                return self.send_json(400, {"error": "Nothing to delete."})
            lines = []
            try:
                res = backuplib.delete_undo_points(d, [str(i) for i in ids], log=lines.append)
            except backuplib.BackupError as e:
                return self.send_json(400, {"error": str(e)})
            except OSError as e:
                return self.send_json(500, {"error": f"Couldn't delete everything: {e}"})
            for line in lines:
                admin_log(d, "backups", line)
            return self.send_json(200, res)
        if action == "restore":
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
            warn = str(max(0, min(60, int(data.get("warnMinutes", 5) or 0))))
            start_after = "1" if data.get("startAfter") else "0"
            match = "--match-format" if data.get("matchFormat") else ""
            # stop.sh does nothing if the server is already stopped; it refuses to stop if the save fails.
            script = (
                'set -e; bash ./stop.sh "$1"; "$2" "$3" restore . "$4" $6; '
                'if [ "$5" = 1 ]; then bash ./start.sh; else echo "Restore finished. The server stays stopped."; fi'
            )
            cmd = ["bash", "-c", script, "restore", warn, sys.executable, bpy, it["id"], start_after, match]
            return self.start_job(
                sid,
                d,
                "restore",
                cmd,
                note=f"{it['name']}" + (" (launch options matched to its save format)" if match else ""),
            )
        # backup now: save first if the server is running, then write the archive
        if state == "running":
            cmd = [
                "bash",
                "-c",
                'set -e; "$1" "$2" . --save-and-wait; "$1" "$3" create .',
                "backup",
                sys.executable,
                rcon,
                bpy,
            ]
            LAST_SAVE[sid] = time.time()
        else:
            cmd = [sys.executable, bpy, "create", "."]
        return self.start_job(sid, d, "backup", cmd)

    def start_job(self, sid, d, action, cmd, note="", log=None):
        try:
            return self.send_json(202, {"job": launch_job(sid, d, action, cmd, note=note, log=log)})
        except JobBusy as e:
            return self.send_json(409, {"error": str(e)})

    def players(self, sid, d):
        return get_players(sid, d)

    def admin_action(self, sid, d, kind):
        try:
            data = self.body_json()
        except (ValueError, json.JSONDecodeError) as e:
            return self.send_json(400, {"error": str(e)})
        who = self.client_address[0]
        if kind == "rcon":
            command = " ".join(str(data.get("command") or "").split("\n")).strip()
            if not command:
                return self.send_json(400, {"error": "Type a command first."})
            if len(command) > 1000:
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
            if len(msg) > 400:
                return self.send_json(400, {"error": "Message is too long (400 characters max)."})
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

    def import_world(self, sid, d):
        """Stop (with warning) -> import a world (current one moved aside as an undo point) -> optional start."""
        try:
            data = self.body_json()
        except (ValueError, json.JSONDecodeError) as e:
            return self.send_json(400, {"error": str(e)})
        src = str(data.get("source") or "")
        probs, _ = worlds.check(self.root, d, src)
        if probs:
            return self.send_json(400, {"error": "\n".join(probs)})
        for s in ("stop.sh", "start.sh"):
            if not os.path.isfile(os.path.join(d, s)):
                return self.send_json(400, {"error": f"{s} not found in {sid}"})
        warn = str(max(0, min(60, int(data.get("warnMinutes", 5) or 0))))
        here = os.path.dirname(os.path.abspath(__file__))
        script = (
            'set -e; bash ./stop.sh "$1"; "$2" "$3" import . "$4" --root "$5" $6; '
            'if [ "$7" = 1 ]; then bash ./start.sh; else echo "Import finished. The server stays stopped."; fi'
        )
        cmd = [
            "bash",
            "-c",
            script,
            "import",
            warn,
            sys.executable,
            os.path.join(here, "worlds.py"),
            src,
            self.root,
            "--mods" if data.get("copyMods") else "",
            "1" if data.get("startAfter") else "0",
        ]
        admin_log(d, self.client_address[0], f"imported a world: {src}")
        return self.start_job(sid, d, "import", cmd, note=src)

    def remove_server(self, sid, d):
        """Stop (with warning) -> remove the stopped container -> move the folder to Archive/. Nothing deleted."""
        try:
            data = self.body_json()
        except (ValueError, json.JSONDecodeError) as e:
            return self.send_json(400, {"error": str(e)})
        name = read_env(os.path.join(d, "server.env")).get("SESSION_NAME") or sid
        if str(data.get("confirm") or "").strip() not in (name, sid):
            return self.send_json(400, {"error": f"Type the server's name ({name}) to confirm."})
        if not os.path.isfile(os.path.join(d, "stop.sh")):
            return self.send_json(400, {"error": f"stop.sh not found in {sid}"})
        warn = str(max(0, min(60, int(data.get("warnMinutes", 5) or 0))))
        here = os.path.dirname(os.path.abspath(__file__))
        log = os.path.join(tempfile.gettempdir(), f"ark-manager-remove-{re.sub(r'[^A-Za-z0-9._-]', '_', sid)}.log")
        script = 'set -e; bash ./stop.sh "$1"; "$2" "$3" remove "$4" --server "$5"'
        cmd = ["bash", "-c", script, "remove", warn, sys.executable, os.path.join(here, "newserver.py"), self.root, sid]
        admin_log(d, self.client_address[0], "removed this server (moved to Archive)")
        return self.start_job(sid, d, "remove", cmd, log=log)

    def discord_save(self):
        try:
            data = self.body_json()
        except (ValueError, json.JSONDecodeError) as e:
            return self.send_json(400, {"error": str(e)})
        cfg = discordbot.load_config()

        def ids(v, what):
            items = v if isinstance(v, list) else re.split(r"[\s,]+", str(v or ""))
            out = []
            for x in items:
                x = re.sub(r"[<@&#!>]", "", str(x)).strip()  # accept pasted mentions like <@123> or <@&456>
                if not x:
                    continue
                if not discordbot.SNOWFLAKE.fullmatch(x):
                    raise ValueError(f"“{x}” isn't a Discord ID ({what} IDs are long numbers, 17 to 20 digits).")
                if x not in out:
                    out.append(x)
            return out

        try:
            if "allowedUsers" in data:
                cfg["allowedUsers"] = ids(data["allowedUsers"], "user")
            if "allowedRoles" in data:
                cfg["allowedRoles"] = ids(data["allowedRoles"], "role")
            if "channelId" in data:
                ch = ids(data["channelId"], "channel")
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
            if not re.fullmatch(r"[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{4,}\.[A-Za-z0-9_\-]{20,}", token):
                return self.send_json(
                    400,
                    {
                        "error": (
                            "That doesn't look like a bot token. In the Developer Portal open your app → Bot → "
                            "Reset Token, and copy the whole token."
                        )
                    },
                )
            try:
                discordbot.check_token(token)
            except discordbot.DiscordError as e:
                if e.status in (401, 403):
                    return self.send_json(
                        400, {"error": "Discord says this token is wrong. Copy it again (Bot → Reset Token)."}
                    )
                warning = f"Couldn't check the token with Discord right now ({e}). Saved it anyway."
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

    def schedules_save(self, what):
        if not SCHED:
            return self.send_json(503, {"error": "Schedules aren't running."})
        try:
            data = self.body_json()
        except (ValueError, json.JSONDecodeError) as e:
            return self.send_json(400, {"error": str(e)})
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

    def schedules_post(self, sid, action):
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

    def new_server(self):
        """Wizard: {..., dryRun} -> problems only; otherwise create the folder (and optionally start it)."""
        try:
            data = self.body_json()
        except (ValueError, json.JSONDecodeError) as e:
            return self.send_json(400, {"error": str(e)})
        if not isinstance(data, dict):
            return self.send_json(400, {"error": "Bad request"})
        with NEW_SERVER_LOCK:
            try:
                p, problems = newsrv.plan(self.root, data)
            except OSError as e:
                return self.send_json(500, {"error": str(e)})
            summary = {
                k: p[k]
                for k in (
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
            }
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
        sid = p["folder"]
        admin_log(
            p["path"],
            self.client_address[0],
            "created this server" + (f" (settings copied from {p['copyFrom']})" if p["copyFrom"] else ""),
        )
        out = {"server": sid, "path": p["path"], "plan": summary, "notes": p.get("notes", []), "job": None}
        if p.get("world"):  # copy the world in (can take a while: a job), then start if asked
            here = os.path.dirname(os.path.abspath(__file__))
            script = (
                'set -e; "$1" "$2" import . "$3" --root "$4"; '
                'if [ "$5" = 1 ]; then bash ./start.sh; else echo "World imported. Start the server when you are '
                'ready."; fi'
            )
            cmd = [
                "bash",
                "-c",
                script,
                "import",
                sys.executable,
                os.path.join(here, "worlds.py"),
                p["world"],
                self.root,
                "1" if start else "0",
            ]
            with JOBS_LOCK:
                log = os.path.join(p["path"], "manager-last-action.log")
                with open(log, "w", encoding="utf-8") as lf:
                    lf.write(
                        f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] import requested: {p['world']}"
                        + (" (then first start)" if start else "")
                        + "\n"
                    )
                    lf.flush()
                    proc = subprocess.Popen(
                        cmd,
                        cwd=p["path"],
                        stdout=lf,
                        stderr=subprocess.STDOUT,
                        stdin=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                JOBS[sid] = {"action": "import", "started": time.time(), "proc": proc, "log": log}
            out["job"] = job_info(sid)
        elif start:
            with JOBS_LOCK:
                log = os.path.join(p["path"], "manager-last-action.log")
                with open(log, "w", encoding="utf-8") as lf:
                    lf.write(
                        f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] start requested (first start: downloads the "
                        "game and mods)\n"
                    )
                    lf.flush()
                    proc = subprocess.Popen(
                        ["bash", "./start.sh"],
                        cwd=p["path"],
                        stdout=lf,
                        stderr=subprocess.STDOUT,
                        stdin=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                JOBS[sid] = {"action": "start", "started": time.time(), "proc": proc, "log": log}
            out["job"] = job_info(sid)
        return self.send_json(201, out)

    def open_terminal(self, d):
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

    def do_PUT(self):
        if not self.authed():
            return
        if not self.same_origin():
            return self.send_json(403, {"error": "Cross-origin request blocked"})
        if urlparse(self.path).path == "/api/discord":
            return self.discord_save()
        ms = re.fullmatch(r"/api/schedules/([^/]+)", urlparse(self.path).path)
        if ms:
            return self.schedules_save(ms.group(1))
        if urlparse(self.path).path == "/api/steamkey":
            try:
                data = self.body_json()
            except (ValueError, json.JSONDecodeError) as e:
                return self.send_json(400, {"error": str(e)})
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
        m = re.fullmatch(r"/api/servers/([^/]+)/files", urlparse(self.path).path)
        if not m:
            return self.send_json(404, {"error": "Not found"})
        d = self.server_dir(m.group(1))
        if not d:
            return
        try:
            data = self.body_json()
        except (ValueError, json.JSONDecodeError) as e:
            return self.send_json(400, {"error": str(e)})
        changes = {k: v for k, v in (data.get("files") or {}).items() if k in FILES and isinstance(v, str)}
        base = data.get("base") or {}
        if not changes:
            return self.send_json(400, {"error": "Nothing to save"})
        # Refuse if someone changed the file on disk since the editor loaded it.
        for fid in changes:
            p = os.path.join(d, FILES[fid])
            cur = Path(p).read_text(encoding="utf-8-sig", errors="replace") if os.path.isfile(p) else None
            if (
                fid in base
                and base[fid] is not None
                and cur is not None
                and cur.replace("\r\n", "\n") != base[fid].replace("\r\n", "\n")
            ):
                return self.send_json(
                    409,
                    {
                        "error": (
                            f"{os.path.basename(p)} was changed on disk since you opened it. Reload the server "
                            "to get the latest version."
                        )
                    },
                )
        # Never let a save make the world unloadable (a -newsaveformat world without -newsaveformat crash-loops).
        if "env" in changes and not data.get("allowSaveFormat"):
            problem = launchline.env_text_blocks_world(d, changes["env"])
            if problem:
                return self.send_json(409, {"error": problem, "code": "newsaveformat"})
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
        self.send_json(
            200, {"saved": [os.path.basename(FILES[f]) for f in changes], "backup": f"config-backups/{stamp}"}
        )

    def do_POST(self):
        if not self.authed():
            return
        if not self.same_origin():
            return self.send_json(403, {"error": "Cross-origin request blocked"})
        if urlparse(self.path).path == "/api/new-server":
            return self.new_server()
        mp = re.fullmatch(r"/api/schedules/([^/]+)/(check|cancel|test)", urlparse(self.path).path)
        if mp:
            return self.schedules_post(mp.group(1), mp.group(2))
        if urlparse(self.path).path == "/api/discord/test":
            cfg = discordbot.load_config()
            if not cfg["token"]:
                return self.send_json(400, {"error": "Paste the bot token first."})
            try:
                return self.send_json(200, discordbot.check_token(cfg["token"]))
            except discordbot.DiscordError as e:
                return self.send_json(400, {"error": str(e)})
        mt = re.fullmatch(r"/api/servers/([^/]+)/terminal", urlparse(self.path).path)
        if mt:
            d = self.server_dir(mt.group(1))
            return self.open_terminal(d) if d else None
        mi = re.fullmatch(r"/api/servers/([^/]+)/(import|remove)", urlparse(self.path).path)
        if mi:
            d = self.server_dir(mi.group(1))
            if not d:
                return None
            return self.import_world(mi.group(1), d) if mi.group(2) == "import" else self.remove_server(mi.group(1), d)
        mb = re.fullmatch(r"/api/servers/([^/]+)/backups/(create|restore|delete)", urlparse(self.path).path)
        if mb:
            d = self.server_dir(mb.group(1))
            return self.backup_action(mb.group(1), d, mb.group(2)) if d else None
        ma = re.fullmatch(r"/api/servers/([^/]+)/(rcon|broadcast|kick|ban|unban)", urlparse(self.path).path)
        if ma:
            d = self.server_dir(ma.group(1))
            return self.admin_action(ma.group(1), d, ma.group(2)) if d else None
        m = re.fullmatch(r"/api/servers/([^/]+)/(start|stop|restart|save|forcestop)", urlparse(self.path).path)
        if not m:
            return self.send_json(404, {"error": "Not found"})
        sid, action = m.groups()
        d = self.server_dir(sid)
        if not d:
            return
        try:
            data = self.body_json()
        except (ValueError, json.JSONDecodeError):
            data = {}
        warn = str(max(0, min(60, int(data.get("warnMinutes", 5)))))
        with JOBS_LOCK:
            j = JOBS.get(sid)
            if j and j["proc"].poll() is None:
                return self.send_json(409, {"error": f"A {j['action']} is already running for this server."})
            rcon = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rcon.py")
            if action == "start":
                cmd = ["bash", "./start.sh"]
            elif action == "stop":
                cmd = ["bash", "./stop.sh", warn]
            elif action == "forcestop":
                cmd = ["bash", "./stop.sh", "--force"]
            elif action == "save":
                wait = SAVE_COOLDOWN - (time.time() - LAST_SAVE.get(sid, 0))
                if wait > 0:
                    return self.send_json(
                        429, {"error": f"A save was just made. You can save again in {int(wait) + 1} seconds."}
                    )
                if not os.path.isfile(rcon):
                    return self.send_json(400, {"error": "rcon.py not found next to ark-manager.py"})
                cmd = [sys.executable, rcon, d, "--save-and-wait"]
                LAST_SAVE[sid] = time.time()
            else:
                cmd = ["bash", "-c", f"bash ./stop.sh {warn} && bash ./start.sh"]
            for s in ("start.sh", "stop.sh"):
                if s in " ".join(cmd) and not os.path.isfile(os.path.join(d, s)):
                    return self.send_json(400, {"error": f"{s} not found in {sid}"})
            log = os.path.join(d, "manager-last-action.log")
            with open(log, "w", encoding="utf-8") as lf:
                lf.write(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {action} requested\n")
                lf.flush()
                proc = subprocess.Popen(
                    cmd, cwd=d, stdout=lf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True
                )
            JOBS[sid] = {"action": action, "started": time.time(), "proc": proc, "log": log}
        self.send_json(202, {"job": job_info(sid)})


def main():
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
    host = "0.0.0.0" if a.lan else "127.0.0.1"
    found = servers(Handler.root)
    print(f"Supply Crate: {len(found)} server(s) in {Handler.root}: {', '.join(found) or '-'}")
    print(f"Open http://{'<this-pc-ip>' if a.lan else 'localhost'}:{a.port}   (Ctrl+C to quit)")
    httpd = ThreadingHTTPServer((host, a.port), Handler)
    global BOT
    BOT = discordbot.Runner(
        f"http://127.0.0.1:{a.port}", a.password, log=lambda msg: print("discord: " + msg, flush=True)
    )
    BOT.apply()  # starts the bot if it's set up and switched on
    global SCHED
    SCHED = schedules.Scheduler(Host(Handler.root), log=lambda msg: print("schedules: " + msg, flush=True))
    SCHED.start()
    httpd.serve_forever()


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        main()
