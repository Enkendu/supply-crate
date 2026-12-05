#!/usr/bin/env python3
"""Tests for the force stop (stop.sh --force) and the crash-loop signals in /api/servers.

    python3 tests/test_forcestop.py

Uses a fake `docker` on PATH that records every call; no real containers are touched.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = 0


def check(name, ok, extra=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + (f"  [{extra}]" if extra and not ok else ""))
    fails += 0 if ok else 1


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
Path(os.path.join(bin_, "python3")).write_text(
    '#!/bin/bash\necho "$*" >> "$DOCKER_LOG.rcon"; exit 1\n'
)  # any RCON use = a failure
os.chmod(os.path.join(bin_, "python3"), 0o755)
REAL_PY = sys.executable

srv = os.path.join(tmp, "root", "Srv")
arks = os.path.join(srv, "data/server/ShooterGame/Saved/SavedArks")
logs = os.path.join(srv, "data/server/ShooterGame/Saved/Logs")
os.makedirs(arks)
os.makedirs(logs)
os.makedirs(os.path.join(srv, "config"))
Path(os.path.join(srv, "compose.yaml")).write_text(
    "services:\n  ark:\n    container_name: ark-test\n    environment:\n      SERVER_MAP: LostIsland\n"
)
Path(os.path.join(srv, "server.env")).write_text("SESSION_NAME=Test\nADMIN_PASSWORD=x\n")
Path(os.path.join(srv, "config/GameUserSettings.ini")).write_text("[ServerSettings]\n")
Path(os.path.join(arks, "LostIsland.ark")).write_bytes(b"\x0b\x00" + b"w" * 100)
for s in ("start.sh", "stop.sh"):
    shutil.copy(os.path.join(REPO, "templates/server", s), srv)


def run(*args, **env):
    open(LOG, "w").close()
    open(LOG + ".rcon", "w").close()
    e = dict(os.environ, PATH=bin_ + ":" + os.environ["PATH"], DOCKER_LOG=LOG, ARK_MANAGER_DIR=REPO)
    for k in ("UP", "GAME", "STATE", "STOP_FAIL"):
        e.pop(k, None)
    e.update(env)
    t = time.time()
    r = subprocess.run(["bash", os.path.join(srv, "stop.sh"), *args], capture_output=True, text=True, env=e)
    calls = [line.split(" ", 1)[1] for line in Path(LOG).read_text().splitlines()]
    return r, calls, time.time() - t, Path(LOG + ".rcon").read_text()


r, calls, _, rc = run("--force", UP="1", GAME="1")
order = [c.split()[0] + ("-" + c.split()[-1] if c.startswith("exec") else "") for c in calls if not c.startswith("ps")]
check("force: exit 0 and says not saved", r.returncode == 0 and "forced, not saved" in r.stdout, r.stdout + r.stderr)
check("force: shows the last save time", "Last save:" in r.stdout)
check("force: never touches RCON (no save attempt)", rc == "", rc)
want = ["update", "exec", "exec", "exec", "stop"]
check(
    "force: restart policy off -> game check -> autorestart off -> kill game -> stop container",
    [c.split()[0] for c in calls if not c.startswith("ps")] == want,
    calls,
)
check("force: restart policy set to no", any(c.startswith("update --restart no ark-test") for c in calls), calls)
check("force: kills only the game process", any("pkill -KILL -x ShooterGameServ" in c for c in calls), calls)
check("force: removes .autorestart", any(".autorestart" in c for c in calls), calls)
check("force: docker stop with a timeout", any(c.startswith("stop -t 60 ark-test") for c in calls), calls)

tmpf = os.path.join(arks, "LostIsland.tmp")
Path(tmpf).write_text("x")
os.utime(tmpf, (time.time() - 7,) * 2)
r, calls, took, _ = run("--force", UP="1", GAME="1")
check(
    "force: waits for a save in progress before killing",
    "waiting for it to finish" in r.stdout and took >= 2,
    (r.stdout, took),
)
os.remove(tmpf)

r, calls, _, _ = run("--force", UP="1")
check(
    "force: game not running -> no kill, container still stopped",
    not any("pkill" in c for c in calls)
    and any(c.startswith("stop ") for c in calls)
    and "isn't running right now" in r.stdout,
    calls,
)
r, calls, _, _ = run("--force")
check(
    "force: container not running -> just make sure it isn't restarted",
    r.returncode == 0
    and any(c.startswith("update --restart no") for c in calls)
    and not any(c.startswith("stop") for c in calls),
    calls,
)
r, calls, _, _ = run("--force", UP="1", GAME="1", STOP_FAIL="1")
check("force: docker stop failure is reported", r.returncode == 1 and "docker stop failed" in r.stdout, r.stdout)
r, calls, _, rc = run("0", UP="1", GAME="1")
check(
    "normal stop without RCON refuses and points to --force",
    r.returncode == 1 and "--force" in r.stdout and not any("pkill" in c for c in calls),
    r.stdout,
)

# ---------------- crash-loop signals in /api/servers
sys.path.insert(0, REPO)
port = 18500 + os.getpid() % 400
env = dict(os.environ, PATH=bin_ + ":" + os.environ["PATH"], DOCKER_LOG=LOG, UP="1")
env.pop("GAME", None)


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


s = servers()
check("healthy server: no crash loop", s["crash"]["loop"] is False and s["crash"]["lastSave"], s.get("crash"))
for i in range(3):
    f = os.path.join(logs, f"ShooterGame-backup-2026.12.01-21.{10 + i}.00.log")
    Path(f).write_text("x")
old = os.path.join(logs, "ShooterGame-backup-2026.11.01-21.00.00.log")
Path(old).write_text("x")
os.utime(old, (time.time() - 7200,) * 2)
s = servers()
check("3 game starts in 20 min -> possible crash loop", s["crash"]["loop"] and s["crash"]["runs"] == 3, s["crash"])
for f in os.listdir(logs):
    os.remove(os.path.join(logs, f))
Path(os.path.join(arks, "LostIsland_FailedAndRestored.bak")).write_text("x")
s = servers()
check("fresh FailedAndRestored.bak -> crash loop", s["crash"]["loop"] and s["crash"]["failedLoad"], s["crash"])
s = servers(STATE="restarting")
check("docker 'restarting' -> crash loop", s["state"] == "restarting" and s["crash"]["loop"], s)
s = servers(UP="")
check("stopped server never flagged", s["crash"]["loop"] is False, s["crash"])

shutil.rmtree(tmp, ignore_errors=True)
print(f"\n{'ALL PASSED' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
