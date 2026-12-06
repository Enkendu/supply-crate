"""Players and admin commands over RCON: who is online, console, broadcast, kick, ban."""

from pathlib import Path
from typing import Any

from ..base import SERVER, HandlerBase, Route
from ..discovery import admin_log
from ..errors import BadRequestError, UpstreamError
from ..players import BLOCKED_COMMANDS, MAX_BROADCAST, MAX_COMMAND, PLAYER_ID


class PlayerHandlers(HandlerBase):
    """Players and admin commands over RCON: who is online, console, broadcast, kick, ban."""

    def player_list(self, sid: str, d: Path) -> None:
        """GET …/players: who is online."""
        return self.send_json(200, self.app.players.get(sid, d))

    def admin_action(self, sid: str, d: Path, kind: str) -> None:
        """POST …/rcon|broadcast|kick|ban|unban: one admin command over RCON, logged."""
        data = self.request_json()
        who = self.client_address[0]
        command, log_text = ADMIN_COMMANDS.get(kind, _player_command)(kind, data)
        try:
            reply = self.app.players.run(sid, d, command, timeout=30)
        except RuntimeError as e:
            admin_log(d, who, f"{log_text}  -> FAILED: {e}")
            raise UpstreamError(str(e)) from e
        admin_log(d, who, log_text)
        if kind in ("kick", "ban"):
            self.app.players.forget(sid)
        return self.send_json(200, {"reply": reply, "command": command})


def _console_command(_kind: str, data: dict[str, Any]) -> tuple[str, str]:
    """(RCON command, admin-log text) for a console command typed on the page; BadRequestError (400) if refused."""
    command = " ".join(str(data.get("command") or "").split("\n")).strip()
    if not command:
        raise BadRequestError("Type a command first.")
    if len(command) > MAX_COMMAND:
        raise BadRequestError("Command is too long.")
    if command.split()[0].lower() in BLOCKED_COMMANDS:
        raise BadRequestError(
            "Use the Stop or Restart button instead: it warns players and waits for the save to finish."
        )
    return command, f"console: {command}"


def _broadcast_command(_kind: str, data: dict[str, Any]) -> tuple[str, str]:
    """(RCON command, admin-log text) for a message to everyone in game; BadRequestError (400) if refused."""
    msg = " ".join(str(data.get("message") or "").split())
    if not msg:
        raise BadRequestError("Type a message first.")
    if len(msg) > MAX_BROADCAST:
        raise BadRequestError(f"Message is too long ({MAX_BROADCAST} characters max).")
    return f"ServerChat {msg}", f"broadcast: {msg}"


def _player_command(kind: str, data: dict[str, Any]) -> tuple[str, str]:
    """(RCON command, admin-log text) to kick, ban or unban a player; BadRequestError (400) for a bad player ID."""
    pid = str(data.get("id") or "").strip()
    if not PLAYER_ID.fullmatch(pid):
        raise BadRequestError("That doesn't look like a player ID (Steam or Epic).")
    name = str(data.get("name") or "")[:80]
    command = {"kick": "KickPlayer", "ban": "BanPlayer", "unban": "UnbanPlayer"}[kind] + " " + pid
    return command, f"{kind}: {pid}" + (f" ({name})" if name else "")


ADMIN_COMMANDS = {"rcon": _console_command, "broadcast": _broadcast_command}


ROUTES = [
    Route("GET", SERVER + r"/players", PlayerHandlers.player_list, server=True),
    Route("POST", SERVER + r"/(rcon|broadcast|kick|ban|unban)", PlayerHandlers.admin_action, server=True),
]
