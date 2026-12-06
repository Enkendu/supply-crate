"""Discord bot for Supply Crate (ARK server manager). Python 3 standard library only: nothing to install.

The bot connects OUT to Discord (like a browser does) and listens for these slash commands:
    /status                      which servers are up, and who is online
    /start  server [force]       start a server (checks free memory first; force skips that check)
    /stop   server [minutes]     safe stop: in-game warning, save, stop (asks for a confirm click first)
    /restart server [minutes]    safe stop, then start again (asks for a confirm click first)
    /save   server               save the world now, and say when the save has been written

Each of these is the server's one job in the manager, as with the page's buttons: while a save, stop, restart or
backup runs, the others are refused for that server, so a stop can never cut a save short.

Nothing on this PC is opened to the internet: no port forwarding. The bot only talks to Discord and to the
manager on this PC (http://127.0.0.1:<port>), using the same start/stop the manager's buttons use.
Who may use the commands is set on the manager page: either only the Discord users / roles listed there
(access "list", the default), or anyone Discord lets use them (access "discord": the Discord server's own channel
access and its Server Settings → Integrations command permissions decide).

It normally runs inside the manager (set it up on the manager's "Discord bot" page). It can also run alone:
    python3 -m supply_crate.discordbot run   [--manager http://127.0.0.1:8080] [--password X]
    python3 -m supply_crate.discordbot check     # test the saved token
Settings: ~/.config/ark-server-manager/discord.json (or $ARK_MANAGER_CONFIG/discord.json), private (0600).
"""

import argparse
import base64
import contextlib
import hashlib
import json
import logging
import os
import random
import re
import socket
import ssl
import struct
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from enum import IntEnum
from http import HTTPStatus
from pathlib import Path
from typing import Any, ClassVar, TypeAlias, TypedDict

from . import setup_logging
from .interfaces import Clock, DiscordApi, GatewaySocket, SystemClock
from .settings import load_settings, manager_url

logger = logging.getLogger(__name__)

USER_AGENT = "DiscordBot (https://github.com/ark-server-manager, 1.0)"
INTENTS = 1  # GUILDS only: tells us which Discord servers the bot is in. Nothing privileged.
PERMISSIONS = 1024 | 2048  # View Channels + Send Messages: all the bot needs to post "server is up"
EPHEMERAL = 64
UP_TIMEOUT = 45 * 60  # how long to wait for a started server to answer before giving up
JOB_TIMEOUT = 90 * 60  # stop following a stop or restart after this many seconds
SAVE_TIMEOUT = 10 * 60  # stop following a save after this many seconds (the save job itself gives up after 5)
NEED_RAM_GB = 12
FATAL_CLOSE = {
    4004: "Discord refused the bot token. Paste a new token on the Discord bot page.",
    4010: "Invalid shard.",
    4011: "Sharding required.",
    4012: "Invalid API version.",
    4013: "Invalid intents.",
    4014: "Disallowed intents.",
}


# ---------------------------------------------------------------- data shapes
class BotConfig(TypedDict):
    """The bot settings (discord.json).

    ACCESS "list": only ALLOWED_USERS and ALLOWED_ROLES may start and stop servers; "discord": Discord's own
    permissions decide. CHANNEL_ID: the one channel the bot answers in ("" for any).
    """

    enabled: bool
    token: str
    access: str
    allowedUsers: list[str]
    allowedRoles: list[str]
    channelId: str


class TokenInfo(TypedDict):
    """Who a bot token belongs to, and the link that invites the bot to a Discord server."""

    name: str | None
    id: str | None
    appId: str | None
    invite: str | None


class BotStatus(TypedDict):
    """The connection state shown on the manager page: off, connecting, online or error, with a message."""

    state: str
    message: str
    user: str | None
    since: float | None


# An interaction (slash command, button press, autocomplete) as Discord sends it: JSON.
Interaction: TypeAlias = dict[str, Any]
# One server of the manager's /api/servers answer: JSON.
ServerInfo: TypeAlias = dict[str, Any]
JobInfo: TypeAlias = dict[str, Any]  # a job as GET /api/jobs/{server} answers it (JSON)


# ---------------------------------------------------------------- settings
def config_path() -> Path:
    """Path of the Discord bot settings file."""
    return load_settings().config_dir / "discord.json"


def load_config() -> BotConfig:
    """The bot settings with every key present and of the right type (defaults when there is no file)."""
    try:
        with config_path().open(encoding="utf-8") as f:
            c = json.load(f)
    except (OSError, ValueError):
        c = {}
    return {
        "enabled": bool(c.get("enabled")),
        "token": str(c.get("token") or ""),
        "access": "discord" if c.get("access") == "discord" else "list",
        "allowedUsers": [str(x) for x in c.get("allowedUsers") or []],
        "allowedRoles": [str(x) for x in c.get("allowedRoles") or []],
        "channelId": str(c.get("channelId") or ""),
    }


