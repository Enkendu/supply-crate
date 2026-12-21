"""Settings presets: what is kept, what is never copied, and the requests that list, save and delete them."""

import json
import os
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from supply_crate import presets
from supply_crate.web.app import App

from .support import CheckCase, InProcessManager, Sandbox


def setting(file: str, section: str, key: str, *values: str) -> dict[str, Any]:
    """One setting as the page sends it."""
    return {"file": file, "section": section, "key": key, "values": list(values)}


GOOD = [
    setting("G", "ServerSettings", "DifficultyOffset", "1.0"),
    setting("G", "ServerSettings", "ServerAdminPassword", "secret"),
    setting("G", "ServerSettings", "RCONPort", "27020"),
    setting("G", "ServerSettings", "ActiveMods", "123,456"),
    setting("G", "SessionSettings", "MaxPlayers", "10"),
    setting("G", "ServerSettings", "SomeOtherPasswordThing", "x"),
    setting("M", "/script/shootergame.shootergamemode", "ConfigOverrideItemCraftingCosts", "(a)", "(b)"),
    setting("M", "/script/shootergame.shootergamemode", "PerLevelStatsMultiplier_Player[0]", "1.5"),
]


class PresetFileTest(CheckCase):
    """presets.py on its own: checks, exclusions and the presets file."""

    def setUp(self) -> None:
        """An empty settings folder for presets.json."""
        self.addCleanup(Sandbox().restore)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.environ["ARK_MANAGER_CONFIG"] = tmp.name
        self.folder = Path(tmp.name)

    def test_never_copied(self) -> None:
        """Passwords, ports, the session settings, mods and RCON are never in a preset."""
        for section, key in [
            ("ServerSettings", "ServerPassword"),
            ("ServerSettings", "serveradminpassword"),
            ("ServerSettings", "AnythingPassword"),
            ("ServerSettings", "Port"),
            ("ServerSettings", "RCONEnabled"),
            ("ServerSettings", "ActiveMods"),
            ("SessionSettings", "SessionName"),
            ("sessionsettings", "MaxPlayers"),
        ]:
            self.check(f"{section}/{key} excluded", presets.is_excluded(section, key))
        self.check("DifficultyOffset kept", not presets.is_excluded("ServerSettings", "DifficultyOffset"))

    def test_save_load_delete(self) -> None:
        """A saved preset keeps only the settings it may; the same name replaces it; delete removes it."""
        p = presets.save_preset({"name": "  My   PvE ", "source": "Test server", "settings": GOOD})
        self.check("name tidied", p["name"] == "My PvE", p["name"])
        keys = [s["key"] for s in p["settings"]]
        self.check(
            "only shareable settings",
            keys == ["DifficultyOffset", "ConfigOverrideItemCraftingCosts", "PerLevelStatsMultiplier_Player[0]"],
            keys,
        )
        self.check("list values kept", p["settings"][1]["values"] == ["(a)", "(b)"], p["settings"])
        saved = json.loads((self.folder / "presets.json").read_text())
        self.check("no password in the file", "secret" not in json.dumps(saved), saved)
        presets.save_preset({"name": "my pve", "settings": [GOOD[0]]})
        presets.save_preset({"name": "Another", "settings": [GOOD[0]]})
        names = [x["name"] for x in presets.load_presets()]
        self.check("same name (any case) replaced; sorted by name", names == ["Another", "my pve"], names)
        self.check(
            "delete", presets.delete_preset("MY PVE") and [x["name"] for x in presets.load_presets()] == ["Another"]
        )
        self.check("delete a missing one", not presets.delete_preset("nope"))

    def test_refused(self) -> None:
        """Presets that aren't valid are refused with a reason."""
        bad: list[tuple[str, Any]] = [
            ("no name", {"name": " ", "settings": [GOOD[0]]}),
            ("long name", {"name": "x" * 61, "settings": [GOOD[0]]}),
            ("only excluded settings", {"name": "a", "settings": [GOOD[1], GOOD[2]]}),
            ("unknown file", {"name": "a", "settings": [setting("env", "x", "SESSION_NAME", "a")]}),
            ("line break in a value", {"name": "a", "settings": [setting("G", "ServerSettings", "A", "1\n[Hack]")]}),
            ("= in a key", {"name": "a", "settings": [setting("G", "ServerSettings", "A=B", "1")]}),
            ("key that starts a section", {"name": "a", "settings": [setting("G", "ServerSettings", "[Hack]", "1")]}),
            ("bracket in a section", {"name": "a", "settings": [setting("G", "Server]Settings", "A", "1")]}),
            ("values not a list", {"name": "a", "settings": [{**GOOD[0], "values": "1.0"}]}),
            ("not an object", ["a"]),
        ]
        for what, data in bad:
            with self.subTest(what), self.assertRaises(ValueError):
                presets.save_preset(data)
        self.check("nothing saved", presets.load_presets() == [])

    def test_broken_file(self) -> None:
        """A broken presets file reads as no presets; a broken entry is left out."""
        (self.folder / "presets.json").write_text("{not json")
        self.check("not JSON: none", presets.load_presets() == [])
        (self.folder / "presets.json").write_text(
            json.dumps({"presets": [{"name": "ok", "settings": [GOOD[0]]}, {"name": 5}]})
        )
        self.check("bad entry left out", [p["name"] for p in presets.load_presets()] == ["ok"])

    def test_switch_record(self) -> None:
        """A switch keeps the preset's name and what it replaced (without excluded keys); clearing forgets it."""
        rec = presets.set_active(
            "alpha", {"preset": " Breeding  weekend ", "previous": [GOOD[0], GOOD[1], setting("G", "S", "New")]}
        )
        self.check("name tidied", rec["preset"] == "Breeding weekend", rec)
        keys = [s["key"] for s in rec["previous"]]
        self.check("password dropped, unset key kept", keys == ["DifficultyOffset", "New"], keys)
        presets.set_active("beta", {"preset": "Other", "previous": []})
        self.check("both kept", sorted(presets.load_active()) == ["alpha", "beta"], presets.load_active())
        self.check("cleared", presets.clear_active("alpha") and list(presets.load_active()) == ["beta"])
        self.check("clear a missing one", not presets.clear_active("alpha"))
        for what, data in [
            ("no name", {"preset": "", "previous": []}),
            ("previous not a list", {"preset": "a", "previous": "x"}),
            ("bad setting", {"preset": "a", "previous": [setting("env", "x", "A", "1")]}),
            ("not an object", ["a"]),
        ]:
            with self.subTest(what), self.assertRaises(ValueError):
                presets.set_active("gamma", data)
        (self.folder / "presets-active.json").write_text(
            json.dumps({"servers": {"ok": {"preset": "a", "previous": []}, "bad": {"preset": 5}}})
        )
        self.check("bad entry left out", list(presets.load_active()) == ["ok"], presets.load_active())
        (self.folder / "presets-active.json").write_text("[]")
        self.check("not an object: none", presets.load_active() == {})


