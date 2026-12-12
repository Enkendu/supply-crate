"""Tests for the force stop (stop.sh --force) and the crash-loop signals in /api/servers.

Uses a fake `docker` on PATH that records every call; no real containers are touched.
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from .support import REPO, CheckCase, free_port

tmp: str
bin_: str
LOG: str
REAL_PY: str
srv: str
arks: str
logs: str
rcon_listener: socket.socket
rcon_used: list[int] = []  # one entry per connection to the server's RCON port


def listen_for_rcon() -> int:
    """Listen on a spare port standing in for the server's RCON port: count and close every connection."""
    global rcon_listener
    rcon_listener = socket.socket()
    rcon_listener.bind(("127.0.0.1", 0))
    rcon_listener.listen()

    def accept() -> None:
        while True:
            try:
                c, _ = rcon_listener.accept()
            except OSError:
                return
            rcon_used.append(1)
            c.close()

    threading.Thread(target=accept, daemon=True).start()
    port: int = rcon_listener.getsockname()[1]
    return port


def setUpModule():
    global tmp, bin_, LOG, REAL_PY, srv, arks, logs
    tmp = tempfile.mkdtemp()
    bin_ = os.path.join(tmp, "bin")
    os.makedirs(bin_)
    LOG = os.path.join(tmp, "docker.log")
    Path(os.path.join(bin_, "docker")).write_text(r"""#!/bin/bash
echo "$(date +%s.%N) $*" >> "$DOCKER_LOG"
case "$1" in
  ps)     [ -n "$UP" ] || exit 0
          if [ "$2" = -a ]; then printf "ark-test\t${STATE:-running}\tUp 3 minutes\n"; else echo ark-test; fi; exit 0;;
  exec)   case "$*" in *pgrep*) [ -n "$GAME" ]; exit $?;; esac; exit 0;;
  stop)   [ -n "$STOP_FAIL" ] && exit 1; exit 0;;
  *)      exit 0;;
esac
""")
    os.chmod(os.path.join(bin_, "docker"), 0o755)
    REAL_PY = sys.executable

    srv = os.path.join(tmp, "root", "Srv")
    arks = os.path.join(srv, "data/server/ShooterGame/Saved/SavedArks")
    logs = os.path.join(srv, "data/server/ShooterGame/Saved/Logs")
    os.makedirs(arks)
    os.makedirs(logs)
    os.makedirs(os.path.join(srv, "config"))
    Path(os.path.join(srv, "compose.yaml")).write_text(
        "services:\n  ark:\n    container_name: ark-test\n    environment:\n      SERVER_MAP: LostIsland\n"
        f'      RCON_PORT: "{listen_for_rcon()}"\n'
    )
    Path(os.path.join(srv, "server.env")).write_text("SESSION_NAME=Test\nADMIN_PASSWORD=x\n")
    Path(os.path.join(srv, "config/GameUserSettings.ini")).write_text("[ServerSettings]\n")
    Path(os.path.join(arks, "LostIsland.ark")).write_bytes(b"\x0b\x00" + b"w" * 100)
    for s in ("start.sh", "stop.sh"):
        shutil.copy(os.path.join(REPO, "templates/server", s), srv)


def tearDownModule():
    rcon_listener.close()
    shutil.rmtree(tmp, ignore_errors=True)


def run(*args, **env):
    open(LOG, "w").close()
    rcon_used.clear()
    e = dict(os.environ, PATH=bin_ + ":" + os.environ["PATH"], DOCKER_LOG=LOG, ARK_MANAGER_DIR=REPO)
    for k in ("UP", "GAME", "STATE", "STOP_FAIL"):
        e.pop(k, None)
    e.update(env)
    t = time.time()
    r = subprocess.run(
        ["bash", os.path.join(srv, "stop.sh"), *args], check=False, capture_output=True, text=True, env=e
    )
    calls = [line.split(" ", 1)[1] for line in Path(LOG).read_text().splitlines()]
    return r, calls, time.time() - t, len(rcon_used)


