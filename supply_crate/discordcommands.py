"""The bot's slash commands, and following the jobs they start until there is something to post.

The commands (see discordbot's docstring) are SlashCommands methods marked with @slash_command: that one place
gives a command its name, description and options for Discord and its handler, so a new command is one method.
Everything goes through the manager's own HTTP API (Manager), as the page's buttons do.
"""

import base64
import contextlib
import json
import logging
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, NamedTuple, TypeAlias

from .discordapi import EPHEMERAL, CallbackType, DiscordError, Interaction, InteractionType
from .discordgateway import BotAccount, StatusBoard
from .interfaces import Clock
from .settings import load_settings

if TYPE_CHECKING:  # only for the type: discordbot imports this module
    from .discordbot import BotConfig

logger = logging.getLogger(__name__)

UP_TIMEOUT = 45 * 60  # how long to wait for a started server to answer before giving up
JOB_TIMEOUT = 90 * 60  # stop following a stop or restart after this many seconds
SAVE_TIMEOUT = 10 * 60  # stop following a save after this many seconds (the save job itself gives up after 5)
BACKUP_TIMEOUT = 60 * 60  # stop following a backup after this many seconds (a big world takes a while)
NEED_RAM_GB = 12

# One server of the manager's /api/servers answer: JSON.
ServerInfo: TypeAlias = dict[str, Any]
JobInfo: TypeAlias = dict[str, Any]  # a job as GET /api/jobs/{server} answers it (JSON)


# ---------------------------------------------------------------- talking to the manager on this PC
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


# ---------------------------------------------------------------- servers in the commands
def options_of(it: Interaction) -> dict[str, Any]:
    """The command's options as {name: value}."""
    return {o["name"]: o.get("value") for o in (it.get("data") or {}).get("options") or []}


def find_server(servers: list[ServerInfo], value: object) -> ServerInfo | None:
    """The server whose id or name is VALUE, else the one server containing it, else None."""
    v = str(value or "").strip().lower()
    for s in servers:
        if s["id"].lower() == v or s["name"].lower() == v:
            return s
    hits = [s for s in servers if v and (v in s["name"].lower() or v in s["id"].lower())]
    return hits[0] if len(hits) == 1 else None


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


# ---------------------------------------------------------------- answering Discord
class Replies:
    """Answers to interactions, and new messages in a channel."""

    def __init__(self, account: BotAccount, board: StatusBoard) -> None:
        self.account = account
        self.board = board

    def respond(self, it: Interaction, kind: int, data: dict[str, Any] | None = None) -> None:
        """Answer an interaction (KIND is Discord's interaction callback type)."""
        body: dict[str, Any] = {"type": kind}
        if data is not None:
            body["data"] = data
        self.account.discord.request(
            self.account.token, "POST", f"/interactions/{it['id']}/{it['token']}/callback", body
        )

    def edit_original(self, it: Interaction, content: str, components: list[Any] | None = None) -> None:
        """Change the original answer to an interaction."""
        body: dict[str, Any] = {"content": content[:2000]}
        if components is not None:
            body["components"] = components
        self.account.discord.request(
            self.account.token, "PATCH", f"/webhooks/{self.account.app_id}/{it['token']}/messages/@original", body
        )

    def post(self, channel_id: str | None, content: str, it: Interaction | None = None) -> None:
        """A new message in the channel (works after the 15-minute interaction window); falls back to a follow-up."""
        try:
            self.account.discord.request(
                self.account.token,
                "POST",
                f"/channels/{channel_id}/messages",
                {"content": content[:2000], "allowed_mentions": {"parse": []}},
            )
        except DiscordError as e:
            if it is not None:
                try:
                    self.account.discord.request(
                        self.account.token,
                        "POST",
                        f"/webhooks/{self.account.app_id}/{it['token']}",
                        {"content": content[:2000], "allowed_mentions": {"parse": []}},
                    )
                    return
                except DiscordError:
                    pass
            self.board.note(f"Couldn't post in the channel (give the bot 'Send Messages' there): {e}")


