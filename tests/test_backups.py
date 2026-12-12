"""Tests for backups.py: listing, full / world-only / settings restores, undo, Back up now, and refusals.

Builds a throwaway server folder with a fake `docker` on PATH and an arkmanager-style backup archive.
"""

import hashlib
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path
from typing import cast

from supply_crate import backups

from .support import REPO, CheckCase, Sandbox, write_program

WORLD_SIZE = 3_000_000
log: list[str] = []
L = log.append

sandbox: Sandbox
tmp: str
srv: str
arks: str
backup_dir: str  # the backup archives, copied into the server folder
orig: dict[str, str]  # the world folder's files and their hashes before any restore


def make_archive(path):
    """Same layout as arkmanager's backups: <time>/LostIsland.ark, profiles, tribes, SaveGames/, INIs."""
    top = "2026-12-01_21.05.42"
    files = {
        "LostIsland.ark": os.urandom(WORLD_SIZE),
        "76561198000000011.arkprofile": b"p1",
        "76561198000000012.arkprofile": b"p2",
        "1000000001.arktribe": b"t1",
        "Game.ini": b"[x]",
        "GameUserSettings.ini": b"[ServerSettings]\nXP=99\n",
        "SaveGames/ImmersiveTamingSettings.sav": b"mod",
    }
    with tarfile.open(path, "w:bz2") as t:
        for name, data in files.items():
            ti = tarfile.TarInfo(f"{top}/{name}")
            ti.size = len(data)
            ti.mtime = time.time()
            t.addfile(ti, io.BytesIO(data))


def h(p):
    return hashlib.md5(Path(p).read_bytes(), usedforsecurity=False).hexdigest()


def snap(srv):
    out = {}
    for root in (os.path.join(srv, backups.ARKS), os.path.join(srv, backups.SAVEGAMES)):
        for r, _, fs in os.walk(root):
            for f in fs:
                out[os.path.relpath(os.path.join(r, f), srv)] = h(os.path.join(r, f))
    return out


def setUpModule():
    global sandbox, tmp, srv, arks, backup_dir
    sandbox = Sandbox()
    os.environ["PYTHONPATH"] = REPO  # the module command lines below run `python3 -m supply_crate.…`
    tmp = tempfile.mkdtemp()
    bin_ = os.path.join(tmp, "bin")
    write_program(
        bin_,
        "docker",
        '#!/bin/bash\n[ -n "$DOCKER_FAIL" ] && exit 1\n[ "$1" = ps ] && [ -n "$RUNNING" ] && echo ark-test\nexit 0\n',
    )
    os.environ["PATH"] = bin_ + ":" + os.environ["PATH"]
    srv = os.path.join(tmp, "Srv")
    arks = os.path.join(srv, backups.ARKS)
    # the backup archives, made once and copied into each fresh server folder
    backup_dir = os.path.join(tmp, "archives")
    bd = os.path.join(backup_dir, "2026-12-01")
    os.makedirs(bd)
    make_archive(os.path.join(bd, "main.2026-12-01_21.05.42.tar.bz2"))
    # tiny backup (no world), and a malicious one with ../ paths and a wrong map
    tiny = os.path.join(bd, "main.2026-12-01_09.00.00.tar.bz2")
    with tarfile.open(tiny, "w:bz2") as t:
        d = b"x"
        ti = tarfile.TarInfo("2026-12-01_09.00.00/Game.ini")
        ti.size = 1
        t.addfile(ti, io.BytesIO(d))
    evil = os.path.join(bd, "main.2026-12-01_08.00.00.tar.bz2")
    with tarfile.open(evil, "w:bz2") as t:
        for name, data in [
            ("x/../../../../escape.ark", b"E"),
            ("x/TheIsland.ark", os.urandom(300000)),
            ("/abs/LostIsland.ark", b"A"),
        ]:
            ti = tarfile.TarInfo(name)
            ti.size = len(data)
            t.addfile(ti, io.BytesIO(data))


