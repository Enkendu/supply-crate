"""The running manager's shared parts, made once at start and handed to the request handlers and the scheduler."""

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .. import StrPath, discordbot, gamedata, schedules
from ..interfaces import Rcon
from .jobs import Jobs
from .players import Players


class App:
    """Everything the handlers share: the server folders, the password, jobs, players, game data, bot, scheduler.

    Args:
        root: the folder that holds the server folders.
        password: the password every request needs (None: no password).
        game_data: the game-data scanner (a fresh one if not given).
        bot: the Discord bot, if there is one.
        scheduler: the scheduler, if there is one.
        rcon: how RCON connections are opened (the real RCON unless given).

    main() sets bot and scheduler once the web server exists (the bot needs its address, the scheduler a Host
    on this App). Tests build an App with fakes for any of them.
    """

    def __init__(
        self,
        root: StrPath,
        password: str | None = None,
        *,
        game_data: gamedata.Scanner | None = None,
        bot: discordbot.Runner | None = None,
        scheduler: schedules.Scheduler | None = None,
        rcon: Rcon | None = None,
    ) -> None:
        self.root = Path(root)
        self.password = password
        self.game_data = game_data or gamedata.Scanner()  # item names + normal recipes read from game files
        self.bot = bot
        self.scheduler = scheduler
        self.jobs = Jobs(on_action_done=self.action_done)
        self.players = Players(self.jobs, rcon)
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
