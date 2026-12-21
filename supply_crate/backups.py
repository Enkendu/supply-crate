"""World and settings backups for one server folder: list, create, restore. Python 3 standard library only.

Used by the manager (Backups page) and handy from a terminal (run from the repo folder):
    python3 -m supply_crate.backups list    <server-folder>
    python3 -m supply_crate.backups create  <server-folder>
        back up the saved world (save first if the server is running)
    python3 -m supply_crate.backups restore <server-folder> <id> [--match-format]
        world restores need the server stopped
    python3 -m supply_crate.backups format  <server-folder> <id>   # save format of a backup's world vs. launch options
    python3 -m supply_crate.backups delete  <server-folder> <id>…  # permanently delete undo points (aside:… ids only)

--match-format: after a world restore, add or remove -newsaveformat in server.env so the launch options fit the
restored world (a world saved with -newsaveformat only loads with it), like importing a world does.

What can be restored (each item has an id like "backup:2026-12-01/main.2026-12-01_21.05.42.tar.bz2"):
  backup:   data/backup/<day>/*.tar.bz2      full: world + player profiles + tribes + mod data (arkmanager's
                                             backups and the ones made here; same format)
  aside:    saves-set-aside/<time>/          full: what a restore moved out of the way (the "undo" point)
  save:     SavedArks/<Map>_DD.MM.YYYY_*.ark world only: ARK's own dated copies
  bak:      SavedArks/<Map>_*Backup.bak      world only: ARK's anti-corruption / new-launch copies
  settings: config-backups/<time>/           INI files / server.env saved by the settings editor

A world restore never deletes anything. It first prepares and checks the chosen backup, then moves the
current world (and ARK's .bak/.tmp recovery files, which ARK would otherwise load instead) into
saves-set-aside/<time>/, then puts the backup in place. World-only restores keep the current players and tribes.
"""

import contextlib
import datetime
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Literal, NotRequired, TypeAlias, TypedDict

from . import StrPath, launchline

SAVED = Path("data", "server", "ShooterGame", "Saved")
ARKS = SAVED / "SavedArks"
SAVEGAMES = SAVED / "SaveGames"
BACKUP_DIR = Path("data", "backup")
ASIDE_DIR = "saves-set-aside"
CONFIG_BACKUPS = "config-backups"
PLAYER_EXT = (".arkprofile", ".profilebak", ".arktribe", ".tribebak")
SETTINGS_FILES = {
    "GameUserSettings.ini": str(Path("config", "GameUserSettings.ini")),
    "Game.ini": str(Path("config", "Game.ini")),
    "server.env": "server.env",
    "PlayersJoinNoCheckList.txt": str(
        Path("data", "server", "ShooterGame", "Binaries", "Linux", "PlayersJoinNoCheckList.txt")
    ),
    "AllowedCheaterSteamIDs.txt": str(Path("data", "server", "ShooterGame", "Saved", "AllowedCheaterSteamIDs.txt")),
}
BAK_KINDS = {
    "AntiCorruptionBackup": "ARK's anti-corruption copy of the world",
    "NewLaunchBackup": "Copy ARK made when the server last started",
    "FailedAndRestored": "The save that FAILED to load (kept by ARK for diagnosis)",
}
TINY_BACKUP = 200 * 1024  # a world compresses to MBs; a backup this small has no world in it
Log: TypeAlias = Callable[[str], object]  # where progress messages go (print, or a job's log)


class BackupError(Exception):
    """A backup, restore or delete could not be done; the message is for the user."""

    pass


# ---------- helpers ----------
def _setting(folder: StrPath, name: str, default: str) -> str:
    """A value from server.env, else from compose.yaml (environment: NAME: value)."""
    try:
        with Path(folder, "server.env").open(encoding="utf-8") as f:
            for line in f:
                if line.startswith(name + "="):
                    return line.split("=", 1)[1].strip() or default
    except OSError:
        pass
    try:
        m = re.search(
            r"^\s*" + name + r"\s*:\s*\"?([^\"\n#]+)\"?",
            Path(folder, "compose.yaml").read_text(encoding="utf-8"),
            re.M,
        )
        if m:
            return m.group(1).strip()
    except OSError:
        pass
    return default


def map_name(folder: StrPath) -> str:
    """The server's map (SERVER_MAP), TheIsland by default."""
    return _setting(folder, "SERVER_MAP", "TheIsland")


def container_name(folder: StrPath) -> str | None:
    """container_name: from compose.yaml, or None."""
    try:
        m = re.search(
            r"^\s*container_name:\s*\"?([^\"\s]+)",
            Path(folder, "compose.yaml").read_text(encoding="utf-8"),
            re.M,
        )
        return m.group(1) if m else None
    except OSError:
        return None