def fresh_server():
    """The server folder as it was before any restore: its world, old saves, backups and a settings backup."""
    global orig
    shutil.rmtree(srv, ignore_errors=True)
    os.makedirs(arks)
    os.makedirs(os.path.join(srv, "config"))
    Path(os.path.join(srv, "compose.yaml")).write_text(
        "services:\n  ark:\n    container_name: ark-test\n    environment:\n      SERVER_MAP: LostIsland\n"
    )
    Path(os.path.join(srv, "server.env")).write_text("SESSION_NAME=T\nADMIN_PASSWORD=x\n")
    Path(os.path.join(srv, "config/GameUserSettings.ini")).write_text("[ServerSettings]\nXP=1\n")
    Path(os.path.join(srv, "config/Game.ini")).write_text("[x]\n")
    # current world: distinct content
    Path(os.path.join(arks, "LostIsland.ark")).write_bytes(b"CURRENT-WORLD" * 1000)
    Path(os.path.join(arks, "111.arkprofile")).write_bytes(b"current-player")
    Path(os.path.join(arks, "999.arktribe")).write_bytes(b"current-tribe")
    Path(os.path.join(arks, "LostIsland_AntiCorruptionBackup.bak")).write_bytes(b"ANTI" * 100)
    Path(os.path.join(arks, "LostIsland_FailedAndRestored.bak")).write_bytes(b"FAILED")
    Path(os.path.join(arks, "LostIsland_08.02.2026_11.30.22.ark")).write_bytes(b"DATED-WORLD" * 100)
    Path(os.path.join(arks, "LostIsland.tmp")).write_bytes(b"partial")
    os.utime(os.path.join(arks, "LostIsland.tmp"), (time.time() - 3600,) * 2)
    os.makedirs(os.path.join(srv, backups.SAVEGAMES))
    Path(os.path.join(srv, backups.SAVEGAMES, "mod.sav")).write_bytes(b"current-mod")
    shutil.copytree(backup_dir, os.path.join(srv, backups.BACKUP_DIR))
    cb = os.path.join(srv, "config-backups", "2026-11-30-10-00-00")
    os.makedirs(cb)
    Path(os.path.join(cb, "GameUserSettings.ini")).write_text("[ServerSettings]\nXP=5\n")
    orig = snap(srv)


def tearDownModule():
    shutil.rmtree(tmp, ignore_errors=True)
    sandbox.restore()


