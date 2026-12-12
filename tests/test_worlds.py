"""Tests for worlds.py (find + import worlds), newserver.remove and the manager's import / remove / worlds API.

Builds a throwaway ArkServers folder (Servers/, Archive/ with two kinds of old install)
with a fake `docker` on PATH.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from supply_crate import backups, launchline, newserver, worlds

from .support import REPO, CheckCase, Sandbox, free_port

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
fid = "folder:Archive/Server3/serverfiles/ShooterGame/Saved:TheIsland"  # the Windows-style old install

sandbox: Sandbox
tmp: str
arkroot: str
root: str  # the servers folder
arch: str  # the Archive folder
alpha: str  # TheIsland, new-format world, 3 players
beta: str  # TheIsland, classic world, 1 player
gamma: str  # Ragnarok, new-format world
arks: str  # beta's world folder
win_saved: str  # the Windows-style old install's Saved folder
base: str


def setUpModule():
    global sandbox, tmp, arkroot, root, arch
    sandbox = Sandbox()
    os.environ["PYTHONPATH"] = REPO  # the module command lines below run `python3 -m supply_crate.…`
    tmp = tempfile.mkdtemp()
    bin_ = os.path.join(tmp, "bin")
    os.makedirs(bin_)
    Path(os.path.join(bin_, "docker")).write_text(DOCKER)
    os.chmod(os.path.join(bin_, "docker"), 0o755)
    os.environ["PATH"] = bin_ + ":" + os.environ["PATH"]
    os.environ["DOCKER_LOG"] = os.path.join(tmp, "docker.log")
    fake_proc = os.path.join(tmp, "proc")  # 20 GB of free memory, no open ports
    os.makedirs(fake_proc)
    Path(fake_proc, "meminfo").write_text("MemAvailable:   20000000 kB\n")
    os.environ["ARK_PROC"] = fake_proc
    arkroot = os.path.join(tmp, "ArkServers")
    root = os.path.join(arkroot, "Servers")
    arch = os.path.join(arkroot, "Archive")


def fresh_tree():
    """A new ArkServers folder: three stopped servers and two old installs in Archive (every test starts here)."""
    global alpha, beta, gamma, arks, win_saved
    os.environ["FAKE_NAMES"] = ""  # set once the servers exist
    os.environ["FAKE_RUNNING"] = ""
    shutil.rmtree(arkroot, ignore_errors=True)
    os.makedirs(root)
    os.makedirs(arch)
    os.symlink(REPO, os.path.join(arkroot, "ark-server-manager"))
    alpha = server(
        "alpha", "TheIsland", 7777, 27015, 27025, extra_opts="-ForceAllowCaveFlyers -newsaveformat", world=11, players=3
    )
    beta = server("beta", "TheIsland", 7781, 27016, 27026, world=9, players=1)  # classic world, no flag
    gamma = server("gamma", "Ragnarok", 7785, 27017, 27027, world=11)
    os.environ["FAKE_NAMES"] = "ark-alpha ark-beta ark-gamma"

    # old installs: one with game Content that must be skipped, and one in an instances/<id>/server layout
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
    pal_saved = os.path.join(arch, "OldHost", "instances", "abc123", "server", "ShooterGame", "Saved")
    ark(os.path.join(pal_saved, "SavedArks", "ScorchedEarth_P.ark"), 9)
    arks = os.path.join(beta, backups.ARKS)


def tearDownModule():
    shutil.rmtree(tmp, ignore_errors=True)
    sandbox.restore()


def ark(path, version, tag=b""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    Path(path).write_bytes(version.to_bytes(2, "little") + tag + b"\0" * 4096)


def server(
    folder, mp, game, query, rcon, extra_opts="-ForceAllowCaveFlyers", mods="111111,222222", world=None, players=0
):
    p = newserver.create(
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
    Path(envp).write_text(worlds.env_set(text, "ARK_EXTRA_OPTS", extra_opts))
    if world is not None:
        arks = os.path.join(d, backups.ARKS)
        ark(os.path.join(arks, f"{mp}.ark"), world, folder.encode())
        for i in range(players):
            Path(os.path.join(arks, f"7656119800000000{i}.arkprofile")).write_text(f"{folder} player {i}")
        Path(os.path.join(arks, "1234.arktribe")).write_text(f"{folder} tribe")
        os.makedirs(os.path.join(d, backups.SAVED, "SaveGames"))
        Path(os.path.join(d, backups.SAVED, "SaveGames", "modsave.bin")).write_text(f"{folder} mod data")
    return d


def back_up_alpha() -> list[worlds.WorldSource]:
    """Make a backup of alpha and return alpha's backups, as import sources."""
    backups.create(alpha, log=lambda *_: None)
    return [s for s in worlds.sources(root) if s["kind"] == "backup" and s["server"] == "alpha"]


