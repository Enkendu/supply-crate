"""The Discord bot page: settings, saving them and testing the token."""

import re
from typing import Any

from ... import discordbot
from ..base import HandlerBase, Route


def discord_info(bot: discordbot.Runner | None) -> dict[str, Any]:
    """The Discord bot settings and the running bot's status (if any) for the page (the token is never sent)."""
    cfg = discordbot.load_config()
    app = discordbot.app_id_from_token(cfg["token"]) if cfg["token"] else ""
    return {
        "enabled": cfg["enabled"],
        "hasToken": bool(cfg["token"]),
        "tokenEnd": cfg["token"][-4:] if cfg["token"] else "",
        "access": cfg["access"],
        "allowedUsers": cfg["allowedUsers"],
        "allowedRoles": cfg["allowedRoles"],
        "channelId": cfg["channelId"],
        "appId": app,
        "invite": discordbot.invite_url(app),
        "configFile": str(discordbot.config_path()),
        "status": bot.info() if bot else {"state": "off", "message": "", "events": []},
    }


def discord_ids(value: object, what: str) -> list[str]:
    """Discord IDs from a list or a comma/space separated text; pasted mentions like <@123> or <@&456> are fine.

    Raises ValueError naming the first entry that isn't a Discord ID.
    """
    items = value if isinstance(value, list) else re.split(r"[\s,]+", str(value or ""))
    out = []
    for item in items:
        x = re.sub(r"[<@&#!>]", "", str(item)).strip()
        if not x:
            continue
        if not discordbot.SNOWFLAKE.fullmatch(x):
            raise ValueError(f"“{x}” isn't a Discord ID ({what} IDs are long numbers, 17 to 20 digits).")
        if x not in out:
            out.append(x)
    return out


class DiscordHandlers(HandlerBase):
    """The Discord bot page: settings, saving them and testing the token."""

    def discord_settings(self) -> None:
        """GET /api/discord: bot settings and status."""
        return self.send_json(200, discord_info(self.app.bot))

    def discord_save(self) -> None:
        """PUT /api/discord: check and save bot settings, then restart the bot."""
        data = self.request_json()
        cfg = discordbot.load_config()
        try:
            if "allowedUsers" in data:
                cfg["allowedUsers"] = discord_ids(data["allowedUsers"], "user")
            if "allowedRoles" in data:
                cfg["allowedRoles"] = discord_ids(data["allowedRoles"], "role")
            if "channelId" in data:
                ch = discord_ids(data["channelId"], "channel")
                if len(ch) > 1:
                    raise ValueError("Give one channel ID (or leave it empty for any channel).")
                cfg["channelId"] = ch[0] if ch else ""
        except ValueError as e:
            return self.send_json(400, {"error": str(e)})
        if "access" in data:
            if data["access"] not in ("list", "discord"):
                return self.send_json(400, {"error": "access must be 'list' or 'discord'"})
            cfg["access"] = data["access"]
        warning = None
        token = str(data.get("token") or "").strip()
        if token.lower().startswith("bot "):
            token = token[4:].strip()
        if token:
            problem, warning = discord_token_problem(token)
            if problem:
                return self.send_json(400, {"error": problem})
            cfg["token"] = token
        if data.get("clearToken"):
            cfg["token"], cfg["enabled"] = "", False
        if "enabled" in data:
            cfg["enabled"] = bool(data["enabled"]) and bool(cfg["token"])
        try:
            discordbot.save_config(cfg)
        except OSError as e:
            return self.send_json(500, {"error": f"Couldn't save the Discord settings: {e}"})
        if self.app.bot:
            self.app.bot.apply(cfg)
        out = discord_info(self.app.bot)
        out["warning"] = warning
        return self.send_json(200, out)

    def discord_test(self) -> None:
        """POST /api/discord/test: check the saved token with Discord."""
        cfg = discordbot.load_config()
        if not cfg["token"]:
            return self.send_json(400, {"error": "Paste the bot token first."})
        try:
            return self.send_json(200, discordbot.check_token(cfg["token"]))
        except discordbot.DiscordError as e:
            return self.send_json(400, {"error": str(e)})


def discord_token_problem(token: str) -> tuple[str | None, str | None]:
    """Check a pasted bot token: (error to show instead of saving, warning to show after saving)."""
    if not re.fullmatch(r"[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{4,}\.[A-Za-z0-9_\-]{20,}", token):
        return (
            "That doesn't look like a bot token. In the Developer Portal open your app → Bot → "
            "Reset Token, and copy the whole token."
        ), None
    try:
        discordbot.check_token(token)
    except discordbot.DiscordError as e:
        if e.status in (401, 403):
            return "Discord says this token is wrong. Copy it again (Bot → Reset Token).", None
        return None, f"Couldn't check the token with Discord right now ({e}). Saved it anyway."
    return None, None


ROUTES = [
    Route("GET", r"/api/discord", DiscordHandlers.discord_settings),
    Route("PUT", r"/api/discord", DiscordHandlers.discord_save),
    Route("POST", r"/api/discord/test", DiscordHandlers.discord_test),
]
