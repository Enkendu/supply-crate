"""Supply Crate - ARK server manager for Linux: tiny local web server for the settings editor.

This module starts it (main); the web server itself is in web/: base.py (HTTP and routing), handlers/ (the API,
one module per area), jobs.py, discovery.py, players.py, logstream.py and host.py.

Serves ark-settings-editor.html and lets it read/write each server's
config/GameUserSettings.ini, config/Game.ini and server.env directly, plus
start/stop the server with its start.sh / stop.sh, talk to it over RCON
(player list, broadcast, admin console, kick/ban), manage backups, show the launch line,
create new server folders, import worlds and remove servers (moved to Archive/, never deleted),
run the optional Discord bot (/status, /start, /stop; outgoing connection only, nothing exposed),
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
import os
import sys
from http.server import ThreadingHTTPServer
from pathlib import Path

from . import discordbot, export_pythonpath, schedules
from .web import context
from .web.discovery import default_root, servers
from .web.handlers import Handler
from .web.host import Host


def main() -> None:
    """Parse the command line, start the Discord bot and the scheduler, and serve until stopped."""
    ap = argparse.ArgumentParser(description="Supply Crate web UI")
    ap.add_argument(
        "--root",
        default=default_root(),
        help="Folder that contains the server folders (default: ../Servers if it exists, else ..)",
    )
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--lan", action="store_true", help="Listen on all network interfaces (requires --password)")
    ap.add_argument(
        "--password", default=os.environ.get("ARK_MANAGER_PASSWORD"), help="Require this password (any username)"
    )
    a = ap.parse_args()
    if a.lan and not a.password:
        sys.exit(
            "--lan needs --password (or ARK_MANAGER_PASSWORD) so others on your network can't change your servers."
        )
    Handler.root = str(Path(a.root).absolute())
    Handler.password = a.password
    export_pythonpath()  # jobs run the package's command-line tools as `python3 -m supply_crate.…`
    host = "0.0.0.0" if a.lan else "127.0.0.1"  # noqa: S104  # --lan asks for this and needs a password
    found = servers(Handler.root)
    print(f"Supply Crate: {len(found)} server(s) in {Handler.root}: {', '.join(found) or '-'}")
    print(f"Open http://{'<this-pc-ip>' if a.lan else 'localhost'}:{a.port}   (Ctrl+C to quit)")
    httpd = ThreadingHTTPServer((host, a.port), Handler)
    context.BOT = discordbot.Runner(
        f"http://127.0.0.1:{a.port}", a.password, log=lambda msg: print("discord: " + msg, flush=True)
    )
    context.BOT.apply()  # starts the bot if it's set up and switched on
    context.SCHED = schedules.Scheduler(Host(Handler.root), log=lambda msg: print("schedules: " + msg, flush=True))
    context.SCHED.start()
    httpd.serve_forever()
