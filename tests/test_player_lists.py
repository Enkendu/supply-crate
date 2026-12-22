"""The join list and the admin list: reading, refusing bad IDs, saving with a backup the Backups page can restore."""

import json
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from supply_crate import backups
from supply_crate.web import player_lists
from supply_crate.web.app import App

from .support import CheckCase, InProcessManager

STEAM = "76561198000000001"
EPIC = "0002a1b2c3d4e5f60718293a4b5c6d7e"


class PlayerListsTest(CheckCase):
    """GET /api/servers/{id}/player-lists and PUT .../player-lists/{whitelist|admins} on a made-up server."""

    def setUp(self) -> None:
        """A server folder whose game isn't installed yet, and the manager serving it."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.srv = Path(tmp.name, "alpha")
        (self.srv / "config").mkdir(parents=True)
        (self.srv / "compose.yaml").write_text("services: {}\n")
        manager = InProcessManager(app=App(tmp.name))
        self.addCleanup(manager.close)
        self.url = f"{manager.url}/api/servers/alpha/player-lists"

    def call(self, url: str, body: object = None) -> tuple[int, Any]:
        """GET, or PUT BODY as JSON; (status, JSON answer)."""
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(url, data=data, method="GET" if body is None else "PUT")
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def test_lists(self) -> None:
        """Empty before the first start; refused until the game is there; saved with a backup; bad IDs refused."""
        status, j = self.call(self.url)
        self.check("empty", status == 200 and j["whitelist"]["ids"] == [] and not j["admins"]["exists"], j)
        status, j = self.call(self.url + "/admins", {"ids": [STEAM]})
        self.check("not installed yet: 409", status == 409 and "start the server once" in j["error"], j)

        admins = self.srv / player_lists.list_path("admins")
        admins.parent.mkdir(parents=True)
        admins.write_text(f"{EPIC}\r\n\r\nnot an id\n")
        (self.srv / player_lists.list_path("whitelist")).parent.mkdir(parents=True)
        self.check("read: IDs only", self.call(self.url)[1]["admins"]["ids"] == [EPIC])

        status, j = self.call(self.url + "/admins", {"ids": [STEAM, f" {EPIC} ", STEAM]})
        self.check("saved once each", status == 200 and j["admins"]["ids"] == [STEAM, EPIC], j)
        self.check("file", admins.read_text() == f"{STEAM}\n{EPIC}\n", admins.read_text())
        old = self.srv / j["backup"] / "AllowedCheaterSteamIDs.txt"
        self.check("old file backed up", old.read_text().startswith(EPIC), j)
        items = [i for i in backups.list_items(self.srv) if i["kind"] == "settings"]
        self.check("restorable on the Backups page", items and "AllowedCheaterSteamIDs.txt" in items[0]["note"], items)
        log = (self.srv / "manager-admin.log").read_text()
        self.check("logged", "admins list saved: 2 player(s)" in log, log)

        status, j = self.call(self.url + "/whitelist", {"ids": [STEAM]})
        self.check("join list saved", status == 200 and j["whitelist"]["ids"] == [STEAM] and j["admins"]["ids"], j)
        for bad in ({"ids": ["76561198; DoExit"]}, {"ids": "x"}, {"ids": [str(10_000 + n) for n in range(501)]}):
            status, j = self.call(self.url + "/whitelist", bad)
            self.check(f"refused {str(bad)[:30]}", status == 400, j)
        status, j = self.call(self.url + "/bans", {"ids": []})
        self.check("unknown list: 404", status == 404, j)

    def test_bans(self) -> None:
        """The game's ban list is read (its "<ID>," lines), never written by the manager."""
        status, j = self.call(self.url)
        self.check(
            "no ban file yet",
            status == 200 and j["bans"] == {"ids": [], "path": player_lists.BAN_LIST, "exists": False},
            j,
        )
        bans = self.srv / player_lists.BAN_LIST
        bans.parent.mkdir(parents=True, exist_ok=True)
        bans.write_text(f"{STEAM},\r\n{EPIC},\r\n\r\n{STEAM},\r\nnot an id,\r\n")
        status, j = self.call(self.url)
        self.check("each banned ID once, in file order", j["bans"]["ids"] == [STEAM, EPIC] and j["bans"]["exists"], j)
        status, j = self.call(self.url + "/whitelist", {"ids": []})
        self.check("a list save answers the bans too", status == 200 and j["bans"]["ids"] == [STEAM, EPIC], j)