# ---------------------------------------------------------------- following a job
class JobWatcher:
    """Follows a start, stop, restart or save through the manager and posts in the channel when it ends.

    Args:
        mgr: the manager's API.
        replies: where to post.
        stop_flag: ends the waits when the bot stops.
        clock: for the time-outs.
    """

    def __init__(self, mgr: Manager, replies: Replies, stop_flag: threading.Event, clock: Clock) -> None:
        self.mgr = mgr
        self.replies = replies
        self.stop_flag = stop_flag
        self.clock = clock
        self.poll = load_settings().discord_poll  # seconds between checks while waiting for a start / stop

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
                return self.replies.post(
                    ch,
                    f"🟢 **{s['name']}** is up and accepting players (took about {mins} min)."
                    + (f" {n} online." if n else ""),
                    it,
                )
            st, j = self.mgr.call("GET", f"/api/jobs/{sid}")
            jb = j.get("job") if st == HTTPStatus.OK else None
            if jb and not jb.get("running") and jb.get("action") == "start" and jb.get("exitCode") not in (0, None):
                tail = "\n".join((jb.get("log") or "").strip().splitlines()[-4:])
                return self.replies.post(
                    ch, f"🔴 **{s['name']}** didn't start (exit code {jb['exitCode']}).\n```\n{tail[-1500:]}\n```", it
                )
            try:
                cur = find_server(self.mgr.servers(), s["id"])
            except RuntimeError:
                cur = None
            if cur and label(cur) == "crash loop?":
                return self.replies.post(
                    ch, f"🔴 **{s['name']}** looks stuck in a crash loop. Check it in the manager.", it
                )
            if self.clock.time() - started > UP_TIMEOUT:
                return self.replies.post(
                    ch,
                    f"🟡 **{s['name']}** still isn't answering after {UP_TIMEOUT // 60} minutes. "
                    "It may still be updating; check it in the manager.",
                    it,
                )
        return None

    def server_name(self, sid: str) -> str:
        """The name of server SID (SID itself if the manager doesn't answer or doesn't know it)."""
        try:
            hit = find_server(self.mgr.servers(), sid)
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
            return self.replies.post(it.get("channel_id"), f"⚫ **{name}** is stopped. The world was saved.", it)
        return self.replies.post(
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
            return self.replies.post(
                it.get("channel_id"),
                self.job_failed(f"Restarting **{name}**", jb) + "\nCheck the server in the manager.",
                it,
            )
        return self.watch_start({"id": sid, "name": name}, it)


# ---------------------------------------------------------------- the commands
SERVER_OPTION: dict[str, Any] = {
    "type": 3,
    "name": "server",
    "description": "Which server",
    "required": True,
    "autocomplete": True,
}
PLAYERS_SERVER_OPTION: dict[str, Any] = {**SERVER_OPTION, "description": "Only this server", "required": False}
MINUTES_OPTION: dict[str, Any] = {
    "type": 4,
    "name": "minutes",
    "description": "Minutes of in-game warning (default 5)",
    "required": False,
    "min_value": 0,
    "max_value": 60,
}
CONFIRMED: dict[str, tuple[str, str]] = {  # action -> (button word, what happens)
    "stop": ("Stop", "Players are warned, the world is saved, then it stops."),
    "restart": ("Restart", "Players are warned, the world is saved, then it stops and starts again."),
}


class JobTexts(NamedTuple):
    """What a job command (/save, /backup) says: emoji, "Saving", the first answer's end, "is saved", "Not saving"."""

    emoji: str
    what: str
    ending: str
    done: str
    refused: str


def time_online(seconds: float) -> str:
    """'under a minute', '25 min', '2 h 5 min'."""
    m = int(seconds // 60)
    if m < 1:
        return "under a minute"
    return f"{m} min" if m < 60 else f"{m // 60} h" + (f" {m % 60} min" if m % 60 else "")


@dataclass(frozen=True)
class SlashCommand:
    """One slash command: what Discord shows for it, and the SlashCommands method that answers it."""

    name: str
    description: str
    options: tuple[dict[str, Any], ...]
    handler: "Callable[[SlashCommands, Interaction], None]"

    def definition(self) -> dict[str, Any]:
        """The command as Discord's "register commands" request wants it."""
        out: dict[str, Any] = {"name": self.name, "description": self.description, "type": 1}
        if self.options:
            out["options"] = list(self.options)
        return out


COMMANDS: dict[str, SlashCommand] = {}  # name -> command, in the order Discord lists them (from @slash_command)


def slash_command(
    name: str, description: str, *options: dict[str, Any]
) -> "Callable[[Callable[[SlashCommands, Interaction], None]], Callable[[SlashCommands, Interaction], None]]":
    """Make a SlashCommands method the answer to /NAME (DESCRIPTION and OPTIONS are what Discord shows)."""

    def add(handler: "Callable[[SlashCommands, Interaction], None]") -> "Callable[[SlashCommands, Interaction], None]":
        COMMANDS[name] = SlashCommand(name, description, options, handler)
        return handler

    return add


class SlashCommands:
    """Answers the slash commands, their autocomplete and the confirm buttons (the Gateway's GatewayHandler).

    Args:
        cfg: the bot settings (who may use the commands, and where).
        mgr: the manager's API.
        account: the bot's token, Discord and Discord servers.
        board: where events are shown.
        stop_flag: ends the waits when the bot stops.
        clock: for the time-outs.
    """

    def __init__(
        self,
        cfg: "BotConfig",
        mgr: Manager,
        account: BotAccount,
        board: StatusBoard,
        stop_flag: threading.Event,
        clock: Clock,
    ) -> None:
        self.cfg = cfg
        self.mgr = mgr
        self.account = account
        self.board = board
        self.replies = Replies(account, board)
        self.watcher = JobWatcher(mgr, self.replies, stop_flag, clock)
        self.registered: set[str] = set()

    def guild_available(self, guild_id: str) -> None:
        """Add the commands to a Discord server the bot is in (once), in the background."""
        if guild_id not in self.registered:
            threading.Thread(target=self.register, args=(guild_id,), daemon=True).start()

    def interaction(self, it: Interaction) -> None:
        """Answer an interaction in the background."""
        threading.Thread(target=self.on_interaction, args=(it,), daemon=True).start()

    def register(self, guild_id: str) -> None:
        """Thread body: add the slash commands to one Discord server."""
        guilds = self.account.guilds
        try:
            self.account.discord.request(
                self.account.token,
                "PUT",
                f"/applications/{self.account.app_id}/guilds/{guild_id}/commands",
                [c.definition() for c in COMMANDS.values()],
            )
            self.registered.add(guild_id)
            names = ", ".join("/" + name for name in COMMANDS)
            self.board.note(f"Commands {names} ready in “{guilds.get(guild_id, guild_id)}”.")
        except DiscordError as e:
            self.board.note(f"Couldn't add the commands to “{guilds.get(guild_id, guild_id)}”: {e}")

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

    def on_interaction(self, it: Interaction) -> None:
        """Thread body: handle one slash command, autocomplete request or button click."""
        try:
            kind = it.get("type")
            if kind == InteractionType.AUTOCOMPLETE:
                return self.autocomplete(it)
            ok, why = self.allowed(it)
            if not ok:
                return self.replies.respond(it, CallbackType.CHANNEL_MESSAGE, {"content": why, "flags": EPHEMERAL})
            if kind == InteractionType.APPLICATION_COMMAND:
                name: Any = (it.get("data") or {}).get("name")
                uid, uname, _ = self.who(it)
                self.board.note(
                    f"{uname} ({uid}) used /{name} {json.dumps(options_of(it)) if options_of(it) else ''}".rstrip()
                )
                command = COMMANDS.get(name)
                if command:
                    command.handler(self, it)
                else:
                    self.cmd_unknown(it)
            elif kind == InteractionType.MESSAGE_COMPONENT:
                self.on_button(it)
        except DiscordError as e:
            self.board.note(f"Discord error while answering: {e}")
        except Exception as e:  # never let one command kill the bot
            self.board.note(f"Error handling a command: {e!r}")
            logger.exception("Error handling a command")
            with contextlib.suppress(DiscordError, OSError, ValueError):  # telling the user is a courtesy
                self.replies.edit_original(it, f"Something went wrong: {e}")

    def cmd_unknown(self, it: Interaction) -> None:
        """Reply to a command this bot doesn't know."""
        self.replies.respond(it, CallbackType.CHANNEL_MESSAGE, {"content": "Unknown command.", "flags": EPHEMERAL})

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
            lab = label(s)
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
        self.replies.respond(it, CallbackType.AUTOCOMPLETE_RESULT, {"choices": choices[:25]})

    @slash_command("status", "Which ARK servers are up, and who is online")
    def cmd_status(self, it: Interaction) -> None:
        """/status: each server's state and who is online."""
        self.replies.respond(
            it, CallbackType.DEFERRED_CHANNEL_MESSAGE
        )  # "thinking…": asking each server for its players can take a few seconds
        servers = self.mgr.servers()
        lines = ["**ARK servers**"]
        for s in servers:
            lab = label(s)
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
        self.replies.edit_original(it, "\n".join(lines) if servers else "No servers found.")

    @slash_command(
        "start",
        "Start an ARK server",
        SERVER_OPTION,
        {"type": 5, "name": "force", "description": "Start even if the PC is low on free memory", "required": False},
    )
    def cmd_start(self, it: Interaction) -> None:
        """/start: check the server and free memory, start it, then wait for it to come up."""
        o = options_of(it)
        self.replies.respond(it, CallbackType.DEFERRED_CHANNEL_MESSAGE)
        servers = self.mgr.servers()
        s = find_server(servers, o.get("server"))
        if not s:
            return self.replies.edit_original(
                it, f"There's no server called “{o.get('server')}”. Pick one from the list."
            )
        lab = label(s)
        if lab == "running":
            return self.replies.edit_original(it, f"**{s['name']}** is already running.")
        if s.get("job") and s["job"].get("running"):
            return self.replies.edit_original(it, f"**{s['name']}** is busy ({lab}). Try again when that's done.")
        if lab == "crash loop?":
            return self.replies.edit_original(
                it,
                f"**{s['name']}** looks stuck in a crash loop. Check it in the manager at home; "
                "starting it again from here won't help.",
            )
        ram = ram_available_gb()
        if ram is not None and ram < NEED_RAM_GB and not o.get("force"):
            return self.replies.edit_original(
                it,
                f"Not starting **{s['name']}**: only {ram:.1f} GB of memory is free on the PC, and an "
                f"ARK server needs about {NEED_RAM_GB} GB. Running out can crash a server mid-save. "
                "Stop another server first, or use `/start` with `force: True` if you're sure.",
            )
        _, uname, _ = self.who(it)
        st, j = self.mgr.call("POST", f"/api/servers/{urllib.parse.quote(s['id'])}/start", {"by": uname})
        if st != HTTPStatus.ACCEPTED:
            return self.replies.edit_original(it, f"Couldn't start **{s['name']}**: {j.get('error') or st}")
        self.replies.edit_original(
            it,
            f"▶️ Starting **{s['name']}** (asked by {uname}). This usually takes 5 to 15 minutes; "
            "I'll post here when it's up.",
        )
        self.board.note(f"Started {s['id']}.")
        self.watcher.watch_start(s, it)
        return None

    @slash_command("stop", "Safely stop an ARK server (warns players and saves first)", SERVER_OPTION, MINUTES_OPTION)
    def cmd_stop(self, it: Interaction) -> None:
        """/stop: ask for confirmation with Stop / Cancel buttons."""
        self.confirm(it, "stop")

    @slash_command(
        "restart", "Safely restart an ARK server (warns players and saves first)", SERVER_OPTION, MINUTES_OPTION
    )
    def cmd_restart(self, it: Interaction) -> None:
        """/restart: ask for confirmation with Restart / Cancel buttons."""
        self.confirm(it, "restart")

    @slash_command("save", "Save an ARK server's world now (says when the save has been written)", SERVER_OPTION)
    def cmd_save(self, it: Interaction) -> None:
        """/save: save the world as the server's job, then say when the save has been written."""
        s = self.free_server(it, "there's nothing to save")
        if s:
            self.run_job(
                it,
                s,
                "save",
                JobTexts("💾", "Saving", "… I'll say here when it's written.", "is saved", "Not saving"),
                SAVE_TIMEOUT,
            )

    @slash_command("backup", "Back up an ARK server now (a running one is saved first)", SERVER_OPTION)
    def cmd_backup(self, it: Interaction) -> None:
        """/backup: back up the server as its job (as the page's Back up now), then say when it's done."""
        s = self.free_server(it, None)
        if s:
            self.run_job(
                it,
                s,
                "backups/create",
                JobTexts(
                    "📦", "Backing up", "… I'll say here when the backup is written.", "is backed up", "Not backing up"
                ),
                BACKUP_TIMEOUT,
            )

    @slash_command("players", "Who is online on the ARK servers, and for how long", PLAYERS_SERVER_OPTION)
    def cmd_players(self, it: Interaction) -> None:
        """/players: the players online on each running server (or the one asked for), with their time online."""
        o = options_of(it)
        self.replies.respond(it, CallbackType.DEFERRED_CHANNEL_MESSAGE)
        servers = self.mgr.servers()
        if o.get("server"):
            s = find_server(servers, o.get("server"))
            if not s:
                return self.replies.edit_original(
                    it, f"There's no server called “{o.get('server')}”. Pick one from the list."
                )
            servers = [s]
        running = [s for s in servers if label(s) == "running"]
        if not running:
            names = ", ".join(f"**{s['name']}**" for s in servers)
            return self.replies.edit_original(it, f"Not running: {names}." if servers else "No servers found.")
        return self.replies.edit_original(it, "\n".join(self.players_lines(s) for s in running))

    def players_lines(self, s: ServerInfo) -> str:
        """Server S's line for /players: who is on and since when (from the player history)."""
        q = urllib.parse.quote(s["id"])
        st, p = self.mgr.call("GET", f"/api/servers/{q}/players", timeout=20)
        if st != HTTPStatus.OK or not p.get("online"):
            return f"🟡 **{s['name']}**: not answering yet (still loading?)"
        players = p.get("players") or []
        if not players:
            return f"🟢 **{s['name']}**: nobody online"
        hst, h = self.mgr.call("GET", f"/api/servers/{q}/player-history", timeout=20)
        since = {x.get("id"): x.get("since") for x in (h.get("players") or [])} if hst == HTTPStatus.OK else {}
        now = self.watcher.clock.time()
        names = []
        for x in players:
            t = since.get(x.get("id"))
            names.append(
                f"{x.get('name') or '?'}" + (f" ({time_online(now - t)})" if isinstance(t, (int, float)) else "")
            )
        count = f"{len(players)} player{'s' if len(players) != 1 else ''}"
        return f"🟢 **{s['name']}** · {count}: " + ", ".join(names)

    def free_server(self, it: Interaction, not_running: str | None) -> ServerInfo | None:
        """The server the command names when it has no job (and runs, unless NOT_RUNNING is None); else None, replied.

        NOT_RUNNING: the reply's ending for a server that isn't running.
        """
        o = options_of(it)
        self.replies.respond(it, CallbackType.DEFERRED_CHANNEL_MESSAGE)
        s = find_server(self.mgr.servers(), o.get("server"))
        if not s:
            self.replies.edit_original(it, f"There's no server called “{o.get('server')}”. Pick one from the list.")
            return None
        if s.get("job") and s["job"].get("running"):
            self.replies.edit_original(it, f"**{s['name']}** is busy ({label(s)}). Try again when that's done.")
            return None
        if not_running and label(s) != "running":
            self.replies.edit_original(it, f"**{s['name']}** isn't running ({label(s)}): {not_running}.")
            return None
        return s

    def run_job(self, it: Interaction, s: ServerInfo, action: str, texts: "JobTexts", timeout: float) -> None:
        """Start server S's ACTION job (POST /api/servers/{id}/ACTION), say so, and edit the answer when it ends."""
        emoji, what, ending, done, refused = texts
        _, uname, _ = self.who(it)
        st, j = self.mgr.call("POST", f"/api/servers/{urllib.parse.quote(s['id'])}/{action}", {"by": uname})
        if st != HTTPStatus.ACCEPTED:  # 409: another job runs; 429: a save was just made
            self.replies.edit_original(it, f"{refused} **{s['name']}**: {j.get('error') or st}")
            return
        self.board.note(f"{what} {s['id']}.")
        self.replies.edit_original(it, f"{emoji} {what} **{s['name']}** (asked by {uname}){ending}")
        jb = self.watcher.wait_for_job(s["id"], timeout)
        if jb is None:
            return
        if jb.get("exitCode") == 0:
            self.replies.edit_original(it, f"{emoji} **{s['name']}** {done} (asked by {uname}).")
            return
        self.replies.edit_original(it, self.watcher.job_failed(f"{what} **{s['name']}**", jb))

    def confirm(self, it: Interaction, action: str) -> None:
        """/stop or /restart (ACTION): check the server, then ask with the action's button and Cancel (private)."""
        o = options_of(it)
        try:
            servers = self.mgr.servers()
        except RuntimeError as e:
            return self.replies.respond(it, CallbackType.CHANNEL_MESSAGE, {"content": str(e), "flags": EPHEMERAL})
        s = find_server(servers, o.get("server"))
        if not s:
            return self.replies.respond(
                it, 4, {"content": f"There's no server called “{o.get('server')}”.", "flags": EPHEMERAL}
            )
        if s.get("job") and s["job"].get("running"):
            return self.replies.respond(
                it,
                4,
                {
                    "content": f"**{s['name']}** is busy ({label(s)}). Try again when that's done.",
                    "flags": EPHEMERAL,
                },
            )
        if label(s) != "running":
            return self.replies.respond(
                it, 4, {"content": f"**{s['name']}** isn't running ({label(s)}).", "flags": EPHEMERAL}
            )
        mins = o.get("minutes")
        mins = 5 if mins is None else max(0, min(60, int(mins)))
        warn = f"with a {mins}-minute warning in game" if mins else "right away (no warning)"
        word, what = CONFIRMED[action]
        self.replies.respond(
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
            return self.replies.respond(
                it, CallbackType.UPDATE_MESSAGE, {"content": "Cancelled. Nothing was changed.", "components": []}
            )
        m = re.fullmatch(r"(stop|restart):(.+):(\d+)", cid)
        if not m:
            return self.replies.respond(
                it, CallbackType.UPDATE_MESSAGE, {"content": "That button has expired.", "components": []}
            )
        action, sid, mins = m.group(1), m.group(2), int(m.group(3))
        _, uname, _ = self.who(it)
        st, j = self.mgr.call(
            "POST", f"/api/servers/{urllib.parse.quote(sid)}/{action}", {"warnMinutes": mins, "by": uname}
        )
        name = self.watcher.server_name(sid)
        if st != HTTPStatus.ACCEPTED:  # e.g. 409 while a save or backup runs: it is never cut short
            return self.replies.respond(
                it,
                CallbackType.UPDATE_MESSAGE,
                {"content": f"Couldn't {action} **{name}**: {j.get('error') or st}", "components": []},
            )
        doing = "Stopping" if action == "stop" else "Restarting"
        self.replies.respond(it, CallbackType.UPDATE_MESSAGE, {"content": f"{doing} **{name}**…", "components": []})
        self.board.note(f"{doing} {sid} ({mins} min warning).")
        how = f": players get a {mins}-minute warning, then the world is saved" if mins else ": saving now"
        self.replies.post(
            it.get("channel_id"),
            f"{'⏹️' if action == 'stop' else '🔄'} {doing} **{name}** (asked by {uname}){how}"
            + ("." if action == "stop" else ", then it starts again."),
            it,
        )
        if action == "stop":
            self.watcher.watch_stop(sid, name, it)
        else:
            self.watcher.watch_restart(sid, name, it)
        return None