def create_fresh() -> str:
    """A new server "Fresh" that was never started (no world, no container); returns its folder."""
    path: str = newserver.create(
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
    return path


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


class WorldsTest(CheckCase):
    """Finding, importing and removing. Each test starts with a fresh ArkServers folder (`fresh_tree`)."""

    def setUp(self):
        fresh_tree()

    def test_01_finding_worlds(self):
        self.check(
            "ark root and Archive found",
            worlds.ark_root(root) == Path(arkroot) and worlds.archive_dir(root) == Path(arch),
        )
        src = worlds.sources(root)
        ids = {s["id"]: s for s in src}
        self.check(
            "servers' current worlds listed",
            "server:alpha" in ids and "server:beta" in ids and "server:gamma" in ids,
            list(ids),
        )
        self.check(
            "server world details",
            ids["server:alpha"]["players"] == 3
            and ids["server:alpha"]["tribes"] == 1
            and ids["server:alpha"]["format"] == "new"
            and ids["server:beta"]["format"] == "classic"
            and ids["server:alpha"]["mods"] == ["111111", "222222"],
            ids["server:alpha"],
        )
        fid = "folder:Archive/Server3/serverfiles/ShooterGame/Saved:TheIsland"
        self.check(
            "Windows-style old install found",
            fid in ids
            and ids[fid]["mods"] == ["731604991", "1404697612"]
            and "Old Windows Island" in ids[fid]["label"]
            and ids[fid]["players"] == 1,
            list(ids),
        )
        self.check(
            "instances-style old install found (mod-less, classic)",
            "folder:Archive/OldHost/instances/abc123/server/ShooterGame/Saved:ScorchedEarth_P" in ids,
        )
        self.check(
            "game Content folder and dated copies skipped",
            not any("Content" in i for i in ids) and not any("01.02.2025" in i for i in ids),
        )
        self.check(
            "exclude leaves out a server",
            "server:alpha" not in {s["id"] for s in worlds.sources(root, exclude="alpha")},
        )
        bk = back_up_alpha()
        self.check("backups of other servers listed", bk and bk[0]["full"] and bk[0]["map"] == "TheIsland", bk)

    def test_02_checks(self):
        pr, _ = worlds.check(root, beta, "server:gamma")
        self.check("different map refused", pr and "Ragnarok" in pr[0], pr)
        pr, _ = worlds.check(root, beta, "server:beta")
        self.check("own world refused", any("own world" in x for x in pr), pr)
        pr, _ = worlds.check(root, beta, "folder:../../etc:passwd")
        self.check("path outside ArkServers refused", pr and "outside" in pr[0], pr)
        pr, _ = worlds.check(root, beta, "server:nope")
        self.check("unknown server refused", pr and "no server" in pr[0], pr)
        os.environ["FAKE_RUNNING"] = "ark-beta"
        try:
            worlds.import_world(beta, "server:alpha", root, log=lambda *_: None)
            self.check("import into a running server refused", False)
        except worlds.WorldImportError as e:
            self.check("import into a running server refused", "running" in str(e), str(e))
        os.environ["FAKE_RUNNING"] = ""

    def test_03_import_new_world_into_classic_server(self):
        """Another server's world (new format) into a classic server, undo, then the other way round."""
        logs: list[str] = []
        r = worlds.import_world(beta, "server:alpha", root, log=logs.append)
        self.check("world copied", Path(os.path.join(arks, "TheIsland.ark")).read_bytes()[2:7] == b"alpha")
        self.check(
            "players and tribes are the imported ones",
            sorted(f for f in os.listdir(arks) if f.endswith(".arkprofile"))
            == [f"7656119800000000{i}.arkprofile" for i in range(3)]
            and Path(os.path.join(arks, "1234.arktribe")).read_text() == "alpha tribe",
        )
        self.check(
            "mod save data replaced",
            Path(os.path.join(beta, backups.SAVED, "SaveGames", "modsave.bin")).read_text() == "alpha mod data",
        )
        self.check(
            "source server untouched",
            Path(os.path.join(alpha, backups.ARKS, "TheIsland.ark")).read_bytes()[2:7] == b"alpha"
            and len([f for f in os.listdir(os.path.join(alpha, backups.ARKS)) if f.endswith(".arkprofile")]) == 3,
        )
        assert r["aside"] is not None
        aside = os.path.join(beta, r["aside"])
        self.check(
            "old world set aside as undo point",
            os.path.isfile(os.path.join(aside, "TheIsland.ark"))
            and Path(os.path.join(aside, "TheIsland.ark")).read_bytes()[2:6] == b"beta"
            and os.path.isfile(os.path.join(aside, "76561198000000000.arkprofile"))
            and os.path.isdir(os.path.join(aside, "SaveGames")),
            os.listdir(aside),
        )
        env = launchline.read_env_file(os.path.join(beta, "server.env"))
        self.check(
            "-newsaveformat added for a new-format world",
            "-newsaveformat" in env["ARK_EXTRA_OPTS"].split() and "-ForceAllowCaveFlyers" in env["ARK_EXTRA_OPTS"],
            env,
        )
        cb = [d for d in os.listdir(os.path.join(beta, backups.CONFIG_BACKUPS)) if d.endswith("-before-import")]
        self.check(
            "server.env backed up before the change",
            cb
            and "-newsaveformat"
            not in Path(os.path.join(beta, backups.CONFIG_BACKUPS, cb[0], "server.env")).read_text(),
        )
        self.check(
            "launch check passes after import",
            subprocess.run(
                [sys.executable, "-m", "supply_crate.launchline", "check", beta], check=False, capture_output=True
            ).returncode
            == 0,
        )
        self.check("result reports the change", r["format"] == "new" and r["changes"], r)
        undo = [i for i in backups.list_items(beta) if i["kind"] == "aside"]
        self.check(
            "undo point listed on the Backups page as full",
            undo and undo[0]["restorable"] and undo[0]["scope"] == "full",
            undo,
        )
        backups.restore(beta, undo[0]["id"], log=lambda *_: None)
        self.check(
            "undo puts the old world back",
            Path(os.path.join(arks, "TheIsland.ark")).read_bytes()[2:6] == b"beta"
            and [f for f in os.listdir(arks) if f.endswith(".arkprofile")] == ["76561198000000000.arkprofile"],
        )
        # classic world into a server with -newsaveformat: the flag is removed
        logs = []
        worlds.import_world(alpha, "server:beta", root, log=logs.append)
        env = launchline.read_env_file(os.path.join(alpha, "server.env"))
        self.check(
            "-newsaveformat removed for a classic world",
            "-newsaveformat" not in env["ARK_EXTRA_OPTS"].split() and "-ForceAllowCaveFlyers" in env["ARK_EXTRA_OPTS"],
            env,
        )

    def test_04_import_old_install_with_its_mods(self):
        logs: list[str] = []
        worlds.import_world(beta, fid, root, log=logs.append)
        self.check(
            "old install imported (world, player, SaveGames)",
            Path(os.path.join(arks, "TheIsland.ark")).read_bytes()[2:9] == b"windows"
            and os.path.isfile(os.path.join(arks, "76561198000000099.arkprofile"))
            and not os.path.exists(os.path.join(arks, "1234.arktribe"))
            and os.listdir(os.path.join(beta, backups.SAVED, "SaveGames")) == ["win.bin"],
        )
        self.check(
            "missing mods are pointed out", any("731604991" in line and "disappears" in line for line in logs), logs
        )
        self.check(
            "Archive copy untouched",
            os.path.isfile(os.path.join(win_saved, "SavedArks", "TheIsland.ark"))
            and os.listdir(os.path.join(win_saved, "SaveGames")) == ["win.bin"],
        )
        worlds.import_world(beta, fid, root, log=lambda *_: None, copy_mods=True)
        self.check(
            "--mods takes the world's mod list",
            launchline.read_env_file(os.path.join(beta, "server.env"))["GAME_MOD_IDS"] == "731604991,1404697612",
        )

    def test_05_import_backup_into_never_started_server(self):
        bk = back_up_alpha()
        newd = create_fresh()
        self.check("new server has no world dirs yet", not os.path.exists(os.path.join(newd, backups.ARKS)))
        r = worlds.import_world(newd, bk[0]["id"], root, log=lambda *_: None)
        self.check(
            "backup archive imported into a never-started server",
            os.path.isfile(os.path.join(newd, backups.ARKS, "TheIsland.ark"))
            and len([f for f in os.listdir(os.path.join(newd, backups.ARKS)) if f.endswith(".arkprofile")]) == 3,
        )
        self.check(
            "no empty undo point when there was no world",
            r["aside"] is None
            and not os.path.isdir(os.path.join(newd, backups.ASIDE_DIR, "x"))
            and not [
                d for d in os.listdir(os.path.join(newd, backups.ASIDE_DIR)) if not d.startswith((".", "HISTORY"))
            ],
        )
        self.check(
            "import adds -newsaveformat to a fresh server",
            "-newsaveformat" in launchline.read_env_file(os.path.join(newd, "server.env")).get("ARK_EXTRA_OPTS", ""),
        )

    def test_06_wizard_world_validation(self):
        p, pr = newserver.plan(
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
        self.check("wizard: world for another map refused", any("set the map to TheIsland" in x for x in pr), pr)
        p, pr = newserver.plan(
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
        self.check(
            "wizard: world accepted, mods default to the world's",
            pr == [] and p["mods"] == ["731604991", "1404697612"] and p["worldLabel"],
            (pr, p["mods"]),
        )

    def test_07_remove(self):
        create_fresh()
        os.environ["FAKE_RUNNING"] = "ark-gamma"
        try:
            newserver.remove(root, "gamma", log=lambda *_: None)
            self.check("remove refuses a running server", False)
        except newserver.NewServerError as e:
            self.check("remove refuses a running server", "still running" in str(e) and os.path.isdir(gamma), str(e))
        os.environ["FAKE_RUNNING"] = ""
        open(os.environ["DOCKER_LOG"], "w").close()
        dest = newserver.remove(root, "gamma", log=lambda *_: None)
        dl = Path(os.environ["DOCKER_LOG"]).read_text()
        self.check("remove: stopped container removed", "rm ark-gamma" in dl and "network rm gamma_default" in dl, dl)
        self.check(
            "remove: folder moved to Archive, nothing deleted",
            not os.path.exists(gamma)
            and os.path.dirname(dest) == arch
            and os.path.basename(dest).startswith("gamma-removed-")
            and os.path.isfile(os.path.join(dest, backups.ARKS, "Ragnarok.ark"))
            and os.path.isfile(os.path.join(dest, "REMOVED.txt")),
        )
        self.check("remove: no longer a server", "gamma" not in newserver.server_folders(root))
        self.check(
            "remove: its world isn't offered from Archive twice as a server",
            "server:gamma" not in {s["id"] for s in worlds.sources(root)},
        )
        self.check(
            "remove: but its world can still be imported from Archive",
            any(s["id"].startswith("folder:Archive/gamma-removed-") for s in worlds.sources(root)),
        )
        os.environ["FAKE_NAMES"] = "ark-alpha ark-beta"  # 'fresh' never had a container
        open(os.environ["DOCKER_LOG"], "w").close()
        newserver.remove(root, "Fresh", log=lambda *_: None)
        self.check(
            "remove a server that never had a container",
            "Fresh" not in newserver.server_folders(root) and "rm " not in Path(os.environ["DOCKER_LOG"]).read_text(),
        )
        r = subprocess.run(
            [sys.executable, "-m", "supply_crate.newserver", "remove", root, "--server", "nope"],
            check=False,
            capture_output=True,
            text=True,
        )
        self.check("CLI remove: unknown server", r.returncode == 1 and "no server" in r.stdout, r.stdout)

    def test_08_manager_api(self):
        global base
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
            except OSError:  # not listening yet
                time.sleep(0.1)
        try:
            st, j = call("GET", "/api/worlds?exclude=beta")
            self.check(
                "API worlds",
                st == 200
                and any(s["id"] == "server:alpha" for s in j["sources"])
                and not any(s["id"] == "server:beta" for s in j["sources"]),
                j,
            )
            st, j = call(
                "POST",
                "/api/servers/beta/import",
                {"source": "folder:Archive/OldHost/instances/abc123/server/ShooterGame/Saved:ScorchedEarth_P"},
            )
            self.check("API import: other map refused", st == 400 and "ScorchedEarth_P" in j["error"], j)
            st, j = call(
                "POST",
                "/api/servers/beta/import",
                {"source": "server:alpha", "warnMinutes": 0, "copyMods": True, "startAfter": False},
            )
            self.check("API import: job started", st == 202 and j["job"]["action"] == "import", j)
            job = wait_job("beta")
            self.check(
                "API import: job ran stop.sh then the import",
                job["exitCode"] == 0 and "Import finished" in job["log"] and "stays stopped" in job["log"],
                job["log"],
            )
            self.check(
                "API import: mods copied",
                launchline.read_env_file(os.path.join(beta, "server.env"))["GAME_MOD_IDS"] == "111111,222222",
            )
            self.check(
                "API import: recorded in admin log",
                "imported a world: server:alpha" in Path(os.path.join(beta, "manager-admin.log")).read_text(),
            )
            st, j = call("POST", "/api/servers/alpha/remove", {"confirm": "wrong"})
            self.check(
                "API remove: needs the name typed",
                st == 400 and "Type the server's name" in j["error"] and os.path.isdir(alpha),
                j,
            )
            st, j = call("POST", "/api/servers/alpha/remove", {"confirm": "alpha", "warnMinutes": 0})
            self.check("API remove: job started", st == 202 and j["job"]["action"] == "remove", j)
            job = wait_job("alpha")
            self.check(
                "API remove: done, folder in Archive",
                job["exitCode"] == 0
                and "Nothing was deleted" in job["log"]
                and not os.path.exists(alpha)
                and any(n.startswith("alpha-removed-") for n in os.listdir(arch)),
                job["log"],
            )
            st, j = call("GET", "/api/servers")
            self.check("API remove: server no longer listed", not any(s["id"] == "alpha" for s in j["servers"]))
            st, j = call("GET", "/api/new-server")
            body = {
                "name": "Imported One",
                "map": "TheIsland",
                "world": "server:beta",
                "adminPassword": "Import3dAdm",
                "ports": {k: j["ports"][k] for k in ("game", "query", "rcon")},
            }
            st, j = call("POST", "/api/new-server", dict(body, dryRun=True))
            self.check(
                "API wizard dry run with a world",
                st == 200 and j["problems"] == [] and j["plan"]["world"] == "server:beta",
                j,
            )
            st, j = call("POST", "/api/new-server", body)
            self.check(
                "API wizard create with a world -> import job",
                st == 201 and j["job"] and j["job"]["action"] == "import",
                j,
            )
            job = wait_job("Imported-One")
            nd = os.path.join(root, "Imported-One")
            self.check(
                "API wizard: world imported before any start",
                job["exitCode"] == 0
                and "World imported" in job["log"]
                and Path(os.path.join(nd, backups.ARKS, "TheIsland.ark")).read_bytes()[2:7] == b"alpha",
                job["log"],
            )  # beta's current world: the copy of alpha's imported through the API above
            self.check(
                "API wizard: README mentions the imported world",
                "imported from" in Path(os.path.join(nd, "README.md")).read_text(),
            )
        finally:
            proc.terminate()
            proc.wait()
