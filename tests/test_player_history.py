"""Player history: joins, leaves, playtime and peaks from the player polling, kept within limits."""

import json
import tempfile
import urllib.request
from pathlib import Path

from supply_crate.scheduler.playerpoll import PlayerPoll
from supply_crate.web import player_history
from supply_crate.web.app import App
from supply_crate.web.player_history import PlayerHistory
from supply_crate.web.players import Player

from .support import CheckCase, InProcessManager, Sandbox

T0 = 1_800_000_000.0  # a made-up time, at the start of an hour
A: Player = {"n": 0, "name": "Ann", "id": "76561198000000001"}
B: Player = {"n": 1, "name": "Bo", "id": "76561198000000002"}


class PlayerHistoryTest(CheckCase):
    """PlayerHistory on a file in a temporary folder."""

    def setUp(self) -> None:
        """An empty history file."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name, "player-history.json")
        self.history = PlayerHistory(self.path)

    def test_joins_leaves_and_playtime(self) -> None:
        """Joins and leaves in order; playtime only between close looks; a stopped server means everyone left."""
        h = self.history
        h.record("s", [A], T0)
        h.record("s", [A, B], T0 + 60)
        h.record("s", [B], T0 + 120)
        h.record("s", [B], T0 + 120 + 1000)  # a long gap: Bo left at the last look and joined again
        h.record("s", None, T0 + 1180)
        view = h.server_view("s")
        events = [(e["t"] - T0, e["kind"], e["name"]) for e in reversed(view["events"])]
        want = [
            (0, "join", "Ann"),
            (60, "join", "Bo"),
            (60, "leave", "Ann"),
            (120, "leave", "Bo"),
            (1120, "join", "Bo"),
            (1120, "leave", "Bo"),
        ]
        self.check("joins and leaves", events == want, events)
        players = {p["name"]: (p["playtime"], p["last"] - T0, p["online"]) for p in view["players"]}
        self.check("playtime and last seen", players == {"Ann": (60, 60, False), "Bo": (60, 1120, False)}, players)
        self.check("newest first", [p["name"] for p in view["players"]] == ["Bo", "Ann"], view["players"])
        self.check("hourly peak", view["peaks"] == [[int(T0), 2]], view["peaks"])
        self.check("names", h.names("s") == {A["id"]: "Ann", B["id"]: "Bo"}, h.names("s"))
        self.check("kept on disk", PlayerHistory(self.path).server_view("s") == view)
        self.check("another server: empty", h.server_view("t") == {"players": [], "events": [], "peaks": []})

    def test_limits(self) -> None:
        """The newest players and events are kept, and peaks for a limited number of days."""
        sandbox = Sandbox()
        self.addCleanup(sandbox.restore)
        sandbox.setattr(player_history, "MAX_PLAYERS", 3)
        sandbox.setattr(player_history, "MAX_EVENTS", 4)
        h = self.history
        for i in range(5):
            p: Player = {"n": 0, "name": f"P{i}", "id": f"7656119800000001{i}"}
            h.record("s", [p], T0 + i * 60)
        view = h.server_view("s")
        self.check("newest players", [p["name"] for p in view["players"]] == ["P4", "P3", "P2"], view["players"])
        self.check("newest events", len(view["events"]) == 4 and view["events"][0]["name"] == "P4", view["events"])
        h.record("s", [], T0 + (player_history.PEAK_DAYS + 1) * 86400)
        self.check("old peaks dropped", len(h.server_view("s")["peaks"]) == 1, h.server_view("s")["peaks"])

    def test_unreadable_file(self) -> None:
        """A broken file starts an empty history, and a write failure doesn't stop the player list."""
        self.path.write_text("{not json")
        self.check("empty", PlayerHistory(self.path).server_view("s")["players"] == [])
        self.path.unlink()
        self.path.mkdir()  # a folder where the file should be: writing fails
        with self.assertLogs("supply_crate.web.player_history", "WARNING"):
            PlayerHistory(self.path).record("s", [A], T0)


class PlayerPollTest(CheckCase):
    """The scheduler looks at running servers once a minute, and once more after a server stops."""

    def test_poll(self) -> None:
        """Calls host.players at most once a minute while running, once after a stop, never while stopped."""
        asked: list[str] = []

        class Host:
            def players(self, sid: str) -> tuple[bool, int]:
                asked.append(sid)
                return True, 0

        poll = PlayerPoll(Host())  # type: ignore[arg-type]  # only players() is used
        poll.check("s", "exited", T0)
        poll.check("s", "running", T0)
        poll.check("s", "running", T0 + 30)
        poll.check("s", "running", T0 + 60)
        poll.check("s", "exited", T0 + 70)
        poll.check("s", "exited", T0 + 200)
        self.check("looks", len(asked) == 3, asked)


class PlayerHistoryRequestTest(CheckCase):
    """GET /api/servers/{id}/player-history and the names in GET .../player-lists."""

    def test_requests(self) -> None:
        """The history of the server, and the names of the players seen there."""
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp, "alpha")
            (d / "config").mkdir(parents=True)
            (d / "compose.yaml").write_text("services: {}\n")
            app = App(tmp)
            app.player_history = PlayerHistory(Path(tmp, "history.json"))
            app.player_history.record("alpha", [A], T0)
            manager = InProcessManager(app=app)
            try:
                with urllib.request.urlopen(f"{manager.url}/api/servers/alpha/player-history", timeout=10) as r:
                    j = json.loads(r.read())
                self.check("history", [p["name"] for p in j["players"]] == ["Ann"] and j["players"][0]["online"], j)
                with urllib.request.urlopen(f"{manager.url}/api/servers/alpha/player-lists", timeout=10) as r:
                    names = json.loads(r.read())["names"]
                self.check("names", names == {A["id"]: "Ann"}, names)
            finally:
                manager.close()
