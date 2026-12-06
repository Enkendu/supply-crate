"""Mods and the Steam Workshop: the API key, search, details and each server's mods."""

import contextlib
from pathlib import Path

from ... import workshop
from ..base import SERVER, HandlerBase, Route


class ModHandlers(HandlerBase):
    """Mods and the Steam Workshop: the API key, search, details and each server's mods."""

    def steam_key(self) -> None:
        """GET /api/steamkey: whether a Steam Web API key is saved (only its last 4 characters)."""
        k = workshop.load_key()
        return self.send_json(200, {"hasKey": bool(k), "keyEnd": k[-4:] if k else "", "file": str(workshop.key_path())})

    def save_steam_key(self) -> None:
        """PUT /api/steamkey: check the key with Steam and save it, or clear it."""
        data = self.request_json()
        if data.get("clear"):
            with contextlib.suppress(FileNotFoundError):
                workshop.key_path().unlink()
            return self.send_json(200, {"hasKey": False, "keyEnd": ""})
        key = str(data.get("key") or "").strip()
        if not workshop.KEY_RE.fullmatch(key):
            return self.send_json(
                400,
                {
                    "error": (
                        "That doesn't look like a Steam Web API key: it is 32 letters and numbers (0-9, A-F), "
                        "shown on steamcommunity.com/dev/apikey."
                    )
                },
            )
        try:
            workshop.check_key(key)
        except workshop.SearchError as e:
            if e.code == "badkey":
                return self.send_json(400, {"error": str(e), "code": e.code})
            return self.send_json(
                502, {"error": f"{e} The key was not saved; try again when Steam can be reached.", "code": e.code}
            )
        try:
            workshop.save_key(key)
        except OSError as e:
            return self.send_json(500, {"error": f"Couldn't save the key: {e}"})
        return self.send_json(200, {"hasKey": True, "keyEnd": key[-4:]})

    def workshop_search(self) -> None:
        """GET /api/workshop/search?q=&sort=&cursor=: search the Workshop."""
        try:
            found = workshop.search(
                self.query_value("q"),
                self.query_value("sort", "relevance"),  # type: ignore[arg-type]  # str default: never None
                self.query_value("cursor", "*"),
            )
        except workshop.SearchError as e:
            return self.send_json(400 if e.code in ("nokey", "badkey") else 502, {"error": str(e), "code": e.code})
        return self.send_json(200, found)

    def workshop_details(self) -> None:
        """GET /api/workshop?ids=: Workshop details for mod IDs."""
        try:
            ids = workshop.parse_ids(self.query_value("ids"))
        except ValueError as e:
            return self.send_json(400, {"error": str(e)})
        det, err = workshop.details(ids[:200], refresh=bool(self.query().get("refresh")))
        return self.send_json(200, {"items": det, "error": err})

    def server_mods(self, _sid: str, d: Path) -> None:
        """GET …/mods[?ids=]: the server's mods with Workshop details and status."""
        q = self.query(keep_blank_values=True)
        try:
            ids = workshop.parse_ids(q["ids"][0]) if "ids" in q else None
        except ValueError as e:
            return self.send_json(400, {"error": str(e)})
        return self.send_json(200, workshop.server_mods(d, ids, refresh=bool(q.get("refresh"))))


ROUTES = [
    Route("GET", r"/api/steamkey", ModHandlers.steam_key),
    Route("PUT", r"/api/steamkey", ModHandlers.save_steam_key),
    Route("GET", r"/api/workshop/search", ModHandlers.workshop_search),
    Route("GET", r"/api/workshop", ModHandlers.workshop_details),
    Route("GET", SERVER + r"/mods", ModHandlers.server_mods, server=True),
]
