#!/usr/bin/env python3
"""Tests for worlds.py (find + import worlds), newserver.remove and the manager's import / remove / worlds API.

    python3 tests/test_worlds.py

Builds a throwaway ArkServers folder (Servers/, Archive/ with a Windows-style and a Palisade-style old install)
with a fake `docker` on PATH.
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

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["PYTHONPATH"] = REPO  # the module command lines below run `python3 -m supply_crate.…`
sys.path.insert(0, REPO)
from supply_crate import backups as B
from supply_crate import launchline as L
from supply_crate import newserver as N
from supply_crate import worlds as W

fails = 0


def check(name, ok, extra=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + (f"  [{extra}]" if extra and not ok else ""))
    fails += 0 if ok else 1


tmp = tempfile.mkdtemp()
bin_ = os.path.join(tmp, "bin")
os.makedirs(bin_)
DOCKER = r"""#!/bin/bash
echo "$*" >> "$DOCKER_LOG"
case "$1" in
  ps)
    if [ "$2" = "-a" ]; then for n in $FAKE_NAMES; do echo "$n"; done
    else case "$*" in *Ports*) echo "";; *) for n in $FAKE_RUNNING; do echo "$n"; done;; esac; fi
    exit 0;;
  inspect) for n in $FAKE_RUNNING; do [ "$n" = "${@: -1}" ] && { echo running; exit 0; }; done; echo exited; exit 0;;
  *) exit 0;;