class ForceStopTest(CheckCase):
    """stop.sh --force: never saves, never uses RCON, kills only the game and stops the container."""

    def test_running_game(self):
        r, calls, _, rc = run("--force", UP="1", GAME="1")
        self.check(
            "force: exit 0 and says not saved",
            r.returncode == 0 and "forced, not saved" in r.stdout,
            r.stdout + r.stderr,
        )
        self.check("force: shows the last save time", "Last save:" in r.stdout)
        self.check("force: never touches RCON (no save attempt)", rc == 0, rc)
        want = ["update", "exec", "exec", "exec", "stop"]
        self.check(
            "force: restart policy off -> game check -> autorestart off -> kill game -> stop container",
            [c.split()[0] for c in calls if not c.startswith("ps")] == want,
            calls,
        )
        self.check(
            "force: restart policy set to no", any(c.startswith("update --restart no ark-test") for c in calls), calls
        )
        self.check(
            "force: kills only the game process", any("pkill -KILL -x ShooterGameServ" in c for c in calls), calls
        )
        self.check("force: removes .autorestart", any(".autorestart" in c for c in calls), calls)
        self.check("force: docker stop with a timeout", any(c.startswith("stop -t 60 ark-test") for c in calls), calls)

    def test_waits_for_a_save_in_progress(self):
        tmpf = os.path.join(arks, "LostIsland.tmp")
        Path(tmpf).write_text("x")
        os.utime(tmpf, (time.time() - 7,) * 2)
        r, _, took, _ = run("--force", UP="1", GAME="1")
        self.check(
            "force: waits for a save in progress before killing",
            "waiting for it to finish" in r.stdout and took >= 2,
            (r.stdout, took),
        )
        os.remove(tmpf)

    def test_game_not_running(self):
        r, calls, _, _ = run("--force", UP="1")
        self.check(
            "force: game not running -> no kill, container still stopped",
            not any("pkill" in c for c in calls)
            and any(c.startswith("stop ") for c in calls)
            and "isn't running right now" in r.stdout,
            calls,
        )

    def test_container_not_running(self):
        r, calls, _, _ = run("--force")
        self.check(
            "force: container not running -> just make sure it isn't restarted",
            r.returncode == 0
            and any(c.startswith("update --restart no") for c in calls)
            and not any(c.startswith("stop") for c in calls),
            calls,
        )

    def test_docker_stop_failure(self):
        r, _, _, _ = run("--force", UP="1", GAME="1", STOP_FAIL="1")
        self.check(
            "force: docker stop failure is reported", r.returncode == 1 and "docker stop failed" in r.stdout, r.stdout
        )

    def test_normal_stop_without_rcon(self):
        r, calls, _, _ = run("0", UP="1", GAME="1")
        self.check(
            "normal stop without RCON refuses and points to --force",
            r.returncode == 1 and "--force" in r.stdout and not any("pkill" in c for c in calls),
            r.stdout,
        )


port: int
env: dict[str, str]
FAILED_LOAD = "LostIsland_FailedAndRestored.bak"  # the game leaves this when the world failed to load


def servers(**extra):
    e = dict(env, **extra)
    p = subprocess.Popen(
        [REAL_PY, os.path.join(REPO, "ark-manager.py"), "--root", os.path.join(tmp, "root"), "--port", str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=e,
    )
    try:
        for _ in range(50):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/servers", timeout=5) as r:
                    return json.loads(r.read())["servers"][0]
            except OSError:
                time.sleep(0.1)
    finally:
        p.terminate()
        p.wait()


class CrashLoopSignalsTest(CheckCase):
    """The crash-loop signals in /api/servers, on one server folder that each test starts healthy."""

    @classmethod
    def setUpClass(cls):
        global port, env
        port = free_port()
        env = dict(os.environ, PATH=bin_ + ":" + os.environ["PATH"], DOCKER_LOG=LOG, UP="1")
        env.pop("GAME", None)

    def setUp(self):
        """A healthy server: no recent game logs and no world that failed to load."""
        for f in os.listdir(logs):
            os.remove(os.path.join(logs, f))
        Path(arks, FAILED_LOAD).unlink(missing_ok=True)

    def test_1_healthy(self):
        s = servers()
        self.check(
            "healthy server: no crash loop", s["crash"]["loop"] is False and s["crash"]["lastSave"], s.get("crash")
        )

    def test_2_three_starts_in_20_minutes(self):
        for i in range(3):
            f = os.path.join(logs, f"ShooterGame-backup-2026.12.01-21.{10 + i}.00.log")
            Path(f).write_text("x")
        old = os.path.join(logs, "ShooterGame-backup-2026.11.01-21.00.00.log")
        Path(old).write_text("x")
        os.utime(old, (time.time() - 7200,) * 2)
        s = servers()
        self.check(
            "3 game starts in 20 min -> possible crash loop", s["crash"]["loop"] and s["crash"]["runs"] == 3, s["crash"]
        )

    def test_3_world_failed_to_load(self):
        Path(arks, FAILED_LOAD).write_text("x")
        s = servers()
        self.check(
            "fresh FailedAndRestored.bak -> crash loop", s["crash"]["loop"] and s["crash"]["failedLoad"], s["crash"]
        )

    def test_4_docker_restarting(self):
        s = servers(STATE="restarting")
        self.check("docker 'restarting' -> crash loop", s["state"] == "restarting" and s["crash"]["loop"], s)

    def test_5_stopped_server_never_flagged(self):
        Path(arks, FAILED_LOAD).write_text("x")
        s = servers(UP="")
        self.check("stopped server never flagged", s["crash"]["loop"] is False, s["crash"])
