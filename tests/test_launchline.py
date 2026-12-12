"""Tests for launchline.py, the start.sh save-format guard and the manager's /launch API + save guard.

Builds throwaway server folders with a fake `docker` on PATH (top / exec / inspect / ps / compose).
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

from supply_crate import launchline

from .support import REPO, CheckCase, Sandbox, free_port

DOCKER = r"""#!/bin/bash
echo "$*" >> "$DOCKER_LOG"
case "$1" in
  top)     [ -n "$RUNNING" ] || exit 1; echo "PID COMMAND"; echo "11 steam-entrypoint"; [ -n "$GAME_PID" ] && echo "$GAME_PID ShooterGameServ"; exit 0;;
  exec)    [ -n "$RUNNING" ] && [ -n "$FAKE_CMDLINE" ] && cat "$FAKE_CMDLINE"; exit 0;;
  inspect) [ -n "$RUNNING" ] && echo running || echo exited; exit 0;;
  ps)      [ -n "$RUNNING" ] && printf 'ark-test\trunning\tUp 1 hour\n'; exit 0;;
  *)       exit 0;;
esac
"""

COMPOSE = """name: t
services:
  ark:
    image: hermsi/ark-server:latest
    container_name: ark-test
    env_file: server.env
    environment:
      PUID: "1000"
      SERVER_MAP: LostIsland
      GAME_CLIENT_PORT: "7787"
      UDP_SOCKET_PORT: "7788"
      SERVER_LIST_PORT: "27018"
      RCON_PORT: "7790"   # never forward
      BACKUP_ON_STOP: "true"
    volumes:
      - ./data:/app
