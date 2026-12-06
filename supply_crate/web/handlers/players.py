"""Players and admin commands over RCON: who is online, console, broadcast, kick, ban."""

from pathlib import Path

from ..base import SERVER, HandlerBase, Route
from ..discovery import admin_log
from ..players import BLOCKED_COMMANDS, MAX_BROADCAST, MAX_COMMAND, PLAYER_ID, PLAYERS_CACHE, get_players, rcon_run


class PlayerHandlers(HandlerBase):
    """Players and admin commands over RCON: who is online, console, broadcast, kick, ban."""

    def player_list(self, sid: str, d: Path) -> None:
        """GET …/players: who is online."""
        return self.send_json(200, get_players(sid, d))

    def admin_action(self, sid: str, d: Path, kind: str) -> None:
        """POST …/rcon|broadcast|kick|ban|unban: one admin command over RCON, logged."""
        data = self.request_json()
        who = self.client_address[0]
        if kind == "rcon":
            command = " ".join(str(data.get("command") or "").split("\n")).strip()
            if not command:
                return self.send_json(400, {"error": "Type a command first."})
            if len(command) > MAX_COMMAND:
                return self.send_json(400, {"error": "Command is too long."})
            if command.split()[0].lower() in BLOCKED_COMMANDS:
                return self.send_json(
                    400,
                    {
                        "error": (
                            "Use the Stop or Restart button instead: it warns players and waits for the save to finish."
                        )
                    },
                )
            log_text = f"console: {command}"
        elif kind == "broadcast":
            msg = " ".join(str(data.get("message") or "").split())
            if not msg:
                return self.send_json(400, {"error": "Type a message first."})
            if len(msg) > MAX_BROADCAST:
                return self.send_json(400, {"error": f"Message is too long ({MAX_BROADCAST} characters max)."})
            command, log_text = f"ServerChat {msg}", f"broadcast: {msg}"
        else:  # kick / ban / unban
            pid = str(data.get("id") or "").strip()
            if not PLAYER_ID.fullmatch(pid):
                return self.send_json(400, {"error": "That doesn't look like a player ID (Steam or Epic)."})
            name = str(data.get("name") or "")[:80]
            command = {"kick": "KickPlayer", "ban": "BanPlayer", "unban": "UnbanPlayer"}[kind] + " " + pid
            log_text = f"{kind}: {pid}" + (f" ({name})" if name else "")
        try:
            reply = rcon_run(sid, d, command, timeout=30)
        except RuntimeError as e:
            admin_log(d, who, f"{log_text}  -> FAILED: {e}")
            return self.send_json(502, {"error": str(e)})
        admin_log(d, who, log_text)
        if kind in ("kick", "ban"):
            PLAYERS_CACHE.pop(sid, None)
        return self.send_json(200, {"reply": reply, "command": command})


ROUTES = [
    Route("GET", SERVER + r"/players", PlayerHandlers.player_list, server=True),
    Route("POST", SERVER + r"/(rcon|broadcast|kick|ban|unban)", PlayerHandlers.admin_action, server=True),
]
