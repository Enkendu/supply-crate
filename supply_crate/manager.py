"""Supply Crate - ARK server manager for Linux: tiny local web server for the settings editor.

This module starts it (main); the web server itself is in web/: app.py (the shared parts, made once here),
base.py (HTTP and routing), handlers/ (the API, one module per area), jobs.py, discovery.py, players.py,
logstream.py and host.py.

Serves ark-settings-editor.html and lets it read/write each server's
config/GameUserSettings.ini, config/Game.ini and server.env directly, plus
start/stop the server with its start.sh / stop.sh, talk to it over RCON
(player list, broadcast, admin console, kick/ban), manage backups, show the launch line,
create new server folders, import worlds and remove servers (moved to Archive/, never deleted),
run the optional Discord bot (/status, /players, /start, /stop, /restart, /save, /backup; outgoing connection
only, nothing exposed),
show Steam Workshop details for each server's mods, and run schedules (daily restart, restart for updates)
and the crash guard (stops a server that keeps crashing, alerts in Discord).

No installs needed: Python 3 standard library only.

Usage (from the repo folder; `python3 ark-manager.py` does the same from anywhere):
    python3 -m supply_crate                       # http://localhost:8080 (this PC only)
    python3 -m supply_crate --lan --password XYZ  # other devices, login required

Server folders are found automatically: ArkServers/Servers/<server> if a Servers folder exists next to
this repo, otherwise ArkServers/<server>. Override with --root or ARK_SERVERS_ROOT.
A server is any folder containing compose.yaml and a config/ folder.
"""

import argparse
import errno
import logging
import sys
from collections.abc import Callable
from pathlib import Path

from . import discordbot, export_pythonpath, resources, scheduler, setup_logging
from .settings import DEFAULT_PORT, MANAGER_HOST, load_settings, manager_url
from .web.app import App, ManagerServer
from .web.discovery import servers
from .web.handlers import Handler
from .web.host import Host
from .web.players import Player

LookListener = Callable[[str, list[Player] | None, float], object]  # (server id, players or None, when)

logger = logging.getLogger(__name__)


def listen(host: str, port: int, app: App) -> ManagerServer:
    """Open the manager's port, or stop with a message if something already listens on it.

    Two managers would both run the schedules and the Discord bot, so a second one (in a terminal or in Docker)
    never starts.
    """
    try:
        return ManagerServer((host, port), Handler, app)
    except OSError as e:
        if e.errno != errno.EADDRINUSE:
            raise
        sys.exit(f"Port {port} is already in use: is the manager already running (in a terminal or in Docker)?")


def looks_for(*listeners: LookListener) -> LookListener:
    """One on_look for the player list that tells each of LISTENERS (the player history, the join and leave alerts)."""

    def on_look(sid: str, players: list[Player] | None, when: float) -> None:
        for listen_to in listeners:
            listen_to(sid, players, when)

    return on_look


def main() -> None:
    """Parse the command line, start the Discord bot and the scheduler, and serve until stopped."""
    settings = load_settings()
    ap = argparse.ArgumentParser(description="Supply Crate web UI")
    ap.add_argument(
        "--root",
        default=settings.servers_root,
        help="Folder that contains the server folders (default: ../Servers if it exists, else ..)",
    )
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--lan", action="store_true", help="Listen on all network interfaces (requires --password)")
    ap.add_argument("--password", default=settings.password, help="Require this password (any username)")
    a = ap.parse_args()
    if a.lan and not a.password:
        sys.exit(
            "--lan needs --password (or ARK_MANAGER_PASSWORD) so others on your network can't change your servers."
        )
    setup_logging()
    app = App(Path(a.root).absolute(), a.password)
    export_pythonpath()  # jobs run the package's command-line tools as `python3 -m supply_crate.…`
    host = "0.0.0.0" if a.lan else MANAGER_HOST  # noqa: S104  # --lan asks for this and needs a password
    found = servers(app.root)
    logger.info("Supply Crate: %d server(s) in %s: %s", len(found), app.root, ", ".join(found) or "-")
    httpd = listen(host, a.port, app)
    logger.info("Open http://%s:%d   (Ctrl+C to quit)", "<this-pc-ip>" if a.lan else "localhost", a.port)
    app.bot = discordbot.Runner(manager_url(a.port), a.password)
    app.bot.apply()  # starts the bot if it's set up and switched on
    app.scheduler = scheduler.Scheduler(Host(app), disk=lambda: resources.disk_space(app.root))
    app.players.on_look = looks_for(app.player_history.record, app.scheduler.players_seen)
    app.scheduler.start()
    httpd.serve_forever()
