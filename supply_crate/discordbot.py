"""Discord bot for Supply Crate (ARK server manager). Python 3 standard library only: nothing to install.

The bot connects OUT to Discord (like a browser does) and listens for these slash commands:
    /status                      which servers are up, and who is online
    /players [server]            who is online on each running server, and for how long
    /start  server [force]       start a server (checks free memory first; force skips that check)
    /stop   server [minutes]     safe stop: in-game warning, save, stop (asks for a confirm click first)
    /restart server [minutes]    safe stop, then start again (asks for a confirm click first)
    /save   server               save the world now, and say when the save has been written
    /backup server               back the server up now (a running one is saved first), and say when it's done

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

The parts: discordapi.py (Discord's REST API and WebSocket), discordgateway.py (staying connected),
discordcommands.py (the slash commands and following their jobs). This module keeps the settings, puts the parts
together (Bot), and starts and stops the bot for the manager (Runner).
"""

import argparse
import json
import logging
import os
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypedDict

from . import setup_logging
from .discordapi import DiscordError, DiscordRest, app_id_from_token, invite_url
from .discordcommands import Manager, SlashCommands
from .discordgateway import BotAccount, BotStatus, Gateway, StatusBoard
from .interfaces import Clock, DiscordApi, SystemClock
from .settings import load_settings, manager_url

logger = logging.getLogger(__name__)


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


# ---------------------------------------------------------------- the bot
class Bot:
    """The Discord bot: a Gateway connection (discordgateway) plus the slash commands (discordcommands)."""

    def __init__(
        self,
        cfg: BotConfig,
        manager: Manager,
        log: Callable[[str], object] | None = None,
        discord: DiscordApi | None = None,
        clock: Clock | None = None,
    ) -> None:
        clock = clock or SystemClock()
        stop_flag = threading.Event()
        self.account = BotAccount(cfg["token"], discord or DiscordRest())
        self.board = StatusBoard(log or logger.info, clock)
        self.commands = SlashCommands(cfg, manager, self.account, self.board, stop_flag, clock)
        self.gateway = Gateway(self.account, self.board, self.commands, stop_flag)

    @property
    def status(self) -> BotStatus:
        """The connection state: off, connecting, connected or error, with a message."""
        return self.board.status

    def info(self) -> dict[str, Any]:
        """Status for the manager page: state, Discord servers, invite link and recent events."""
        return dict(
            self.board.status,
            guilds=[{"id": k, "name": v} for k, v in self.account.guilds.items()],
            appId=self.account.app_id,
            invite=invite_url(self.account.app_id),
            events=list(self.board.events),
        )

    def run(self) -> None:
        """Stay connected until stop() is called or the token is refused."""
        self.gateway.run()

    def stop(self) -> None:
        """Disconnect and stop run()."""
        self.gateway.stop()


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
