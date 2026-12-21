"""The admin console's own buttons: what may be saved, the file, and the requests that list and save them."""

import json
import os
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from supply_crate.web import console_buttons
from supply_crate.web.app import App

from .support import CheckCase, InProcessManager, Sandbox


class ConsoleButtonsTest(CheckCase):
    """console_buttons.py on its own, and GET/PUT /api/console-buttons."""

    def setUp(self) -> None:
        """An empty settings folder for console-buttons.json."""
        self.addCleanup(Sandbox().restore)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.environ["ARK_MANAGER_CONFIG"] = tmp.name
        self.folder = Path(tmp.name)

    def test_save_and_load(self) -> None:
        """Buttons are tidied, kept in order, and a label defaults to the command."""
        saved = console_buttons.save_buttons(
            [{"label": "  Day  time ", "command": "SetTimeOfDay\n 10:00"}, {"command": "DestroyWildDinos"}]
        )
        self.check(
            "tidied",
            saved
            == [
                {"label": "Day time", "command": "SetTimeOfDay 10:00"},
                {"label": "DestroyWildDinos", "command": "DestroyWildDinos"},
            ],
            saved,
        )
        self.check("read back", console_buttons.load_buttons() == saved)
        self.check("private file", (self.folder / "console-buttons.json").stat().st_mode & 0o077 == 0)
        console_buttons.save_buttons([])
        self.check("emptied", console_buttons.load_buttons() == [])

    def test_refused(self) -> None:
        """Shutdown commands, SaveWorld, empty or overlong ones and too many buttons are refused."""
        bad: list[tuple[str, Any]] = [
            ("not a list", {"label": "a"}),
            ("not an object", ["DoExit"]),
            ("shutdown", [{"label": "Bye", "command": "doexit"}]),
            ("quit", [{"command": "Quit now"}]),
            ("save", [{"command": "SaveWorld"}]),
            ("empty", [{"label": "x", "command": "  "}]),
            ("long command", [{"command": "x" * 1001}]),
            ("long label", [{"label": "x" * 41, "command": "GetChat"}]),
            ("too many", [{"command": "GetChat"}] * 41),
        ]
        for what, data in bad:
            with self.subTest(what), self.assertRaises(ValueError):
                console_buttons.save_buttons(data)
        self.check("nothing saved", console_buttons.load_buttons() == [])

    def test_broken_file(self) -> None:
        """A broken file reads as no buttons; a broken or blocked entry is left out."""
        path = self.folder / "console-buttons.json"
        path.write_text("{not json")
        self.check("not JSON", console_buttons.load_buttons() == [])
        path.write_text(json.dumps({"buttons": [{"command": "GetChat"}, 5, {"command": "DoExit"}]}))
        self.check(
            "bad entries left out", console_buttons.load_buttons() == [{"label": "GetChat", "command": "GetChat"}]
        )

    def call(self, url: str, method: str = "GET", body: object = None) -> tuple[int, Any]:
        """Send a request and return (status, JSON answer)."""
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(url, data=data, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def test_requests(self) -> None:
        """List, save, refuse a shutdown command or a body that isn't an object."""
        manager = InProcessManager(app=App(str(self.folder)))
        self.addCleanup(manager.close)
        url = f"{manager.url}/api/console-buttons"
        self.check("empty", self.call(url) == (200, {"buttons": []}))
        status, j = self.call(url, "PUT", {"buttons": [{"label": "Chat", "command": "GetChat"}]})
        self.check("saved", status == 200 and j["buttons"] == [{"label": "Chat", "command": "GetChat"}], j)
        self.check("listed", self.call(url)[1] == j)
        status, j = self.call(url, "PUT", {"buttons": [{"command": "DoExit"}]})
        self.check("shutdown refused", status == 400 and "Stop or Restart" in j["error"], j)
        status, j = self.call(url, "PUT", ["x"])
        self.check("not an object: 400", status == 400, j)
