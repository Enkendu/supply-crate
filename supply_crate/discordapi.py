"""Discord's side of the bot: its REST API, its Gateway WebSocket, and the codes both use.

Nothing here knows about ARK servers or the manager: discordgateway.py keeps the bot connected, discordcommands.py
answers the slash commands, and discordbot.py puts them together. Python 3 standard library only.
"""

import base64
import contextlib
import hashlib
import json
import os
import re
import socket
import ssl
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from enum import IntEnum
from http import HTTPStatus
from typing import Any, TypeAlias

from .settings import load_settings

USER_AGENT = "DiscordBot (https://github.com/ark-server-manager, 1.0)"
PERMISSIONS = 1024 | 2048  # View Channels + Send Messages: all the bot needs to post "server is up"
EPHEMERAL = 64
SNOWFLAKE = re.compile(r"\d{17,20}")

# An interaction (slash command, button press, autocomplete) as Discord sends it: JSON.
Interaction: TypeAlias = dict[str, Any]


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


# ---------------------------------------------------------------- the real Discord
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
