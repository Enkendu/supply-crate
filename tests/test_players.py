#!/usr/bin/env python3
"""End-to-end test of the Players & console endpoints against tests/fake_rcon.py.

    python3 tests/test_players.py

Makes a throwaway server folder, starts the fake RCON server and ark-manager.py on spare
ports, then checks the player list, broadcast, console, kick, ban and the safety checks.
No docker needed (the manager just tries RCON when docker isn't there).
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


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


def main():
    tmp = tempfile.mkdtemp(prefix="ark-test-")
    srv = os.path.join(tmp, "Test-Server")
    os.makedirs(os.path.join(srv, "config"))
    rport, mport = free_port(), free_port()
    Path(os.path.join(srv, "compose.yaml")).write_text(
        f'services:\n  ark:\n    container_name: ark-test-nonexistent\n    environment:\n      RCON_PORT: "{rport}"\n'
    )
    Path(os.path.join(srv, "server.env")).write_text("SESSION_NAME=Test Server\nADMIN_PASSWORD=secret\n")
    procs = []
    fails = 0

    def check(name, ok, extra=""):
        nonlocal fails
        print(("PASS " if ok else "FAIL ") + name + (f"  {extra}" if extra and not ok else ""))
        fails += not ok

    try:
        base = f"http://127.0.0.1:{mport}/"
        procs.append(
            subprocess.Popen(
                [sys.executable, os.path.join(REPO, "ark-manager.py"), "--root", tmp, "--port", str(mport)],
                stderr=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
            )
        )
        for _ in range(100):  # wait up to 20 s for the manager to answer (slow machines, CI)
            try:
                urllib.request.urlopen(base, timeout=2).close()
                break
            except OSError:
                time.sleep(0.2)
        # 1. RCON not up yet -> offline with a readable message
        code, j = call(base, "api/servers/Test-Server/players")
        check("offline when RCON is down", code == 200 and j["online"] is False and "not reachable" in j["message"], j)

        procs.append(
            subprocess.Popen(
                [sys.executable, os.path.join(REPO, "tests", "fake_rcon.py"), str(rport), "secret"],
                cwd=tmp,
                stdout=subprocess.DEVNULL,
            )
        )
        time.sleep(6)  # let the 5 s players cache expire
        code, j = call(base, "api/servers/Test-Server/players")
        names = [p["name"] for p in j.get("players", [])]
        check("lists 3 players", code == 200 and j["online"] and len(names) == 3, j)
        check("name containing a comma parsed", "Dodo, the Brave" in names, names)
        check("Epic ID parsed", any(p["id"] == "0002a1b2c3d4e5f60718293a4b5c6d7e" for p in j["players"]), j)

        code, j = call(base, "api/servers/Test-Server/broadcast", {"message": "Restart in 10 minutes\nsecond line"})
        check("broadcast ok", code == 200 and j["command"] == "ServerChat Restart in 10 minutes second line", j)
        code, j = call(base, "api/servers/Test-Server/broadcast", {"message": "   "})
        check("empty broadcast refused", code == 400)

        code, j = call(base, "api/servers/Test-Server/rcon", {"command": "GetChat"})
        check("console GetChat returns chat", code == 200 and "Restart in 10 minutes" in j["reply"], j)
        for bad in ("DoExit", "  quit now", "exit"):
            code, j = call(base, "api/servers/Test-Server/rcon", {"command": bad})
            check(f"console blocks {bad.strip()!r}", code == 400 and "Stop or Restart" in j["error"], j)

        code, j = call(base, "api/servers/Test-Server/kick", {"id": "76561198000000001", "name": "Rex Rider"})
        check("kick ok", code == 200 and "Kicked" in j["reply"], j)
        code, j = call(base, "api/servers/Test-Server/ban", {"id": "76561198000000002", "name": "Dodo, the Brave"})
        check("ban ok", code == 200 and "Banned" in j["reply"], j)
        code, j = call(base, "api/servers/Test-Server/players")
        check("kicked/banned players gone (cache cleared)", code == 200 and len(j["players"]) == 1, j)
        code, j = call(base, "api/servers/Test-Server/kick", {"id": "76561198; DoExit"})
        check("kick refuses bad ID (no command injection)", code == 400, j)
        code, j = call(base, "api/servers/Test-Server/unban", {"id": "76561198000000002"})
        check("unban ok", code == 200 and "Unbanned" in j["reply"], j)
        code, j = call(base, "api/servers/Nope/players")
        check("unknown server 404", code == 404)

        sent = Path(os.path.join(tmp, "fake-rcon-commands.log")).read_text()
        check("no DoExit ever reached the server", "doexit" not in sent.lower(), sent)
        log = Path(os.path.join(srv, "manager-admin.log")).read_text()
        check(
            "admin log records kick and ban",
            "kick: 76561198000000001 (Rex Rider)" in log and "ban: 76561198000000002" in log,
            log,
        )

        # wrong password -> clear message
        Path(os.path.join(srv, "server.env")).write_text("ADMIN_PASSWORD=wrong\n")
        code, j = call(base, "api/servers/Test-Server/rcon", {"command": "ListPlayers"})
        check("wrong password explained", code == 502 and "password rejected" in j["error"], j)
    finally:
        for p in procs:
            p.kill()
    print("ALL PASSED" if not fails else f"{fails} FAILED")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
