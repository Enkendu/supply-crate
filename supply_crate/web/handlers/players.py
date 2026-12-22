"""Players: who is online, admin commands over RCON, the console's own buttons, the join and admin lists."""

from pathlib import Path
from typing import Any

from ...configfiles import back_up_and_write_paths
from ...newserver import ini_get
from .. import console_buttons, player_lists
from ..base import SERVER, HandlerBase, Route
from ..discovery import admin_log
from ..errors import BadRequestError, ConflictError, ServerFaultError, UpstreamError
from ..players import BLOCKED_COMMANDS, MAX_BROADCAST, MAX_COMMAND, PLAYER_ID


class PlayerHandlers(HandlerBase):
    """Players and admin commands over RCON: who is online, console, broadcast, kick, ban."""

    def player_list(self, sid: str, d: Path) -> None:
        """Who is online."""
        return self.send_json(200, self.app.players.get(sid, d))

    def admin_action(self, sid: str, d: Path, kind: str) -> None:
        """One admin command over RCON (console, message to everyone, kick, ban, unban), logged."""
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

    def show_motd(self, sid: str, d: Path) -> None:
        """Show the saved Message of the day in game now (SetMessageOfTheDay), without a restart."""
        motd = saved_motd(d)
        if not motd:
            raise BadRequestError("There's no Message of the day in the saved settings (Administration).")
        try:
            self.app.players.run(sid, d, f"SetMessageOfTheDay {motd}", timeout=15)
        except RuntimeError as e:
            raise UpstreamError(str(e)) from e
        admin_log(d, self.client_address[0], f"message of the day: {motd}")
        return self.send_json(200, {"motd": motd})

    def read_player_lists(self, sid: str, d: Path) -> None:
        """The join list, the admin list and the ban list, with the names of players seen on the server."""
        lists: dict[str, object] = {kind: player_lists.read_list(d, kind) for kind in player_lists.LISTS}
        lists["bans"] = player_lists.read_bans(d)
        return self.send_json(200, {**lists, "names": self.app.player_history.names(sid)})

    def player_history(self, sid: str, _d: Path) -> None:
        """Players seen on the server (last seen, playtime), recent joins and leaves, and hourly peaks."""
        return self.send_json(200, self.app.player_history.server_view(sid))

    def save_player_list(self, _sid: str, d: Path, kind: str) -> None:
        """Save one list (the old file is backed up to config-backups/ first); it applies from the next start."""
        data = self.request_json()
        try:
            ids = player_lists.clean_ids(data.get("ids") if isinstance(data, dict) else None)
        except ValueError as e:
            raise BadRequestError(str(e)) from e
        if not player_lists.can_write(d, kind):
            raise ConflictError("The game isn't installed in this server folder yet: start the server once first.")
        try:
            stamp = back_up_and_write_paths(d, {player_lists.list_path(kind): "".join(i + "\n" for i in ids)})
        except OSError as e:
            raise ServerFaultError(f"Couldn't save the list: {e}") from e
        admin_log(d, self.client_address[0], f"{kind} list saved: {len(ids)} player(s)")
        lists: dict[str, object] = {k: player_lists.read_list(d, k) for k in player_lists.LISTS}
        lists["bans"] = player_lists.read_bans(d)
        return self.send_json(200, {**lists, "backup": f"config-backups/{stamp}"})

    def list_console_buttons(self) -> None:
        """The admin console's own buttons (one list for all servers)."""
        return self.send_json(200, {"buttons": console_buttons.load_buttons()})

    def save_console_buttons(self) -> None:
        """Replace the console's own buttons with the list sent (shutdown commands are refused)."""
        data = self.request_json()
        try:
            buttons = console_buttons.save_buttons(data.get("buttons") if isinstance(data, dict) else None)
        except ValueError as e:
            raise BadRequestError(str(e)) from e
        except OSError as e:
            raise ServerFaultError(f"Couldn't save the buttons: {e}") from e
        return self.send_json(200, {"buttons": buttons})


def _console_command(_kind: str, data: dict[str, Any]) -> tuple[str, str]:
    """(RCON command, admin-log text) for a console command typed on the page; BadRequestError (400) if refused."""
    command = " ".join(str(data.get("command") or "").split("\n")).strip()
    if not command:
        raise BadRequestError("Type a command first.")
    if len(command) > MAX_COMMAND:
        raise BadRequestError("Command is too long.")
    hint = BLOCKED_COMMANDS.get(command.split()[0].lower())
    if hint:
        raise BadRequestError(hint)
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


def saved_motd(d: Path) -> str:
    """The Message of the day in the server's saved GameUserSettings.ini (on one line), or ""."""
    try:
        text = (d / "config" / "GameUserSettings.ini").read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""
    return " ".join((ini_get(text, "MessageOfTheDay", "Message") or "").split())


ADMIN_COMMANDS = {"rcon": _console_command, "broadcast": _broadcast_command}


ROUTES = [
    Route("GET", SERVER + r"/players", PlayerHandlers.player_list, server=True),
    Route("POST", SERVER + r"/(rcon|broadcast|kick|ban|unban)", PlayerHandlers.admin_action, server=True),
    Route("GET", SERVER + r"/player-lists", PlayerHandlers.read_player_lists, server=True),
    Route("GET", SERVER + r"/player-history", PlayerHandlers.player_history, server=True),
    Route("PUT", SERVER + r"/player-lists/(whitelist|admins)", PlayerHandlers.save_player_list, server=True),
    Route("POST", SERVER + r"/motd", PlayerHandlers.show_motd, server=True),
    Route("GET", r"/api/console-buttons", PlayerHandlers.list_console_buttons),
    Route("PUT", r"/api/console-buttons", PlayerHandlers.save_console_buttons),
]
