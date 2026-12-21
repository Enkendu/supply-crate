"""Disk and memory: reading sizes and /proc/meminfo, docker stats, GET /api/resources and the low-disk warning."""

import json
import os
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

from supply_crate import resources, schedules
from supply_crate.resources import GB
from supply_crate.web.app import App

from .support import CheckCase, InProcessManager, Sandbox, write_program

DOCKER = """#!/bin/bash
[ "$1" = stats ] || exit 0
printf 'ark-alpha\\t9.5GiB / 62.71GiB\\nother\\t55.94MiB / 62.71GiB\\nark-beta\\t-- / --\\n'
"""


class SizesTest(CheckCase):
    """The small readers: sizes as Docker shows them, /proc/meminfo, the warning level."""

    def test_parse_size(self) -> None:
        """Binary and decimal units; anything else is None."""
        for text, want in (
            ("9.5GiB", int(9.5 * GB)),
            (" 512MiB ", 512 * 1024**2),
            ("2GB", 2 * 1000**3),
            ("0B", 0),
            ("--", None),
            ("5 parsecs", None),
            ("1.2.3GiB", None),
        ):
            self.check(f"{text!r}", resources.parse_size(text) == want, resources.parse_size(text))

    def test_memory_info(self) -> None:
        """MemAvailable and MemTotal in bytes; None without MemAvailable or without the file."""
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp, "meminfo")
            f.write_text("MemTotal:       65000000 kB\nMemFree: 1 kB\nMemAvailable:   20000000 kB\n")
            self.check("read", resources.memory_info(f) == {"free": 20000000 * 1024, "total": 65000000 * 1024})
            f.write_text("MemTotal: 5 kB\n")
            self.check("no MemAvailable", resources.memory_info(f) is None)
            self.check("no file", resources.memory_info(Path(tmp, "none")) is None)

    def test_disk_threshold(self) -> None:
        """Only the listed choices; saved in the alert settings."""
        self.check("a choice", resources.disk_threshold("50") == 50)
        for bad in ("7", "x", None, 1000):
            with self.subTest(bad), self.assertRaises(ValueError):
                resources.disk_threshold(bad)
        a = schedules.normalize_alerts({"diskGb": 10, "lowDisk": 1})
        self.check("alert settings", a["diskGb"] == 10 and a["lowDisk"] is True, a)
        self.check("off by default", schedules.ALERT_DEFAULTS["lowDisk"] is False)


class ResourcesRequestTest(CheckCase):
    """GET /api/resources and the lowDisk part of GET /api/servers, with a fake docker and a fake drive."""

    def setUp(self) -> None:
        """A running server Alpha (container ark-alpha), a stopped Beta, and the manager."""
        sandbox = Sandbox()
        self.addCleanup(sandbox.restore)
        self.sandbox = sandbox
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        bin_ = os.path.join(tmp.name, ".bin")
        write_program(bin_, "docker", DOCKER)
        os.environ["PATH"] = bin_ + ":" + os.environ["PATH"]
        for sid in ("alpha", "beta"):
            d = Path(tmp.name, "root", sid)
            (d / "config").mkdir(parents=True)
            (d / "compose.yaml").write_text(f"services:\n  ark:\n    container_name: ark-{sid}\n")
            (d / "server.env").write_text(f"SESSION_NAME=Server {sid}\n")
        manager = InProcessManager(app=App(Path(tmp.name, "root")))
        self.addCleanup(manager.close)
        self.url = manager.url
        schedules.config_path().unlink(missing_ok=True)

    def get(self, path: str) -> Any:
        """GET PATH; its JSON answer."""
        with urllib.request.urlopen(self.url + path, timeout=30) as r:
            return json.loads(r.read())

    def test_resources(self) -> None:
        """The drive, the PC's memory and each running server's memory (only servers Docker lists with a size)."""
        j = self.get("/api/resources")
        self.check("docker answered", j["docker"] is True, j)
        self.check(
            "running servers only",
            j["servers"] == [{"id": "alpha", "name": "Server alpha", "memory": int(9.5 * GB)}],
            j,
        )
        self.check("drive", j["disk"]["total"] >= j["disk"]["free"] > 0, j)
        self.check("warning level", j["diskGb"] == resources.DISK_DEFAULT, j)

    def test_low_disk_in_the_server_list(self) -> None:
        """lowDisk is null with room to spare, and the space and level when under the level."""
        self.sandbox.setattr(resources, "disk_space", lambda _p: {"free": 25 * GB, "total": 100 * GB})
        self.check("enough room", self.get("/api/servers")["lowDisk"] is None)
        cfg = schedules.load()
        cfg["alerts"]["diskGb"] = 30
        schedules.config_path().parent.mkdir(parents=True, exist_ok=True)
        schedules.config_path().write_text(json.dumps(cfg))
        j = self.get("/api/servers")["lowDisk"]
        self.check("under 30 GB", j == {"free": 25 * GB, "total": 100 * GB, "level": 30 * GB}, j)
