"""The bot's connection to Discord's Gateway: log in, heartbeats, reconnect and resume, and hand on the events.

Gateway keeps one connection open (reconnecting with a growing pause, giving up only when Discord refuses the
token or the settings) and passes the Discord servers the bot is in and every interaction to its GatewayHandler
(discordcommands.SlashCommands). StatusBoard holds the state and recent events the manager's page shows.
"""

import json
import random
import threading
import time
from collections.abc import Callable
from http import HTTPStatus
from typing import Any, Protocol, TypedDict

from .discordapi import DiscordError, GatewayOp, Interaction, WebSocketClosedError, app_id_from_token
from .interfaces import Clock, DiscordApi, GatewaySocket

INTENTS = 1  # GUILDS only: tells us which Discord servers the bot is in. Nothing privileged.
FATAL_CLOSE = {
    4004: "Discord refused the bot token. Paste a new token on the Discord bot page.",
    4010: "Invalid shard.",
    4011: "Sharding required.",
    4012: "Invalid API version.",
    4013: "Invalid intents.",
    4014: "Disallowed intents.",
}


class BotStatus(TypedDict):
    """The connection state shown on the manager page: off, connecting, online or error, with a message."""

    state: str
    message: str
    user: str | None
    since: float | None


class BotAccount:
    """The bot as Discord knows it: its token, the Discord it talks to, its application id and its Discord servers.

    The application id comes from the token until Discord's READY message names it.
    """

    def __init__(self, token: str, discord: DiscordApi) -> None:
        self.token = token
        self.discord = discord
        self.app_id = app_id_from_token(token)
        self.guilds: dict[str, str] = {}  # the Discord servers the bot is in: id -> name


class StatusBoard:
    """The bot's state and its recent events, as the manager's page shows them; each event is also logged."""

    def __init__(self, log: Callable[[str], object], clock: Clock) -> None:
        self.status: BotStatus = {"state": "off", "message": "", "user": None, "since": None}
        self.events: list[str] = []
        self.clock = clock
        self._log = log
        self.lock = threading.Lock()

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


class GatewayHandler(Protocol):
    """What the Gateway hands on. Both are called on the Gateway's own thread, so they must return quickly."""

    def guild_available(self, guild_id: str) -> None:
        """The bot is in this Discord server (on connecting, or when it was just added)."""
        ...

    def interaction(self, it: Interaction) -> None:
        """Someone used a slash command, clicked a button or is typing an option."""
        ...


class Gateway:
    """One Gateway connection, kept open until stop() (see the module docstring).

    Args:
        account: the bot's token, Discord and Discord servers (the Gateway fills in the servers).
        board: where the connection state and events are shown.
        handler: gets the Discord servers and the interactions.
        stop_flag: set to stop (shared with the commands, so their waits end too).
    """

    def __init__(
        self, account: BotAccount, board: StatusBoard, handler: GatewayHandler, stop_flag: threading.Event
    ) -> None:
        self.account = account
        self.board = board
        self.handler = handler
        self.stop_flag = stop_flag
        self.ws: GatewaySocket | None = None
        self.seq: int | None = None
        self.session_id: str | None = None
        self.resume_url: str | None = None
        self.acked = True

    def send(self, op: int, d: object) -> None:
        """Send one Gateway message."""
        self.ws.send(json.dumps({"op": op, "d": d}))  # type: ignore[union-attr]  # only called while connected

    def _heartbeat(self, ws: GatewaySocket, interval: float) -> None:
        """Thread body: send heartbeats every INTERVAL seconds; close WS when one goes unanswered."""
        time.sleep(interval * random.random())  # noqa: S311  # timing jitter, not security
        while not self.stop_flag.is_set() and self.ws is ws:
            if not self.acked:  # no answer to the last heartbeat: the connection is dead
                self.board.note("Discord stopped answering; reconnecting.")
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
        self.board.set_state("off", "Stopped.")

    def _connect(self) -> GatewaySocket:
        """Open the Gateway (resuming the last session if there is one), start the heartbeat and log in."""
        if self.session_id and self.resume_url:
            url = self.resume_url + ("&" if "?" in self.resume_url else "/?") + "v=10&encoding=json"
        else:
            url = self.account.discord.gateway_url(self.account.token)
        self.board.set_state("connecting", "Connecting to Discord…")
        self.ws = ws = self.account.discord.connect(url)
        hello = json.loads(ws.recv())
        if hello.get("op") != GatewayOp.HELLO:
            raise WebSocketClosedError(1002, "no hello")
        interval = hello["d"]["heartbeat_interval"] / 1000.0
        self.acked = True
        threading.Thread(target=self._heartbeat, args=(ws, interval), daemon=True).start()
        if self.session_id:
            self.send(GatewayOp.RESUME, {"token": self.account.token, "session_id": self.session_id, "seq": self.seq})
        else:
            self.send(
                GatewayOp.IDENTIFY,
                {
                    "token": self.account.token,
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
                self.board.set_state("error", FATAL_CLOSE[4004])
                self.board.note(FATAL_CLOSE[4004])
                return True
            self.board.set_state("connecting", str(e))
            return False
        self.board.set_state("connecting", f"Connection problem ({e}); retrying.")
        return False

    def _closed_for_good(self, e: WebSocketClosedError) -> bool:
        """After Discord closed the connection: True if it won't take us back (bad token, intents...)."""
        if e.code in FATAL_CLOSE:
            self.board.set_state("error", FATAL_CLOSE[e.code])
            self.board.note(FATAL_CLOSE[e.code])
            return True
        if e.code in (4007, 4009, 1000):  # the session can't be resumed: identify again
            self.session_id, self.seq = None, None
        self.board.set_state("connecting", f"Reconnecting (Discord closed the connection: {e.code}).")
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
            self.board.set_state("connected", f"Connected as {self.board.status.get('user')}.")
        elif t == "GUILD_CREATE":
            self.account.guilds[d["id"]] = d.get("name") or d["id"]
            self.handler.guild_available(d["id"])
        elif t == "GUILD_DELETE" and not d.get("unavailable"):
            self.account.guilds.pop(d.get("id"), None)
        elif t == "INTERACTION_CREATE":
            self.handler.interaction(d)

    def _on_ready(self, d: Any) -> None:
        """Logged in: remember the session (to resume it later) and who the bot is."""
        self.session_id = d["session_id"]
        self.resume_url = d.get("resume_gateway_url")
        u = d.get("user") or {}
        self.account.app_id = (d.get("application") or {}).get("id") or self.account.app_id
        self.board.status["user"] = u.get("global_name") or u.get("username")
        self.board.set_state("connected", f"Connected as {self.board.status['user']}.")
        self.board.note(f"Connected to Discord as {self.board.status['user']}.")
        if not d.get("guilds"):
            self.board.note("The bot isn't in any Discord server yet. Use the invite link on the manager page.")