def save_config(c: BotConfig) -> None:
    """Write the bot settings, readable only by the user (0600)."""
    load_settings().config_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = config_path().with_name(config_path().name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(c, f, indent=2)
    tmp.chmod(0o600)
    tmp.replace(config_path())


SNOWFLAKE = re.compile(r"\d{17,20}")


class WsOp(IntEnum):
    """WebSocket frame opcodes (RFC 6455)."""

    CONTINUATION = 0x0
    TEXT = 0x1
    BINARY = 0x2
    CLOSE = 0x8
    PING = 0x9
    PONG = 0xA


WS_LEN_16 = 126  # payload length byte meaning "the length follows in 2 bytes"
WS_LEN_64 = 127  # ... "in 8 bytes"
WS_MAX_16 = 0x10000  # lengths below this fit in 2 bytes


class GatewayOp(IntEnum):
    """Discord Gateway opcodes."""

    DISPATCH = 0
    HEARTBEAT = 1
    IDENTIFY = 2
    RESUME = 6
    RECONNECT = 7
    INVALID_SESSION = 9
    HELLO = 10
    HEARTBEAT_ACK = 11


class InteractionType(IntEnum):
    """What a Discord interaction is."""

    APPLICATION_COMMAND = 2
    MESSAGE_COMPONENT = 3
    AUTOCOMPLETE = 4


class CallbackType(IntEnum):
    """How the bot answers an interaction."""

    CHANNEL_MESSAGE = 4
    DEFERRED_CHANNEL_MESSAGE = 5
    UPDATE_MESSAGE = 7
    AUTOCOMPLETE_RESULT = 8


def app_id_from_token(token: str) -> str:
    """A bot token starts with the bot's user id in base64; for bots that is also the application id."""
    try:
        part = token.split(".", maxsplit=1)[0]
        return base64.b64decode(part + "=" * (-len(part) % 4)).decode()
    except ValueError:  # not base64, or not text
        return ""


def invite_url(app_id: str) -> str:
    """The link that adds the bot to a Discord server ("" without an application id)."""
    return (
        (
            f"https://discord.com/oauth2/authorize?client_id={app_id}&scope=bot%20applications.commands"
            f"&permissions={PERMISSIONS}"
        )
        if app_id
        else ""
    )


# ---------------------------------------------------------------- Discord REST
class DiscordError(Exception):
    """A Discord API call failed; STATUS is the HTTP status (0 = Discord couldn't be reached)."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def check_token(token: str, discord: DiscordApi | None = None) -> TokenInfo:
    """{name, id, appId, invite} for a token, or raises DiscordError. discord: the API to ask (the real one)."""
    me = (discord or DiscordRest()).request(token, "GET", "/users/@me", tries=2)
    app_id = app_id_from_token(token) or me.get("id")
    return {
        "name": me.get("global_name") or me.get("username"),
        "id": me.get("id"),
        "appId": app_id,
        "invite": invite_url(app_id),
    }


# ---------------------------------------------------------------- a small WebSocket client (RFC 6455)
class WebSocketClosedError(Exception):
    """The WebSocket was closed; CODE is the close code (1006 = connection lost)."""

    def __init__(self, code: int, reason: str = "") -> None:
        super().__init__(f"closed {code} {reason}")
        self.code = code


class WebSocket:
    """A minimal WebSocket client (RFC 6455): text messages, pings, close."""

    GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

    def __init__(self, url: str, timeout: float = 30) -> None:
        """Connect and do the opening handshake (ws:// or wss://)."""
        u = urllib.parse.urlsplit(url)
        secure = u.scheme == "wss"
        port = u.port or (443 if secure else 80)
        raw = socket.create_connection((u.hostname, port), timeout=timeout)
        if secure:
            raw = ssl.create_default_context().wrap_socket(raw, server_hostname=u.hostname)
        self.sock = raw
        self.send_lock = threading.Lock()
        self.buf = b""
        key = base64.b64encode(os.urandom(16)).decode()
        path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        host = u.hostname + (f":{u.port}" if u.port else "")  # type: ignore[operator]  # a ws:// URL always has a host
        self.sock.sendall(
            (
                f"GET {path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nUser-Agent: {USER_AGENT}\r\n\r\n"
            ).encode()
        )
        while b"\r\n\r\n" not in self.buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise WebSocketClosedError(1006, "no handshake reply")
            self.buf += chunk
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        lines = head.decode("latin-1").split("\r\n")
        if " 101 " not in lines[0] + " ":
            raise WebSocketClosedError(1006, f"handshake refused: {lines[0]}")
        hdrs = {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in lines[1:])}
        want = base64.b64encode(hashlib.sha1((key + self.GUID).encode(), usedforsecurity=False).digest()).decode()
        if hdrs.get("sec-websocket-accept") != want:
            raise WebSocketClosedError(1006, "bad handshake")
        self.sock.settimeout(None)

    def _read(self, n: int) -> bytes:
        """Exactly N bytes from the connection (buffered)."""
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise WebSocketClosedError(1006, "connection lost")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        """Send one masked frame (clients must mask)."""
        mask = os.urandom(4)
        n = len(payload)
        head = bytes([0x80 | opcode])
        if n < WS_LEN_16:
            head += bytes([0x80 | n])
        elif n < WS_MAX_16:
            head += bytes([0x80 | WS_LEN_16]) + struct.pack("!H", n)
        else:
            head += bytes([0x80 | WS_LEN_64]) + struct.pack("!Q", n)
        body = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        with self.send_lock:
            self.sock.sendall(head + mask + body)

    def send(self, text: str) -> None:
        """Send a text message."""
        self._send_frame(WsOp.TEXT, text.encode())

    def _read_frame(self) -> tuple[bool, int, bytes]:
        """The next frame: (is it the last part of its message, opcode, unmasked payload)."""
        b1, b2 = self._read(2)
        n = b2 & 0x7F
        if n == WS_LEN_16:
            n = struct.unpack("!H", self._read(2))[0]
        elif n == WS_LEN_64:
            n = struct.unpack("!Q", self._read(8))[0]
        mask = self._read(4) if b2 & 0x80 else None
        data = self._read(n)
        if mask:
            data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        return bool(b1 & 0x80), b1 & 0x0F, data

    def recv(self) -> str:
        """Next complete text message. Answers pings; raises WebSocketClosedError when the other side closes."""
        parts, kind = [], None
        while True:
            fin, op, data = self._read_frame()
            if op == WsOp.CLOSE:
                code = struct.unpack("!H", data[:2])[0] if len(data) >= 2 else 1005  # a 2-byte code
                with contextlib.suppress(OSError):
                    self._send_frame(WsOp.CLOSE, data[:2])
                raise WebSocketClosedError(code, data[2:].decode(errors="replace"))
            if op == WsOp.PING:
                self._send_frame(WsOp.PONG, data)
                continue
            if op == WsOp.PONG:
                continue
            if op in (WsOp.TEXT, WsOp.BINARY):
                kind, parts = op, [data]
            elif op == WsOp.CONTINUATION:
                parts.append(data)
            if fin and kind:
                return b"".join(parts).decode(errors="replace")

    def close(self, code: int = 1000) -> None:
        """Send a close frame and close the socket, ignoring errors."""
        with contextlib.suppress(OSError):
            self._send_frame(WsOp.CLOSE, struct.pack("!H", code))
        with contextlib.suppress(OSError):
            self.sock.shutdown(socket.SHUT_RDWR)
        with contextlib.suppress(OSError):
            self.sock.close()


# ---------------------------------------------------------------- talking to the manager on this PC
class DiscordRest:
    """The real Discord: its REST API over HTTPS and its Gateway over a WebSocket (see interfaces.DiscordApi).

    Args:
        api: the REST API's address (the settings' discord_api unless given).
        gateway: the Gateway's address; "" asks Discord for it (the settings' discord_gateway unless given).
    """

    def __init__(self, api: str | None = None, gateway: str | None = None) -> None:
        settings = load_settings()
        self.api = settings.discord_api if api is None else api
        self.gateway = settings.discord_gateway if gateway is None else gateway

    def request(self, token: str, method: str, path: str, body: object = None, tries: int = 4) -> Any:
        """Call Discord's REST API; returns the JSON answer (None if empty).

        Retries rate limits and network errors up to TRIES times; raises DiscordError.
        """
        url = self.api + path
        data = json.dumps(body).encode() if body is not None else None
        for attempt in range(tries):
            req = urllib.request.Request(  # noqa: S310  # fixed http(s) URL, not user input
                url,
                data=data,
                method=method,
                headers={"Authorization": f"Bot {token}", "User-Agent": USER_AGENT, "Content-Type": "application/json"},
            )
            try:
                with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310  # fixed http(s) URL, not user input
                    raw = r.read()
                    return json.loads(raw) if raw else None
            except urllib.error.HTTPError as e:
                raw = e.read()
                try:
                    j = json.loads(raw or b"{}")
                except ValueError:
                    j = {}
                if e.code == HTTPStatus.TOO_MANY_REQUESTS and attempt < tries - 1:
                    time.sleep(min(float(j.get("retry_after") or 1), 30) + 0.1)
                    continue
                msg = j.get("message") or raw.decode(errors="replace")[:200] or str(e)
                raise DiscordError(e.code, f"Discord said {e.code}: {msg}") from e
            except (urllib.error.URLError, OSError) as e:
                if attempt < tries - 1:
                    time.sleep(1 + attempt * 2)
                    continue
                raise DiscordError(0, f"Can't reach Discord: {getattr(e, 'reason', e)}") from e
        return None

    def gateway_url(self, token: str) -> str:
        """The Gateway WebSocket URL (from Discord, unless gateway is set)."""
        if self.gateway:
            return self.gateway
        url: str = self.request(token, "GET", "/gateway/bot")["url"]
        return url.rstrip("/") + "/?v=10&encoding=json"

    def connect(self, url: str) -> WebSocket:
        """Open the Gateway WebSocket."""
        return WebSocket(url)


class Manager:
    """Client for the manager's own HTTP API on this PC (Basic auth when a password is set)."""

    def __init__(self, base: str, password: str | None = None) -> None:
        self.base = base.rstrip("/")
        self.auth = ("Basic " + base64.b64encode(f"bot:{password}".encode()).decode()) if password else None

    def call(self, method: str, path: str, body: object = None, timeout: float = 30) -> tuple[int, dict[str, Any]]:
        """Call the manager's API: (HTTP status, JSON answer). Status 0 when the manager can't be reached."""
        h = {"Content-Type": "application/json"}
        if self.auth:
            h["Authorization"] = self.auth
        req = urllib.request.Request(  # noqa: S310  # fixed http(s) URL, not user input
            self.base + path, method=method, headers=h, data=json.dumps(body).encode() if body is not None else None
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310  # fixed http(s) URL, not user input
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}")
            except ValueError:
                return e.code, {"error": f"HTTP {e.code}"}
        except (urllib.error.URLError, OSError) as e:
            return 0, {"error": f"Can't reach the manager: {getattr(e, 'reason', e)}"}

    def servers(self) -> list[ServerInfo]:
        """The manager's server list (GET /api/servers); RuntimeError if it doesn't answer."""
        st, j = self.call("GET", "/api/servers")
        if st != HTTPStatus.OK:
            raise RuntimeError(j.get("error") or "The manager didn't answer.")
        servers: list[ServerInfo] = j["servers"]
        return servers


def ram_available_gb() -> float | None:
    """Free memory (MemAvailable) in GB, or None if it can't be read."""
    try:
        m = re.search(r"^MemAvailable:\s+(\d+)\s*kB", load_settings().meminfo.read_text(), re.M)
        return int(m.group(1)) / 1024**2 if m else None
    except OSError:
        return None


# ---------------------------------------------------------------- the bot
class Bot:
    """The Discord bot: a Gateway connection plus the /status, /start and /stop commands."""

    def __init__(
        self,
        cfg: BotConfig,
        manager: Manager,
        log: Callable[[str], object] | None = None,
        discord: DiscordApi | None = None,
        clock: Clock | None = None,
    ) -> None:
        self.cfg = cfg
        self.discord: DiscordApi = discord or DiscordRest()
        self.clock: Clock = clock or SystemClock()
        self.token = cfg["token"]
        self.mgr = manager
        self.app_id = app_id_from_token(self.token)
        self.stop_flag = threading.Event()
        self.ws: GatewaySocket | None = None
        self.seq: int | None = None
        self.session_id: str | None = None
        self.resume_url: str | None = None
        self.acked = True
        self.guilds: dict[str, str] = {}
        self.registered: set[str] = set()
        self.status: BotStatus = {"state": "off", "message": "", "user": None, "since": None}
        self.events: list[str] = []
        self._log = log or logger.info
        self.poll = load_settings().discord_poll  # seconds between checks while waiting for a start / stop
        self.lock = threading.Lock()

    # ---------- status shown on the manager page
    def note(self, text: str) -> None:
        """Add a line to the bot's event list (shown on the manager page) and the log."""
        line = f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {text}"
        with self.lock:
            self.events.append(line)
            del self.events[:-40]
        self._log(line)

    def set_state(self, state: str, message: str = "") -> None:
        """Set the connection state shown on the manager page."""
        self.status["state"], self.status["message"], self.status["since"] = state, message, self.clock.time()

    def info(self) -> dict[str, Any]:
        """Status for the manager page: state, Discord servers, invite link and recent events."""
        return dict(
            self.status,
            guilds=[{"id": k, "name": v} for k, v in self.guilds.items()],
            appId=self.app_id,
            invite=invite_url(self.app_id),
            events=list(self.events),
        )

    # ---------- gateway
    def send(self, op: int, d: object) -> None:
        """Send one Gateway message."""
        self.ws.send(json.dumps({"op": op, "d": d}))  # type: ignore[union-attr]  # only called while connected

    def _heartbeat(self, ws: GatewaySocket, interval: float) -> None:
        """Thread body: send heartbeats every INTERVAL seconds; close WS when one goes unanswered."""
        time.sleep(interval * random.random())  # noqa: S311  # timing jitter, not security
        while not self.stop_flag.is_set() and self.ws is ws:
            if not self.acked:  # no answer to the last heartbeat: the connection is dead
                self.note("Discord stopped answering; reconnecting.")
                ws.close(4000)
                return
            self.acked = False
            try:
                self.send(GatewayOp.HEARTBEAT, self.seq)
            except OSError:
                return
            if self.stop_flag.wait(interval):
                return

    def run(self) -> None:
        """Stay connected until stop() is called or the token is refused."""
        backoff = 1
        while not self.stop_flag.is_set():
            try:
                ws = self._connect()
                backoff = 1
                while not self.stop_flag.is_set():
                    self.dispatch(json.loads(ws.recv()))
            except (WebSocketClosedError, DiscordError, OSError, ValueError, KeyError) as e:
                if self.stop_flag.is_set() and not isinstance(e, DiscordError):
                    break
                if self._gives_up_after(e):
                    return
            finally:
                w, self.ws = self.ws, None
                if w:
                    w.close()
            if self.stop_flag.wait(backoff):
                break
            backoff = min(backoff * 2, 60)
        self.set_state("off", "Stopped.")

    def _connect(self) -> GatewaySocket:
        """Open the Gateway (resuming the last session if there is one), start the heartbeat and log in."""
        if self.session_id and self.resume_url:
            url = self.resume_url + ("&" if "?" in self.resume_url else "/?") + "v=10&encoding=json"
        else:
            url = self.discord.gateway_url(self.token)
        self.set_state("connecting", "Connecting to Discord…")
        self.ws = ws = self.discord.connect(url)
        hello = json.loads(ws.recv())
        if hello.get("op") != GatewayOp.HELLO:
            raise WebSocketClosedError(1002, "no hello")
        interval = hello["d"]["heartbeat_interval"] / 1000.0
        self.acked = True
        threading.Thread(target=self._heartbeat, args=(ws, interval), daemon=True).start()
        if self.session_id:
            self.send(GatewayOp.RESUME, {"token": self.token, "session_id": self.session_id, "seq": self.seq})
        else:
            self.send(
                GatewayOp.IDENTIFY,
                {
                    "token": self.token,
                    "intents": INTENTS,
                    "properties": {
                        "os": "linux",
                        "browser": "ark-server-manager",
                        "device": "ark-server-manager",
                    },
                },
            )
        return ws

    def _gives_up_after(self, e: Exception) -> bool:
        """After the connection failed with E: show why, and return True if retrying can't help (bad token...)."""
        if isinstance(e, WebSocketClosedError):
            return self._closed_for_good(e)
        if isinstance(e, DiscordError):
            if e.status == HTTPStatus.UNAUTHORIZED:
                self.set_state("error", FATAL_CLOSE[4004])
                self.note(FATAL_CLOSE[4004])
                return True
            self.set_state("connecting", str(e))
            return False
        self.set_state("connecting", f"Connection problem ({e}); retrying.")
        return False

    def _closed_for_good(self, e: WebSocketClosedError) -> bool:
        """After Discord closed the connection: True if it won't take us back (bad token, intents...)."""
        if e.code in FATAL_CLOSE:
            self.set_state("error", FATAL_CLOSE[e.code])
            self.note(FATAL_CLOSE[e.code])
            return True
        if e.code in (4007, 4009, 1000):  # the session can't be resumed: identify again
            self.session_id, self.seq = None, None
        self.set_state("connecting", f"Reconnecting (Discord closed the connection: {e.code}).")
        return False

    def stop(self) -> None:
        """Disconnect and stop run()."""
        self.stop_flag.set()
        w = self.ws
        if w:
            w.close()

    def dispatch(self, msg: dict[str, Any]) -> None:
        """Handle one Gateway message (heartbeat acks, reconnect requests, READY, guilds, interactions)."""
        d: Any  # the event's data: JSON from Discord
        op, d, t = msg.get("op"), msg.get("d"), msg.get("t")
        if msg.get("s") is not None:
            self.seq = msg["s"]
        if op == GatewayOp.HEARTBEAT_ACK:
            self.acked = True
        elif op == GatewayOp.HEARTBEAT:
            self.send(GatewayOp.HEARTBEAT, self.seq)
        elif op == GatewayOp.RECONNECT:  # Discord asks us to reconnect (and resume)
            raise WebSocketClosedError(4000, "reconnect requested")
        elif op == GatewayOp.INVALID_SESSION:
            if not d:
                self.session_id, self.seq = None, None
            time.sleep(1 + random.random() * 4)  # noqa: S311  # timing jitter, not security
            raise WebSocketClosedError(4000, "invalid session")
        elif op == GatewayOp.DISPATCH:
            self._on_event(t, d)

    def _on_event(self, t: str | None, d: Any) -> None:
        """Handle one Gateway event (a DISPATCH message) of type T with data D."""
        if t == "READY":
            self._on_ready(d)
        elif t == "RESUMED":
            self.set_state("connected", f"Connected as {self.status.get('user')}.")
        elif t == "GUILD_CREATE":
            self.guilds[d["id"]] = d.get("name") or d["id"]
            if d["id"] not in self.registered:
                threading.Thread(target=self.register, args=(d["id"],), daemon=True).start()
        elif t == "GUILD_DELETE" and not d.get("unavailable"):
            self.guilds.pop(d.get("id"), None)
        elif t == "INTERACTION_CREATE":
            threading.Thread(target=self.on_interaction, args=(d,), daemon=True).start()

    def _on_ready(self, d: Any) -> None:
        """Logged in: remember the session (to resume it later) and who the bot is."""
        self.session_id = d["session_id"]
        self.resume_url = d.get("resume_gateway_url")
        u = d.get("user") or {}
        self.app_id = (d.get("application") or {}).get("id") or self.app_id
        self.status["user"] = u.get("global_name") or u.get("username")
        self.set_state("connected", f"Connected as {self.status['user']}.")
        self.note(f"Connected to Discord as {self.status['user']}.")
        if not d.get("guilds"):
            self.note("The bot isn't in any Discord server yet. Use the invite link on the manager page.")

    # ---------- slash commands
    SERVER_OPTION: ClassVar[dict[str, Any]] = {
        "type": 3,
        "name": "server",
        "description": "Which server",
        "required": True,
        "autocomplete": True,
    }
    MINUTES_OPTION: ClassVar[dict[str, Any]] = {
        "type": 4,
        "name": "minutes",
        "description": "Minutes of in-game warning (default 5)",
        "required": False,
        "min_value": 0,
        "max_value": 60,
    }
    CONFIRMED: ClassVar[dict[str, tuple[str, str]]] = {  # action -> (button word, what happens)
        "stop": ("Stop", "Players are warned, the world is saved, then it stops."),
        "restart": ("Restart", "Players are warned, the world is saved, then it stops and starts again."),
    }
    COMMANDS: ClassVar[list[dict[str, Any]]] = [
        {"name": "status", "description": "Which ARK servers are up, and who is online", "type": 1},
        {
            "name": "start",
            "description": "Start an ARK server",
            "type": 1,
            "options": [
                SERVER_OPTION,
                {
                    "type": 5,
                    "name": "force",
                    "description": "Start even if the PC is low on free memory",
                    "required": False,
                },
            ],
        },
        {
            "name": "stop",
            "description": "Safely stop an ARK server (warns players and saves first)",
            "type": 1,
            "options": [SERVER_OPTION, MINUTES_OPTION],
        },
        {
            "name": "restart",
            "description": "Safely restart an ARK server (warns players and saves first)",
            "type": 1,
            "options": [SERVER_OPTION, MINUTES_OPTION],
        },
        {
            "name": "save",
            "description": "Save an ARK server's world now (says when the save has been written)",
            "type": 1,
            "options": [SERVER_OPTION],
        },
    ]

    def register(self, guild_id: str) -> None:
        """Thread body: add the slash commands to one Discord server."""
        try:
            self.discord.request(
                self.token, "PUT", f"/applications/{self.app_id}/guilds/{guild_id}/commands", self.COMMANDS
            )
            self.registered.add(guild_id)
            names = ", ".join("/" + c["name"] for c in self.COMMANDS)
            self.note(f"Commands {names} ready in “{self.guilds.get(guild_id, guild_id)}”.")
        except DiscordError as e:
            self.note(f"Couldn't add the commands to “{self.guilds.get(guild_id, guild_id)}”: {e}")

    def respond(self, it: Interaction, kind: int, data: dict[str, Any] | None = None) -> None:
        """Answer an interaction (KIND is Discord's interaction callback type)."""
        body: dict[str, Any] = {"type": kind}
        if data is not None:
            body["data"] = data
        self.discord.request(self.token, "POST", f"/interactions/{it['id']}/{it['token']}/callback", body)

    def edit_original(self, it: Interaction, content: str, components: list[Any] | None = None) -> None:
        """Change the original answer to an interaction."""
        body: dict[str, Any] = {"content": content[:2000]}
        if components is not None:
            body["components"] = components
        self.discord.request(self.token, "PATCH", f"/webhooks/{self.app_id}/{it['token']}/messages/@original", body)

    def post(self, channel_id: str | None, content: str, it: Interaction | None = None) -> None:
        """A new message in the channel (works after the 15-minute interaction window); falls back to a follow-up."""
        try:
            self.discord.request(
                self.token,
                "POST",
                f"/channels/{channel_id}/messages",
                {"content": content[:2000], "allowed_mentions": {"parse": []}},
            )
        except DiscordError as e:
            if it is not None:
                try:
                    self.discord.request(
                        self.token,
                        "POST",
                        f"/webhooks/{self.app_id}/{it['token']}",
                        {"content": content[:2000], "allowed_mentions": {"parse": []}},
                    )
                    return
                except DiscordError:
                    pass
            self.note(f"Couldn't post in the channel (give the bot 'Send Messages' there): {e}")

    def who(self, it: Interaction) -> tuple[str, str, list[str]]:
        """(user id, display name, role ids) of whoever used the interaction."""
        u = (it.get("member") or {}).get("user") or it.get("user") or {}
        return (
            u.get("id", ""),
            u.get("global_name") or u.get("username") or "someone",
            (it.get("member") or {}).get("roles") or [],
        )

    def allowed(self, it: Interaction) -> tuple[bool, str]:
        """Whether this user may use the commands here, and if not, why (for the reply)."""
        uid, _, roles = self.who(it)
        if not it.get("guild_id"):
            return False, "Use the commands in your Discord server, not in a direct message."
        ch = self.cfg.get("channelId")
        if ch and it.get("channel_id") != ch:
            return False, "The ARK commands only work in the channel chosen in the manager."
        if self.cfg.get("access") == "discord":  # Discord's own channel / command permissions decide
            return True, ""
        users, rls = set(self.cfg.get("allowedUsers") or []), set(self.cfg.get("allowedRoles") or [])
        if not users and not rls:
            return False, (
                "Nobody is allowed to use the ARK commands yet. Add your Discord user ID (or a role) "
                "on the manager's Discord bot page, or let Discord decide who may use them."
            )
        if uid in users or rls.intersection(roles):
            return True, ""
        return False, "You're not on the list of people allowed to use the ARK commands."

    @staticmethod
    def opts(it: Interaction) -> dict[str, Any]:
        """The command's options as {name: value}."""
        return {o["name"]: o.get("value") for o in (it.get("data") or {}).get("options") or []}

    def find_server(self, servers: list[ServerInfo], value: object) -> ServerInfo | None:
        """The server whose id or name is VALUE, else the one server containing it, else None."""
        v = str(value or "").strip().lower()
        for s in servers:
            if s["id"].lower() == v or s["name"].lower() == v:
                return s
        hits = [s for s in servers if v and (v in s["name"].lower() or v in s["id"].lower())]
        return hits[0] if len(hits) == 1 else None

    @staticmethod
    def label(s: ServerInfo) -> str:
        """A server's state in words for Discord: running, stopped, starting, crash loop? ..."""
        st: Any = s.get("state")  # JSON from the manager
        if s.get("job") and s["job"].get("running"):
            action: str = s["job"]["action"]
            return {
                "start": "starting",
                "restart": "restarting",
                "stop": "stopping",
                "forcestop": "stopping",
                "save": "saving",
                "import": "importing a world",
                "remove": "being removed",
            }.get(action, action)
        if st == "restarting" or (s.get("crash") or {}).get("loop"):
            return "crash loop?"
        return {"running": "running", "exited": "stopped", "created": "stopped", "not created": "never started"}.get(
            st, st or "unknown"
        )

    def on_interaction(self, it: Interaction) -> None:
        """Thread body: handle one slash command, autocomplete request or button click."""
        try:
            kind = it.get("type")
            if kind == InteractionType.AUTOCOMPLETE:
                return self.autocomplete(it)
            ok, why = self.allowed(it)
            if not ok:
                return self.respond(it, CallbackType.CHANNEL_MESSAGE, {"content": why, "flags": EPHEMERAL})
            if kind == InteractionType.APPLICATION_COMMAND:
                name: Any = (it.get("data") or {}).get("name")
                uid, uname, _ = self.who(it)
                self.note(f"{uname} ({uid}) used /{name} {json.dumps(self.opts(it)) if self.opts(it) else ''}".rstrip())
                commands = {
                    "status": self.cmd_status,
                    "start": self.cmd_start,
                    "stop": self.cmd_stop,
                    "restart": self.cmd_restart,
                    "save": self.cmd_save,
                }
                commands.get(name, self.cmd_unknown)(it)
            elif kind == InteractionType.MESSAGE_COMPONENT:
                self.on_button(it)
        except DiscordError as e:
            self.note(f"Discord error while answering: {e}")
        except Exception as e:  # never let one command kill the bot
            self.note(f"Error handling a command: {e!r}")
            logger.exception("Error handling a command")
            with contextlib.suppress(DiscordError, OSError, ValueError):  # telling the user is a courtesy
                self.edit_original(it, f"Something went wrong: {e}")

    def cmd_unknown(self, it: Interaction) -> None:
        """Reply to a command this bot doesn't know."""
        self.respond(it, CallbackType.CHANNEL_MESSAGE, {"content": "Unknown command.", "flags": EPHEMERAL})

    def autocomplete(self, it: Interaction) -> None:
        """Offer server names for the `server` option, likeliest first (stopped ones for /start, else running)."""
        typed = ""
        for o in (it.get("data") or {}).get("options") or []:
            if o.get("focused"):
                typed = str(o.get("value") or "").lower()
        try:
            servers = self.mgr.servers()
        except RuntimeError:
            servers = []
        name = (it.get("data") or {}).get("name")
        choices = []
        for s in servers:
            if typed and typed not in s["name"].lower() and typed not in s["id"].lower():
                continue
            lab = self.label(s)
            choices.append(
                {
                    "name": f"{s['name']} ({lab})"[:100],
                    "value": s["id"][:100],
                    "_rank": 0 if (lab != "running") == (name == "start") else 1,
                }
            )
        choices.sort(key=lambda c: (c["_rank"], c["name"].lower()))
        for c in choices:
            c.pop("_rank")
        self.respond(it, CallbackType.AUTOCOMPLETE_RESULT, {"choices": choices[:25]})

    def cmd_status(self, it: Interaction) -> None:
        """/status: each server's state and who is online."""
        self.respond(
            it, CallbackType.DEFERRED_CHANNEL_MESSAGE
        )  # "thinking…": asking each server for its players can take a few seconds
        servers = self.mgr.servers()
        lines = ["**ARK servers**"]
        for s in servers:
            lab = self.label(s)
            dot = {"running": "🟢", "stopped": "⚫", "never started": "⚫", "crash loop?": "🔴"}.get(lab, "🟡")
            line = f"{dot} **{s['name']}**: {lab}"
            if s.get("state") == "running" and lab == "running":
                st, p = self.mgr.call("GET", f"/api/servers/{urllib.parse.quote(s['id'])}/players", timeout=20)
                if st == HTTPStatus.OK and p.get("online"):
                    names = [x.get("name") or "?" for x in p.get("players") or []]
                    line += f" · {len(names)} player{'s' if len(names) != 1 else ''}" + (
                        f": {', '.join(names)}" if names else ""
                    )
                elif st == HTTPStatus.OK:
                    line += " · not answering yet (still loading?)"
            lines.append(line)
        ram = ram_available_gb()
        if ram is not None:
            lines.append(f"-# {ram:.1f} GB of memory free on the server PC")
        self.edit_original(it, "\n".join(lines) if servers else "No servers found.")

    def cmd_start(self, it: Interaction) -> None:
        """/start: check the server and free memory, start it, then wait for it to come up."""
        o = self.opts(it)
        self.respond(it, CallbackType.DEFERRED_CHANNEL_MESSAGE)
        servers = self.mgr.servers()
        s = self.find_server(servers, o.get("server"))
        if not s:
            return self.edit_original(it, f"There's no server called “{o.get('server')}”. Pick one from the list.")
        lab = self.label(s)
        if lab == "running":
            return self.edit_original(it, f"**{s['name']}** is already running.")
        if s.get("job") and s["job"].get("running"):
            return self.edit_original(it, f"**{s['name']}** is busy ({lab}). Try again when that's done.")
        if lab == "crash loop?":
            return self.edit_original(
                it,
                f"**{s['name']}** looks stuck in a crash loop. Check it in the manager at home; "
                "starting it again from here won't help.",
            )
        ram = ram_available_gb()
        if ram is not None and ram < NEED_RAM_GB and not o.get("force"):
            return self.edit_original(
                it,
                f"Not starting **{s['name']}**: only {ram:.1f} GB of memory is free on the PC, and an "
                f"ARK server needs about {NEED_RAM_GB} GB. Running out can crash a server mid-save. "
                "Stop another server first, or use `/start` with `force: True` if you're sure.",
            )
        _, uname, _ = self.who(it)
        st, j = self.mgr.call("POST", f"/api/servers/{urllib.parse.quote(s['id'])}/start", {"by": uname})
        if st != HTTPStatus.ACCEPTED:
            return self.edit_original(it, f"Couldn't start **{s['name']}**: {j.get('error') or st}")
        self.edit_original(
            it,
            f"▶️ Starting **{s['name']}** (asked by {uname}). This usually takes 5 to 15 minutes; "
            "I'll post here when it's up.",
        )
        self.note(f"Started {s['id']}.")
        self.watch_start(s, it)
        return None

    def watch_start(self, s: ServerInfo, it: Interaction) -> None:
        """Post in the channel when a started server is up, fails, crash-loops or times out."""
        sid = urllib.parse.quote(s["id"])
        started = self.clock.time()
        ch = it.get("channel_id")
        while not self.stop_flag.wait(self.poll):
            st, p = self.mgr.call("GET", f"/api/servers/{sid}/players", timeout=20)
            if st == HTTPStatus.OK and p.get("online"):
                n = len(p.get("players") or [])
                mins = max(1, round((self.clock.time() - started) / 60))
                return self.post(
                    ch,
                    f"🟢 **{s['name']}** is up and accepting players (took about {mins} min)."
                    + (f" {n} online." if n else ""),
                    it,
                )
            st, j = self.mgr.call("GET", f"/api/jobs/{sid}")
            jb = j.get("job") if st == HTTPStatus.OK else None
            if jb and not jb.get("running") and jb.get("action") == "start" and jb.get("exitCode") not in (0, None):
                tail = "\n".join((jb.get("log") or "").strip().splitlines()[-4:])
                return self.post(
                    ch, f"🔴 **{s['name']}** didn't start (exit code {jb['exitCode']}).\n```\n{tail[-1500:]}\n```", it
                )
            try:
                cur = self.find_server(self.mgr.servers(), s["id"])
            except RuntimeError:
                cur = None
            if cur and self.label(cur) == "crash loop?":
                return self.post(ch, f"🔴 **{s['name']}** looks stuck in a crash loop. Check it in the manager.", it)
            if self.clock.time() - started > UP_TIMEOUT:
                return self.post(
                    ch,
                    f"🟡 **{s['name']}** still isn't answering after {UP_TIMEOUT // 60} minutes. "
                    "It may still be updating; check it in the manager.",
                    it,
                )
        return None

    def cmd_stop(self, it: Interaction) -> None:
        """/stop: ask for confirmation with Stop / Cancel buttons."""
        self.confirm(it, "stop")

    def cmd_restart(self, it: Interaction) -> None:
        """/restart: ask for confirmation with Restart / Cancel buttons."""
        self.confirm(it, "restart")

    def confirm(self, it: Interaction, action: str) -> None:
        """/stop or /restart (ACTION): check the server, then ask with the action's button and Cancel (private)."""
        o = self.opts(it)
        try:
            servers = self.mgr.servers()
        except RuntimeError as e:
            return self.respond(it, CallbackType.CHANNEL_MESSAGE, {"content": str(e), "flags": EPHEMERAL})
        s = self.find_server(servers, o.get("server"))
        if not s:
            return self.respond(
                it, 4, {"content": f"There's no server called “{o.get('server')}”.", "flags": EPHEMERAL}
            )
        if s.get("job") and s["job"].get("running"):
            return self.respond(
                it,
                4,
                {
                    "content": f"**{s['name']}** is busy ({self.label(s)}). Try again when that's done.",
                    "flags": EPHEMERAL,
                },
            )
        if self.label(s) != "running":
            return self.respond(
                it, 4, {"content": f"**{s['name']}** isn't running ({self.label(s)}).", "flags": EPHEMERAL}
            )
        mins = o.get("minutes")
        mins = 5 if mins is None else max(0, min(60, int(mins)))
        warn = f"with a {mins}-minute warning in game" if mins else "right away (no warning)"
        word, what = self.CONFIRMED[action]
        self.respond(
            it,
            4,
            {
                "flags": EPHEMERAL,
                "content": f"{word} **{s['name']}** {warn}? {what}",
                "components": [
                    {
                        "type": 1,
                        "components": [
                            {
                                "type": 2,
                                "style": 4,
                                "label": f"{word} {s['name']}"[:80],
                                "custom_id": f"{action}:{s['id']}:{mins}"[:100],
                            },
                            {"type": 2, "style": 2, "label": "Cancel", "custom_id": "cancel"},
                        ],
                    }
                ],
            },
        )
        return None

    def on_button(self, it: Interaction) -> None:
        """A Stop / Restart / Cancel button: do it through the manager, then follow it."""
        cid = (it.get("data") or {}).get("custom_id") or ""
        if cid == "cancel":
            return self.respond(
                it, CallbackType.UPDATE_MESSAGE, {"content": "Cancelled. Nothing was changed.", "components": []}
            )
        m = re.fullmatch(r"(stop|restart):(.+):(\d+)", cid)
        if not m:
            return self.respond(
                it, CallbackType.UPDATE_MESSAGE, {"content": "That button has expired.", "components": []}
            )
        action, sid, mins = m.group(1), m.group(2), int(m.group(3))
        _, uname, _ = self.who(it)
        st, j = self.mgr.call(
            "POST", f"/api/servers/{urllib.parse.quote(sid)}/{action}", {"warnMinutes": mins, "by": uname}
        )
        name = self.server_name(sid)
        if st != HTTPStatus.ACCEPTED:  # e.g. 409 while a save or backup runs: it is never cut short
            return self.respond(
                it,
                CallbackType.UPDATE_MESSAGE,
                {"content": f"Couldn't {action} **{name}**: {j.get('error') or st}", "components": []},
            )
        doing = "Stopping" if action == "stop" else "Restarting"
        self.respond(it, CallbackType.UPDATE_MESSAGE, {"content": f"{doing} **{name}**…", "components": []})
        self.note(f"{doing} {sid} ({mins} min warning).")
        how = f": players get a {mins}-minute warning, then the world is saved" if mins else ": saving now"
        self.post(
            it.get("channel_id"),
            f"{'⏹️' if action == 'stop' else '🔄'} {doing} **{name}** (asked by {uname}){how}"
            + ("." if action == "stop" else ", then it starts again."),
            it,
        )
        if action == "stop":
            self.watch_stop(sid, name, it)
        else:
            self.watch_restart(sid, name, it)
        return None

    def server_name(self, sid: str) -> str:
        """The name of server SID (SID itself if the manager doesn't answer or doesn't know it)."""
        try:
            hit = self.find_server(self.mgr.servers(), sid)
        except RuntimeError:
            return sid
        return hit["name"] if hit else sid

    def wait_for_job(self, sid: str, timeout: float) -> JobInfo | None:
        """Wait until server SID's job has finished and return it; None if the bot stops or TIMEOUT seconds pass."""
        q = urllib.parse.quote(sid)
        started = self.clock.time()
        while not self.stop_flag.wait(self.poll):
            st, j = self.mgr.call("GET", f"/api/jobs/{q}")
            jb: JobInfo | None = j.get("job") if st == HTTPStatus.OK else None
            if jb and not jb.get("running"):
                return jb
            if self.clock.time() - started > timeout:
                return None
        return None

    @staticmethod
    def job_failed(what: str, jb: JobInfo) -> str:
        """A Discord message: WHAT failed, with the job's exit code and the end of its log."""
        tail = "\n".join((jb.get("log") or "").strip().splitlines()[-4:])
        return f"🔴 {what} failed (exit code {jb.get('exitCode')}).\n```\n{tail[-1500:]}\n```"

    def watch_stop(self, sid: str, name: str, it: Interaction) -> None:
        """Post in the channel when the stop has finished or failed (gives up after JOB_TIMEOUT)."""
        jb = self.wait_for_job(sid, JOB_TIMEOUT)
        if jb is None:
            return None
        if jb.get("exitCode") == 0:
            return self.post(it.get("channel_id"), f"⚫ **{name}** is stopped. The world was saved.", it)
        return self.post(
            it.get("channel_id"),
            self.job_failed(f"Stopping **{name}**", jb) + "\nIt may still be running; check the manager.",
            it,
        )

    def watch_restart(self, sid: str, name: str, it: Interaction) -> None:
        """Once the restart's stop and start have run, post when the server is up (or that the restart failed)."""
        jb = self.wait_for_job(sid, JOB_TIMEOUT)
        if jb is None:
            return None
        if jb.get("exitCode") != 0:
            return self.post(
                it.get("channel_id"),
                self.job_failed(f"Restarting **{name}**", jb) + "\nCheck the server in the manager.",
                it,
            )
        return self.watch_start({"id": sid, "name": name}, it)

    def cmd_save(self, it: Interaction) -> None:
        """/save: save the world as the server's job, then say when the save has been written."""
        o = self.opts(it)
        self.respond(it, CallbackType.DEFERRED_CHANNEL_MESSAGE)
        s = self.find_server(self.mgr.servers(), o.get("server"))
        if not s:
            return self.edit_original(it, f"There's no server called “{o.get('server')}”. Pick one from the list.")
        if s.get("job") and s["job"].get("running"):
            return self.edit_original(it, f"**{s['name']}** is busy ({self.label(s)}). Try again when that's done.")
        if self.label(s) != "running":
            return self.edit_original(it, f"**{s['name']}** isn't running ({self.label(s)}): there's nothing to save.")
        _, uname, _ = self.who(it)
        st, j = self.mgr.call("POST", f"/api/servers/{urllib.parse.quote(s['id'])}/save", {"by": uname})
        if st != HTTPStatus.ACCEPTED:  # 409: another job runs; 429: a save was just made
            return self.edit_original(it, f"Not saving **{s['name']}**: {j.get('error') or st}")
        self.note(f"Saving {s['id']}.")
        self.edit_original(it, f"💾 Saving **{s['name']}** (asked by {uname})… I'll say here when it's written.")
        jb = self.wait_for_job(s["id"], SAVE_TIMEOUT)
        if jb is None:
            return None
        if jb.get("exitCode") == 0:
            return self.edit_original(it, f"💾 **{s['name']}** is saved (asked by {uname}).")
        return self.edit_original(it, self.job_failed(f"Saving **{s['name']}**", jb))


# ---------------------------------------------------------------- running inside the manager
class Runner:
    """Starts/stops the bot thread when the settings change. Used by manager.py."""

    def __init__(
        self,
        manager_url: str,
        password: str | None = None,
        log: Callable[[str], object] | None = None,
        discord: DiscordApi | None = None,
    ) -> None:
        self.manager_url, self.password, self.log = manager_url, password, log
        self.discord = discord  # the Discord the bot talks to (the real one if None)
        self.bot: Bot | None = None
        self.thread: threading.Thread | None = None
        self.lock = threading.Lock()

    def apply(self, cfg: BotConfig | None = None) -> None:
        """Restart the bot with CFG (default: the saved settings); stop it when disabled."""
        cfg = cfg or load_config()
        with self.lock:
            if self.bot:
                self.bot.stop()
                if self.thread:
                    self.thread.join(timeout=5)
                self.bot = self.thread = None
            if cfg["enabled"] and cfg["token"]:
                self.bot = Bot(cfg, Manager(self.manager_url, self.password), log=self.log, discord=self.discord)
                self.thread = threading.Thread(target=self.bot.run, daemon=True, name="discord-bot")
                self.thread.start()

    def info(self) -> dict[str, Any]:
        """The bot's status for the page ("off" when it isn't running)."""
        b = self.bot
        if not b:
            return {"state": "off", "message": "The bot is off.", "events": []}
        return b.info()


def main(argv: list[str]) -> int:
    """Command-line entry point; returns the exit code (see the module docstring)."""
    ap = argparse.ArgumentParser(description="Supply Crate Discord bot")
    ap.add_argument("cmd", choices=("run", "check"))
    ap.add_argument("--manager", default=manager_url())
    ap.add_argument("--password", default=load_settings().password)
    a = ap.parse_args(argv[1:])
    cfg = load_config()
    if not cfg["token"]:
        print(f"No bot token saved in {config_path()}. Set it up on the manager's Discord bot page.")
        return 1
    if a.cmd == "check":
        try:
            r = check_token(cfg["token"])
        except DiscordError as e:
            print(f"Token check failed: {e}")
            return 1
        print(f"OK: the token belongs to {r['name']}. Invite link: {r['invite']}")
        return 0
    setup_logging()
    bot = Bot(cfg, Manager(a.manager, a.password))
    try:
        bot.run()
    except KeyboardInterrupt:
        bot.stop()
    print(bot.status.get("message", ""))
    return 0 if bot.status.get("state") != "error" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
