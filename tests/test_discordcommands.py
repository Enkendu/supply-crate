"""The slash-command registry and how the bot's parts fit together, without a Gateway connection."""

import threading
from typing import Any

from supply_crate import discordbot, discordcommands
from supply_crate.discordapi import CallbackType, InteractionType
from supply_crate.discordgateway import BotAccount, StatusBoard
from supply_crate.interfaces import GatewaySocket, SystemClock

from .support import CheckCase

ME = "100000000000000001"


class RecordingDiscord:
    """A Discord that remembers every REST request and answers None."""

    def __init__(self) -> None:
        self.requests: list[tuple[str, str, Any]] = []

    def request(self, token: str, method: str, path: str, body: object = None, tries: int = 4) -> Any:
        """Remember the request."""
        self.requests.append((method, path, body))

    def gateway_url(self, token: str) -> str:
        """Not used here."""
        raise NotImplementedError

    def connect(self, url: str) -> GatewaySocket:
        """Not used here."""
        raise NotImplementedError


def commands_with(discord: RecordingDiscord) -> discordcommands.SlashCommands:
    """SlashCommands for a bot that lets ME use the commands anywhere."""
    cfg: discordbot.BotConfig = {
        "enabled": True,
        "token": "token",
        "access": "list",
        "allowedUsers": [ME],
        "allowedRoles": [],
        "channelId": "",
    }
    return discordcommands.SlashCommands(
        cfg,
        discordcommands.Manager("http://127.0.0.1:9"),
        BotAccount("token", discord),
        StatusBoard(lambda line: None, SystemClock()),
        threading.Event(),
        SystemClock(),
    )


def command(name: str) -> dict[str, Any]:
    """A slash command interaction from ME in a Discord server."""
    return {
        "id": "1",
        "token": "t",
        "type": InteractionType.APPLICATION_COMMAND,
        "guild_id": "2",
        "channel_id": "3",
        "member": {"user": {"id": ME, "username": "me"}, "roles": []},
        "data": {"name": name},
    }


class SlashCommandsTest(CheckCase):
    """Each command is declared once, by @slash_command on its method."""

    def test_registry(self) -> None:
        """Every command is registered once, in Discord's order, and answered by its cmd_ method."""
        names = list(discordcommands.COMMANDS)
        self.check(
            "the commands, in order",
            names == ["status", "start", "stop", "restart", "save", "backup", "players"],
            names,
        )
        for name, cmd in discordcommands.COMMANDS.items():
            self.check(f"/{name} answered by cmd_{name}", cmd.handler.__name__ == f"cmd_{name}", cmd.handler)
            d = cmd.definition()
            self.check(f"/{name} is a chat command", d["name"] == name and d["type"] == 1 and d["description"], d)
        self.check("/status has no options", "options" not in discordcommands.COMMANDS["status"].definition())
        start = [o["name"] for o in discordcommands.COMMANDS["start"].definition()["options"]]
        self.check("/start: server and force", start == ["server", "force"], start)

    def test_register_sends_every_definition(self) -> None:
        """Adding the commands to a Discord server sends all the definitions and notes it once."""
        discord = RecordingDiscord()
        cmds = commands_with(discord)
        cmds.register("2")
        method, path, body = discord.requests[0]
        self.check("PUT to the guild's commands", method == "PUT" and path.endswith("/guilds/2/commands"), path)
        self.check("all definitions", body == [c.definition() for c in discordcommands.COMMANDS.values()], body)
        self.check("registered", cmds.registered == {"2"})
        self.check(
            "noted",
            "Commands /status, /start, /stop, /restart, /save, /backup, /players ready" in cmds.board.events[-1],
        )

    def test_unknown_command(self) -> None:
        """A command the bot doesn't know gets a private "Unknown command." answer."""
        discord = RecordingDiscord()
        commands_with(discord).on_interaction(command("dance"))
        method, path, body = discord.requests[0]
        self.check("answered", method == "POST" and path == "/interactions/1/t/callback", path)
        self.check(
            "unknown command",
            body == {"type": CallbackType.CHANNEL_MESSAGE, "data": {"content": "Unknown command.", "flags": 64}},
            body,
        )

    def test_bot_puts_the_parts_together(self) -> None:
        """Bot shares one account, status board and stop flag between the Gateway and the commands."""
        bot = discordbot.Bot(
            {"enabled": True, "token": "", "access": "list", "allowedUsers": [], "allowedRoles": [], "channelId": ""},
            discordcommands.Manager("http://127.0.0.1:9"),
            discord=RecordingDiscord(),
        )
        self.check("same account", bot.gateway.account is bot.commands.account is bot.account)
        self.check("same board", bot.gateway.board is bot.commands.board is bot.board)
        self.check("commands get the Gateway's events", bot.gateway.handler is bot.commands)
        self.check("same stop flag", bot.gateway.stop_flag is bot.commands.watcher.stop_flag)
        bot.stop()
        self.check("stop sets the shared flag", bot.commands.watcher.stop_flag.is_set())
        self.check("status is the board's", bot.status is bot.board.status and bot.info()["state"] == "off")
