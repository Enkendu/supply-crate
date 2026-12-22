"""Tests for discordbot.py and the manager's Discord bot page API, against a FAKE Discord on this PC.

The fake Discord is a local web server (Discord's REST API) plus a local WebSocket server (Discord's gateway).
The real manager runs with a fake `docker`; the servers' start.sh / stop.sh are replaced by tiny fakes that flip
a state file and start/stop a fake RCON server, so /start, /status and /stop go through the manager for real.
Nothing here talks to the real Discord.
"""

import base64
import hashlib
import json
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from supply_crate import discordapi, discordbot, discordcommands, newserver
from supply_crate.settings import load_settings

from .support import REPO, CheckCase, Sandbox, free_port, write_program

APP = "123456789012345678"
GOOD = base64.b64encode(APP.encode()).decode().rstrip("=") + ".GhAbCd." + "x" * 38
BAD = base64.b64encode(b"999999999999999999").decode().rstrip("=") + ".GhAbCd." + "y" * 38
GUILD, CHANNEL, OTHER_CH = "111111111111111111", "222222222222222222", "222222222222222299"
ME, STRANGER, ROLE = "333333333333333333", "444444444444444444", "555555555555555555"

# ---------------------------------------------------------------- fake Discord REST
REST: list[tuple[str, str, Any, str | None]] = []  # (method, path, body)
REST_LOCK = threading.Lock()