esac
"""
Path(os.path.join(bin_, "docker")).write_text(DOCKER)
os.chmod(os.path.join(bin_, "docker"), 0o755)
os.environ["PATH"] = bin_ + ":" + os.environ["PATH"]
os.environ["DOCKER_LOG"] = os.path.join(tmp, "docker.log")
os.environ["FAKE_NAMES"] = ""  # set once the servers exist
os.environ["FAKE_RUNNING"] = ""
N.PROC_NET = os.path.join(tmp, "no-proc-net")

arkroot = os.path.join(tmp, "ArkServers")
root = os.path.join(arkroot, "Servers")
arch = os.path.join(arkroot, "Archive")
os.makedirs(root)
os.makedirs(arch)
os.symlink(REPO, os.path.join(arkroot, "ark-server-manager"))


def ark(path, version, tag=b""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    Path(path).write_bytes(version.to_bytes(2, "little") + tag + b"\0" * 4096)


def server(
    folder, mp, game, query, rcon, extra_opts="-ForceAllowCaveFlyers", mods="111111,222222", world=None, players=0
):
    p = N.create(
        root,
        {
            "name": folder.replace("-", " "),
            "folder": folder,
            "map": mp,
            "adminPassword": "Admin" + folder.replace("-", ""),
            "mods": mods,
            "ports": {"game": game, "query": query, "rcon": rcon},
        },
        log=lambda *_: None,
        check_host=False,
    )
    d = p["path"]
    envp = os.path.join(d, "server.env")
    text = Path(envp).read_text()
    Path(envp).write_text(W.env_set(text, "ARK_EXTRA_OPTS", extra_opts))
    if world is not None:
        arks = os.path.join(d, B.ARKS)
        ark(os.path.join(arks, f"{mp}.ark"), world, folder.encode())
        for i in range(players):
            Path(os.path.join(arks, f"7656119800000000{i}.arkprofile")).write_text(f"{folder} player {i}")
        Path(os.path.join(arks, "1234.arktribe")).write_text(f"{folder} tribe")
        os.makedirs(os.path.join(d, B.SAVED, "SaveGames"))
        Path(os.path.join(d, B.SAVED, "SaveGames", "modsave.bin")).write_text(f"{folder} mod data")
    return d


alpha = server(
    "alpha", "TheIsland", 7777, 27015, 27025, extra_opts="-ForceAllowCaveFlyers -newsaveformat", world=11, players=3
)
beta = server("beta", "TheIsland", 7781, 27016, 27026, world=9, players=1)  # classic world, no flag
gamma = server("gamma", "Ragnarok", 7785, 27017, 27027, world=11)
os.environ["FAKE_NAMES"] = "ark-alpha ark-beta ark-gamma"

# old installs: Windows/linuxgsm-style (with game Content that must be skipped) and Palisade-style
win_saved = os.path.join(arch, "Server3", "serverfiles", "ShooterGame", "Saved")
ark(os.path.join(win_saved, "SavedArks", "TheIsland.ark"), 11, b"windows")
ark(
    os.path.join(win_saved, "SavedArks", "TheIsland_01.02.2025_10.00.00.ark"), 11
)  # ARK's dated copy: not a world to list
Path(os.path.join(win_saved, "SavedArks", "76561198000000099.arkprofile")).write_text("win player")
os.makedirs(os.path.join(win_saved, "SaveGames"))
Path(os.path.join(win_saved, "SaveGames", "win.bin")).write_text("win mod data")
os.makedirs(os.path.join(win_saved, "Config", "WindowsServer"))
Path(os.path.join(win_saved, "Config", "WindowsServer", "GameUserSettings.ini")).write_text(
    "[ServerSettings]\r\nActiveMods=731604991,1404697612\r\n[SessionSettings]\r\nSessionName=Old Windows Island\r\n"
)
ark(
    os.path.join(arch, "Server3", "serverfiles", "ShooterGame", "Content", "SavedArks", "TheIsland.ark"), 11
)  # inside game files: skipped
pal_saved = os.path.join(arch, "Palisade", "instances", "abc123", "server", "ShooterGame", "Saved")
ark(os.path.join(pal_saved, "SavedArks", "ScorchedEarth_P.ark"), 9)

# ---------------------------------------------------------------- finding worlds
check("ark root and Archive found", W.ark_root(root) == arkroot and W.archive_dir(root) == arch)
src = W.sources(root)
ids = {s["id"]: s for s in src}
check(
    "servers' current worlds listed",
    "server:alpha" in ids and "server:beta" in ids and "server:gamma" in ids,
    list(ids),
)
check(
    "server world details",
    ids["server:alpha"]["players"] == 3
    and ids["server:alpha"]["tribes"] == 1
    and ids["server:alpha"]["format"] == "new"
    and ids["server:beta"]["format"] == "classic"
    and ids["server:alpha"]["mods"] == ["111111", "222222"],
    ids["server:alpha"],
)
fid = "folder:Archive/Server3/serverfiles/ShooterGame/Saved:TheIsland"
check(
    "Windows-style old install found",
    fid in ids
    and ids[fid]["mods"] == ["731604991", "1404697612"]
    and "Old Windows Island" in ids[fid]["label"]
    and ids[fid]["players"] == 1,
    list(ids),
)
check(
    "Palisade-style old install found (mod-less, classic)",
    "folder:Archive/Palisade/instances/abc123/server/ShooterGame/Saved:ScorchedEarth_P" in ids,
)
check(
    "game Content folder and dated copies skipped",
    not any("Content" in i for i in ids) and not any("01.02.2025" in i for i in ids),
)
check("exclude leaves out a server", "server:alpha" not in {s["id"] for s in W.sources(root, exclude="alpha")})
B.create(alpha, log=lambda *_: None)
bk = [s for s in W.sources(root) if s["kind"] == "backup" and s["server"] == "alpha"]
check("backups of other servers listed", bk and bk[0]["full"] and bk[0]["map"] == "TheIsland", bk)

# ---------------------------------------------------------------- checks
pr, _ = W.check(root, beta, "server:gamma")
check("different map refused", pr and "Ragnarok" in pr[0], pr)
pr, _ = W.check(root, beta, "server:beta")
check("own world refused", any("own world" in x for x in pr), pr)
pr, _ = W.check(root, beta, "folder:../../etc:passwd")
check("path outside ArkServers refused", pr and "outside" in pr[0], pr)
pr, _ = W.check(root, beta, "server:nope")
check("unknown server refused", pr and "no server" in pr[0], pr)
os.environ["FAKE_RUNNING"] = "ark-beta"
try:
    W.import_world(beta, "server:alpha", root, log=lambda *_: None)
    check("import into a running server refused", False)
except W.ImportError_ as e:
    check("import into a running server refused", "running" in str(e), str(e))
os.environ["FAKE_RUNNING"] = ""

# ---------------------------------------------------------------- import: another server's world (new format) into a classic server
logs = []
r = W.import_world(beta, "server:alpha", root, log=logs.append)
arks = os.path.join(beta, B.ARKS)
check("world copied", Path(os.path.join(arks, "TheIsland.ark")).read_bytes()[2:7] == b"alpha")
check(
    "players and tribes are the imported ones",
    sorted(f for f in os.listdir(arks) if f.endswith(".arkprofile"))
    == [f"7656119800000000{i}.arkprofile" for i in range(3)]
    and Path(os.path.join(arks, "1234.arktribe")).read_text() == "alpha tribe",
)
check(
    "mod save data replaced",
    Path(os.path.join(beta, B.SAVED, "SaveGames", "modsave.bin")).read_text() == "alpha mod data",
)
check(
    "source server untouched",
    Path(os.path.join(alpha, B.ARKS, "TheIsland.ark")).read_bytes()[2:7] == b"alpha"
    and len([f for f in os.listdir(os.path.join(alpha, B.ARKS)) if f.endswith(".arkprofile")]) == 3,
)
aside = os.path.join(beta, r["aside"])
check(
    "old world set aside as undo point",
    os.path.isfile(os.path.join(aside, "TheIsland.ark"))
    and Path(os.path.join(aside, "TheIsland.ark")).read_bytes()[2:6] == b"beta"
    and os.path.isfile(os.path.join(aside, "76561198000000000.arkprofile"))
    and os.path.isdir(os.path.join(aside, "SaveGames")),
    os.listdir(aside),
)
env = L.read_env_file(os.path.join(beta, "server.env"))
check(
    "-newsaveformat added for a new-format world",
    "-newsaveformat" in env["ARK_EXTRA_OPTS"].split() and "-ForceAllowCaveFlyers" in env["ARK_EXTRA_OPTS"],
    env,
)
cb = [d for d in os.listdir(os.path.join(beta, B.CONFIG_BACKUPS)) if d.endswith("-before-import")]
check(
    "server.env backed up before the change",
    cb and "-newsaveformat" not in Path(os.path.join(beta, B.CONFIG_BACKUPS, cb[0], "server.env")).read_text(),
)
check(
    "launch check passes after import",
    subprocess.run([sys.executable, "-m", "supply_crate.launchline", "check", beta], capture_output=True).returncode
    == 0,
)
check("result reports the change", r["format"] == "new" and r["changes"], r)
undo = [i for i in B.list_items(beta) if i["kind"] == "aside"]
check(
    "undo point listed on the Backups page as full", undo and undo[0]["restorable"] and undo[0]["scope"] == "full", undo
)
B.restore(beta, undo[0]["id"], log=lambda *_: None)
check(
    "undo puts the old world back",
    Path(os.path.join(arks, "TheIsland.ark")).read_bytes()[2:6] == b"beta"
    and [f for f in os.listdir(arks) if f.endswith(".arkprofile")] == ["76561198000000000.arkprofile"],
)
# classic world into a server with -newsaveformat: the flag is removed
logs = []
W.import_world(alpha, "server:beta", root, log=logs.append)
env = L.read_env_file(os.path.join(alpha, "server.env"))
check(
    "-newsaveformat removed for a classic world",
    "-newsaveformat" not in env["ARK_EXTRA_OPTS"].split() and "-ForceAllowCaveFlyers" in env["ARK_EXTRA_OPTS"],
    env,
)

# ---------------------------------------------------------------- import: an old install, with its mods
logs = []
W.import_world(beta, fid, root, log=logs.append)
check(
    "old install imported (world, player, SaveGames)",
    Path(os.path.join(arks, "TheIsland.ark")).read_bytes()[2:9] == b"windows"
    and os.path.isfile(os.path.join(arks, "76561198000000099.arkprofile"))
    and not os.path.exists(os.path.join(arks, "1234.arktribe"))
    and os.listdir(os.path.join(beta, B.SAVED, "SaveGames")) == ["win.bin"],
)
check("missing mods are pointed out", any("731604991" in line and "disappears" in line for line in logs), logs)
check(
    "Archive copy untouched",
    os.path.isfile(os.path.join(win_saved, "SavedArks", "TheIsland.ark"))
    and os.listdir(os.path.join(win_saved, "SaveGames")) == ["win.bin"],
)
W.import_world(beta, fid, root, log=lambda *_: None, copy_mods=True)
check(
    "--mods takes the world's mod list",
    L.read_env_file(os.path.join(beta, "server.env"))["GAME_MOD_IDS"] == "731604991,1404697612",
)

# ---------------------------------------------------------------- import: a backup archive, into a never-started new server
newd = N.create(
    root,
    {
        "name": "Fresh",
        "map": "TheIsland",
        "adminPassword": "FreshAdmin1",
        "ports": {"game": 7791, "query": 27019, "rcon": 27029},
    },
    log=lambda *_: None,
    check_host=False,
)["path"]
check("new server has no world dirs yet", not os.path.exists(os.path.join(newd, B.ARKS)))
r = W.import_world(newd, bk[0]["id"], root, log=lambda *_: None)
check(
    "backup archive imported into a never-started server",
    os.path.isfile(os.path.join(newd, B.ARKS, "TheIsland.ark"))
    and len([f for f in os.listdir(os.path.join(newd, B.ARKS)) if f.endswith(".arkprofile")]) == 3,
)
check(
    "no empty undo point when there was no world",
    r["aside"] is None
    and not os.path.isdir(os.path.join(newd, B.ASIDE_DIR, "x"))
    and not [d for d in os.listdir(os.path.join(newd, B.ASIDE_DIR)) if not d.startswith((".", "HISTORY"))],
)
check(
    "import adds -newsaveformat to a fresh server",
    "-newsaveformat" in L.read_env_file(os.path.join(newd, "server.env")).get("ARK_EXTRA_OPTS", ""),
)

# wizard: world validation
p, pr = N.plan(
    root,
    {
        "name": "Wrong map",
        "map": "Ragnarok",
        "world": "server:alpha",
        "adminPassword": "Abcdef123",
        "ports": {"game": 7801, "query": 27060, "rcon": 27070},
    },
    check_host=False,
)
check("wizard: world for another map refused", any("set the map to TheIsland" in x for x in pr), pr)
p, pr = N.plan(
    root,
    {
        "name": "Right map",
        "map": "TheIsland",
        "world": fid,
        "adminPassword": "Abcdef123",
        "ports": {"game": 7801, "query": 27060, "rcon": 27070},
    },
    check_host=False,
)
check(
    "wizard: world accepted, mods default to the world's",
    pr == [] and p["mods"] == ["731604991", "1404697612"] and p["worldLabel"],
    (pr, p["mods"]),
)

# ---------------------------------------------------------------- remove
os.environ["FAKE_RUNNING"] = "ark-gamma"
try:
    N.remove(root, "gamma", log=lambda *_: None)
    check("remove refuses a running server", False)
except N.NewServerError as e:
    check("remove refuses a running server", "still running" in str(e) and os.path.isdir(gamma), str(e))
os.environ["FAKE_RUNNING"] = ""
open(os.environ["DOCKER_LOG"], "w").close()
dest = N.remove(root, "gamma", log=lambda *_: None)
dl = Path(os.environ["DOCKER_LOG"]).read_text()
check("remove: stopped container removed", "rm ark-gamma" in dl and "network rm gamma_default" in dl, dl)
check(
    "remove: folder moved to Archive, nothing deleted",
    not os.path.exists(gamma)
    and os.path.dirname(dest) == arch
    and os.path.basename(dest).startswith("gamma-removed-")
    and os.path.isfile(os.path.join(dest, B.ARKS, "Ragnarok.ark"))
    and os.path.isfile(os.path.join(dest, "REMOVED.txt")),
)
check("remove: no longer a server", "gamma" not in N.server_folders(root))
check(
    "remove: its world isn't offered from Archive twice as a server",
    "server:gamma" not in {s["id"] for s in W.sources(root)},
)
check(
    "remove: but its world can still be imported from Archive",
    any(s["id"].startswith("folder:Archive/gamma-removed-") for s in W.sources(root)),
)
os.environ["FAKE_NAMES"] = "ark-alpha ark-beta"  # 'fresh' never had a container
open(os.environ["DOCKER_LOG"], "w").close()
N.remove(root, "Fresh", log=lambda *_: None)
check(
    "remove a server that never had a container",
    "Fresh" not in N.server_folders(root) and "rm " not in Path(os.environ["DOCKER_LOG"]).read_text(),
)
r = subprocess.run(
    [sys.executable, "-m", "supply_crate.newserver", "remove", root, "--server", "nope"],
    capture_output=True,
    text=True,
)
check("CLI remove: unknown server", r.returncode == 1 and "no server" in r.stdout, r.stdout)


# ---------------------------------------------------------------- manager API
def free_port():
    s_ = socket.socket()
    s_.bind(("127.0.0.1", 0))
    p_ = s_.getsockname()[1]
    s_.close()
    return p_


mport = free_port()
proc = subprocess.Popen(
    [sys.executable, os.path.join(REPO, "ark-manager.py"), "--root", root, "--port", str(mport)],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
)
base = f"http://127.0.0.1:{mport}"
for _ in range(50):
    try:
        urllib.request.urlopen(base + "/api/servers", timeout=1)
        break
    except Exception:
        time.sleep(0.1)


def call(method, path, body=None):
    rq = urllib.request.Request(
        base + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(rq, timeout=20) as r_:
            return r_.status, json.loads(r_.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def wait_job(sid):
    for _ in range(200):
        _, j = call("GET", f"/api/jobs/{sid}")
        if j["job"] and not j["job"]["running"]:
            return j["job"]
        time.sleep(0.1)
    return j["job"]


try:
    st, j = call("GET", "/api/worlds?exclude=beta")
    check(
        "API worlds",
        st == 200
        and any(s["id"] == "server:alpha" for s in j["sources"])
        and not any(s["id"] == "server:beta" for s in j["sources"]),
        j,
    )
    st, j = call(
        "POST",
        "/api/servers/beta/import",
        {"source": "folder:Archive/Palisade/instances/abc123/server/ShooterGame/Saved:ScorchedEarth_P"},
    )
    check("API import: other map refused", st == 400 and "ScorchedEarth_P" in j["error"], j)
    st, j = call(
        "POST",
        "/api/servers/beta/import",
        {"source": "server:alpha", "warnMinutes": 0, "copyMods": True, "startAfter": False},
    )
    check("API import: job started", st == 202 and j["job"]["action"] == "import", j)
    job = wait_job("beta")
    check(
        "API import: job ran stop.sh then the import",
        job["exitCode"] == 0 and "Import finished" in job["log"] and "stays stopped" in job["log"],
        job["log"],
    )
    check(
        "API import: mods copied", L.read_env_file(os.path.join(beta, "server.env"))["GAME_MOD_IDS"] == "111111,222222"
    )
    check(
        "API import: recorded in admin log",
        "imported a world: server:alpha" in Path(os.path.join(beta, "manager-admin.log")).read_text(),
    )
    st, j = call("POST", "/api/servers/alpha/remove", {"confirm": "wrong"})
    check(
        "API remove: needs the name typed",
        st == 400 and "Type the server's name" in j["error"] and os.path.isdir(alpha),
        j,
    )
    st, j = call("POST", "/api/servers/alpha/remove", {"confirm": "alpha", "warnMinutes": 0})
    check("API remove: job started", st == 202 and j["job"]["action"] == "remove", j)
    job = wait_job("alpha")
    check(
        "API remove: done, folder in Archive",
        job["exitCode"] == 0
        and "Nothing was deleted" in job["log"]
        and not os.path.exists(alpha)
        and any(n.startswith("alpha-removed-") for n in os.listdir(arch)),
        job["log"],
    )
    st, j = call("GET", "/api/servers")
    check("API remove: server no longer listed", not any(s["id"] == "alpha" for s in j["servers"]))
    st, j = call("GET", "/api/new-server")
    body = {
        "name": "Imported One",
        "map": "TheIsland",
        "world": "server:beta",
        "adminPassword": "Import3dAdm",
        "ports": {k: j["ports"][k] for k in ("game", "query", "rcon")},
    }
    st, j = call("POST", "/api/new-server", dict(body, dryRun=True))
    check(
        "API wizard dry run with a world", st == 200 and j["problems"] == [] and j["plan"]["world"] == "server:beta", j
    )
    st, j = call("POST", "/api/new-server", body)
    check("API wizard create with a world -> import job", st == 201 and j["job"] and j["job"]["action"] == "import", j)
    job = wait_job("Imported-One")
    nd = os.path.join(root, "Imported-One")
    check(
        "API wizard: world imported before any start",
        job["exitCode"] == 0
        and "World imported" in job["log"]
        and Path(os.path.join(nd, B.ARKS, "TheIsland.ark")).read_bytes()[2:6] == b"beta",
        job["log"],
    )  # alpha held a copy of beta's world by then
    check(
        "API wizard: README mentions the imported world",
        "imported from" in Path(os.path.join(nd, "README.md")).read_text(),
    )
finally:
    proc.terminate()
    proc.wait()

shutil.rmtree(tmp, ignore_errors=True)
print(f"\n{'ALL PASSED' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)