def server_running(folder: StrPath) -> bool | None:
    """True / False, or None if docker can't be asked."""
    ctr = container_name(folder)
    try:
        r = subprocess.run(
            ["docker", "ps", "--format", "{{.Names}}"], check=False, capture_output=True, text=True, timeout=15
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return bool(ctr) and ctr in r.stdout.split()


def _stamp_time(text: str, fmt_re: str, fmt: str) -> float | None:
    """Unix time of the first FMT_RE match in TEXT, parsed with strptime FMT; None if there is none."""
    m = re.search(fmt_re, text)
    if not m:
        return None
    try:
        return datetime.datetime.strptime(m.group(0), fmt).timestamp()
    except ValueError:
        return None


def _dir_size(path: StrPath) -> int:
    """Total size in bytes of the files under PATH."""
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            with contextlib.suppress(OSError):
                total += Path(root, f).stat().st_size
    return total


def _now_stamp() -> str:
    """Local time as YYYY-MM-DD_HH.MM.SS, for folder and file names."""
    return datetime.datetime.now().strftime("%Y-%m-%d_%H.%M.%S")


# ---------- data shapes ----------
ItemKind = Literal["backup", "aside", "save", "bak", "settings"]
Scope = Literal["full", "world", "settings"]


class BackupItem(TypedDict):
    """One restorable thing on the Backups page.

    KIND: a backup archive, a world set aside by a restore (an undo point), ARK's dated save or .bak copy, or a
    settings backup. SCOPE: what restoring it puts back (world + players, the world only, or settings files).
    """

    id: str
    kind: ItemKind
    scope: Scope
    name: str
    time: float
    size: int
    restorable: bool
    note: str


class CurrentWorld(TypedDict):
    """The map's world file: whether it exists, its time and size, and warnings about leftover files."""

    map: str
    file: str
    exists: bool
    warnings: list[str]
    time: NotRequired[float]
    size: NotRequired[int]


class Deleted(TypedDict):
    """What delete_undo_points removed: the undo points' names and the bytes freed."""

    deleted: list[str]
    freed: int


class FormatCheck(TypedDict):
    """Whether a backup's world fits the next start's launch options; TEXT explains a mismatch."""

    scope: Scope
    match: bool
    format: NotRequired[launchline.FormatName]
    version: NotRequired[int | None]
    launchHas: NotRequired[bool]
    text: NotRequired[str]


class SettingsRestored(TypedDict):
    """The settings files put back, and the folder with the versions they replaced."""

    restored: list[str]
    previous: str


class WorldReplaced(TypedDict):
    """The undo point holding the world that was replaced (None when there was no world)."""

    aside: str | None


# ---------- listing ----------
def current_world(folder: StrPath) -> CurrentWorld:
    """The map's world file: whether it exists, its time and size, and warnings about leftover files."""
    mp = map_name(folder)
    arks = Path(folder, ARKS)
    out: CurrentWorld = {"map": mp, "file": f"{mp}.ark", "exists": False, "warnings": []}
    try:
        st = (arks / f"{mp}.ark").stat()
        out["exists"], out["time"], out["size"] = True, st.st_mtime, st.st_size
    except OSError:
        pass
    try:
        tmp = (arks / f"{mp}.tmp").stat()
        if not out["exists"] or tmp.st_mtime > out["time"]:
            out["warnings"].append(
                f"{mp}.tmp is newer than the world file: a save was cut off at some point. "
                "The world file itself is the last complete save; the .tmp is harmless."
            )
    except OSError:
        pass
    if (arks / f"{mp}_FailedAndRestored.bak").exists():
        out["warnings"].append(
            f"{mp}_FailedAndRestored.bak exists: ARK failed to load a world at some point and "
            "fell back to a copy. Check the world is the one you expect."
        )
    return out


def list_items(folder: StrPath) -> list[BackupItem]:
    """Everything restorable for this server, newest first."""
    mp = map_name(folder)
    items = [
        *_backup_archives(folder, mp),
        *_set_aside(folder, mp),
        *_ark_copies(folder, mp),
        *_settings_backups(folder),
    ]
    items.sort(key=lambda i: i["time"], reverse=True)
    return items


def _backup_archives(folder: StrPath, mp: str) -> list[BackupItem]:
    """The backup archives (full backups made by the manager or arkmanager)."""
    items: list[BackupItem] = []
    bdir = Path(folder, BACKUP_DIR)
    if bdir.is_dir():
        for root, _, files in os.walk(bdir):
            for f in files:
                if not f.endswith((".tar.bz2", ".tar.gz", ".tgz", ".tar")):
                    continue
                p = Path(root, f)
                st = p.stat()
                rel = str(p.relative_to(bdir))
                t = _stamp_time(f, r"\d{4}-\d{2}-\d{2}_\d{2}\.\d{2}\.\d{2}", "%Y-%m-%d_%H.%M.%S") or st.st_mtime
                tiny = st.st_size < TINY_BACKUP and not _archive_has_world(p, mp)
                items.append(
                    {
                        "id": "backup:" + rel,
                        "kind": "backup",
                        "scope": "full",
                        "name": f,
                        "time": t,
                        "size": st.st_size,
                        "restorable": not tiny,
                        "note": "Probably empty: no world file in it (made while there was no saved world)"
                        if tiny
                        else "World, player profiles, tribes, mod data and settings",
                    }
                )
    return items


def _set_aside(folder: StrPath, mp: str) -> list[BackupItem]:
    """The worlds that restores and imports moved aside (undo points)."""
    items: list[BackupItem] = []
    adir = Path(folder, ASIDE_DIR)
    if adir.is_dir():
        for p in adir.iterdir():
            name = p.name
            if name.startswith(".") or not p.is_dir():
                continue
            has_world = (p / f"{mp}.ark").is_file()
            # Undoing a world-only restore must stay world-only (that folder holds no player files).
            has_players = any(f.name.endswith(PLAYER_EXT) for f in p.iterdir())
            note = ""
            with contextlib.suppress(OSError), (p / "INFO.txt").open(encoding="utf-8") as f:
                note = f.readline().strip()
            t = _stamp_time(name, r"\d{4}-\d{2}-\d{2}_\d{2}\.\d{2}\.\d{2}", "%Y-%m-%d_%H.%M.%S") or p.stat().st_mtime
            items.append(
                {
                    "id": "aside:" + name,
                    "kind": "aside",
                    "scope": "full" if has_players else "world",
                    "name": name,
                    "time": t,
                    "size": _dir_size(p),
                    "restorable": has_world,
                    "note": (note or "World and players moved aside by a restore")
                    if has_world
                    else (note + " — no world file in it").strip(" —"),
                }
            )
    return items


def _ark_copies(folder: StrPath, mp: str) -> list[BackupItem]:
    """ARK's own copies of the world in SavedArks: dated saves and .bak files."""
    items: list[BackupItem] = []
    arks = Path(folder, ARKS)
    if arks.is_dir():
        for p in arks.iterdir():
            f = p.name
            if not p.is_file() or not f.startswith(mp + "_"):
                continue
            st = p.stat()
            rest = f[len(mp) + 1 :]
            if f.endswith(".ark") and re.fullmatch(r"\d{2}\.\d{2}\.\d{4}_\d{2}\.\d{2}\.\d{2}\.ark", rest):
                items.append(
                    {
                        "id": "save:" + f,
                        "kind": "save",
                        "scope": "world",
                        "name": f,
                        "time": st.st_mtime,
                        "size": st.st_size,
                        "restorable": True,
                        "note": "ARK's own dated copy of the world",
                    }
                )
            elif f.endswith(".bak") and rest[:-4] in BAK_KINDS:
                kind = rest[:-4]
                items.append(
                    {
                        "id": "bak:" + f,
                        "kind": "bak",
                        "scope": "world",
                        "name": f,
                        "time": st.st_mtime,
                        "size": st.st_size,
                        "restorable": kind != "FailedAndRestored",
                        "note": BAK_KINDS[kind],
                    }
                )
    return items


def _settings_backups(folder: StrPath) -> list[BackupItem]:
    """The settings backups in config-backups/."""
    items: list[BackupItem] = []
    cdir = Path(folder, CONFIG_BACKUPS)
    if cdir.is_dir():
        for p in cdir.iterdir():
            name = p.name
            files = _settings_files_in(p)
            if not files:
                continue
            t = None
            m = re.search(r"(\d{4})-(\d{2})-(\d{2})[-_](\d{2})[-.](\d{2})[-.](\d{2})", name)
            if m:
                t = datetime.datetime(*map(int, m.groups())).timestamp()  # type: ignore[arg-type]  # mypy cannot count *map() args
            t = t or p.stat().st_mtime
            size = sum(src.stat().st_size for src, _ in files)
            items.append(
                {
                    "id": "settings:" + name,
                    "kind": "settings",
                    "scope": "settings",
                    "name": name,
                    "time": t,
                    "size": size,
                    "restorable": True,
                    "note": ", ".join(sorted({Path(dst).name for _, dst in files})),
                }
            )
    return items


def _archive_has_world(path: StrPath, mp: str) -> bool:
    """Only used for small archives (cheap to read): does it contain <time>/<Map>.ark?"""
    try:
        with tarfile.open(path, "r:*") as tar:
            return any(m.isfile() and m.name.replace("\\", "/").rstrip("/").split("/")[-1] == f"{mp}.ark" for m in tar)
    except (tarfile.TarError, OSError):
        return False


def _settings_files_in(path: Path) -> list[tuple[Path, str]]:
    """[(source path, destination relative to the server folder)] for a config-backups entry."""
    out: list[tuple[Path, str]] = []
    if path.is_dir():
        out.extend(
            (path / f, SETTINGS_FILES[f])
            for f in sorted(p.name for p in path.iterdir())
            if f in SETTINGS_FILES and (path / f).is_file()
        )
    elif path.is_file():
        for known, dst in SETTINGS_FILES.items():
            if path.name.startswith(known):
                out.append((path, dst))
    return out


def find(folder: StrPath, item_id: str) -> BackupItem:
    """The backup item with this id; BackupError if it is gone."""
    for it in list_items(folder):
        if it["id"] == item_id:
            return it
    raise BackupError("That backup no longer exists. Reload the list.")


def item_path(folder: StrPath, it: BackupItem) -> Path:
    """Path of a backup item's file or folder."""
    kind, name = it["id"].split(":", 1)
    bases: dict[str, StrPath] = {
        "backup": BACKUP_DIR,
        "aside": ASIDE_DIR,
        "save": ARKS,
        "bak": ARKS,
        "settings": CONFIG_BACKUPS,
    }
    return Path(folder, bases[kind], name)


# ---------- deleting undo points ----------
def delete_undo_points(folder: StrPath, ids: Iterable[str], log: Log = print) -> Deleted:
    """Permanently delete undo points (saves-set-aside/<time>/).

    Nothing else can be deleted this way: every id must be an undo point that exists, and its folder must sit
    directly inside saves-set-aside/.
    """
    root = Path(os.path.realpath(Path(folder, ASIDE_DIR)))
    items = {it["id"]: it for it in list_items(folder) if it["kind"] == "aside"}
    todo = []
    for i in dict.fromkeys(ids):
        if not str(i).startswith("aside:"):
            raise BackupError("Only undo points can be deleted here.")
        it = items.get(i)
        if not it:
            raise BackupError("That undo point no longer exists. Reload the list.")
        p = Path(os.path.realpath(item_path(folder, it)))
        if p.parent != root or not p.is_dir() or item_path(folder, it).is_symlink():
            raise BackupError(f"Refusing to delete {it['name']}: it isn't an undo-point folder.")
        todo.append((it, p))
    freed, done = 0, []
    for it, p in todo:
        size = it["size"]
        shutil.rmtree(p)
        freed += size
        done.append(it["name"])
        log(f"Deleted undo point {it['name']} ({size / 1e6:.0f} MB).")
    if done:
        with (root / "HISTORY.txt").open("a", encoding="utf-8") as f:
            f.write(f"{_now_stamp()}  deleted undo point{'s' if len(done) > 1 else ''} {', '.join(done)}\n")
    return {"deleted": done, "freed": freed}


def undo_point_count(folder: StrPath) -> int:
    """How many undo points there are (real folders in saves-set-aside/), counted without reading them."""
    adir = Path(folder, ASIDE_DIR)
    try:
        return sum(1 for p in adir.iterdir() if not p.name.startswith(".") and p.is_dir() and not p.is_symlink())
    except OSError:
        return 0


def clean_up_undo_points(folder: StrPath, keep: int, log: Log = print) -> Deleted:
    """Delete all but the newest KEEP undo points (at least the newest one is always kept), as delete_undo_points.

    Only undo points: backups, ARK's copies, settings backups and the world itself are never touched.
    """
    asides = [  # newest first; a link is left alone (delete_undo_points would refuse it)
        it for it in list_items(folder) if it["kind"] == "aside" and not item_path(folder, it).is_symlink()
    ]
    old = asides[max(1, keep) :]
    if not old:
        return {"deleted": [], "freed": 0}
    return delete_undo_points(folder, [it["id"] for it in old], log)


# ---------- save format ----------
_FORMAT_CACHE: dict[tuple[str, float, int], launchline.SaveFormat] = {}


def world_format(folder: StrPath, it: BackupItem) -> launchline.SaveFormat:
    """{"format": "new"|"classic"|"unknown", "version"} of the world inside a backup item.

    Reads 2 bytes; for an archive it decompresses up to the world file (a few seconds for a big .tar.bz2), so
    results are cached.
    """
    mp = map_name(folder)
    src = item_path(folder, it)
    path = src / f"{mp}.ark" if it["kind"] == "aside" else src
    try:
        st = path.stat()
    except OSError:
        return {"format": "unknown", "version": None}
    key = (str(path), st.st_mtime, st.st_size)
    if key in _FORMAT_CACHE:
        return _FORMAT_CACHE[key]
    out: launchline.SaveFormat = {"format": "unknown", "version": None}
    if it["kind"] in ("save", "bak", "aside"):
        out = launchline.save_format(path) or out
    elif it["kind"] == "backup":
        try:
            with tarfile.open(path, "r:*") as tar:
                for m in tar:
                    parts = [p for p in m.name.replace("\\", "/").split("/") if p not in ("", ".")]
                    if m.isfile() and len(parts) == 2 and parts[1] == f"{mp}.ark":
                        with tar.extractfile(m) as f:  # type: ignore[union-attr]  # None only for non-files
                            head = f.read(2)
                        if len(head) == 2:
                            v = int.from_bytes(head, "little", signed=True)
                            out = {"version": v, "format": launchline.format_name(v)}
                        break
        except (tarfile.TarError, OSError, EOFError):
            pass
    _FORMAT_CACHE[key] = out
    return out


def format_check(folder: StrPath, item_id: str) -> FormatCheck:
    """Does the backup's world fit the launch options the next start will use? For the restore confirmation."""
    it = find(folder, item_id)
    if it["scope"] == "settings":
        return {"scope": "settings", "match": True}
    w = world_format(folder, it)
    has = launchline.has_flag(launchline.next_line(folder), launchline.NEWSAVE_FLAG)
    out: FormatCheck = {
        "scope": it["scope"],
        "format": w["format"],
        "version": w["version"],
        "launchHas": has,
        "match": True,
        "text": "",
    }
    if w["format"] == "new" and not has:
        out["match"] = False
        out["text"] = (
            f"This backup's world is in the new save format (version {w['version']}), but the launch "
            "options don't have -newsaveformat. Restored like that, the server can't load the world: "
            "it falls back to an older copy and crash-loops (start.sh refuses to start it)."
        )
    elif w["format"] == "classic" and has:
        out["match"] = False
        out["text"] = (
            f"This backup's world is in the classic save format (version {w['version']}), but the "
            "launch options have -newsaveformat. ARK would load it and convert it to the new "
            "format at its next save, for good (one way)."
        )
    elif w["format"] == "unknown":
        out["text"] = (
            "Couldn't read the save format of this backup's world. Check the Launch line page after restoring."
        )
    return out


# ---------- create ----------
def create(folder: StrPath, log: Log = print) -> Path:
    """Write data/backup/<day>/main.<time>.tar.bz2 (same layout as arkmanager's backups) from the saved world."""
    mp = map_name(folder)
    arks = Path(folder, ARKS)
    world = arks / f"{mp}.ark"
    if not world.is_file():
        raise BackupError(f"There is no saved world ({mp}.ark) to back up yet.")
    _wait_for_save(arks, mp, log)
    stamp = _now_stamp()
    day_dir = _writable_backup_dir(folder, stamp[:10])
    out = day_dir / f"main.{stamp}.tar.bz2"
    for attempt in (1, 2):
        before = world.stat().st_mtime
        fd, tmp_name = tempfile.mkstemp(dir=day_dir, prefix=".tmp-", suffix=".tar.bz2")
        os.close(fd)
        tmp = Path(tmp_name)
        try:
            _write_backup(tmp, folder, mp, stamp)
            if world.stat().st_mtime != before:
                raise BackupError("the world was saved again while the backup was being written")
            tmp.chmod(0o664)
            tmp.replace(out)
            size = out.stat().st_size
            log(f"Backup written: {out.relative_to(folder)} ({size / 1e6:.1f} MB)")
            return out
        except BackupError as e:
            tmp.unlink()
            if attempt == 2:
                raise
            log(f"Retrying: {e}.")
            _wait_for_save(arks, mp, log)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    raise BackupError("the backup could not be written")  # not reached: the last attempt returns or raises


def _writable_backup_dir(folder: StrPath, day: str) -> Path:
    """data/backup/<day>, made if needed. Raises BackupError if it can't be made or written to."""
    day_dir = Path(folder, BACKUP_DIR, day)
    try:
        day_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise BackupError(f"Can't create {day_dir}: {e}") from e
    if not os.access(day_dir, os.W_OK):
        raise BackupError(
            f"The manager can't write to {day_dir}. It must run as the same user as PUID in compose.yaml."
        )
    return day_dir


def _write_backup(path: Path, folder: StrPath, mp: str, stamp: str) -> None:
    """Write the backup archive PATH: the world, player profiles, tribes, SaveGames and the settings, in STAMP/."""
    arks = Path(folder, ARKS)
    with tarfile.open(path, "w:bz2") as tar:
        tar.add(arks / f"{mp}.ark", arcname=f"{stamp}/{mp}.ark")
        for f in sorted(p.name for p in arks.iterdir()):
            if f.endswith(PLAYER_EXT):
                tar.add(arks / f, arcname=f"{stamp}/{f}")
        sg = Path(folder, SAVEGAMES)
        if sg.is_dir():
            tar.add(sg, arcname=f"{stamp}/SaveGames")
        for name in ("GameUserSettings.ini", "Game.ini"):
            p = Path(folder, "config", name)
            if p.is_file():
                tar.add(p, arcname=f"{stamp}/{name}")


def _wait_for_save(arks: StrPath, mp: str, log: Log, quiet_secs: float = 10, max_wait: float = 120) -> None:
    """Wait while ARK is writing a save (<Map>.tmp changed in the last few seconds)."""
    tmp = Path(arks, f"{mp}.tmp")
    start, said = time.time(), False
    while time.time() - start < max_wait:
        try:
            age = time.time() - tmp.stat().st_mtime
        except OSError:
            return
        if age >= quiet_secs:
            return
        if not said:
            log("A save is being written; waiting for it to finish...")
            said = True
        time.sleep(2)
    raise BackupError("ARK kept writing a save for 2 minutes. Try again in a moment.")


# ---------- restore ----------
def restore(
    folder: StrPath, item_id: str, log: Log = print, match_format: bool = False
) -> SettingsRestored | WorldReplaced:
    """Restore a backup item: settings files, or the world (the server must be stopped).

    With MATCH_FORMAT, a world restore also makes -newsaveformat in server.env fit the restored world.
    """
    it = find(folder, item_id)
    if not it["restorable"]:
        raise BackupError(f"{it['name']} can't be restored: {it['note']}")
    if it["scope"] == "settings":
        return _restore_settings(folder, it, log)
    res = _restore_world(folder, it, log)
    if match_format:
        from . import worlds  # noqa: PLC0415  # worlds imports this module

        fmt = launchline.world_info(folder).get("format", "unknown")
        if fmt in ("new", "classic"):
            worlds.match_launch_options(folder, fmt, log, _now_stamp())
        else:
            log("WARNING: couldn't tell the restored world's save format. Check the Launch line page before starting.")
    return res


def _restore_settings(folder: StrPath, it: BackupItem, log: Log) -> SettingsRestored:
    """Put a config-backups entry's files back, keeping the current ones in <time>-before-restore/."""
    files = _settings_files_in(item_path(folder, it))
    stamp = _now_stamp()
    keep = Path(folder, CONFIG_BACKUPS, f"{stamp}-before-restore")
    keep.mkdir(parents=True, exist_ok=True)
    done = []
    for src, rel in files:
        dst = Path(folder, rel)
        if dst.is_file():
            shutil.copy2(dst, keep / dst.name)
        _atomic_copy(src, dst)
        done.append(dst.name)
    log(f"Restored {', '.join(done)} from {it['name']}. Previous versions: {CONFIG_BACKUPS}/{stamp}-before-restore")
    return {"restored": done, "previous": f"{CONFIG_BACKUPS}/{stamp}-before-restore"}


def _atomic_copy(src: Path, dst: Path) -> None:
    """Copy SRC over DST via a temporary file, keeping DST's permissions."""
    st = dst.stat() if dst.exists() else None
    fd, tmp_name = tempfile.mkstemp(dir=dst.parent, prefix=".tmp-")
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        shutil.copyfile(src, tmp)
        tmp.chmod((st.st_mode & 0o7777) if st else 0o644)
        tmp.replace(dst)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _restore_world(folder: StrPath, it: BackupItem, log: Log) -> WorldReplaced:
    """Restore a world backup item with replace_world."""
    return replace_world(
        folder, it["name"], it["id"], it["scope"] == "full", lambda mp, stage: _stage(folder, it, mp, stage), log
    )


def replace_world(
    folder: StrPath,
    label: str,
    ident: str,
    full: bool,
    stage_fn: Callable[[str, str], None],
    log: Log,
    create_dirs: bool = False,
) -> WorldReplaced:
    """Put a world in place of the current one, safely. Used by restore and by worlds.py (import).

    stage_fn(map_name, staging_dir) must copy <Map>.ark (and for a full restore the .arkprofile/.arktribe files
    and SaveGames/) into staging_dir. Nothing is touched until that worked and the world file is there.
    The current world is moved to saves-set-aside/<time>/ (the undo point), never deleted.
    create_dirs: make SavedArks/ if the server has never been started (a new server's first world).
    """
    mp = map_name(folder)
    arks = Path(folder, ARKS)
    saved = Path(folder, SAVED)
    _check_world_can_be_replaced(folder, create_dirs)
    stamp = _now_stamp()
    aside_root = Path(folder, ASIDE_DIR)
    aside_root.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(dir=aside_root, prefix=f".staging-{stamp}-"))
    try:
        # 1. Prepare and check the backup before touching anything.
        staged = _stage_world(stage_fn, stage, mp, label, full, log)
        # 2. Move the current world (and what belongs with it) aside.
        aside = _new_aside_folder(aside_root, stamp)
        stamp = aside.name
        moved = _move_world_aside(arks, saved, aside, mp, full, staged)
        _note_aside(aside, label, ident, moved, log)
        # 3. Put the backup in place.
        _put_staged_in_place(stage, staged, arks, saved, aside, moved, log)
        with (aside_root / "HISTORY.txt").open("a", encoding="utf-8") as f:
            f.write(
                f"{stamp}  restored {ident}  "
                + (f"(previous world in {stamp}/)\n" if moved else "(there was no world before)\n")
            )
        log(f"Put {label} in place as {mp}.ark" + ("" if full else " (players and tribes unchanged)") + ".")
        return {"aside": f"{ASIDE_DIR}/{stamp}" if moved else None}
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def _check_world_can_be_replaced(folder: StrPath, create_dirs: bool) -> None:
    """Raise BackupError unless the server is stopped and its save folders exist and can be written.

    With CREATE_DIRS, SavedArks/ is made first if the server has never been started.
    """
    arks = Path(folder, ARKS)
    saved = Path(folder, SAVED)
    running = server_running(folder)
    if running is None:
        raise BackupError("Can't ask Docker whether the server is running, so nothing was changed.")
    if running:
        raise BackupError("The server is running. Stop it first (the Backups page does this for you).")
    if create_dirs and not arks.is_dir():
        try:
            arks.mkdir(parents=True)
            for d in (Path(folder, "data", "server"), Path(folder, "data", "server", "ShooterGame"), saved, arks):
                d.chmod(0o775)  # the game runs as another user
        except OSError as e:
            raise BackupError(f"Can't create {arks}: {e}") from e
    for d in (arks, saved):
        if not d.is_dir():
            raise BackupError(f"{d} doesn't exist. Has this server been started at least once?")
        if not os.access(d, os.W_OK | os.X_OK):
            raise BackupError(f"The manager can't write to {d}. It must run as the same user as PUID in compose.yaml.")