class RestoreTest(CheckCase):
    """Listing, refusals, restores and undo on one server folder, rebuilt for each test (`fresh_server`)."""

    def setUp(self):
        fresh_server()

    def test_1_list(self):
        items = backups.list_items(srv)
        ids = {i["id"]: i for i in items}
        self.check(
            "list: real backup present + restorable",
            ids["backup:2026-12-01/main.2026-12-01_21.05.42.tar.bz2"]["restorable"] is True,
        )
        self.check(
            "list: tiny backup not restorable",
            ids["backup:2026-12-01/main.2026-12-01_09.00.00.tar.bz2"]["restorable"] is False,
        )
        self.check("list: dated save world-only", ids["save:LostIsland_08.02.2026_11.30.22.ark"]["scope"] == "world")
        self.check(
            "list: FailedAndRestored not restorable", ids["bak:LostIsland_FailedAndRestored.bak"]["restorable"] is False
        )
        self.check("list: settings backup", ids["settings:2026-11-30-10-00-00"]["note"] == "GameUserSettings.ini")
        self.check("list: newest first", [i["time"] for i in items] == sorted([i["time"] for i in items], reverse=True))
        cw = backups.current_world(srv)
        self.check(
            "current world + 2 warnings? (FailedAndRestored only; tmp older)",
            cw["exists"] and len(cw["warnings"]) == 1,
            cw["warnings"],
        )

    def test_2_refusals_change_nothing(self):
        os.environ["RUNNING"] = "1"
        try:
            backups.restore(srv, "backup:2026-12-01/main.2026-12-01_21.05.42.tar.bz2", L)
            self.check("refuses while running", False)
        except backups.BackupError as e:
            self.check("refuses while running", "running" in str(e))
        del os.environ["RUNNING"]
        os.environ["DOCKER_FAIL"] = "1"
        try:
            backups.restore(srv, "backup:2026-12-01/main.2026-12-01_21.05.42.tar.bz2", L)
            self.check("refuses when docker can't be asked", False)
        except backups.BackupError as e:
            self.check("refuses when docker can't be asked", "Docker" in str(e))
        del os.environ["DOCKER_FAIL"]
        self.check("nothing changed by refusals", snap(srv) == orig)
        for bad in (
            "bak:LostIsland_FailedAndRestored.bak",
            "backup:2026-12-01/main.2026-12-01_09.00.00.tar.bz2",
            "save:../../etc/passwd",
            "backup:../../x",
        ):
            try:
                backups.restore(srv, bad, L)
                self.check(f"refuses {bad}", False)
            except backups.BackupError:
                self.check(f"refuses {bad}", True)
        try:
            backups.restore(srv, "backup:2026-12-01/main.2026-12-01_08.00.00.tar.bz2", L)
            self.check("evil/wrong-map archive refused", False)
        except backups.BackupError as e:
            self.check(
                "evil/wrong-map archive refused, nothing changed",
                "doesn't contain" in str(e) and snap(srv) == orig,
                str(e),
            )
        self.check(
            "no file escaped the staging folder", not any(f == "escape.ark" for r, _, fs in os.walk(tmp) for f in fs)
        )
        self.check(
            "no staging leftovers",
            not any(n.startswith(".staging") for n in os.listdir(os.path.join(srv, backups.ASIDE_DIR))),
        )

    def test_3_full_restore_and_undo(self):
        backups.restore(srv, "backup:2026-12-01/main.2026-12-01_21.05.42.tar.bz2", L)
        now = snap(srv)
        self.check("full: world is the backup's", os.path.getsize(os.path.join(arks, "LostIsland.ark")) == WORLD_SIZE)
        self.check(
            "full: players/tribes replaced",
            "ARKS/111.arkprofile" not in now and any(k.endswith("76561198000000011.arkprofile") for k in now),
        )
        self.check(
            "full: SaveGames replaced",
            any(k.endswith("ImmersiveTamingSettings.sav") for k in now) and not any(k.endswith("mod.sav") for k in now),
        )
        self.check(
            "full: .bak/.tmp moved aside, dated save kept",
            not os.path.exists(os.path.join(arks, "LostIsland_AntiCorruptionBackup.bak"))
            and not os.path.exists(os.path.join(arks, "LostIsland.tmp"))
            and os.path.exists(os.path.join(arks, "LostIsland_08.02.2026_11.30.22.ark")),
        )
        self.check(
            "full: INIs in the archive NOT restored",
            Path(os.path.join(srv, "config/GameUserSettings.ini")).read_text() == "[ServerSettings]\nXP=1\n",
        )
        self.check(
            "full: perms open for the container",
            oct(os.stat(os.path.join(arks, "LostIsland.ark")).st_mode & 0o777) == "0o666",
        )
        asides = [i for i in backups.list_items(srv) if i["kind"] == "aside"]
        self.check(
            "full: one undo point listed, full scope",
            len(asides) == 1 and asides[0]["scope"] == "full" and asides[0]["restorable"],
            asides,
        )
        time.sleep(1.1)
        backups.restore(srv, asides[0]["id"], L)
        now = snap(srv)
        want = {k: v for k, v in orig.items() if not k.endswith((".bak", ".tmp"))}
        got = {k: v for k, v in now.items() if not k.endswith((".bak", ".tmp"))}
        self.check("undo: world, players, tribes, SaveGames identical to before", got == want, set(got) ^ set(want))

    def test_4_world_only_restore_and_undo(self):
        before = snap(srv)
        backups.restore(srv, "save:LostIsland_08.02.2026_11.30.22.ark", L)
        now = snap(srv)
        self.check(
            "world-only: world = dated save",
            h(os.path.join(arks, "LostIsland.ark")) == h(os.path.join(arks, "LostIsland_08.02.2026_11.30.22.ark")),
        )
        self.check(
            "world-only: players/tribes/SaveGames untouched",
            {k: v for k, v in now.items() if k.endswith((".arkprofile", ".arktribe", ".sav"))}
            == {k: v for k, v in before.items() if k.endswith((".arkprofile", ".arktribe", ".sav"))},
        )
        wa = next(i for i in backups.list_items(srv) if i["kind"] == "aside")
        self.check("world-only undo point is world-only", wa["scope"] == "world", wa)
        time.sleep(1.1)
        backups.restore(srv, wa["id"], L)
        self.check(
            "world-only undo: world back, players untouched",
            snap(srv)["data/server/ShooterGame/Saved/SavedArks/LostIsland.ark"]
            == before["data/server/ShooterGame/Saved/SavedArks/LostIsland.ark"]
            and {k: v for k, v in snap(srv).items() if k.endswith(".arkprofile")}
            == {k: v for k, v in before.items() if k.endswith(".arkprofile")},
        )

    def test_5_restore_anti_corruption_bak(self):
        backups.restore(srv, "bak:LostIsland_AntiCorruptionBackup.bak", L)
        self.check(
            ".bak restore works even though the .bak itself is moved aside",
            Path(os.path.join(arks, "LostIsland.ark")).read_bytes() == b"ANTI" * 100,
        )

    def test_6_back_up_now(self):
        Path(os.path.join(arks, "LostIsland.ark")).write_bytes(b"NEWWORLD" * 50000)
        out = backups.create(srv, L)
        it = next(i for i in backups.list_items(srv) if i["id"].endswith(os.path.basename(out)))
        self.check("create: listed + restorable", it["restorable"] and it["scope"] == "full", it)
        with tarfile.open(out) as tf:
            names = tf.getnames()
        self.check(
            "create: arkmanager layout (<time>/LostIsland.ark, profiles, SaveGames, INIs)",
            any(n.endswith("/LostIsland.ark") for n in names)
            and any(n.endswith(".arkprofile") for n in names)
            and any("/SaveGames/" in n for n in names)
            and any(n.endswith("/Game.ini") for n in names),
            names,
        )
        Path(os.path.join(arks, "LostIsland.ark")).write_bytes(b"OTHER")
        time.sleep(1.1)
        backups.restore(srv, it["id"], L)
        self.check(
            "create round trip restores the same world",
            Path(os.path.join(arks, "LostIsland.ark")).read_bytes() == b"NEWWORLD" * 50000,
        )
        os.unlink(os.path.join(arks, "LostIsland.ark"))
        try:
            backups.create(srv, L)
            self.check("create refuses with no world", False)
        except backups.BackupError:
            self.check("create refuses with no world", True)

    def test_7_settings_restore(self):
        res = cast("backups.SettingsRestored", backups.restore(srv, "settings:2026-11-30-10-00-00", L))
        self.check(
            "settings restored", Path(os.path.join(srv, "config/GameUserSettings.ini")).read_text().endswith("XP=5\n")
        )
        self.check(
            "settings: previous kept",
            Path(os.path.join(srv, res["previous"], "GameUserSettings.ini")).read_text().endswith("XP=1\n"),
        )

    def test_8_command_line(self):
        r = subprocess.run(
            [sys.executable, "-m", "supply_crate.backups", "list", srv], check=False, capture_output=True, text=True
        )
        self.check("CLI list works", r.returncode == 0 and "Current world" in r.stdout, r.stderr)
        r = subprocess.run(
            [sys.executable, "-m", "supply_crate.backups", "restore", srv, "save:nope.ark"],
            check=False,
            capture_output=True,
            text=True,
        )
        self.check("CLI error exits 1 with message", r.returncode == 1 and "ERROR" in r.stdout)


