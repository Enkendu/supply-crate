#!/usr/bin/env python3
"""Tests for discordbot.py and the manager's Discord bot page API, against a FAKE Discord on this PC.

    python3 tests/test_discord.py

The fake Discord is a local web server (Discord's REST API) plus a local WebSocket server (Discord's gateway).
The real manager runs with a fake `docker`; the servers' start.sh / stop.sh are replaced by tiny fakes that flip
a state file and start/stop a fake RCON server, so /start, /status and /stop go through the manager for real.
Nothing here talks to the real Discord.
"""

import base64
import hashlib
import json
import os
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

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

fails = 0


def check(name, ok, extra=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + (f"  [{extra}]" if extra and not ok else ""))
    fails += 0 if ok else 1


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


tmp = tempfile.mkdtemp()
APP = "123456789012345678"
GOOD = base64.b64encode(APP.encode()).decode().rstrip("=") + ".GhAbCd." + "x" * 38
BAD = base64.b64encode(b"999999999999999999").decode().rstrip("=") + ".GhAbCd." + "y" * 38
GUILD, CHANNEL, OTHER_CH = "111111111111111111", "222222222222222222", "222222222222222299"
ME, STRANGER, ROLE = "333333333333333333", "444444444444444444", "555555555555555555"

# ---------------------------------------------------------------- fake Discord REST
REST = []  # (method, path, body)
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

    do_GET = do_POST = do_PUT = do_PATCH = _go


rest_port = free_port()
threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", rest_port), FakeRest).serve_forever, daemon=True).start()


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
gw_port = free_port()
GW_URL = f"ws://127.0.0.1:{gw_port}/?v=10&encoding=json"
GW = {"conns": 0, "identify": [], "resume": [], "heartbeats": 0, "out": None, "sock": None}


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
    acc = base64.b64encode(hashlib.sha1(key + b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest()).decode()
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


threading.Thread(target=gw_server, daemon=True).start()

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
    hits = rest_calls(
        lambda r: r[0] == "POST" and r[1] == f"/channels/{CHANNEL}/messages" and want in r[2]["content"], timeout
    )
    return hits


# ---------------------------------------------------------------- environment for the bot and the manager
os.environ["ARK_DISCORD_API"] = f"http://127.0.0.1:{rest_port}/api/v10"
os.environ["ARK_DISCORD_GATEWAY"] = GW_URL
os.environ["ARK_MANAGER_CONFIG"] = os.path.join(tmp, "cfg")
os.environ["ARK_DISCORD_POLL"] = "0.3"
MEM = os.path.join(tmp, "meminfo")
Path(MEM).write_text("MemAvailable:   20000000 kB\n")
os.environ["ARK_MEMINFO"] = MEM
sys.path.insert(0, REPO)
from supply_crate import discordbot as D

# ---------------------------------------------------------------- unit: token, websocket, config
check("app id from token", D.app_id_from_token(GOOD) == APP)
check(
    "invite link has bot + slash-command scopes and only view/send permissions",
    D.invite_url(APP)
    == f"https://discord.com/oauth2/authorize?client_id={APP}&scope=bot%20applications.commands&permissions=3072",
)
r = D.check_token(GOOD)
check("check_token: good", r["name"] == "ArkBot" and r["appId"] == APP)
try:
    D.check_token(BAD)
    check("check_token: bad token refused", False)
except D.DiscordError as e:
    check("check_token: bad token refused", e.status == 401)
c = D.load_config()
check("no settings -> off", c["enabled"] is False and c["token"] == "")
D.save_config(dict(c, token="secret"))
check(
    "settings file is private (0600)",
    (os.stat(D.config_path()).st_mode & 0o777) == 0o600 and (os.stat(D.config_dir()).st_mode & 0o777) == 0o700,
)
os.remove(D.config_path())

# ---------------------------------------------------------------- servers + fake docker + fake start/stop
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
  *) exit 0;;
esac
""")
os.chmod(os.path.join(bin_, "docker"), 0o755)
os.environ["PATH"] = bin_ + ":" + os.environ["PATH"]
os.environ["STATE_DIR"] = STATE
sys.path.insert(0, REPO)
from supply_crate import newserver as N

N.PROC_NET = os.path.join(tmp, "none")
SERVERS = {}
for i, (name, game) in enumerate((("Alpha Island", 7777), ("Beta Center", 7781))):
    rcon = free_port()
    p = N.create(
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
    Path(os.path.join(d, "start.sh")).write_text(f"""#!/bin/bash