def _stage_world(
    stage_fn: Callable[[str, str], None], stage: Path, mp: str, label: str, full: bool, log: Log
) -> list[str]:
    """Copy the new world into STAGE with stage_fn and check it has a world file; returns what STAGE holds."""
    log(f"Preparing {label} ...")
    stage_fn(mp, str(stage))
    staged_world = stage / f"{mp}.ark"
    if not staged_world.is_file() or staged_world.stat().st_size == 0:
        raise BackupError(f"{label} doesn't contain a {mp}.ark world file. Nothing was changed.")
    staged = sorted(p.name for p in stage.iterdir())
    log(
        f"  contains: {mp}.ark ({staged_world.stat().st_size / 1e6:.1f} MB)"
        + (f", {sum(f.endswith(PLAYER_EXT) for f in staged)} player/tribe files" if full else "")
        + (", mod data (SaveGames)" if "SaveGames" in staged else "")
    )
    return staged


def _new_aside_folder(aside_root: Path, stamp: str) -> Path:
    """A new, empty saves-set-aside/<STAMP>/ (STAMP-2, -3, ... for two restores or imports in the same second)."""
    n = 2
    while (aside_root / stamp).exists():
        stamp = f"{_now_stamp()}-{n}"
        n += 1
    aside = aside_root / stamp
    aside.mkdir(parents=True)
    return aside