class PresetRequestTest(CheckCase):
    """The requests: GET, PUT and POST delete on /api/presets."""

    def call(self, url: str, body: object = None, method: str = "") -> tuple[int, Any]:
        """GET (or POST body as JSON, or METHOD) and return (status, JSON answer)."""
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(url, data=data, method=method or ("GET" if body is None else "POST"))
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def test_requests(self) -> None:
        """List, save (refusing bad ones), delete."""
        self.addCleanup(Sandbox().restore)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.environ["ARK_MANAGER_CONFIG"] = tmp.name
        manager = InProcessManager(app=App(tmp.name))
        self.addCleanup(manager.close)
        url = f"{manager.url}/api/presets"
        status, j = self.call(url)
        self.check("empty list, with the exclusion rule", status == 200 and j["presets"] == [], j)
        self.check("rule names the passwords", "ServerAdminPassword" in j["excluded"]["keys"], j)
        status, j = self.call(url, method="PUT", body={"name": "PvE", "source": "Alpha", "settings": GOOD})
        self.check("saved", status == 200 and j["preset"]["name"] == "PvE" and len(j["presets"]) == 1, j)
        self.check("without the password", "secret" not in json.dumps(j), j)
        status, j = self.call(url, method="PUT", body={"name": "", "settings": GOOD})
        self.check("no name: 400", status == 400 and "name" in j["error"], j)
        status, j = self.call(url + "/delete", {"name": "nope"})
        self.check("delete a missing one: 404", status == 404, j)
        status, j = self.call(url + "/delete", {"name": "pve"})
        self.check("deleted", status == 200 and j["presets"] == [], j)

    def test_switch_requests(self) -> None:
        """Remember a server's switch, refuse a bad one or an unknown server, and forget it."""
        self.addCleanup(Sandbox().restore)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.environ["ARK_MANAGER_CONFIG"] = tmp.name
        root = Path(tmp.name) / "servers"
        (root / "alpha" / "config").mkdir(parents=True)
        (root / "alpha" / "compose.yaml").write_text("services: {}\n")
        manager = InProcessManager(app=App(str(root)))
        self.addCleanup(manager.close)
        url = f"{manager.url}/api/servers/alpha/active-preset"
        status, j = self.call(url, method="PUT", body={"preset": "Weekend", "previous": [GOOD[0]]})
        self.check("remembered", status == 200 and j["active"]["alpha"]["preset"] == "Weekend", j)
        status, j = self.call(f"{manager.url}/api/presets")
        self.check("listed with the presets", j["active"]["alpha"]["previous"] == [GOOD[0]], j)
        status, j = self.call(url, method="PUT", body={"preset": "", "previous": []})
        self.check("no name: 400", status == 400, j)
        status, j = self.call(f"{manager.url}/api/servers/nope/active-preset", method="PUT", body={})
        self.check("unknown server: 404", status == 404, j)
        status, j = self.call(url + "/clear", {})
        self.check("forgotten", status == 200 and j["active"] == {}, j)