fs: str
fbd: str


def fmt_archive(name, world):
    p = os.path.join(fbd, name)
    with tarfile.open(p, "w:bz2") as t:
        top = name.split(".", 1)[1].rsplit(".tar", 1)[0]
        for n, data in ((f"{top}/1.arkprofile", b"p"), (f"{top}/LostIsland.ark", world + os.urandom(300000))):
            ti = tarfile.TarInfo(n)
            ti.size = len(data)
            t.addfile(ti, io.BytesIO(data))


class SaveFormatTest(CheckCase):
    """Does the backup's world fit the launch options? (-newsaveformat worlds only load with it)"""

    @classmethod
    def setUpClass(cls):
        global fs, fbd
        fs = os.path.join(tmp, "Fmt")
        farks = os.path.join(fs, backups.ARKS)
        os.makedirs(farks)
        os.makedirs(os.path.join(fs, "config"))
        Path(os.path.join(fs, "compose.yaml")).write_text(
            "services:\n  ark:\n    container_name: ark-fmt\n    environment:\n      SERVER_MAP: LostIsland\n"
        )
        Path(os.path.join(fs, "server.env")).write_text("SESSION_NAME=F\nADMIN_PASSWORD=x\nARK_EXTRA_OPTS=-crossplay\n")
        v11, v9 = (11).to_bytes(2, "little") + b"w" * 5000, (9).to_bytes(2, "little") + b"c" * 5000
        Path(os.path.join(farks, "LostIsland.ark")).write_bytes(v9)
        Path(os.path.join(farks, "LostIsland_01.12.2026_10.00.00.ark")).write_bytes(v11)
        fbd = os.path.join(fs, backups.BACKUP_DIR, "2026-12-01")
        os.makedirs(fbd)
        fmt_archive("main.2026-12-01_11.00.00.tar.bz2", v11)
        fmt_archive("main.2026-12-01_12.00.00.tar.bz2", v9)

    def test_1_format_check(self):
        c = backups.format_check(fs, "backup:2026-12-01/main.2026-12-01_11.00.00.tar.bz2")
        self.check(
            "format: new-format world in an archive, launch without -newsaveformat -> mismatch",
            c["format"] == "new" and c["version"] == 11 and c["match"] is False and "crash-loops" in c["text"],
            c,
        )
        c = backups.format_check(fs, "backup:2026-12-01/main.2026-12-01_12.00.00.tar.bz2")
        self.check(
            "format: classic world, launch without the switch -> fits",
            c["format"] == "classic" and c["match"] is True and not c["text"],
            c,
        )
        c = backups.format_check(fs, "save:LostIsland_01.12.2026_10.00.00.ark")
        self.check("format: dated save read directly", c["format"] == "new" and c["match"] is False, c)
        fresh_server()  # the main server folder, with its settings backup
        self.check(
            "format: settings backups aren't checked",
            backups.format_check(srv, "settings:2026-11-30-10-00-00")["match"] is True,
        )

    def test_2_restore_matches_format(self):
        log.clear()
        backups.restore(fs, "backup:2026-12-01/main.2026-12-01_11.00.00.tar.bz2", L, match_format=True)
        env = Path(os.path.join(fs, "server.env")).read_text()
        self.check(
            "restore + match: -newsaveformat added, other options kept",
            "ARK_EXTRA_OPTS=-crossplay -newsaveformat" in env,
            env,
        )
        self.check(
            "restore + match: old server.env kept",
            any(
                os.path.isfile(os.path.join(fs, "config-backups", d, "server.env"))
                for d in os.listdir(os.path.join(fs, "config-backups"))
            ),
        )
        self.check("restore + match: logged", any("added -newsaveformat" in line for line in log), log)
        c = backups.format_check(fs, "backup:2026-12-01/main.2026-12-01_12.00.00.tar.bz2")
        self.check(
            "format: classic world but launch has -newsaveformat -> mismatch (one-way conversion)",
            c["match"] is False and "one way" in c["text"],
            c,
        )
        backups.restore(fs, "backup:2026-12-01/main.2026-12-01_12.00.00.tar.bz2", L, match_format=True)
        self.check(
            "restore + match: -newsaveformat removed for a classic world",
            "ARK_EXTRA_OPTS=-crossplay\n" in Path(os.path.join(fs, "server.env")).read_text(),
        )
        before = Path(os.path.join(fs, "server.env")).read_text()
        backups.restore(fs, "backup:2026-12-01/main.2026-12-01_11.00.00.tar.bz2", L)
        self.check(
            "restore without match leaves server.env alone", Path(os.path.join(fs, "server.env")).read_text() == before
        )
        r = subprocess.run(
            [
                sys.executable,
                "-m",
                "supply_crate.backups",
                "format",
                fs,
                "backup:2026-12-01/main.2026-12-01_12.00.00.tar.bz2",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.check("CLI format", r.returncode == 0 and "classic save format" in r.stdout, r.stdout + r.stderr)


ds: str
outside: str


class DeleteUndoPointsTest(CheckCase):
    """Deleting undo points (and nothing else). Each test starts with three undo points and a link."""

    def setUp(self):
        global ds, outside
        ds = os.path.join(tmp, "Del")
        outside = os.path.join(tmp, "Outside")
        for folder in (ds, outside):
            shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(os.path.join(ds, backups.ARKS))
        os.makedirs(os.path.join(ds, "config"))
        Path(os.path.join(ds, "compose.yaml")).write_text(
            "services:\n  ark:\n    container_name: ark-del\n    environment:\n      SERVER_MAP: LostIsland\n"
        )
        Path(os.path.join(ds, backups.ARKS, "LostIsland.ark")).write_bytes(b"current")
        for st in ("2026-12-01_10.00.00", "2026-12-02_10.00.00", "2026-12-03_10.00.00"):
            p = os.path.join(ds, backups.ASIDE_DIR, st)
            os.makedirs(p)
            Path(os.path.join(p, "LostIsland.ark")).write_bytes(b"x" * 1000)
            Path(os.path.join(p, "1.arkprofile")).write_bytes(b"p")
        os.makedirs(outside)
        Path(os.path.join(outside, "LostIsland.ark")).write_bytes(b"keep me")
        os.symlink(outside, os.path.join(ds, backups.ASIDE_DIR, "2026-11-30_10.00.00"))

    def test_1_delete_one(self):
        ids = [i["id"] for i in backups.list_items(ds) if i["kind"] == "aside"]
        self.check("delete: undo points listed", len(ids) == 4, ids)
        log.clear()
        r = backups.delete_undo_points(ds, ["aside:2026-12-01_10.00.00"], L)
        self.check(
            "delete: one undo point removed",
            not os.path.exists(os.path.join(ds, backups.ASIDE_DIR, "2026-12-01_10.00.00"))
            and r["deleted"] == ["2026-12-01_10.00.00"]
            and r["freed"] >= 1000,
            r,
        )
        self.check(
            "delete: current world untouched",
            Path(os.path.join(ds, backups.ARKS, "LostIsland.ark")).read_bytes() == b"current",
        )
        self.check(
            "delete: noted in HISTORY.txt and the log",
            "deleted undo point 2026-12-01_10.00.00"
            in Path(os.path.join(ds, backups.ASIDE_DIR, "HISTORY.txt")).read_text()
            and any("Deleted undo point" in line for line in log),
        )

    def test_2_refusals(self):
        for bad, word in (
            (["save:LostIsland.ark"], "Only undo points"),
            (["aside:nope"], "no longer exists"),
            (["aside:2026-11-30_10.00.00"], "isn't an undo-point folder"),
        ):
            try:
                backups.delete_undo_points(ds, bad, L)
                self.check(f"delete refuses {bad}", False)
            except backups.BackupError as e:
                self.check(f"delete refuses {bad}", word in str(e), str(e))
        self.check(
            "delete: link target outside untouched",
            Path(os.path.join(outside, "LostIsland.ark")).read_bytes() == b"keep me",
        )
        try:
            backups.delete_undo_points(ds, ["aside:2026-12-02_10.00.00", "aside:nope"], L)
            self.check("delete: all-or-nothing check first", False)
        except backups.BackupError:
            self.check(
                "delete: nothing deleted when one id is bad",
                os.path.isdir(os.path.join(ds, backups.ASIDE_DIR, "2026-12-02_10.00.00")),
            )

    def test_3_command_line_deletes_several(self):
        os.unlink(os.path.join(ds, backups.ASIDE_DIR, "2026-11-30_10.00.00"))
        r = subprocess.run(
            [
                sys.executable,
                "-m",
                "supply_crate.backups",
                "delete",
                ds,
                "aside:2026-12-01_10.00.00",
                "aside:2026-12-02_10.00.00",
                "aside:2026-12-03_10.00.00",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        self.check(
            "CLI delete several",
            r.returncode == 0
            and "Freed" in r.stdout
            and not [i for i in backups.list_items(ds) if i["kind"] == "aside"],
            r.stdout + r.stderr,
        )
