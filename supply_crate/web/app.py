"""The running manager's shared parts, made once at start and handed to the request handlers and the scheduler."""

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .. import StrPath, gamedata
from ..interfaces import BotControl, GameDataSource, Rcon, ScheduleControl
from .all_servers import AllServers
from .jobs import Jobs
from .player_history import PlayerHistory
from .players import Players


class App:
    """Everything the handlers share: server folders, password, jobs, players, game data, bot, scheduler and more.

    Args:
        root: the folder that holds the server folders.
        password: the password every request needs (None: no password).
        game_data: the game-data scanner (a fresh one if not given).
        bot: the Discord bot, if there is one.
        scheduler: the scheduler, if there is one.
        rcon: how RCON connections are opened (the real RCON unless given).

    main() sets bot and scheduler once the web server exists (the bot needs its address, the scheduler a Host
    on this App). The App and the handlers know them only by their interfaces (supply_crate/interfaces.py), so
    tests build an App with fakes for any of them.
    """

    def __init__(
        self,
        root: StrPath,
        password: str | None = None,
        *,
        game_data: GameDataSource | None = None,
        bot: BotControl | None = None,
        scheduler: ScheduleControl | None = None,
        rcon: Rcon | None = None,
    ) -> None:
        self.root = Path(root)
        self.password = password
        self.game_data: GameDataSource = game_data or gamedata.Scanner()  # item names + recipes from game files
        self.bot: BotControl | None = bot
        self.scheduler: ScheduleControl | None = scheduler
        self.jobs = Jobs(on_action_done=self.action_done)
        self.player_history = PlayerHistory()  # joins, leaves, playtime and peaks, from every look at the players
        self.players = Players(self.jobs, rcon, on_look=self.player_history.record)
        self.all_servers = AllServers(self.root, self.jobs)  # save, back up or restart every server
        self.new_server_lock = threading.Lock()  # one server created at a time (ports and names checked, then written)

    def action_done(self, sid: str, action: str, rc: int, by: str) -> None:
        """A manual start/stop/restart has ended: the scheduler posts it (if its alerts are on)."""
        if self.scheduler:
            self.scheduler.action_done(sid, action, rc, by)

    def container_base(self, sid: str) -> float | None:
        """When the scheduler last saw the server's container start, or None (manager restarts aren't crashes)."""
        return self.scheduler.bases.get(sid) if self.scheduler else None


class ManagerServer(ThreadingHTTPServer):
    """The web server: each request's handler reaches the App as self.server.app."""

    def __init__(self, address: tuple[str, int], handler: type[BaseHTTPRequestHandler], app: App) -> None:
        self.app = app
        super().__init__(address, handler)
