"""End-to-end test of the Players & console endpoints against tests/fake_rcon.py.

Makes a throwaway server folder, starts the fake RCON server and the manager (in this process) on
spare ports, then checks the player list, broadcast, console, kick, ban and the safety checks.
No docker needed (the manager just tries RCON when docker isn't there).
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from .support import REPO, CheckCase, InProcessManager, free_port

tmp: str
base: str
manager: InProcessManager


def call(base, path, body=None):
    req = urllib.request.Request(
        base + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="GET" if body is None else "POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def make_server(name: str, password: str) -> tuple[str, int]:
    """A new server folder NAME whose RCON (on a spare port) takes PASSWORD; returns its folder and RCON port."""
    srv = os.path.join(tmp, name)
    os.makedirs(os.path.join(srv, "config"))
    rport = free_port()
    Path(os.path.join(srv, "compose.yaml")).write_text(
        f'services:\n  ark:\n    container_name: ark-test-nonexistent\n    environment:\n      RCON_PORT: "{rport}"\n'
    )
    Path(os.path.join(srv, "server.env")).write_text(f"SESSION_NAME={name}\nADMIN_PASSWORD={password}\n")
    return srv, rport


class PlayersTest(CheckCase):
    """RCON down; up (players, console, kick, ban); a wrong password. Each test has its own server folder."""

    @classmethod
    def setUpClass(cls):
        global tmp, base, manager
        tmp = tempfile.mkdtemp(prefix="ark-test-")
        manager = InProcessManager(tmp)
        base = manager.url + "/"

    @classmethod
    def tearDownClass(cls):
        manager.close()
        shutil.rmtree(tmp, ignore_errors=True)

    def start_rcon(self, srv: str, rport: int) -> None:
        """Start the fake RCON server (password "secret", commands logged in SRV) until the test ends."""
        p = subprocess.Popen(
            [sys.executable, os.path.join(REPO, "tests", "fake_rcon.py"), str(rport), "secret"],
            cwd=srv,
            stdout=subprocess.DEVNULL,
        )
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        for _ in range(100):  # until it listens (the manager would remember "offline" for 5 s)
            try:
                socket.create_connection(("127.0.0.1", rport), timeout=1).close()
                return
            except OSError:
                time.sleep(0.1)
        raise AssertionError("the fake RCON server didn't start")

    def test_1_offline_when_rcon_is_down(self):
        make_server("Down-Server", "secret")
        code, j = call(base, "api/servers/Down-Server/players")
        self.check(
            "offline when RCON is down", code == 200 and j["online"] is False and "not reachable" in j["message"], j
        )

    def test_2_players_and_console(self):
        srv, rport = make_server("Test-Server", "secret")
        self.start_rcon(srv, rport)
        code, j = call(base, "api/servers/Test-Server/players")
        names = [p["name"] for p in j.get("players", [])]
        self.check("lists 3 players", code == 200 and j["online"] and len(names) == 3, j)
        self.check("name containing a comma parsed", "Dodo, the Brave" in names, names)
        self.check("Epic ID parsed", any(p["id"] == "0002a1b2c3d4e5f60718293a4b5c6d7e" for p in j["players"]), j)

        code, j = call(base, "api/servers/Test-Server/broadcast", {"message": "Restart in 10 minutes\nsecond line"})
        self.check("broadcast ok", code == 200 and j["command"] == "ServerChat Restart in 10 minutes second line", j)
        code, j = call(base, "api/servers/Test-Server/broadcast", {"message": "   "})
        self.check("empty broadcast refused", code == 400)

        code, j = call(base, "api/servers/Test-Server/rcon", {"command": "GetChat"})
        self.check("console GetChat returns chat", code == 200 and "Restart in 10 minutes" in j["reply"], j)
        for bad in ("DoExit", "  quit now", "exit"):
            code, j = call(base, "api/servers/Test-Server/rcon", {"command": bad})
            self.check(f"console blocks {bad.strip()!r}", code == 400 and "Stop or Restart" in j["error"], j)
        code, j = call(base, "api/servers/Test-Server/rcon", {"command": "SaveWorld"})
        self.check("console blocks SaveWorld (only the Save job saves)", code == 400 and "Save button" in j["error"], j)

        code, j = call(base, "api/servers/Test-Server/kick", {"id": "76561198000000001", "name": "Rex Rider"})
        self.check("kick ok", code == 200 and "Kicked" in j["reply"], j)
        code, j = call(base, "api/servers/Test-Server/ban", {"id": "76561198000000002", "name": "Dodo, the Brave"})
        self.check("ban ok", code == 200 and "Banned" in j["reply"], j)
        code, j = call(base, "api/servers/Test-Server/players")
        self.check("kicked/banned players gone (cache cleared)", code == 200 and len(j["players"]) == 1, j)
        code, j = call(base, "api/servers/Test-Server/kick", {"id": "76561198; DoExit"})
        self.check("kick refuses bad ID (no command injection)", code == 400, j)
        code, j = call(base, "api/servers/Test-Server/unban", {"id": "76561198000000002"})
        self.check("unban ok", code == 200 and "Unbanned" in j["reply"], j)
        code, j = call(base, "api/servers/Nope/players")
        self.check("unknown server 404", code == 404)

        sent = Path(os.path.join(srv, "fake-rcon-commands.log")).read_text()
        self.check(
            "no DoExit or SaveWorld ever reached the server",
            "doexit" not in sent.lower() and "saveworld" not in sent.lower(),
            sent,
        )
        log = Path(os.path.join(srv, "manager-admin.log")).read_text()
        self.check(
            "admin log records kick and ban",
            "kick: 76561198000000001 (Rex Rider)" in log and "ban: 76561198000000002" in log,
            log,
        )

    def test_3_wrong_password(self):
        srv, rport = make_server("Wrong-Password", "wrong")
        self.start_rcon(srv, rport)
        code, j = call(base, "api/servers/Wrong-Password/rcon", {"command": "ListPlayers"})
        self.check("wrong password explained", code == 502 and "password rejected" in j["error"], j)

    def test_4_message_of_the_day(self):
        """The saved Message of the day is shown in game with SetMessageOfTheDay; none saved or RCON down refused."""
        srv, rport = make_server("Motd-Server", "secret")
        code, j = call(base, "api/servers/Motd-Server/motd", {})
        self.check("no message saved: 400", code == 400 and "Message of the day" in j["error"], j)
        Path(os.path.join(srv, "config", "GameUserSettings.ini")).write_text(
            "[ServerSettings]\nXPMultiplier=2\n\n[MessageOfTheDay]\nMessage=Welcome  to the\\nisland\nDuration=20\n"
        )
        code, j = call(base, "api/servers/Motd-Server/motd", {})
        self.check("RCON down: 502", code == 502, j)
        self.start_rcon(srv, rport)
        code, j = call(base, "api/servers/Motd-Server/motd", {})
        self.check("shown", code == 200 and j["motd"] == "Welcome to the\\nisland", j)
        sent = Path(os.path.join(srv, "fake-rcon-commands.log")).read_text()
        self.check("sent as SetMessageOfTheDay", "SetMessageOfTheDay Welcome to the\\nisland" in sent, sent)
        log = Path(os.path.join(srv, "manager-admin.log")).read_text()
        self.check("logged", "message of the day: Welcome" in log, log)