"""
ENV = "SESSION_NAME=Lost Island Server\nSERVER_PASSWORD=joinpw\nADMIN_PASSWORD=adminpw\nMAX_PLAYERS=70\nGAME_MOD_IDS=1,2,3\n\nDISABLE_BATTLEYE=true\nARK_EXTRA_OPTS={opts}\n"
NEW_OPTS = "-ForceAllowCaveFlyers -EnableIdlePlayerKick -servergamelog -MinimumTimeBetweenInventoryRetrieval=3600 -newsaveformat"
want_url = (
    "LostIsland?RCONEnabled=True?RCONPort=7790?SessionName=Lost Island Server?Port=7787?QueryPort=27018"
    "?ServerPassword=joinpw?ServerAdminPassword=adminpw?MaxPlayers=70?GameModIds=1,2,3?listen"
)
argv = [
    "/app/server/ShooterGame/Binaries/Linux/ShooterGameServer",
    want_url,
    "-ForceAllowCaveFlyers",
    "-NoBattlEye",
    "-servergamelog",
]

sandbox: Sandbox
tmp: str
new: str  # a server with a new-format (version 11) world
old: str  # a server with a classic (version 9) world
odd: str  # a server with a version 10 world
none_: str  # a server without a world yet
proc: str  # a fake /proc


def setUpModule():
    global sandbox, tmp, proc
    sandbox = Sandbox()
    os.environ["PYTHONPATH"] = REPO  # the module command lines below run `python3 -m supply_crate.…`
    tmp = tempfile.mkdtemp()
    bin_ = os.path.join(tmp, "bin")
    os.makedirs(bin_)
    Path(os.path.join(bin_, "docker")).write_text(DOCKER)
    os.chmod(os.path.join(bin_, "docker"), 0o755)
    os.environ["PATH"] = bin_ + ":" + os.environ["PATH"]
    os.environ["DOCKER_LOG"] = os.path.join(tmp, "docker.log")
    proc = os.path.join(tmp, "proc")
    os.environ["ARK_PROC"] = proc


def fresh_servers():
    """Four new server folders, nothing running and an empty fake /proc (every test starts from this)."""
    global new, old, odd, none_
    for k in ("RUNNING", "GAME_PID", "FAKE_CMDLINE"):
        os.environ.pop(k, None)
    for folder in ("root", "proc"):
        shutil.rmtree(os.path.join(tmp, folder), ignore_errors=True)
    os.makedirs(os.path.join(tmp, "root"))
    os.makedirs(os.path.join(proc, "4242"))
    new = make_server("New", 11, NEW_OPTS)
    old = make_server("Old", 9, "-ForceAllowCaveFlyers -crossplay")
    odd = make_server("Odd", 10, "")
    none_ = make_server("NoWorld", 0, NEW_OPTS, world=False)


def tearDownModule():
    shutil.rmtree(tmp, ignore_errors=True)
    sandbox.restore()


def make_server(name, version, opts, world=True):
    srv = os.path.join(tmp, "root", name)
    arks = os.path.join(srv, launchline.ARKS)
    os.makedirs(arks)
    os.makedirs(os.path.join(srv, "config"))
    os.makedirs(os.path.join(srv, launchline.LOGS))
    Path(os.path.join(srv, "compose.yaml")).write_text(COMPOSE)
    Path(os.path.join(srv, "server.env")).write_text(ENV.format(opts=opts))
    Path(os.path.join(srv, "config/GameUserSettings.ini")).write_text("[ServerSettings]\n")
    Path(os.path.join(srv, "config/Game.ini")).write_text("[x]\n")
    for s in ("start.sh", "stop.sh"):  # same wrappers as templates/server
        shutil.copy(os.path.join(REPO, "templates/server", s), srv)
    if world:
        Path(os.path.join(arks, "LostIsland.ark")).write_bytes(version.to_bytes(2, "little") + os.urandom(4000))
    return srv


def write_logs(srv):
    """Game logs: an older one with the start line, a newer one without it and the current (empty) one."""
    logs = os.path.join(srv, launchline.LOGS)
    Path(os.path.join(logs, "ShooterGame-backup-2026.11.30-20.47.02.log")).write_text(
        '[2026.12.01-02.59.40:092][  0]ARK Version: 361.7\n[2026.12.01-03.02.10:178][  0]Commandline:  "LostIsland?SessionName=Lost Island Server?ServerAdminPassword=secret?listen" -NoBattlEye -newsaveformat\n'
    )
    time.sleep(0.05)
    Path(os.path.join(logs, "ShooterGame-backup-2026.12.01-20.08.02.log")).write_text(
        "[2026.12.02-03.10.04:000][  0]ARK Version: 361.7\n"
    )
    Path(os.path.join(logs, "ShooterGame.log")).write_text("")


def levels(srv, run=None):
    return {
        c["id"]: c["level"]
        for c in launchline.save_format_checks(launchline.world_info(srv), launchline.next_line(srv), run)
    }


class LaunchLineTest(CheckCase):
    """Launch lines and the save-format guard. Each test starts with fresh server folders (`fresh_servers`)."""

    def setUp(self):
        fresh_servers()

    def test_1_save_format(self):
        self.check(
            "save version 11 = new format",
            launchline.world_info(new)["format"] == "new" and launchline.world_info(new)["version"] == 11,
        )
        self.check("save version 9 = classic format", launchline.world_info(old)["format"] == "classic")
        self.check("save version 10 = unknown (not guessed)", launchline.world_info(odd)["format"] == "unknown")
        self.check("no world file", launchline.world_info(none_)["exists"] is False)

    def test_2_next_start_line(self):
        """No data/arkmanager yet -> built-in instance template; then an instance config."""
        nl = launchline.next_line(new)
        self.check("next line: map URL like the real log line", nl[0] == want_url, nl[0])
        self.check(
            "next line: switches (flags sorted, then options)",
            nl[1:]
            == [
                "-EnableIdlePlayerKick",
                "-ForceAllowCaveFlyers",
                "-NoBattlEye",
                "-newsaveformat",
                "-servergamelog",
                "-MinimumTimeBetweenInventoryRetrieval=3600",
            ],
            nl[1:],
        )
        self.check("compose comment after value is ignored", "RCONPort=7790?" in nl[0])
        # ENABLE_CROSSPLAY + -crossplay in extra opts -> only once; empty join password -> ?ServerPassword
        with open(os.path.join(old, "server.env"), "a") as f:
            f.write("ENABLE_CROSSPLAY=true\nSERVER_PASSWORD=\n")
        ol = launchline.next_line(old)
        self.check("crossplay only once", ol.count("-crossplay") == 1, ol)
        self.check("empty password -> bare ?ServerPassword", "?ServerPassword?" in ol[0], ol[0])
        # an instance config with extra arkmanager options and a cluster line
        am = os.path.join(old, launchline.AM_DIR, "instances")
        os.makedirs(am)
        Path(os.path.join(am, "main.cfg")).write_text("""arkserverroot="${ARK_SERVER_VOLUME}/server"   # path