def _move_world_aside(arks: Path, saved: Path, aside: Path, mp: str, full: bool, staged: list[str]) -> list[str]:
    """Move the current world (and for FULL, the players, tribes and mod data) into ASIDE; returns what moved."""
    moved = []
    names = [f"{mp}.ark", f"{mp}.tmp"] + [f"{mp}_{k}.bak" for k in BAK_KINDS]
    if full:
        names += [p.name for p in arks.iterdir() if p.name.endswith(PLAYER_EXT)]
    for f in names:
        p = arks / f
        if p.is_file():
            shutil.move(p, aside / f)
            moved.append(f)
    if full and "SaveGames" in staged and (saved / "SaveGames").is_dir():
        shutil.move(saved / "SaveGames", aside / "SaveGames")
        moved.append("SaveGames/")
    return moved


def _note_aside(aside: Path, label: str, ident: str, moved: list[str], log: Log) -> None:
    """Write ASIDE/INFO.txt about what was moved there, or remove ASIDE if nothing was (there was no world)."""
    if moved:
        with (aside / "INFO.txt").open("w", encoding="utf-8") as f:
            f.write(
                f"Current world set aside on {aside.name} before putting {label} in place\n"
                f"Restored item: {ident}\nMoved here: {', '.join(moved)}\n"
            )
        log(
            f"Current world moved aside to {ASIDE_DIR}/{aside.name}/ ({len(moved)} item(s)); restore it from the list "
            "to undo."
        )
    else:
        aside.rmdir()  # nothing to undo: there was no world yet
        log("There was no world here yet, so nothing needed to be moved aside.")


