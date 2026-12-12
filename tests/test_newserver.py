"""Tests for newserver.py (new-server wizard) and the manager's /api/new-server.

Builds a throwaway servers folder with a fake `docker` on PATH and a fake /proc/net.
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
from typing import Any

from supply_crate import launchline, newserver
from supply_crate import rcon as rconlib

from .support import REPO, CheckCase, Sandbox, free_port

DOCKER = r"""#!/bin/bash
echo "$*" >> "$DOCKER_LOG"
case "$1" in
  ps)
    [ -n "$DOCKER_FAIL_PS" ] && exit 1
    if [ "$2" = "-a" ]; then
      case "$*" in *Names*) for n in $FAKE_NAMES; do echo "$n"; done;; esac
    else
      case "$*" in *Ports*) echo "$FAKE_PORTS";; esac
    fi
    exit 0;;
  inspect) echo exited; exit 0;;
  *) exit 0;;
esac
"""
TPL = Path(os.path.join(REPO, "templates/server/compose.yaml")).read_text()
GUS = (
    "; my notes\r\n[ServerSettings]\r\nServerAdminPassword=oldadmin\r\nDifficultyOffset=1.000000\r\nRCONPort=7780\r\n"
    "ServerAdminPassword=dupe\r\nActiveMods=609380111,1814953878\r\nCustomThing=keep me\r\n\r\n[SessionSettings]\r\n"
    "SessionName=Island Server\r\nPort=7777\r\n\r\n[/Script/Engine.GameSession]\r\nMaxPlayers=42\r\n\r\n[MessageOfTheDay]\r\nMessage=Hi\r\n"
)

sandbox: Sandbox
tmp: str
meminfo: str  # a fake /proc/meminfo
root: str  # the servers folder
uni: str  # the island server, the source for copied settings
s: dict[str, int]  # the ports suggested before any new server exists
base: dict[str, Any]  # a valid new-server request
mport: int
base_url: str


def setUpModule():
    global sandbox, tmp, meminfo, root, mport, base_url
    sandbox = Sandbox()
    os.environ["PYTHONPATH"] = REPO  # the module command lines below run `python3 -m supply_crate.…`
    tmp = tempfile.mkdtemp()
    bin_ = os.path.join(tmp, "bin")
    os.makedirs(bin_)
    Path(os.path.join(bin_, "docker")).write_text(DOCKER)
    os.chmod(os.path.join(bin_, "docker"), 0o755)
    os.environ["PATH"] = bin_ + ":" + os.environ["PATH"]
    os.environ["DOCKER_LOG"] = os.path.join(tmp, "docker.log")
    os.environ["FAKE_PORTS"] = "0.0.0.0:9000->9000/tcp, :::9000->9000/tcp"

    # fake /proc/net: something on this PC listens on UDP 7783 and TCP 27025 (LISTEN), and has an outgoing TCP from 7793
    fake_proc = os.path.join(tmp, "proc")
    pn = os.path.join(fake_proc, "net")
    os.makedirs(pn)
    hdr = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
    Path(os.path.join(pn, "udp")).write_text(
        hdr + f"   1: 00000000:{7783:04X} 00000000:0000 07 00000000:00000000 00:00000000 00000000  1000        0 1\n"
    )
    Path(os.path.join(pn, "tcp")).write_text(
        hdr
        + f"   1: 00000000:{27025:04X} 00000000:0000 0A 00000000:00000000 00:00000000 00000000  1000        0 1\n"
        + f"   2: 0100007F:{7793:04X} 0100007F:1F90 01 00000000:00000000 00:00000000 00000000  1000        0 1\n"
    )
    Path(os.path.join(pn, "udp6")).write_text(hdr)
    Path(os.path.join(pn, "tcp6")).write_text(hdr)
    meminfo = os.path.join(fake_proc, "meminfo")
    os.environ["ARK_PROC"] = fake_proc
    root = os.path.join(tmp, "ArkServers", "Servers")
    os.makedirs(os.path.join(tmp, "ArkServers", "Archive"))
    os.symlink(REPO, os.path.join(tmp, "ArkServers", "ark-server-manager"))  # same layout as a real install
    mport = free_port()
    base_url = f"http://127.0.0.1:{mport}"


def fresh_root():
    """The servers folder with only the four existing servers, and the fake PC as it was (every test starts here)."""
    global uni, s, base
    os.environ["FAKE_NAMES"] = "ark-island ark-lost some-other-container"
    os.environ.pop("DOCKER_FAIL_PS", None)
    Path(meminfo).write_text("MemTotal: 32000000 kB\nMemAvailable:   20000000 kB\n")
    shutil.rmtree(root, ignore_errors=True)
    shutil.rmtree(os.path.join(tmp, "standalone"), ignore_errors=True)
    os.makedirs(root)
    uni = existing(
        "Island-Server",
        "Island Server",
        "ark-island",
        "island-server",
        7777,
        7779,
        7780,
        "LostIsland",
        env_extra="RCON_PORT=7780\nENABLE_CROSSPLAY=false\n",
        gus=GUS,
    )
    # the 7779/7780 overlap with a game+2 slot is real: the island server uses them for query/RCON
    existing(
        "Lost-Island-Server", "Lost Island Server", "ark-lost", "lost-island-server", 7787, 27018, 7790, "LostIsland"
    )
    existing("Genesis-2", "Genesis 2", "ark-genesis-2", "genesis-2", 7791, 27019, 27029, "Gen2")
    existing("Crystal", "Crystal Isles", "ark-crystal", "crystal", 7781, 27016, 27026, "CrystalIsles")
    os.makedirs(os.path.join(root, "not-a-server"))  # no compose.yaml: ignored
    s = newserver.suggest_ports(root)
    base = {
        "name": "Ragnarok Server",
        "map": "Ragnarok",
        "adminPassword": "Adm1nPassw0rd",
        "joinPassword": "",
        "ports": {"game": s["game"], "query": s["query"], "rcon": s["rcon"]},
    }


def create_first_server() -> str:
    """Create the first new server (from `base`, with a join password and a mod) and return its folder."""
    path: str = newserver.create(root, dict(base, joinPassword="join123", mods="731604991"), log=lambda *_: None)[
        "path"
    ]
    return path


def tearDownModule():
    shutil.rmtree(tmp, ignore_errors=True)
    sandbox.restore()


def read_raw(path):
    """A file's text with its line endings exactly as stored (no \\r\\n -> \\n translation)."""
    with open(path, newline="") as f:
        return f.read()