echo "fake start"; sleep 0.5
echo running > "$STATE_DIR/{ctr}"
nohup {sys.executable} {REPO}/tests/fake_rcon.py {rcon} Pw{i}secret1 >/dev/null 2>&1 &
echo "game is up"
""")
    Path(os.path.join(d, "stop.sh")).write_text(f"""#!/bin/bash
echo "fake stop, warning $1 minutes"; sleep 0.3
pkill -f "fake_rcon.py {rcon} " ; echo exited > "$STATE_DIR/{ctr}"
echo "stopped and saved"
""")
    SERVERS[p["folder"]] = {"rcon": rcon, "ctr": ctr, "name": name}
ALPHA, BETA = "Alpha-Island", "Beta-Center"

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
    except Exception:
        time.sleep(0.1)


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


def bot_state(want, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        j = call("GET", "/api/discord")[1]
        if j["status"]["state"] == want:
            return j
        time.sleep(0.1)
    return call("GET", "/api/discord")[1]


try:
    st, j = call("GET", "/api/discord")
    check("API: bot off at first", st == 200 and j["status"]["state"] == "off" and not j["hasToken"], j)
    st, j = call("PUT", "/api/discord", {"token": "not a token"})
    check("API: garbage token refused", st == 400 and "doesn't look like a bot token" in j["error"], j)
    st, j = call("PUT", "/api/discord", {"token": BAD})
    check(
        "API: wrong token refused (checked with Discord)",
        st == 400 and "token is wrong" in j["error"] and not os.path.exists(D.config_path()),
        j,
    )
    st, j = call("PUT", "/api/discord", {"allowedUsers": "12345"})
    check("API: bad user id refused", st == 400 and "isn't a Discord ID" in j["error"], j)
    st, j = call(
        "PUT",
        "/api/discord",
        {"token": "Bot " + GOOD, "allowedUsers": f"<@{ME}>", "allowedRoles": "", "channelId": "", "enabled": True},
        headers={"Origin": "http://evil.example"},
    )
    check("API: cross-origin save blocked", st == 403)
    st, j = call(
        "PUT",
        "/api/discord",
        {"token": "Bot " + GOOD, "allowedUsers": f"<@{ME}>", "allowedRoles": "", "channelId": "", "enabled": True},
    )
    check(
        "API: saved (pasted 'Bot ' prefix and <@mention> cleaned up)",
        st == 200 and j["hasToken"] and j["allowedUsers"] == [ME] and j["enabled"],
        j,
    )
    check("API: token never sent back to the page", GOOD not in json.dumps(j) and j["tokenEnd"] == GOOD[-4:])
    check("API: invite link offered", j["invite"].startswith("https://discord.com/oauth2/authorize?client_id=" + APP))
    j = bot_state("connected")
    check(
        "bot connects (identify with GUILDS intent only)",
        j["status"]["state"] == "connected" and GW["identify"] and GW["identify"][-1]["intents"] == 1,
        j["status"],
    )
    reg = rest_calls(lambda r: r[0] == "PUT" and r[1] == f"/applications/{APP}/guilds/{GUILD}/commands")
    check(
        "slash commands registered in the Discord server",
        reg and sorted(c["name"] for c in reg[0][2]) == ["start", "status", "stop"],
        reg,
    )
    check(
        "server name shown on the page",
        any(g["name"] == "Test Tribe" for g in call("GET", "/api/discord")[1]["status"]["guilds"]),
    )
    time.sleep(1.0)
    check("heartbeats sent", GW["heartbeats"] >= 1, GW["heartbeats"])

    # --- permissions
    it = interaction(2, cmd("status"), user=STRANGER)
    cb = callback(it)
    check(
        "stranger refused (private reply)",
        cb and cb["type"] == 4 and cb["data"]["flags"] == 64 and "not on the list" in cb["data"]["content"],
        cb,
    )
    it = interaction(2, cmd("status"), guild=None)
    cb = callback(it)
    check("direct messages refused", cb and "not in a direct message" in cb["data"]["content"], cb)

    # --- autocomplete
    it = interaction(4, {"name": "start", "type": 1, "options": [{"name": "server", "value": "alp", "focused": True}]})
    cb = callback(it)
    check(
        "autocomplete filters by what's typed",
        cb
        and cb["type"] == 8
        and [c["value"] for c in cb["data"]["choices"]] == [ALPHA]
        and "stopped" in cb["data"]["choices"][0]["name"],
        cb,
    )

    # --- /status
    it = interaction(2, cmd("status"))
    cb = callback(it)
    out = edits(it, want="Alpha Island")
    check(
        "/status: deferred, then lists both servers as stopped",
        cb and cb["type"] == 5 and out and "Alpha Island**: stopped" in out[-1] and "Beta Center**: stopped" in out[-1],
        out,
    )

    # --- /start with too little memory
    Path(MEM).write_text("MemAvailable:    4000000 kB\n")
    it = interaction(2, cmd("start", server=ALPHA))
    out = edits(it, want="Not starting")
    check(
        "/start refused when the PC is low on memory",
        out
        and "only 3.8 GB" in out[-1]
        and SERVERS[ALPHA]["ctr"]
        and Path(os.path.join(STATE, SERVERS[ALPHA]["ctr"])).read_text().strip() == "exited",
        out,
    )
    # --- /start force
    it = interaction(2, cmd("start", server=ALPHA, force=True))
    out = edits(it, want="Starting")
    check("/start force: starting message", out and "Starting **Alpha Island**" in out[-1], out)
    up = channel_posts("is up", timeout=30)
    check(
        "/start: 'is up' posted once the server answers RCON",
        up and "Alpha Island" in up[0][2]["content"] and "3 online" in up[0][2]["content"],
        up,
    )
    check(
        "/start went through the manager (job log)",
        "fake start" in (call("GET", f"/api/jobs/{ALPHA}")[1]["job"] or {}).get("log", ""),
    )
    Path(MEM).write_text("MemAvailable:   20000000 kB\n")
    it = interaction(2, cmd("start", server=ALPHA))
    out = edits(it, want="already running")
    check("/start on a running server: says so", out and "already running" in out[-1], out)
    it = interaction(2, cmd("start", server="nope"))
    out = edits(it, want="no server")
    check("/start unknown server", out and "no server called" in out[-1], out)

    # --- /status with players
    it = interaction(2, cmd("status"))
    out = edits(it, want="players")
    check(
        "/status: running server with player names",
        out and "Alpha Island**: running · 3 players: Rex Rider" in out[-1],
        out,
    )

    # --- /stop: confirm, cancel, confirm
    it = interaction(2, cmd("stop", server=ALPHA, minutes=0))
    cb = callback(it)
    btns = cb and cb["data"]["components"][0]["components"]
    check(
        "/stop asks to confirm (private, with Stop + Cancel buttons)",
        cb
        and cb["data"]["flags"] == 64
        and btns[0]["custom_id"] == f"stop:{ALPHA}:0"
        and btns[1]["custom_id"] == "cancel",
        cb,
    )
    it2 = interaction(3, {"custom_id": "cancel", "component_type": 2})
    cb = callback(it2)
    check(
        "Cancel button: nothing changes",
        cb
        and cb["type"] == 7
        and "Cancelled" in cb["data"]["content"]
        and Path(os.path.join(STATE, SERVERS[ALPHA]["ctr"])).read_text().strip() == "running",
        cb,
    )
    it3 = interaction(3, {"custom_id": f"stop:{ALPHA}:0", "component_type": 2}, user=STRANGER)
    cb = callback(it3)
    check(
        "Stop button pressed by a stranger: refused",
        cb
        and "not on the list" in cb["data"]["content"]
        and Path(os.path.join(STATE, SERVERS[ALPHA]["ctr"])).read_text().strip() == "running",
        cb,
    )
    it4 = interaction(3, {"custom_id": f"stop:{ALPHA}:0", "component_type": 2})
    cb = callback(it4)
    check("Stop button: stopping", cb and cb["type"] == 7 and "Stopping" in cb["data"]["content"], cb)
    down = channel_posts("is stopped", timeout=30)
    check("/stop: 'stopped' posted when the safe stop finished", down and "Alpha Island" in down[0][2]["content"], down)
    check(
        "/stop used the manager's stop with the chosen warning",
        "warning 0 minutes" in call("GET", f"/api/jobs/{ALPHA}")[1]["job"]["log"],
    )
    it = interaction(2, cmd("stop", server=BETA))
    cb = callback(it)
    check("/stop on a stopped server: says so", cb and "isn't running" in cb["data"]["content"], cb)

    # --- role-based permission + channel lock
    st, j = call("PUT", "/api/discord", {"allowedUsers": "", "allowedRoles": ROLE, "channelId": CHANNEL})
    bot_state("connected")
    time.sleep(0.5)
    it = interaction(2, cmd("status"), user=STRANGER, roles=[ROLE])
    cb = callback(it)
    check("allowed by role", cb and cb["type"] == 5, cb)
    it = interaction(2, cmd("status"), user=STRANGER, roles=[ROLE], channel=OTHER_CH)
    cb = callback(it)
    check("other channel refused when a channel is set", cb and "only work in the channel" in cb["data"]["content"], cb)

    # --- reconnect + resume
    before = len(GW["resume"])
    ws_send(GW["sock"], json.dumps({"op": 7, "d": None}))
    end = time.time() + 10
    while time.time() < end and len(GW["resume"]) == before:
        time.sleep(0.1)
    check(
        "reconnect request -> resumes the same session",
        len(GW["resume"]) > before and GW["resume"][-1]["session_id"] == "sess1",
        GW["resume"],
    )
    check("still connected after resume", bot_state("connected")["status"]["state"] == "connected")

    # --- "Let Discord decide": no ID check, the channel lock still applies
    st, j = call("PUT", "/api/discord", {"access": "bogus"})
    check("API: unknown access mode refused", st == 400, j)
    st, j = call(
        "PUT", "/api/discord", {"access": "discord", "allowedUsers": "", "allowedRoles": "", "channelId": CHANNEL}
    )
    check("API: access 'discord' saved", st == 200 and j["access"] == "discord", j)
    bot_state("connected")
    time.sleep(0.5)
    it = interaction(2, cmd("status"), user=STRANGER)
    cb = callback(it)
    check("Discord decides: anyone Discord lets through may use the commands", cb and cb["type"] == 5, cb)
    it = interaction(2, cmd("status"), user=STRANGER, channel=OTHER_CH)
    cb = callback(it)
    check("Discord decides: channel lock still applies", cb and "only work in the channel" in cb["data"]["content"], cb)
    it = interaction(2, cmd("status"), user=STRANGER, guild=None)
    cb = callback(it)
    check(
        "Discord decides: direct messages still refused", cb and "not in a direct message" in cb["data"]["content"], cb
    )
    it = interaction(3, {"custom_id": "cancel", "component_type": 2}, user=STRANGER)
    cb = callback(it)
    check("Discord decides: buttons work for them too", cb and cb["type"] == 7, cb)
    st, j = call("PUT", "/api/discord", {"access": "list"})
    check("API: back to 'only people I list'", st == 200 and j["access"] == "list", j)

    # --- nobody allowed yet
    call("PUT", "/api/discord", {"allowedUsers": "", "allowedRoles": "", "channelId": ""})
    bot_state("connected")
    time.sleep(0.5)
    it = interaction(2, cmd("status"))
    cb = callback(it)
    check(
        "with nobody on the list, everyone is refused (safe default)",
        cb and "Nobody is allowed" in cb["data"]["content"],
        cb,
    )

    # --- off, and token check button
    st, j = call("PUT", "/api/discord", {"enabled": False})
    check("switching off stops the bot", st == 200 and bot_state("off")["status"]["state"] == "off")
    st, j = call("POST", "/api/discord/test")
    check("Check token button", st == 200 and j["name"] == "ArkBot", j)
    st, j = call("PUT", "/api/discord", {"clearToken": True})
    check(
        "remove token",
        st == 200 and not j["hasToken"] and not j["enabled"] and GOOD not in Path(D.config_path()).read_text(),
    )
finally:
    proc.terminate()
    proc.wait()
    subprocess.run(["pkill", "-f", "fake_rcon.py"], capture_output=True)

# ---------------------------------------------------------------- a revoked token stops the bot (no endless retry)
D.save_config({"enabled": True, "token": BAD, "allowedUsers": [ME], "allowedRoles": [], "channelId": ""})
b = D.Bot(D.load_config(), D.Manager(base))
t = threading.Thread(target=b.run, daemon=True)
t.start()
t.join(10)
check(
    "refused token: bot stops with a clear message",
    not t.is_alive() and b.status["state"] == "error" and "token" in b.status["message"],
    b.status,
)

shutil.rmtree(tmp, ignore_errors=True)
print(f"\n{'ALL PASSED' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)