def _put_staged_in_place(
    stage: Path, staged: list[str], arks: Path, saved: Path, aside: Path, moved: list[str], log: Log
) -> None:
    """Move the staged files into the save folders; if that fails, put the previous world (MOVED) back."""
    try:
        for f in staged:
            dst = saved / "SaveGames" if f == "SaveGames" else arks / f
            shutil.move(stage / f, dst)
            _open_perms(dst)
    except BaseException as e:
        log(f"Restore failed while copying ({e}); putting the previous world back.")
        for f in staged:
            dst = saved / "SaveGames" if f == "SaveGames" else arks / f
            if (dst.exists() or dst.is_symlink()) and not (stage / f).exists():
                if dst.is_dir():
                    shutil.rmtree(dst)
                else:
                    dst.unlink()
        for entry in moved:
            f = entry.rstrip("/")
            dst = saved / f if f == "SaveGames" else arks / f
            shutil.move(aside / f, dst)
        raise


def _stage(folder: StrPath, it: BackupItem, mp: str, stage: StrPath) -> None:
    """stage_fn for a backup item: copy its world (and players, tribes, SaveGames) into STAGE."""
    src = item_path(folder, it)
    stage = Path(stage)
    if it["kind"] in ("save", "bak"):
        shutil.copy2(src, stage / f"{mp}.ark")
    elif it["kind"] == "aside":
        for p in src.iterdir():
            f = p.name
            if f == f"{mp}.ark" or f.endswith(PLAYER_EXT):
                shutil.copy2(p, stage / f)
            elif f == "SaveGames" and p.is_dir():
                shutil.copytree(p, stage / f)
    elif it["kind"] == "backup":
        _extract(src, mp, stage)