def existing(folder, session, ctr, project, game, query, rcon, mapname, env_extra="", gus=None):
    d = os.path.join(root, folder)
    os.makedirs(os.path.join(d, "config"))
    c = (
        TPL.replace("name: my-ark-server", f"name: {project}")
        .replace("container_name: ark-my-server", f"container_name: {ctr}")
        .replace("SERVER_MAP: TheIsland", f"SERVER_MAP: {mapname}")
        .replace('GAME_CLIENT_PORT: "7777"', f'GAME_CLIENT_PORT: "{game}"')
        .replace('UDP_SOCKET_PORT: "7778"', f'UDP_SOCKET_PORT: "{game + 1}"')
        .replace('SERVER_LIST_PORT: "27015"', f'SERVER_LIST_PORT: "{query}"')
        .replace('RCON_PORT: "27020"', f'RCON_PORT: "{rcon}"')
        .replace("TZ: Etc/UTC", "TZ: Europe/Oslo")
        .replace('"7777:7777/udp"', f'"{game}:{game}/udp"')
        .replace('"7778:7778/udp"', f'"{game + 1}:{game + 1}/udp"')
        .replace('"27015:27015/udp"', f'"{query}:{query}/udp"')
        .replace('"27020:27020/tcp"', f'"{rcon}:{rcon}/tcp"')
    )
    Path(os.path.join(d, "compose.yaml")).write_text(c)
    Path(os.path.join(d, "server.env")).write_text(
        f"# Secrets for {session}\nSESSION_NAME={session}\nSERVER_PASSWORD=oldjoin\nADMIN_PASSWORD=oldadmin\nMAX_PLAYERS=42\n"
        f"GAME_MOD_IDS=609380111,1814953878\n\n# Launch options.\nDISABLE_BATTLEYE=true\nARK_EXTRA_OPTS=-ForceAllowCaveFlyers -newsaveformat\n{env_extra}"
    )
    Path(os.path.join(d, "config/GameUserSettings.ini")).write_text(gus or "[ServerSettings]\nRCONEnabled=True\n")
    Path(os.path.join(d, "config/Game.ini")).write_text("[/script/shootergame.shootergamemode]\nXPMultiplier=3.0\n")
    return d