ark_RCONEnabled="True"                     # Enable RCON
ark_RCONPort=${RCON_PORT}
ark_SessionName=${SESSION_NAME}
#ark_TotalConversionMod="496735411"
ark_Port=${GAME_CLIENT_PORT}
ark_QueryPort=${SERVER_LIST_PORT}
ark_MaxPlayers=${MAX_PLAYERS}
arkflag_PreventHibernation=true
arkopt_StructureDestructionTag=DestroySwampSnowStructures
[ -z "${CLUSTER_ID}" ] || arkopt_clusterid="${CLUSTER_ID}"
""")
        ol = launchline.next_line(old)
        self.check("instance config: commented line skipped", "TotalConversionMod" not in ol[0])
        self.check(
            "instance config: arkflag/arkopt included",
            "-PreventHibernation" in ol and "-StructureDestructionTag=DestroySwampSnowStructures" in ol,
            ol,
        )
        self.check("instance config: cluster line skipped when CLUSTER_ID empty", not any("clusterid" in a for a in ol))
        with open(os.path.join(old, "server.env"), "a") as f:
            f.write("CLUSTER_ID=mycluster\n")
        self.check(
            "instance config: cluster line used when CLUSTER_ID set",
            "-clusterid=mycluster" in launchline.next_line(old),
            launchline.next_line(old),
        )

    def test_3_running_line(self):
        """Fake docker top + /proc."""
        Path(os.path.join(proc, "4242", "cmdline")).write_bytes("\0".join(argv).encode() + b"\0")
        os.environ.update(RUNNING="1", GAME_PID="4242")
        run = launchline.running_line("ark-test")
        self.check("running line from /proc (spaces in server name kept)", run == argv[1:], run)
        shutil.rmtree(os.path.join(proc, "4242"))
        cmdfile = os.path.join(tmp, "cmdline")
        Path(cmdfile).write_bytes("\0".join(argv).encode() + b"\0")
        os.environ["FAKE_CMDLINE"] = cmdfile
        self.check(
            "running line via docker exec when /proc isn't readable", launchline.running_line("ark-test") == argv[1:]
        )
        os.environ.pop("GAME_PID")
        self.check("no game process yet -> None", launchline.running_line("ark-test") is None)
        os.environ.pop("RUNNING")

    def test_4_logged_line(self):
        write_logs(new)
        lg = launchline.logged_line(new)
        assert lg is not None
        self.check(
            "logged line: newest file that has it",
            lg and lg["file"] == "ShooterGame-backup-2026.11.30-20.47.02.log",
            lg,
        )
        self.check("logged line: counts newer logs without it", lg and lg["newer"] == 2, lg)
        self.check(
            "logged line: start time from the UTC stamp", lg and abs(lg["time"] - 1796094130) < 1, lg and lg["time"]
        )
        self.check(
            "logged line: quoted map URL kept whole",
            lg and lg["args"][0].startswith("LostIsland?SessionName=Lost Island Server?"),
            lg and lg["args"],
        )
        win = launchline.split_line(
            "LostIsland?listen?Port=7787?MaxPlayers=70 -ActiveEvent=vday -ForceAllowCaveFlyers -NoBattlEye -newsaveformat"
        )
        self.check(
            "Windows-style unquoted line splits",
            win[0] == "LostIsland?listen?Port=7787?MaxPlayers=70" and win[-1] == "-newsaveformat",
            win,
        )

    def test_5_mask_and_diff(self):
        write_logs(new)
        lg = launchline.logged_line(new)
        assert lg is not None
        m = launchline.masked(lg["args"])
        self.check("passwords hidden", "secret" not in " ".join(m) and "ServerAdminPassword=••••" in m[0], m)
        dd = launchline.diff(
            ["X?ServerAdminPassword=a?MaxPlayers=70?listen", "-NoBattlEye"],
            ["X?ServerAdminPassword=b?MaxPlayers=70?listen", "-NoBattlEye", "-newsaveformat"],
        )
        self.check("diff: added switch", any(x["what"] == "-newsaveformat" and x["from"] is None for x in dd), dd)
        self.check(
            "diff: changed password shown only as ••••",
            any(x["what"] == "ServerAdminPassword" and x["to"] == "••••" for x in dd)
            and "b" not in json.dumps([x["to"] for x in dd]),
            dd,
        )
        self.check(
            "diff: case-insensitive, unchanged parts not listed",
            launchline.diff(["X?listen", "-NoBattlEye"], ["X?listen", "-nobattleye"]) == [],
        )

    def test_6_checks_and_command_line(self):
        self.check("new world + flag -> ok", levels(new) == {"newsave-ok": "ok"}, levels(new))
        Path(os.path.join(new, "server.env")).write_text(ENV.format(opts="-ForceAllowCaveFlyers"))
        self.check("new world, flag missing -> danger", levels(new).get("newsave-missing") == "danger", levels(new))
        self.check(
            "new world, running without flag -> danger",
            levels(new, ["LostIsland?listen", "-NoBattlEye"]).get("newsave-running") == "danger",
        )
        r = subprocess.run(
            [sys.executable, "-m", "supply_crate.launchline", "check", new], check=False, capture_output=True, text=True
        )
        self.check(
            "CLI check exits 3 and says why", r.returncode == 3 and "REFUSING TO START" in r.stdout, r.stdout + r.stderr
        )
        with open(os.path.join(old, "server.env"), "a") as f:
            f.write("ARK_EXTRA_OPTS=-newsaveformat\n")
        self.check(
            "classic world + flag -> warn (conversion is one way)",
            levels(old).get("newsave-convert") == "warn",
            levels(old),
        )
        r = subprocess.run(
            [sys.executable, "-m", "supply_crate.launchline", "check", old], check=False, capture_output=True, text=True
        )
        self.check("CLI check: warning doesn't block", r.returncode == 0 and "Note:" in r.stdout, r.stdout)
        self.check("no world yet -> info only", set(levels(none_).values()) == {"info"})
        self.check(
            "env guard: dropping the flag is refused",
            launchline.env_text_blocks_world(new, ENV.format(opts="-servergamelog")) is not None,
        )
        self.check(
            "env guard: keeping it is fine", launchline.env_text_blocks_world(new, ENV.format(opts=NEW_OPTS)) is None
        )
        self.check(
            "env guard: classic world never refused", launchline.env_text_blocks_world(old, "ARK_EXTRA_OPTS=\n") is None
        )

    def test_7_start_sh_refuses_an_unloadable_world(self):
        os.environ["ARK_MANAGER_DIR"] = REPO
        Path(os.path.join(new, "server.env")).write_text(ENV.format(opts="-ForceAllowCaveFlyers"))  # flag dropped
        open(os.environ["DOCKER_LOG"], "w").close()
        r = subprocess.run(["bash", os.path.join(new, "start.sh")], check=False, capture_output=True, text=True)
        self.check(
            "start.sh refuses without -newsaveformat",
            r.returncode == 1
            and "Not started" in r.stdout
            and "compose" not in Path(os.environ["DOCKER_LOG"]).read_text(),
            r.stdout + r.stderr,
        )
        r = subprocess.run(
            ["bash", os.path.join(new, "start.sh")],
            check=False,
            capture_output=True,
            text=True,
            env=dict(os.environ, ARK_SKIP_LAUNCH_CHECK="1"),
        )
        self.check(
            "start.sh: ARK_SKIP_LAUNCH_CHECK=1 overrides",
            r.returncode == 0 and "compose up" in Path(os.environ["DOCKER_LOG"]).read_text(),
            r.stdout + r.stderr,
        )
        Path(os.path.join(new, "server.env")).write_text(ENV.format(opts=NEW_OPTS))
        open(os.environ["DOCKER_LOG"], "w").close()
        r = subprocess.run(["bash", os.path.join(new, "start.sh")], check=False, capture_output=True, text=True)
        self.check(
            "start.sh starts when the flag is there",
            r.returncode == 0 and "compose up" in Path(os.environ["DOCKER_LOG"]).read_text(),
            r.stdout + r.stderr,
        )
        env_file = Path(os.path.join(new, "server.env"))
        kept = env_file.read_text()
        env_file.unlink()
        open(os.environ["DOCKER_LOG"], "w").close()
        r = subprocess.run(["bash", os.path.join(new, "start.sh")], check=False, capture_output=True, text=True)
        env_file.write_text(kept)
        self.check(
            "start.sh says so when server.env is missing",
            r.returncode == 1
            and "no server.env" in r.stdout
            and "compose" not in Path(os.environ["DOCKER_LOG"]).read_text(),
            r.stdout + r.stderr,
        )

    def test_8_manager_api(self):
        global port
        write_logs(new)
        port = free_port()
        mgr = subprocess.Popen(
            [
                sys.executable,
                os.path.join(REPO, "ark-manager.py"),
                "--root",
                os.path.join(tmp, "root"),
                "--port",
                str(port),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            for _ in range(50):
                try:
                    call("/api/servers")
                    break
                except OSError:
                    time.sleep(0.1)
            st, rep = call("/api/servers/New/launch")
            self.check(
                "API /launch",
                st == 200
                and rep["world"]["format"] == "new"
                and rep["next"]["text"].startswith('"LostIsland?')
                and "adminpw" not in json.dumps(rep),
                (st, rep),
            )
            self.check(
                "API /launch: stopped -> logged line shown",
                rep["running"] is None and rep["logged"] and rep["logged"]["newer"] == 2,
                rep.get("logged"),
            )
            os.environ.update(RUNNING="1", GAME_PID="4242")
            os.makedirs(os.path.join(proc, "4242"), exist_ok=True)
            Path(os.path.join(proc, "4242", "cmdline")).write_bytes("\0".join(argv).encode() + b"\0")
            mgr.terminate()
            mgr.wait()
            mgr = subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    f"import sys; sys.argv=['ark-manager.py','--root',{os.path.join(tmp, 'root')!r},'--port','{port}']; "
                    f"sys.path.insert(0,{REPO!r}); import runpy; runpy.run_path({os.path.join(REPO, 'ark-manager.py')!r}, run_name='__main__')",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            for _ in range(50):
                try:
                    call("/api/servers")
                    break
                except OSError:
                    time.sleep(0.1)
            st, rep = call("/api/servers/New/launch")
            self.check(
                "API /launch: running line + danger (running without the flag)",
                st == 200 and rep["running"] and any(c["id"] == "newsave-running" for c in rep["checks"]),
                [c["id"] for c in rep.get("checks", [])],
            )
            self.check(
                "API /launch: pending changes listed",
                any(x["what"] == "-newsaveformat" for x in rep["pending"]),
                rep["pending"],
            )
            os.environ.pop("RUNNING")
            os.environ.pop("GAME_PID")
            st, f = call("/api/servers/New/files")
            bad = f["files"]["env"].replace(" -newsaveformat", "")
            st, j = call("/api/servers/New/files", "PUT", {"files": {"env": bad}, "base": {"env": f["files"]["env"]}})
            self.check(
                "API save refuses dropping -newsaveformat", st == 409 and j.get("code") == "newsaveformat", (st, j)
            )
            self.check(
                "…and leaves server.env untouched",
                Path(os.path.join(new, "server.env")).read_text() == f["files"]["env"],
            )
            st, j = call(
                "/api/servers/New/files",
                "PUT",
                {"files": {"env": bad}, "base": {"env": f["files"]["env"]}, "allowSaveFormat": True},
            )
            self.check(
                "API save with allowSaveFormat goes through (with backup)",
                st == 200 and "-newsaveformat" not in Path(os.path.join(new, "server.env")).read_text(),
                (st, j),
            )
            st, j = call("/api/servers/Old/files", "PUT", {"files": {"env": "ARK_EXTRA_OPTS=\n"}, "base": {}})
            self.check("API save on a classic world isn't blocked", st == 200, (st, j))
        finally:
            mgr.terminate()
            mgr.wait()


port: int


def call(path, method="GET", body=None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())
