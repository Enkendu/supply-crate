"""The launch line report and the game data read from the server's game files."""

from pathlib import Path

from ... import launchline
from .. import context
from ..base import SERVER, HandlerBase, Route
from ..discovery import container_name, container_state


class GameDataHandlers(HandlerBase):
    """The launch line report and the game data read from the server's game files."""

    def launch_line(self, _sid: str, d: Path) -> None:
        """GET …/launch: the launch line report."""
        ctr = container_name(d)
        try:
            rep = launchline.report(d, container_state(ctr) if ctr else None)
        except Exception as e:  # never break the page over a diagnostic view
            return self.send_json(500, {"error": f"Can't build the launch line: {e}"})
        return self.send_json(200, rep)

    def game_data(self, sid: str, d: Path) -> None:
        """GET …/gamedata[?rescan=1]: item names, recipes and stack sizes (scanned in the background)."""
        res = context.GAMEDATA.get(sid, d, rescan=self.query_value("rescan") == "1")
        err = context.GAMEDATA.error(sid)
        if err and not res.get("scanning"):
            res = dict(res or {}, error=err)
        return self.send_json(200, res)


ROUTES = [
    Route("GET", SERVER + r"/launch", GameDataHandlers.launch_line, server=True),
    Route("GET", SERVER + r"/gamedata", GameDataHandlers.game_data, server=True),
]