def call(method, path, body=None, headers=None):
    req_ = urllib.request.Request(
        base_url + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers=dict({"Content-Type": "application/json"}, **(headers or {})),
    )
    try:
        with urllib.request.urlopen(req_, timeout=15) as r_:
            return r_.status, json.loads(r_.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def start_manager():
    """Run the manager on `mport` and wait until it answers."""
    proc = subprocess.Popen(
        [sys.executable, os.path.join(REPO, "ark-manager.py"), "--root", root, "--port", str(mport)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(50):
        try:
            urllib.request.urlopen(base_url + "/api/servers", timeout=1)
            break
        except OSError:  # not listening yet
            time.sleep(0.1)
    return proc


class NewServerTest(CheckCase):
    """The wizard. Each test starts with the same four servers (`fresh_root`) and makes its own new ones."""

    def setUp(self):
        fresh_root()

    def test_01_ports(self):
        used, ctrs, projs = newserver.taken(root)
        self.check(
            "taken: all four ports of every server",
            {7777, 7778, 7779, 7780, 7787, 7788, 27018, 7790, 27029} <= set(used),
            sorted(used),
        )
        self.check("taken: container and project names", "ark-island" in ctrs and "lost-island-server" in projs)
        hp = newserver.host_ports()
        self.check("host ports: UDP bound + TCP LISTEN + docker published", {7783, 27025, 9000} <= hp, sorted(hp))
        self.check("host ports: outgoing TCP connection is not 'in use'", 7793 not in hp)
        self.check(
            "suggest: skips server ports and ports in use (7783 busy -> 7785)", (s["game"], s["raw"]) == (7785, 7786), s
        )
        self.check(
            "suggest: query/RCON pair 2701x/2702x, skipping 27025 in use", (s["query"], s["rcon"]) == (27017, 27027), s
        )
        self.check(
            "port problems: suggested ports are fine",
            newserver.port_problems(root, s["game"], s["query"], s["rcon"]) == [],
        )
        pp = newserver.port_problems(root, 7779, 27015, 27015)
        self.check("port problems: clash with another server", any("used by Island-Server" in x for x in pp), pp)
        self.check("port problems: query = RCON", any("same as" in x for x in pp), pp)
        pp = newserver.port_problems(root, 7789, 27050, 27051)  # 7790 is Lost Island's RCON port
        self.check(
            "port problems: game+1 clash is caught",
            any("raw socket port (game+1) 7790 is already used by Lost-Island-Server" in x for x in pp),
            pp,
        )
        pp = newserver.port_problems(root, 7783, 27050, 27051)
        self.check("port problems: in use on this PC", any("in use on this PC" in x for x in pp), pp)
        pp = newserver.port_problems(root, 80, 27050, 27051)
        self.check("port problems: low port refused", any("1024" in x for x in pp), pp)
        pp = newserver.port_problems(root, 27049, 27050, 27051)
        self.check("port problems: game+1 = query refused", any("same as" in x for x in pp), pp)

    def test_02_validation(self):
        p, pr = newserver.plan(root, base)
        self.check("plan: valid request has no problems", pr == [], pr)
        self.check(
            "plan: folder and container from the name",
            (p["folder"], p["container"], p["project"])
            == ("Ragnarok-Server", "ark-ragnarok-server", "ragnarok-server"),
            p,
        )
        bad: list[tuple[dict[str, Any], str]] = [
            ({"name": ""}, "Give the server a name"),
            ({"name": 'Bad "quote"'}, "can't contain"),
            ({"folder": "Island-Server"}, "already a folder"),
            ({"folder": "island-server"}, "already a folder"),
            ({"folder": "not-a-server"}, "already a folder"),
            ({"folder": "../escape"}, "letters, numbers"),
            ({"folder": "Archive"}, "already a folder"),
            ({"adminPassword": ""}, "Set an admin password"),
            ({"adminPassword": "has space"}, "no spaces"),
            ({"joinPassword": "x?y"}, "no spaces"),
            ({"joinPassword": "Adm1nPassw0rd"}, "different admin password"),
            ({"mods": "123abc"}, "isn't a Steam Workshop"),
            ({"map": "The Island"}, "map name"),
            ({"mapModId": "abc"}, "mod ID"),
            ({"copyFrom": "nope"}, "no such server"),
            ({"ports": {"game": 7787, "query": 27050, "rcon": 27051}}, "used by Lost-Island-Server"),
        ]
        for change, want in bad:
            _, pr = newserver.plan(root, dict(base, **change))
            self.check(f"plan refuses {change}", any(want in x for x in pr), pr)
        existing_ctr = dict(base, folder="Some-Other-Container")
        os.environ["FAKE_NAMES"] = "ark-island ark-some-other-container"
        _, pr = newserver.plan(root, existing_ctr)
        self.check("plan: refuses a container name Docker already has", any("Docker container" in x for x in pr), pr)
        os.environ["FAKE_NAMES"] = "ark-island ark-lost some-other-container"
        p, pr = newserver.plan(
            root,
            dict(base, mods="https://steamcommunity.com/sharedfiles/filedetails/?id=731604991, 731604991\n1404697612"),
        )
        self.check(
            "plan: Workshop links accepted, duplicates dropped", p["mods"] == ["731604991", "1404697612"], p["mods"]
        )
        p, pr = newserver.plan(
            root,
            dict(
                base,
                map="Caballus_P",
                mapModId="https://steamcommunity.com/sharedfiles/filedetails/?id=1679826889",
                mods="731604991,1679826889",
            ),
        )
        self.check(
            "plan: mod map's mod goes first, once",
            p["mods"] == ["1679826889", "731604991"] and pr == [],
            (p["mods"], pr),
        )
        p, pr = newserver.plan(root, dict(base, copyFrom="Island-Server"))
        self.check(
            "plan: copying without a mod list takes the source's mods",
            p["mods"] == ["609380111", "1814953878"],
            p["mods"],
        )
        p, pr = newserver.plan(root, dict(base, copyFrom="Island-Server", mods=""))
        self.check("plan: an empty mod list given stays empty", p["mods"] == [], p["mods"])

    def test_03_create_with_game_defaults(self):
        d = create_first_server()
        self.check("create: folder made", os.path.isdir(d) and os.path.basename(d) == "Ragnarok-Server")
        for f in (
            "compose.yaml",
            "server.env",
            "config/GameUserSettings.ini",
            "config/Game.ini",
            "start.sh",
            "stop.sh",
            "README.md",
        ):
            self.check(f"create: has {f}", os.path.isfile(os.path.join(d, f)))
        self.check("create: data/ made by us (not by Docker as root)", os.path.isdir(os.path.join(d, "data")))
        self.check(
            "create: start/stop executable",
            os.access(os.path.join(d, "start.sh"), os.X_OK) and os.access(os.path.join(d, "stop.sh"), os.X_OK),
        )
        self.check(
            "create: wrappers identical to templates/server",
            all(
                Path(os.path.join(d, x)).read_text() == Path(os.path.join(REPO, "templates/server", x)).read_text()
                for x in ("start.sh", "stop.sh")
            ),
        )
        self.check(
            "create: server.env private (0600)", (os.stat(os.path.join(d, "server.env")).st_mode & 0o777) == 0o600
        )
        self.check("create: no leftover temp folder", not [x for x in os.listdir(root) if x.startswith(".new-")])
        env = launchline.container_env(d)
        self.check(
            "compose+env read back by launchline",
            (
                env["SERVER_MAP"],
                env["GAME_CLIENT_PORT"],
                env["UDP_SOCKET_PORT"],
                env["SERVER_LIST_PORT"],
                env["RCON_PORT"],
            )
            == ("Ragnarok", str(s["game"]), str(s["raw"]), str(s["query"]), str(s["rcon"])),
            env,
        )
        self.check(
            "server.env values",
            (
                env["SESSION_NAME"],
                env["SERVER_PASSWORD"],
                env["ADMIN_PASSWORD"],
                env["GAME_MOD_IDS"],
                env["MAX_PLAYERS"],
            )
            == ("Ragnarok Server", "join123", "Adm1nPassw0rd", "731604991", "70"),
            env,
        )
        self.check("container name", launchline.container_name(d) == "ark-ragnarok-server")
        port, pw, save = rconlib.server_info(d)
        self.check(
            "rcon.py finds the RCON port and admin password",
            (port, pw) == (s["rcon"], "Adm1nPassw0rd") and save.as_posix().endswith("SavedArks/Ragnarok.ark"),
        )
        comp = Path(os.path.join(d, "compose.yaml")).read_text()
        self.check(
            "compose: ports list is exactly the four ports",
            comp.count(":")
            and all(
                f'"{a}:{a}/{pr}"' in comp
                for a, pr in ((s["game"], "udp"), (s["raw"], "udp"), (s["query"], "udp"), (s["rcon"], "tcp"))
            )
            and "27020:27020" not in comp
            and "7777:7777" not in comp,
        )
        self.check(
            "compose: TZ and PUID taken from existing servers", "TZ: Europe/Oslo" in comp and 'PUID: "1000"' in comp
        )
        self.check("compose: project name", "\nname: ragnarok-server\n" in comp)
        gus = Path(os.path.join(d, "config/GameUserSettings.ini")).read_text()
        self.check(
            "default GUS: session name, RCON on, max players 70",
            "SessionName=Ragnarok Server" in gus and "RCONEnabled=True" in gus and "MaxPlayers=70" in gus,
            gus,
        )
        self.check("default GUS: no other server's password in it", "oldadmin" not in gus)
        used2, _, _ = newserver.taken(root)
        self.check("new server's ports are now taken", used2.get(s["game"]) == "Ragnarok-Server")
        n2 = newserver.suggest_ports(root)
        self.check("next suggestion moves on", n2["game"] != s["game"] and n2["query"] != s["query"], n2)
        try:
            newserver.create(root, base, log=lambda *_: None)
            self.check("create twice refused", False)
        except newserver.NewServerError as e:
            self.check("create twice refused (ports and folder)", "already" in str(e), str(e))
        self.check("refused create leaves nothing behind", not [x for x in os.listdir(root) if x.startswith(".new-")])

    def test_04_new_server_runs_on_its_own(self):
        """The wrappers find the repo and start.sh works without the manager."""
        d = create_first_server()
        proj = os.path.join(tmp, "standalone", "ArkServers")
        os.makedirs(os.path.join(proj, "Servers"))
        os.symlink(REPO, os.path.join(proj, "ark-server-manager"))
        shutil.copytree(d, os.path.join(proj, "Servers", "Ragnarok-Server"))
        open(os.environ["DOCKER_LOG"], "w").close()
        env_run = dict(os.environ)
        env_run.pop("ARK_MANAGER_DIR", None)
        r = subprocess.run(
            ["./start.sh"],
            check=False,
            cwd=os.path.join(proj, "Servers", "Ragnarok-Server"),
            capture_output=True,
            text=True,
            env=env_run,
            timeout=60,
        )
        dl = Path(os.environ["DOCKER_LOG"]).read_text()
        self.check(
            "standalone ./start.sh: finds the repo and runs docker compose up",
            r.returncode == 0 and "compose up -d" in dl and "update --restart unless-stopped ark-ragnarok-server" in dl,
            r.stdout + r.stderr + dl,
        )
        r = subprocess.run(
            ["./stop.sh"],
            check=False,
            cwd=os.path.join(proj, "Servers", "Ragnarok-Server"),
            capture_output=True,
            text=True,
            env=env_run,
            timeout=60,
        )
        self.check(
            "standalone ./stop.sh works (not running -> says so)",
            r.returncode == 0 and "not running" in r.stdout,
            r.stdout + r.stderr,
        )
        r = subprocess.run(
            [sys.executable, "-m", "supply_crate.launchline", "check", d], check=False, capture_output=True, text=True
        )
        self.check("launchline check passes on a new server (no world yet)", r.returncode == 0, r.stdout)

    def test_05_create_copying_settings(self):
        create_first_server()
        n2 = newserver.suggest_ports(root)  # the ports after the first new server
        req = dict(
            base,
            name="Island Two",
            map="TheIsland",
            copyFrom="Island-Server",
            adminPassword="NewAdmin99",
            joinPassword="",
            ports=dict(zip(("game", "query", "rcon"), (n2["game"], n2["query"], n2["rcon"]), strict=False)),
        )
        p = newserver.create(root, req, log=lambda *_: None)
        d2 = p["path"]
        gus = read_raw(os.path.join(d2, "config/GameUserSettings.ini"))
        self.check(
            "copy: INI comments, unknown keys and other sections kept",
            "; my notes" in gus
            and "CustomThing=keep me" in gus
            and "[MessageOfTheDay]" in gus
            and "DifficultyOffset=1.000000" in gus,
            gus,
        )
        self.check(
            "copy: old admin password replaced, duplicate dropped",
            "oldadmin" not in gus and "dupe" not in gus and gus.count("ServerAdminPassword=NewAdmin99") == 1,
            gus,
        )
        self.check(
            "copy: session name, RCON port, game port in INI updated",
            "SessionName=Island Two" in gus
            and f"RCONPort={n2['rcon']}" in gus
            and f"Port={n2['game']}" in gus
            and "Port=7777" not in gus,
            gus,
        )
        self.check("copy: ActiveMods follows the new mod list", "ActiveMods=609380111,1814953878" in gus)
        self.check(
            "copy: no join password line added when the source had none",
            "ServerPassword=" not in gus.replace("ServerAdminPassword", ""),
        )
        self.check("copy: Game.ini copied", "XPMultiplier=3.0" in Path(os.path.join(d2, "config/Game.ini")).read_text())
        env = launchline.read_env_file(os.path.join(d2, "server.env"))
        self.check(
            "copy: launch options, max players, extra keys copied",
            env.get("ARK_EXTRA_OPTS") == "-ForceAllowCaveFlyers -newsaveformat"
            and env.get("MAX_PLAYERS") == "42"
            and env.get("ENABLE_CROSSPLAY") == "false",
            env,
        )
        self.check(
            "copy: passwords are the new ones, not copied",
            env.get("ADMIN_PASSWORD") == "NewAdmin99" and env.get("SERVER_PASSWORD") == "",
            env,
        )
        self.check("copy: per-server keys (RCON_PORT) not copied into server.env", "RCON_PORT" not in env, env)
        self.check("copy: rcon.py uses the new RCON port", rconlib.server_info(d2)[0] == n2["rcon"])
        self.check("copy: map is the new one", launchline.container_env(d2)["SERVER_MAP"] == "TheIsland")
        self.check("copy: source server untouched", read_raw(os.path.join(uni, "config/GameUserSettings.ini")) == GUS)
        rd = Path(os.path.join(d2, "README.md")).read_text()
        self.check(
            "README: ports and copy source",
            str(n2["rcon"]) in rd and "copied from Island-Server" in rd and "never forward" in rd.lower(),
        )

    def test_06_copy_from_an_odd_compose_file(self):
        """Copy from a server whose compose.yaml has an odd layout -> standard compose, with a note."""
        odd = existing("Odd", "Odd one", "ark-odd", "odd", 7801, 27060, 27070, "TheIsland")
        with open(os.path.join(odd, "compose.yaml"), "a") as f:
            f.write("  other:\n    image: x\n    container_name: second\n")
        n3 = newserver.suggest_ports(root)
        p = newserver.create(root, dict(base, name="From Odd", copyFrom="Odd", ports=n3), log=lambda *_: None)
        self.check(
            "odd compose: falls back to the template, with a note",
            p["notes"] and "unusual layout" in p["notes"][0] and launchline.container_name(p["path"]) == "ark-from-odd",
            p["notes"],
        )

    def test_07_preflight(self):
        """The disk check is made independent of this machine's free space."""
        sandbox.setattr(newserver, "NEED_DISK_GB", 0)
        pf = newserver.preflight(root)
        self.check("preflight ok with 20 GB RAM free", pf["ok"] and (pf["ramFreeGB"] or 0) > 19, pf)
        Path(meminfo).write_text("MemAvailable:    4000000 kB\n")
        pf = newserver.preflight(root)
        self.check(
            "preflight refuses with 4 GB RAM free", not pf["ok"] and any("12 GB" in c["text"] for c in pf["checks"]), pf
        )
        Path(meminfo).write_text("MemAvailable:   20000000 kB\n")

    def test_08_command_line(self):
        r = subprocess.run(
            [sys.executable, "-m", "supply_crate.newserver", "ports", root], check=False, capture_output=True, text=True
        )
        self.check("CLI ports", r.returncode == 0 and "Suggested: game" in r.stdout, r.stdout + r.stderr)
        r = subprocess.run(
            [
                sys.executable,
                "-m",
                "supply_crate.newserver",
                "create",
                root,
                "--name",
                "CLI Server",
                "--map",
                "Fjordur",
                "--copy-from",
                "Lost-Island-Server",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.check(
            "CLI create (ports picked, password generated, mods from the copied server)",
            r.returncode == 0
            and os.path.isfile(os.path.join(root, "CLI-Server", "compose.yaml"))
            and launchline.read_env_file(os.path.join(root, "CLI-Server", "server.env")).get("GAME_MOD_IDS")
            == "609380111,1814953878",
            r.stdout + r.stderr,
        )

    def test_09_manager_api(self):
        proc = start_manager()
        try:
            st, j = call("GET", "/api/new-server")
            self.check(
                "API GET defaults",
                st == 200
                and j["ports"]["game"]
                and len(j["adminPassword"]) == 16
                and any(m["id"] == "Fjordur" for m in j["maps"])
                and any(x["id"] == "Island-Server" and x["mods"] for x in j["servers"])
                and "checks" in j["preflight"],
                j,
            )
            ports = {k: j["ports"][k] for k in ("game", "query", "rcon")}
            body = {"name": "Api Server", "map": "TheCenter", "adminPassword": "ApiAdmin1", "ports": ports}
            st, j2 = call("POST", "/api/new-server", dict(body, dryRun=True))
            self.check(
                "API dry run: no problems, folder suggested",
                st == 200 and j2["problems"] == [] and j2["plan"]["folder"] == "Api-Server",
                j2,
            )
            self.check("API dry run writes nothing", not os.path.exists(os.path.join(root, "Api-Server")))
            st, j2 = call("POST", "/api/new-server", dict(body, name="", dryRun=True))
            self.check("API dry run reports problems", st == 200 and any("name" in x for x in j2["problems"]), j2)
            st, j2 = call("POST", "/api/new-server", body, headers={"Origin": "http://evil.example"})
            self.check(
                "API create: cross-origin blocked", st == 403 and not os.path.exists(os.path.join(root, "Api-Server"))
            )
            st, j2 = call("POST", "/api/new-server", dict(body, folder="Lost-Island-Server"))
            self.check("API create refuses an existing folder", st == 400 and "already a folder" in j2["error"], j2)
            st, j2 = call("POST", "/api/new-server", body)
            self.check(
                "API create (no start) -> 201", st == 201 and j2["server"] == "Api-Server" and j2["job"] is None, j2
            )
            st, js = call("GET", "/api/servers")
            self.check(
                "new server listed by the manager",
                any(x["id"] == "Api-Server" and x["name"] == "Api Server" and x["canStart"] for x in js["servers"]),
                js,
            )
            st, jf = call("GET", "/api/servers/Api-Server/files")
            self.check(
                "editor can open the new server",
                st == 200 and "SESSION_NAME=Api Server" in jf["files"]["env"] and jf["warnings"] == [],
                jf,
            )
            self.check(
                "admin log records the creation",
                "created this server" in Path(os.path.join(root, "Api-Server", "manager-admin.log")).read_text(),
            )
        finally:
            proc.terminate()
            proc.wait()

    def test_10_api_preflight_refusal_and_start(self):
        """A manager whose docker can't list containers, then one that can."""
        os.environ["DOCKER_FAIL_PS"] = "1"
        proc = start_manager()
        try:
            st, j = call("GET", "/api/new-server")
            body = {
                "name": "Started One",
                "map": "TheIsland",
                "adminPassword": "StartAdm1n",
                "ports": {k: j["ports"][k] for k in ("game", "query", "rcon")},
                "start": True,
            }
            st, j2 = call("POST", "/api/new-server", body)
            self.check(
                "API create+start refused by preflight (409), nothing written",
                st == 409
                and j2.get("code") == "preflight"
                and j2["checks"]
                and not os.path.exists(os.path.join(root, "Started-One")),
                j2,
            )
            open(os.environ["DOCKER_LOG"], "w").close()
            st, j2 = call("POST", "/api/new-server", dict(body, startAnyway=True))
            self.check(
                "API create+start anyway -> 201 with a start job",
                st == 201 and j2["job"] and j2["job"]["action"] == "start",
                j2,
            )
            for _ in range(100):
                st, jj = call("GET", "/api/servers/Started-One/job")
                if jj["job"] and not jj["job"]["running"]:
                    break
                time.sleep(0.1)
            self.check(
                "first start ran ./start.sh (docker compose up)",
                jj["job"]["exitCode"] == 0 and "compose up -d" in Path(os.environ["DOCKER_LOG"]).read_text(),
                jj,
            )
            self.check(
                "first start logged in manager-last-action.log",
                "first start" in Path(os.path.join(root, "Started-One", "manager-last-action.log")).read_text(),
            )
        finally:
            proc.terminate()
            proc.wait()
            os.environ.pop("DOCKER_FAIL_PS", None)
