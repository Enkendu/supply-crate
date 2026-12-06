"""The settings object: every environment variable is read in settings.py, with the same defaults as before."""

import re
from pathlib import Path
from typing import ClassVar

from supply_crate import REPO_DIR
from supply_crate.settings import DEFAULT_PORT, default_servers_root, load_settings, manager_url

from .support import CheckCase


class SettingsTest(CheckCase):
    def test_defaults(self) -> None:
        s = load_settings({})
        self.check("servers next to the repo", s.servers_root == default_servers_root())
        self.check(
            "servers root is Servers/ or the parent",
            s.servers_root in (REPO_DIR.parent / "Servers", REPO_DIR.parent),
            s.servers_root,
        )
        self.check("config folder", s.config_dir == Path.home() / ".config" / "ark-server-manager", s.config_dir)
        self.check("no password", s.password is None)
        self.check("real Steam", s.steam_api == "https://api.steampowered.com")
        self.check("real Discord", s.discord_api == "https://discord.com/api/v10" and s.discord_gateway == "")
        self.check(
            "timings",
            (s.discord_poll, s.schedule_tick, s.countdown_minute) == (15, 30, 60),
            (s.discord_poll, s.schedule_tick, s.countdown_minute),
        )
        self.check(
            "/proc", (s.proc, s.proc_net, s.meminfo) == (Path("/proc"), Path("/proc/net"), Path("/proc/meminfo"))
        )
        self.check("manager address", manager_url() == f"http://127.0.0.1:{DEFAULT_PORT}" and DEFAULT_PORT == 8080)

    def test_environment(self) -> None:
        s = load_settings(
            {
                "ARK_SERVERS_ROOT": "/srv/ark",
                "ARK_MANAGER_CONFIG": "/tmp/cfg",
                "ARK_MANAGER_PASSWORD": "pw",
                "ARK_STEAM_API": "http://127.0.0.1:1",
                "ARK_DISCORD_API": "http://127.0.0.1:2",
                "ARK_DISCORD_GATEWAY": "ws://127.0.0.1:3",
                "ARK_DISCORD_POLL": "0.3",
                "ARK_SCHEDULE_TICK": "1",
                "ARK_COUNTDOWN_MINUTE": "0.5",
                "ARK_PROC": "/tmp/proc",
            }
        )
        self.check("servers root", s.servers_root == Path("/srv/ark"))
        self.check("config folder", s.config_dir == Path("/tmp/cfg"))
        self.check("password", s.password == "pw")
        self.check("empty password = none", load_settings({"ARK_MANAGER_PASSWORD": ""}).password is None)
        self.check(
            "fake Steam and Discord",
            (s.steam_api, s.discord_api, s.discord_gateway)
            == ("http://127.0.0.1:1", "http://127.0.0.1:2", "ws://127.0.0.1:3"),
        )
        self.check("timings", (s.discord_poll, s.schedule_tick, s.countdown_minute) == (0.3, 1, 0.5))
        self.check("fake /proc", s.proc_net == Path("/tmp/proc/net") and s.meminfo == Path("/tmp/proc/meminfo"))
        empty = load_settings({"ARK_SERVERS_ROOT": "", "ARK_MANAGER_CONFIG": "", "ARK_PROC": ""})
        self.check(
            "empty values mean the default",
            (empty.servers_root, empty.config_dir, empty.proc)
            == (default_servers_root(), Path.home() / ".config" / "ark-server-manager", Path("/proc")),
        )
        self.check("manager on another port", manager_url(8091) == "http://127.0.0.1:8091")

    def test_a_timing_that_is_not_a_number_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            load_settings({"ARK_SCHEDULE_TICK": "soon"})


class OnePlaceTest(CheckCase):
    """Only settings.py reads Supply Crate's environment variables (ROADMAP step D24)."""

    # Other uses of the environment: passing PYTHONPATH to jobs, and the whole environment to a terminal window.
    ALLOWED: ClassVar[set[str]] = {"settings.py", "__init__.py", "web/handlers/logs.py"}

    def test_no_other_module_reads_the_environment(self) -> None:
        found = [
            f"{path.relative_to(REPO_DIR)}:{n}"
            for path in sorted((REPO_DIR / "supply_crate").rglob("*.py"))
            if str(path.relative_to(REPO_DIR / "supply_crate")) not in self.ALLOWED
            for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if re.search(r"\bos\.environ\b|\bgetenv\(", line)
        ]
        self.check("environment read outside settings.py", not found, "\n".join(found))