class FakeRest(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _go(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"null") if n else None
        path = self.path.replace("/api/v10", "")
        with REST_LOCK:
            REST.append((self.command, path, body, self.headers.get("Authorization")))
        if self.headers.get("Authorization") != f"Bot {GOOD}":
            return self._send(401, {"message": "401: Unauthorized", "code": 0})
        if path == "/users/@me":
            return self._send(200, {"id": APP, "username": "ArkBot"})
        if path == "/gateway/bot":
            return self._send(200, {"url": GW_URL})
        if path.endswith("/callback"):
            return self._send(204, None)
        return self._send(200, {"id": "1"})

    def _send(self, code, obj):
        b = json.dumps(obj).encode() if obj is not None else b""
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    do_GET = do_POST = do_PUT = do_PATCH = _go  # noqa: N815  # names http.server calls


def rest_calls(pred, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        with REST_LOCK:
            hits = [r for r in REST if pred(r)]
        if hits:
            return hits
        time.sleep(0.05)
    return []


# ---------------------------------------------------------------- fake Discord gateway (WebSocket server)
gw_port: int
GW_URL: str
GW: dict[str, Any] = {"conns": 0, "identify": [], "resume": [], "heartbeats": 0, "out": None, "sock": None}


def ws_read(c, buf):
    def need(n):
        while len(buf[0]) < n:
            x = c.recv(65536)
            if not x:
                raise ConnectionError
            buf[0] += x
        out, buf[0] = buf[0][:n], buf[0][n:]
        return out

    b1, b2 = need(2)
    n = b2 & 0x7F
    if n == 126:
        n = struct.unpack("!H", need(2))[0]
    elif n == 127:
        n = struct.unpack("!Q", need(8))[0]
    mask = need(4) if b2 & 0x80 else b"\0\0\0\0"
    data = bytes(b ^ mask[i % 4] for i, b in enumerate(need(n)))
    return b1 & 0x0F, data


def ws_send(c, text, op=1):
    d = text.encode() if isinstance(text, str) else text
    n = len(d)
    h = bytes([0x80 | op]) + (
        bytes([n])
        if n < 126
        else bytes([126]) + struct.pack("!H", n)
        if n < 65536
        else bytes([127]) + struct.pack("!Q", n)
    )
    c.sendall(h + d)


SEQ = [0]


def gw_dispatch(t, d):
    SEQ[0] += 1
    ws_send(GW["sock"], json.dumps({"op": 0, "t": t, "s": SEQ[0], "d": d}))


def gw_client(c):
    buf = [b""]
    req = b""
    while b"\r\n\r\n" not in req:
        req += c.recv(4096)
    head, buf[0] = req.split(b"\r\n\r\n", 1)
    key = next(
        line.split(b":", 1)[1].strip() for line in head.split(b"\r\n") if line.lower().startswith(b"sec-websocket-key")
    )
    acc = base64.b64encode(
        hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11", usedforsecurity=False).digest()
    ).decode()
    c.sendall(
        f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {acc}\r\n\r\n".encode()
    )
    GW["conns"] += 1
    GW["sock"] = c
    ws_send(c, json.dumps({"op": 10, "d": {"heartbeat_interval": 400}}))
    try:
        while True:
            op, data = ws_read(c, buf)
            if op == 8:
                return
            m = json.loads(data)
            if m["op"] == 1:
                GW["heartbeats"] += 1
                ws_send(c, json.dumps({"op": 11}))
            elif m["op"] == 2:
                GW["identify"].append(m["d"])
                if m["d"]["token"] != GOOD:
                    ws_send(c, struct.pack("!H", 4004) + b"Authentication failed.", op=8)
                    return
                gw_dispatch(
                    "READY",
                    {
                        "v": 10,
                        "session_id": "sess1",
                        "resume_gateway_url": f"ws://127.0.0.1:{gw_port}",
                        "user": {"id": APP, "username": "ArkBot"},
                        "application": {"id": APP},
                        "guilds": [{"id": GUILD, "unavailable": True}],
                    },
                )
                gw_dispatch("GUILD_CREATE", {"id": GUILD, "name": "Test Tribe"})
            elif m["op"] == 6:
                GW["resume"].append(m["d"])
                gw_dispatch("RESUMED", {})
    except (ConnectionError, OSError):
        return


def gw_server():
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", gw_port))
    s.listen(5)
    while True:
        c, _ = s.accept()
        threading.Thread(target=gw_client, args=(c,), daemon=True).start()


IDS = [1000]


def interaction(kind, data, user=ME, roles=(), channel=CHANNEL, guild=GUILD):
    IDS[0] += 1
    it = {
        "id": str(IDS[0]),
        "token": f"itok{IDS[0]}",
        "type": kind,
        "data": data,
        "channel_id": channel,
        "application_id": APP,
    }
    if guild:
        it["guild_id"] = guild
        it["member"] = {"user": {"id": user, "username": "tester"}, "roles": list(roles)}
    else:
        it["user"] = {"id": user, "username": "tester"}
    gw_dispatch("INTERACTION_CREATE", it)
    return it


def cmd(name, **opts):
    return {"name": name, "type": 1, "options": [{"name": k, "value": v} for k, v in opts.items()]}


def callback(it, timeout=10):
    hits = rest_calls(lambda r: r[0] == "POST" and r[1] == f"/interactions/{it['id']}/{it['token']}/callback", timeout)
    return hits[0][2] if hits else None


def edits(it, timeout=10, want=None):
    end = time.time() + timeout
    while time.time() < end:
        hits = [r[2]["content"] for r in REST if r[0] == "PATCH" and it["token"] in r[1]]
        if hits and (want is None or any(want in h for h in hits)):
            return hits
        time.sleep(0.05)
    return [r[2]["content"] for r in REST if r[0] == "PATCH" and it["token"] in r[1]]


def channel_posts(want, timeout=20):
    return rest_calls(
        lambda r: r[0] == "POST" and r[1] == f"/channels/{CHANNEL}/messages" and want in r[2]["content"], timeout
    )


def count_posts(want):
    """How many channel messages so far contain WANT."""
    with REST_LOCK:
        return sum(
            1 for r in REST if r[0] == "POST" and r[1] == f"/channels/{CHANNEL}/messages" and want in r[2]["content"]
        )


# ---------------------------------------------------------------- the manager, with two servers
sandbox: Sandbox
tmp: str
rest: ThreadingHTTPServer
MEM: str  # the fake /proc/meminfo
STATE: str  # the fake docker's container states
SERVERS: dict[str, dict[str, Any]] = {}
ALPHA, BETA = "Alpha-Island", "Beta-Center"
proc: subprocess.Popen[bytes] | None = None
discord: discordapi.DiscordRest
base: str


def setUpModule():
    global sandbox, tmp, rest, gw_port, GW_URL, MEM, STATE, proc, base, discord
    sandbox = Sandbox()
    tmp = tempfile.mkdtemp()
    rest_port = free_port()
    rest = ThreadingHTTPServer(("127.0.0.1", rest_port), FakeRest)
    threading.Thread(target=rest.serve_forever, daemon=True).start()
    gw_port = free_port()
    GW_URL = f"ws://127.0.0.1:{gw_port}/?v=10&encoding=json"
    threading.Thread(target=gw_server, daemon=True).start()
    # environment for the bot and the manager
    os.environ["ARK_DISCORD_API"] = f"http://127.0.0.1:{rest_port}/api/v10"
    os.environ["ARK_DISCORD_GATEWAY"] = GW_URL
    os.environ["ARK_MANAGER_CONFIG"] = os.path.join(tmp, "cfg")
    os.environ["ARK_DISCORD_POLL"] = "0.3"
    fake_proc = os.path.join(tmp, "proc")  # free memory only; no open ports
    os.makedirs(fake_proc)
    MEM = os.path.join(fake_proc, "meminfo")
    Path(MEM).write_text("MemAvailable:   20000000 kB\n")
    os.environ["ARK_PROC"] = fake_proc
    # the bot and the token checks in this process talk to the fake Discord
    discord = discordapi.DiscordRest(os.environ["ARK_DISCORD_API"], GW_URL)
    # servers + fake docker + fake start/stop
    root = os.path.join(tmp, "ArkServers", "Servers")
    os.makedirs(root)
    os.symlink(REPO, os.path.join(tmp, "ArkServers", "ark-server-manager"))
    STATE = os.path.join(tmp, "state")
    os.makedirs(STATE)
    bin_ = os.path.join(tmp, "bin")
    os.makedirs(bin_)
    Path(os.path.join(bin_, "docker")).write_text(r"""#!/bin/bash
case "$1" in
  ps) if [ "$2" = "-a" ]; then
        case "$*" in *State*) for f in "$STATE_DIR"/*; do [ -f "$f" ] && printf '%s\t%s\tx\n' "$(basename "$f")" "$(cat "$f")"; done;;
                      *) for f in "$STATE_DIR"/*; do [ -f "$f" ] && basename "$f"; done;; esac
      else for f in "$STATE_DIR"/*; do [ -f "$f" ] && [ "$(cat "$f")" = running ] && basename "$f"; done; fi; exit 0;;
  inspect) f="$STATE_DIR/${@: -1}"; [ -f "$f" ] && { cat "$f"; exit 0; }; exit 1;;
  compose) [ -x ./fake-up.sh ] && ./fake-up.sh; exit 0;;
  exec) case "$*" in *pkill*) "$HOOKS/$4-down.sh";; esac; exit 0;;
  stop) "$HOOKS/${@: -1}-down.sh"; exit 0;;
  *) exit 0;;
esac
""")
    os.chmod(os.path.join(bin_, "docker"), 0o755)
    os.environ["PATH"] = bin_ + ":" + os.environ["PATH"]
    os.environ["STATE_DIR"] = STATE
    hooks = os.path.join(tmp, "hooks")  # what ending a container's game does: <container>-down.sh
    os.makedirs(hooks)
    os.environ["HOOKS"] = hooks
    os.environ["ARK_SAVE_SETTLE"] = "3"  # a save counts as written 3 s after the fake server's last write
    os.environ["ARK_SKIP_LAUNCH_CHECK"] = "1"  # the fake server's save file is random bytes, not an ARK world
    for i, (name, game) in enumerate((("Alpha Island", 7777), ("Beta Center", 7781))):
        rcon = free_port()
        p = newserver.create(
            root,
            {
                "name": name,
                "map": "TheIsland",
                "adminPassword": f"Pw{i}secret1",
                "ports": {"game": game, "query": 27015 + i, "rcon": rcon},
            },
            log=lambda *_: None,
            check_host=False,
        )
        d, ctr = p["path"], p["container"]
        Path(os.path.join(STATE, ctr)).write_text("exited")
        saves = Path(d, "data", "server", "ShooterGame", "Saved", "SavedArks")
        saves.mkdir(parents=True)
        # The manager starts and stops with control.py; the fake docker runs these for `compose up` and for ending
        # the game (or stopping the container).
        write_program(
            d,
            "fake-up.sh",
            f"""#!/bin/bash
echo "fake start"; sleep 0.5
echo running > "$STATE_DIR/{ctr}"
nohup {sys.executable} {REPO}/tests/fake_rcon.py {rcon} Pw{i}secret1 {saves / "TheIsland.ark"} >/dev/null 2>&1 &
echo "game is up"
""",
        )
        write_program(
            hooks,
            f"{ctr}-down.sh",
            f"""#!/bin/bash
pkill -f "fake_rcon.py {rcon} " ; echo exited > "$STATE_DIR/{ctr}"
echo "fake stop"
""",
        )
        SERVERS[p["folder"]] = {"rcon": rcon, "ctr": ctr, "name": name, "saves": saves}
    mport = free_port()
    with open(os.path.join(tmp, "manager.log"), "w") as mlog:
        proc = subprocess.Popen(
            [sys.executable, os.path.join(REPO, "ark-manager.py"), "--root", root, "--port", str(mport)],
            stdout=mlog,
            stderr=subprocess.STDOUT,
        )
    base = f"http://127.0.0.1:{mport}"
    for _ in range(60):
        try:
            urllib.request.urlopen(base + "/api/servers", timeout=1)
            break
        except OSError:  # not listening yet
            time.sleep(0.1)


def stop_manager():
    """Stop the manager and the fake RCON servers its fake start.sh started (once)."""
    global proc
    if proc is not None:
        proc.terminate()
        proc.wait()
        proc = None
        # Only this run's: another test run (mutation testing runs several at once) has its own fake servers.
        mine = rf"fake_rcon\.py .*{re.escape(tmp)}/"
        subprocess.run(["pkill", "-f", mine], check=False, capture_output=True)


def tearDownModule():
    stop_manager()
    rest.shutdown()
    rest.server_close()
    shutil.rmtree(tmp, ignore_errors=True)
    sandbox.restore()


def call(method, path, body=None, headers=None):
    rq = urllib.request.Request(
        base + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers=dict({"Content-Type": "application/json"}, **(headers or {})),
    )
    try:
        with urllib.request.urlopen(rq, timeout=20) as r_:
            return r_.status, json.loads(r_.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def wait_online(sid, timeout=15):
    """Whether the server answers RCON (its players list) within TIMEOUT seconds."""
    end = time.time() + timeout
    while time.time() < end:
        if call("GET", f"/api/servers/{sid}/players")[1].get("online"):
            return True
        time.sleep(0.2)
    return False


def wait_job_done(sid, timeout=15):
    """Whether the server's job (if any) has finished within TIMEOUT seconds."""
    end = time.time() + timeout
    while time.time() < end:
        if not (call("GET", f"/api/jobs/{sid}")[1].get("job") or {}).get("running"):
            return True
        time.sleep(0.1)
    return False


def bot_state(want, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        j = call("GET", "/api/discord")[1]
        if j["status"]["state"] == want:
            return j
        time.sleep(0.1)
    return call("GET", "/api/discord")[1]


def guild_names(timeout=10):
    """The Discord servers the page lists, once the bot has heard of any (they arrive after it connects)."""
    end = time.time() + timeout
    while True:
        names = [g["name"] for g in call("GET", "/api/discord")[1]["status"]["guilds"]]
        if names or time.time() >= end:
            return names
        time.sleep(0.1)


def container_state(sid):
    """What the fake docker says about the server's container: "running" or "exited"."""
    return Path(STATE, SERVERS[sid]["ctr"]).read_text().strip()


def make_stopped(sid):
    """Stop the server if it runs (a safe stop through the manager) and wait until its job is done."""
    if not wait_job_done(sid, 60):
        raise AssertionError(f"{sid}: a job is still running")
    if container_state(sid) == "running":
        call("POST", f"/api/servers/{sid}/stop", {"warnMinutes": 0})
        if not wait_job_done(sid, 60) or container_state(sid) != "exited":
            raise AssertionError(f"{sid} didn't stop")


def make_running(sid):
    """Start the server if it doesn't run, and wait until it answers RCON and its job is done."""
    if not wait_job_done(sid, 60):
        raise AssertionError(f"{sid}: a job is still running")
    if container_state(sid) != "running":
        call("POST", f"/api/servers/{sid}/start", {})
    if not (wait_online(sid, 30) and wait_job_done(sid, 30)):
        raise AssertionError(f"{sid} didn't start")


def reset_bot():
    """The bot off and no bot settings saved, as before anyone set it up."""
    call("PUT", "/api/discord", {"enabled": False, "clearToken": True})
    discordbot.config_path().unlink(missing_ok=True)
    if bot_state("off")["status"]["state"] != "off":
        raise AssertionError("the bot didn't stop")


def connect_bot(**settings):
    """Save a good token with only me allowed (changed by SETTINGS), and wait until the bot is connected and knows
    the Discord server."""
    body = {"token": GOOD, "access": "list", "allowedUsers": ME, "allowedRoles": "", "channelId": "", "enabled": True}
    st, j = call("PUT", "/api/discord", dict(body, **settings))
    if st != 200 or bot_state("connected")["status"]["state"] != "connected" or not guild_names():
        raise AssertionError(f"the bot didn't connect: {j}")


class DiscordBotTest(CheckCase):
    """Setting up the bot and using it from Discord. Each test starts with the bot off and not set up, alerts on
    without a channel, enough free memory and nothing sent to Discord yet; it starts or stops the servers it needs."""

    def setUp(self):
        reset_bot()
        Path(MEM).write_text("MemAvailable:   20000000 kB\n")
        call("PUT", "/api/schedules/alerts", {"channelId": "", "starts": True, "stops": True})
        with REST_LOCK:
            REST.clear()

    def test_01_token_invite_and_settings_file(self):
        self.check("app id from token", discordapi.app_id_from_token(GOOD) == APP)
        self.check(
            "invite link has bot + slash-command scopes and only view/send permissions",
            discordapi.invite_url(APP)
            == f"https://discord.com/oauth2/authorize?client_id={APP}&scope=bot%20applications.commands&permissions=3072",
        )
        r = discordbot.check_token(GOOD, discord)
        self.check("check_token: good", r["name"] == "ArkBot" and r["appId"] == APP)
        try:
            discordbot.check_token(BAD, discord)
            self.check("check_token: bad token refused", False)
        except discordapi.DiscordError as e:
            self.check("check_token: bad token refused", e.status == 401)
        c = discordbot.load_config()
        self.check("no settings -> off", c["enabled"] is False and c["token"] == "")
        discordbot.save_config({**c, "token": "secret"})
        self.check(
            "settings file is private (0600)",
            (os.stat(discordbot.config_path()).st_mode & 0o777) == 0o600
            and (os.stat(load_settings().config_dir).st_mode & 0o777) == 0o700,
        )
        os.remove(discordbot.config_path())

    def test_02_page_settings_and_connect(self):
        beats = GW["heartbeats"]
        st, j = call("GET", "/api/discord")
        self.check("API: bot off at first", st == 200 and j["status"]["state"] == "off" and not j["hasToken"], j)
        st, j = call("PUT", "/api/discord", {"token": "not a token"})
        self.check("API: garbage token refused", st == 400 and "doesn't look like a bot token" in j["error"], j)
        st, j = call("PUT", "/api/discord", {"token": BAD})
        self.check(
            "API: wrong token refused (checked with Discord)",
            st == 400 and "token is wrong" in j["error"] and not os.path.exists(discordbot.config_path()),
            j,
        )
        st, j = call("PUT", "/api/discord", {"allowedUsers": "12345"})
        self.check("API: bad user id refused", st == 400 and "isn't a Discord ID" in j["error"], j)
        st, j = call(
            "PUT",
            "/api/discord",
            {"token": "Bot " + GOOD, "allowedUsers": f"<@{ME}>", "allowedRoles": "", "channelId": "", "enabled": True},
            headers={"Origin": "http://evil.example"},
        )
        self.check("API: cross-origin save blocked", st == 403)
        st, j = call(
            "PUT",
            "/api/discord",
            {"token": "Bot " + GOOD, "allowedUsers": f"<@{ME}>", "allowedRoles": "", "channelId": "", "enabled": True},
        )
        self.check(
            "API: saved (pasted 'Bot ' prefix and <@mention> cleaned up)",
            st == 200 and j["hasToken"] and j["allowedUsers"] == [ME] and j["enabled"],
            j,
        )
        self.check("API: token never sent back to the page", GOOD not in json.dumps(j) and j["tokenEnd"] == GOOD[-4:])
        self.check(
            "API: invite link offered", j["invite"].startswith("https://discord.com/oauth2/authorize?client_id=" + APP)
        )
        j = bot_state("connected")
        self.check(
            "bot connects (identify with GUILDS intent only)",
            j["status"]["state"] == "connected" and GW["identify"] and GW["identify"][-1]["intents"] == 1,
            j["status"],
        )
        reg = rest_calls(lambda r: r[0] == "PUT" and r[1] == f"/applications/{APP}/guilds/{GUILD}/commands")
        self.check(
            "slash commands registered in the Discord server",
            reg
            and sorted(c["name"] for c in reg[0][2])
            == ["backup", "players", "restart", "save", "start", "status", "stop"],
            reg,
        )
        self.check(
            "server name shown on the page",
            "Test Tribe" in guild_names(),
        )
        time.sleep(1.0)
        self.check("heartbeats sent", GW["heartbeats"] > beats, GW["heartbeats"])

    def test_03_permissions(self):
        connect_bot()
        it = interaction(2, cmd("status"), user=STRANGER)
        cb = callback(it)
        self.check(
            "stranger refused (private reply)",
            cb and cb["type"] == 4 and cb["data"]["flags"] == 64 and "not on the list" in cb["data"]["content"],
            cb,
        )
        it = interaction(2, cmd("status"), guild=None)
        cb = callback(it)
        self.check("direct messages refused", cb and "not in a direct message" in cb["data"]["content"], cb)

    def test_04_autocomplete(self):
        make_stopped(ALPHA)
        connect_bot()
        it = interaction(
            4, {"name": "start", "type": 1, "options": [{"name": "server", "value": "alp", "focused": True}]}
        )
        cb = callback(it)
        self.check(
            "autocomplete filters by what's typed",
            cb
            and cb["type"] == 8
            and [c["value"] for c in cb["data"]["choices"]] == [ALPHA]
            and "stopped" in cb["data"]["choices"][0]["name"],
            cb,
        )

    def test_05_status(self):
        make_stopped(ALPHA)
        make_stopped(BETA)
        connect_bot()
        it = interaction(2, cmd("status"))
        cb = callback(it)
        out = edits(it, want="Alpha Island")
        self.check(
            "/status: deferred, then lists both servers as stopped",
            cb
            and cb["type"] == 5
            and out
            and "Alpha Island**: stopped" in out[-1]
            and "Beta Center**: stopped" in out[-1],
            out,
        )

    def test_06_start(self):
        """Refused when the PC is low on memory, then forced, then on a running and an unknown server."""
        make_stopped(ALPHA)
        connect_bot()
        Path(MEM).write_text("MemAvailable:    4000000 kB\n")
        it = interaction(2, cmd("start", server=ALPHA))
        out = edits(it, want="Not starting")
        self.check(
            "/start refused when the PC is low on memory",
            out
            and "only 3.8 GB" in out[-1]
            and SERVERS[ALPHA]["ctr"]
            and Path(os.path.join(STATE, SERVERS[ALPHA]["ctr"])).read_text().strip() == "exited",
            out,
        )
        # --- /start force (alerts on, in the test channel, so the start is announced)
        call("PUT", "/api/schedules/alerts", {"channelId": CHANNEL})
        it = interaction(2, cmd("start", server=ALPHA, force=True))
        out = edits(it, want="Starting")
        self.check("/start force: starting message", out and "Starting **Alpha Island**" in out[-1], out)
        up = channel_posts("is up", timeout=30)
        self.check(
            "/start: 'is up' posted once the server answers RCON",
            up and "Alpha Island" in up[0][2]["content"] and "3 online" in up[0][2]["content"],
            up,
        )
        ann = channel_posts("was started", timeout=15)
        self.check(
            "/start: announced in the alert channel, with who asked",
            ann and "**Alpha Island** was started by tester in Discord" in ann[0][2]["content"],
            ann,
        )
        self.check(
            "/start went through the manager (job log)",
            "fake start" in (call("GET", f"/api/jobs/{ALPHA}")[1]["job"] or {}).get("log", ""),
        )
        Path(MEM).write_text("MemAvailable:   20000000 kB\n")
        it = interaction(2, cmd("start", server=ALPHA))
        out = edits(it, want="already running")
        self.check("/start on a running server: says so", out and "already running" in out[-1], out)
        it = interaction(2, cmd("start", server="nope"))
        out = edits(it, want="no server")
        self.check("/start unknown server", out and "no server called" in out[-1], out)

    def test_07_status_with_players(self):
        make_running(ALPHA)
        connect_bot()
        it = interaction(2, cmd("status"))
        out = edits(it, want="players")
        self.check(
            "/status: running server with player names",
            out and "Alpha Island**: running · 3 players: Rex Rider" in out[-1],
            out,
        )

    def test_07b_players_and_backup(self):
        """/players: who is on and for how long, per running server; /backup: the server's backup job."""
        make_running(ALPHA)
        make_stopped(BETA)
        connect_bot()
        call("GET", f"/api/servers/{ALPHA}/players?fresh=1")  # a first look, so the history knows since when
        out = edits(interaction(2, cmd("players")), want="players")
        self.check(
            "/players: the running server's players and their time online",
            out and "Alpha Island** · 3 players: Rex Rider (under a minute)" in out[-1] and "Beta" not in out[-1],
            out,
        )
        out = edits(interaction(2, cmd("players", server=BETA)), want="Not running")
        self.check("/players for a stopped server: says so", out and "Not running: **Beta Center**" in out[-1], out)
        Path(SERVERS[BETA]["saves"]).mkdir(parents=True, exist_ok=True)
        Path(SERVERS[BETA]["saves"], "TheIsland.ark").write_bytes(b"made-up world")
        it = interaction(2, cmd("backup", server=BETA))
        out = edits(it, want="Backing up")
        self.check("/backup: backing up, as the server's job", out and "Backing up **Beta Center**" in out[-1], out)
        out = edits(it, timeout=60, want="backed up")
        self.check("/backup: says when the backup is written", out and "**Beta Center** is backed up" in out[-1], out)
        self.check("the backup job ran", call("GET", f"/api/jobs/{BETA}")[1]["job"]["action"] == "backup")

    def test_08_stop(self):
        """Confirm, cancel, a stranger's press, confirm; then a stopped server."""
        make_running(ALPHA)
        make_stopped(BETA)
        call("PUT", "/api/schedules/alerts", {"channelId": CHANNEL})  # so the stop is announced
        connect_bot()
        it = interaction(2, cmd("stop", server=ALPHA, minutes=0))
        cb = callback(it)
        btns = cb and cb["data"]["components"][0]["components"]
        self.check(
            "/stop asks to confirm (private, with Stop + Cancel buttons)",
            cb
            and cb["data"]["flags"] == 64
            and btns[0]["custom_id"] == f"stop:{ALPHA}:0"
            and btns[1]["custom_id"] == "cancel",
            cb,
        )
        it2 = interaction(3, {"custom_id": "cancel", "component_type": 2})
        cb = callback(it2)
        self.check(
            "Cancel button: nothing changes",
            cb
            and cb["type"] == 7
            and "Cancelled" in cb["data"]["content"]
            and Path(os.path.join(STATE, SERVERS[ALPHA]["ctr"])).read_text().strip() == "running",
            cb,
        )
        it3 = interaction(3, {"custom_id": f"stop:{ALPHA}:0", "component_type": 2}, user=STRANGER)
        cb = callback(it3)
        self.check(
            "Stop button pressed by a stranger: refused",
            cb
            and "not on the list" in cb["data"]["content"]
            and Path(os.path.join(STATE, SERVERS[ALPHA]["ctr"])).read_text().strip() == "running",
            cb,
        )
        it4 = interaction(3, {"custom_id": f"stop:{ALPHA}:0", "component_type": 2})
        cb = callback(it4)
        self.check("Stop button: stopping", cb and cb["type"] == 7 and "Stopping" in cb["data"]["content"], cb)
        down = channel_posts("is stopped", timeout=30)
        self.check(
            "/stop: 'stopped' posted when the safe stop finished",
            down and "Alpha Island" in down[0][2]["content"],
            down,
        )
        ann = channel_posts("was stopped", timeout=15)
        self.check(
            "/stop: announced in the alert channel, with who asked",
            ann and "**Alpha Island** was stopped by tester in Discord" in ann[0][2]["content"],
            ann,
        )
        call("PUT", "/api/schedules/alerts", {"stops": False})
        call("POST", f"/api/servers/{ALPHA}/start", {})
        wait_job_done(ALPHA)
        call("POST", f"/api/servers/{ALPHA}/stop", {"warnMinutes": 0})
        wait_job_done(ALPHA)  # the safe stop saves first
        ann = channel_posts("was started from the manager", timeout=15)
        time.sleep(2)
        self.check(
            "manager page start: announced 'from the manager'; stop alerts off: no stop post",
            ann and len(channel_posts("was stopped", timeout=1)) == 1,
            ann,
        )
        self.check(
            "/stop used the manager's stop with the chosen warning",
            "Saving world..." in (log := call("GET", f"/api/jobs/{ALPHA}")[1]["job"]["log"])
            and "Warned players" not in log,
            log,
        )
        it = interaction(2, cmd("stop", server=BETA))
        cb = callback(it)
        self.check("/stop on a stopped server: says so", cb and "isn't running" in cb["data"]["content"], cb)

    def test_08a_save_and_restart(self):
        """/save is the server's one job: while it runs nothing can stop, restart or save the server; /restart."""
        ark = Path(SERVERS[ALPHA]["saves"], "TheIsland.ark")
        make_stopped(ALPHA)
        call("PUT", "/api/schedules/alerts", {"channelId": CHANNEL, "stops": False})
        connect_bot()
        call("POST", f"/api/servers/{ALPHA}/start", {})
        self.check("the server is up", wait_online(ALPHA) and wait_job_done(ALPHA))
        it = interaction(2, cmd("save", server=ALPHA))
        out = edits(it, want="Saving")
        self.check("/save: saving, as the server's job", out and "Saving **Alpha Island**" in out[-1], out)
        self.check("the save job is running", call("GET", f"/api/jobs/{ALPHA}")[1]["job"]["running"])
        for action in ("stop", "restart"):
            cb = callback(interaction(3, {"custom_id": f"{action}:{ALPHA}:0", "component_type": 2}))
            self.check(
                f"{action} button during the save: refused by the manager",
                cb
                and f"Couldn't {action}" in cb["data"]["content"]
                and "save is already running" in cb["data"]["content"],
                cb,
            )
        cb = callback(interaction(2, cmd("restart", server=ALPHA)))
        self.check("/restart during the save: busy", cb and "busy (saving)" in cb["data"]["content"], cb)
        out = edits(interaction(2, cmd("save", server=ALPHA)), want="busy")
        self.check("/save during the save: busy", out and "busy (saving)" in out[-1], out)
        st, j = call("POST", f"/api/servers/{ALPHA}/forcestop", {})
        self.check("force stop during the save: refused (409)", st == 409, j)
        st, j = call("POST", f"/api/servers/{ALPHA}/rcon", {"command": "saveworld"})
        self.check("console SaveWorld: refused (only the save job saves)", st == 400, j)
        self.check(
            "the server kept running",
            Path(os.path.join(STATE, SERVERS[ALPHA]["ctr"])).read_text().strip() == "running",
        )
        out = edits(it, timeout=60, want="is saved")
        self.check("/save: 'saved' once the file was written and settled", out and "is saved" in out[-1], out)
        self.check("the save file was written in full", ark.is_file() and ark.stat().st_size == 500000)
        out = edits(interaction(2, cmd("save", server=ALPHA)), want="Not saving")
        self.check("/save right after a save: refused", out and "just made" in out[-1], out)

        it = interaction(2, cmd("restart", server=ALPHA, minutes=0))
        cb = callback(it)
        btns = cb and cb["data"]["components"][0]["components"]
        self.check(
            "/restart asks to confirm (Restart + Cancel)",
            cb and "Restart **Alpha Island**" in cb["data"]["content"] and btns[0]["custom_id"] == f"restart:{ALPHA}:0",
            cb,
        )
        ups = count_posts("is up")
        cb = callback(interaction(3, {"custom_id": f"restart:{ALPHA}:0", "component_type": 2}))
        self.check("Restart button: restarting", cb and "Restarting" in cb["data"]["content"], cb)
        end = time.time() + 30
        while time.time() < end and count_posts("is up") == ups:
            time.sleep(0.1)
        self.check("/restart: 'is up' posted once the server answers again", count_posts("is up") > ups)
        log = call("GET", f"/api/jobs/{ALPHA}")[1]["job"]["log"]
        self.check("/restart: the safe stop, then the start", "Stopped cleanly." in log and "fake start" in log, log)
        wait_job_done(ALPHA)
        call("POST", f"/api/servers/{ALPHA}/stop", {"warnMinutes": 0})
        wait_job_done(ALPHA)

    def test_09_role_permission_and_channel_lock(self):
        connect_bot()
        call("PUT", "/api/discord", {"allowedUsers": "", "allowedRoles": ROLE, "channelId": CHANNEL})
        bot_state("connected")
        time.sleep(0.5)
        it = interaction(2, cmd("status"), user=STRANGER, roles=[ROLE])
        cb = callback(it)
        self.check("allowed by role", cb and cb["type"] == 5, cb)
        it = interaction(2, cmd("status"), user=STRANGER, roles=[ROLE], channel=OTHER_CH)
        cb = callback(it)
        self.check(
            "other channel refused when a channel is set",
            cb and "only work in the channel" in cb["data"]["content"],
            cb,
        )

    def test_10_reconnect_and_resume(self):
        connect_bot()
        before = len(GW["resume"])
        ws_send(GW["sock"], json.dumps({"op": 7, "d": None}))
        end = time.time() + 10
        while time.time() < end and len(GW["resume"]) == before:
            time.sleep(0.1)
        self.check(
            "reconnect request -> resumes the same session",
            len(GW["resume"]) > before and GW["resume"][-1]["session_id"] == "sess1",
            GW["resume"],
        )
        self.check("still connected after resume", bot_state("connected")["status"]["state"] == "connected")

    def test_11_let_discord_decide(self):
        """No ID check; the channel lock still applies."""
        connect_bot()
        st, j = call("PUT", "/api/discord", {"access": "bogus"})
        self.check("API: unknown access mode refused", st == 400, j)
        st, j = call(
            "PUT", "/api/discord", {"access": "discord", "allowedUsers": "", "allowedRoles": "", "channelId": CHANNEL}
        )
        self.check("API: access 'discord' saved", st == 200 and j["access"] == "discord", j)
        bot_state("connected")
        time.sleep(0.5)
        it = interaction(2, cmd("status"), user=STRANGER)
        cb = callback(it)
        self.check("Discord decides: anyone Discord lets through may use the commands", cb and cb["type"] == 5, cb)
        it = interaction(2, cmd("status"), user=STRANGER, channel=OTHER_CH)
        cb = callback(it)
        self.check(
            "Discord decides: channel lock still applies",
            cb and "only work in the channel" in cb["data"]["content"],
            cb,
        )
        it = interaction(2, cmd("status"), user=STRANGER, guild=None)
        cb = callback(it)
        self.check(
            "Discord decides: direct messages still refused",
            cb and "not in a direct message" in cb["data"]["content"],
            cb,
        )
        it = interaction(3, {"custom_id": "cancel", "component_type": 2}, user=STRANGER)
        cb = callback(it)
        self.check("Discord decides: buttons work for them too", cb and cb["type"] == 7, cb)
        st, j = call("PUT", "/api/discord", {"access": "list"})
        self.check("API: back to 'only people I list'", st == 200 and j["access"] == "list", j)

    def test_12_nobody_allowed_yet(self):
        connect_bot()
        call("PUT", "/api/discord", {"allowedUsers": "", "allowedRoles": "", "channelId": ""})
        bot_state("connected")
        time.sleep(0.5)
        it = interaction(2, cmd("status"))
        cb = callback(it)
        self.check(
            "with nobody on the list, everyone is refused (safe default)",
            cb and "Nobody is allowed" in cb["data"]["content"],
            cb,
        )

    def test_13_switch_off_and_token_check(self):
        connect_bot()
        st, j = call("PUT", "/api/discord", {"enabled": False})
        self.check("switching off stops the bot", st == 200 and bot_state("off")["status"]["state"] == "off")
        st, j = call("POST", "/api/discord/test")
        self.check("Check token button", st == 200 and j["name"] == "ArkBot", j)
        st, j = call("PUT", "/api/discord", {"clearToken": True})
        self.check(
            "remove token",
            st == 200
            and not j["hasToken"]
            and not j["enabled"]
            and GOOD not in Path(discordbot.config_path()).read_text(),
        )

    def test_14_revoked_token_stops_the_bot(self):
        """No endless retry."""
        discordbot.save_config(
            {"enabled": True, "token": BAD, "access": "list", "allowedUsers": [ME], "allowedRoles": [], "channelId": ""}
        )
        b = discordbot.Bot(discordbot.load_config(), discordcommands.Manager(base), discord=discord)
        t = threading.Thread(target=b.run, daemon=True)
        t.start()
        t.join(10)
        self.check(
            "refused token: bot stops with a clear message",
            not t.is_alive() and b.status["state"] == "error" and "token" in b.status["message"],
            b.status,
        )