def _extract(archive: Path, mp: str, stage: Path) -> None:
    """Copy the world, player/tribe files and SaveGames out of a backup archive.

    Ignores everything else (e.g. the INIs inside: settings are restored separately). Never writes outside the
    staging folder.
    """
    try:
        tar = tarfile.open(archive, "r:*")  # noqa: SIM115  # closed by the `with tar:` below
    except (tarfile.TarError, OSError) as e:
        raise BackupError(f"Can't open {archive.name}: {e}") from e
    with tar:
        for m in tar:
            parts = [p for p in m.name.replace("\\", "/").split("/") if p not in ("", ".")]
            if ".." in parts or m.name.startswith("/") or len(parts) < 2:
                continue
            rel = parts[1:]  # drop the archive's top folder (<time>/)
            name = rel[0]
            if len(rel) == 1 and m.isfile() and (name == f"{mp}.ark" or name.endswith(PLAYER_EXT)):
                dst = stage / name
            elif name == "SaveGames" and len(rel) > 1 and m.isfile():
                dst = stage.joinpath(*rel)
            else:
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(m) as fsrc, dst.open("wb") as fdst:  # type: ignore[union-attr]  # None only for non-files
                shutil.copyfileobj(fsrc, fdst, 1024 * 1024)
            os.utime(dst, (m.mtime, m.mtime))


def _open_perms(path: Path) -> None:
    """The game runs as the container's user; make sure it can read and overwrite what we put in place."""
    if path.is_dir():
        path.chmod(0o777)  # the game runs as another user
        for root, dirs, files in os.walk(path):
            for d in dirs:
                Path(root, d).chmod(0o777)  # the game runs as another user
            for f in files:
                Path(root, f).chmod(0o666)  # the game runs as another user
    else:
        path.chmod(0o666)  # the game runs as another user


# ---------- command line ----------
def main(argv: list[str]) -> int:
    """Command-line entry point; returns the exit code (see the module docstring)."""
    if (
        len(argv) < 3
        or argv[1] not in ("list", "create", "restore", "format", "delete")
        or (argv[1] in ("restore", "format", "delete") and len(argv) < 4)
    ):
        print(__doc__.split("\n\n")[1])
        return 2
    folder = Path(argv[2]).absolute()
    try:
        if argv[1] == "list":
            cw = current_world(folder)
            print(
                f"Current world: {cw['file']}"
                + (
                    f"  {datetime.datetime.fromtimestamp(cw['time']):%Y-%m-%d %H:%M}  {cw['size'] / 1e6:.1f} MB"
                    if cw["exists"]
                    else "  (none)"
                )
            )
            for w in cw["warnings"]:
                print("  ! " + w)
            for it in list_items(folder):
                print(
                    f"{datetime.datetime.fromtimestamp(it['time']):%Y-%m-%d %H:%M}  {it['size'] / 1e6:7.1f} MB  "
                    f"{'   ' if it['restorable'] else 'no '} {it['id']}  - {it['note']}"
                )
        elif argv[1] == "create":
            create(folder)
        elif argv[1] == "delete":
            r = delete_undo_points(folder, argv[3:])
            print(f"Freed {r['freed'] / 1e6:.0f} MB.")
        elif argv[1] == "format":
            c = format_check(folder, argv[3])
            print(
                f"World: {c.get('format')} save format (version {c.get('version')}); launch options "
                f"{'have' if c.get('launchHas') else 'lack'} -newsaveformat. " + (c.get("text") or "They fit.")
            )
        else:
            restore(folder, argv[3], match_format="--match-format" in argv[4:])
    except BackupError as e:
        print(f"ERROR: {e}", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
