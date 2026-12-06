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
from typing import Any, TypeAlias

from . import launchline

SAVED = os.path.join("data", "server", "ShooterGame", "Saved")
ARKS = os.path.join(SAVED, "SavedArks")
SAVEGAMES = os.path.join(SAVED, "SaveGames")
BACKUP_DIR = os.path.join("data", "backup")
ASIDE_DIR = "saves-set-aside"
CONFIG_BACKUPS = "config-backups"
PLAYER_EXT = (".arkprofile", ".profilebak", ".arktribe", ".tribebak")
SETTINGS_FILES = {
    "GameUserSettings.ini": os.path.join("config", "GameUserSettings.ini"),
    "Game.ini": os.path.join("config", "Game.ini"),
    "server.env": "server.env",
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
def _setting(folder: str, name: str, default: str) -> str:
    """A value from server.env, else from compose.yaml (environment: NAME: value)."""
    try:
        with open(os.path.join(folder, "server.env"), encoding="utf-8") as f:
            for line in f:
                if line.startswith(name + "="):
                    return line.split("=", 1)[1].strip() or default
    except OSError:
        pass
    try:
        m = re.search(
            r"^\s*" + name + r"\s*:\s*\"?([^\"\n#]+)\"?",
            Path(os.path.join(folder, "compose.yaml")).read_text(encoding="utf-8"),
            re.M,
        )
        if m:
            return m.group(1).strip()
    except OSError:
        pass
    return default


def map_name(folder: str) -> str:
    """The server's map (SERVER_MAP), TheIsland by default."""
    return _setting(folder, "SERVER_MAP", "TheIsland")


def container_name(folder: str) -> str | None:
    """container_name: from compose.yaml, or None."""
    try:
        m = re.search(
            r"^\s*container_name:\s*\"?([^\"\s]+)",
            Path(os.path.join(folder, "compose.yaml")).read_text(encoding="utf-8"),
            re.M,
        )
        return m.group(1) if m else None
    except OSError:
        return None


def server_running(folder: str) -> bool | None:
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


def _dir_size(path: str) -> int:
    """Total size in bytes of the files under PATH."""
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            with contextlib.suppress(OSError):
                total += os.path.getsize(os.path.join(root, f))
    return total


def _now_stamp() -> str:
    """Local time as YYYY-MM-DD_HH.MM.SS, for folder and file names."""
    return datetime.datetime.now().strftime("%Y-%m-%d_%H.%M.%S")


# ---------- listing ----------
def current_world(folder: str) -> dict[str, Any]:
    """The map's world file: whether it exists, its time and size, and warnings about leftover files."""
    mp = map_name(folder)
    arks = os.path.join(folder, ARKS)
    out: dict[str, Any] = {"map": mp, "file": f"{mp}.ark", "exists": False, "warnings": []}
    try:
        st = os.stat(os.path.join(arks, f"{mp}.ark"))
        out.update(exists=True, time=st.st_mtime, size=st.st_size)
    except OSError:
        pass
    try:
        tmp = os.stat(os.path.join(arks, f"{mp}.tmp"))
        if not out["exists"] or tmp.st_mtime > out["time"]:
            out["warnings"].append(
                f"{mp}.tmp is newer than the world file: a save was cut off at some point. "
                "The world file itself is the last complete save; the .tmp is harmless."
            )
    except OSError:
        pass
    if os.path.exists(os.path.join(arks, f"{mp}_FailedAndRestored.bak")):
        out["warnings"].append(
            f"{mp}_FailedAndRestored.bak exists: ARK failed to load a world at some point and "
            "fell back to a copy. Check the world is the one you expect."
        )
    return out


def list_items(folder: str) -> list[dict[str, Any]]:
    """Everything restorable for this server, newest first."""
    mp = map_name(folder)
    items: list[dict[str, Any]] = []

    bdir = os.path.join(folder, BACKUP_DIR)
    if os.path.isdir(bdir):
        for root, _, files in os.walk(bdir):
            for f in files:
                if not f.endswith((".tar.bz2", ".tar.gz", ".tgz", ".tar")):
                    continue
                p = os.path.join(root, f)
                st = os.stat(p)
                rel = os.path.relpath(p, bdir)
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

    adir = os.path.join(folder, ASIDE_DIR)
    if os.path.isdir(adir):
        for name in os.listdir(adir):
            p = os.path.join(adir, name)
            if name.startswith(".") or not os.path.isdir(p):
                continue
            has_world = os.path.isfile(os.path.join(p, f"{mp}.ark"))
            # Undoing a world-only restore must stay world-only (that folder holds no player files).
            has_players = any(f.endswith(PLAYER_EXT) for f in os.listdir(p))
            note = ""
            with contextlib.suppress(OSError), open(os.path.join(p, "INFO.txt"), encoding="utf-8") as f:
                note = f.readline().strip()
            t = _stamp_time(name, r"\d{4}-\d{2}-\d{2}_\d{2}\.\d{2}\.\d{2}", "%Y-%m-%d_%H.%M.%S") or os.stat(p).st_mtime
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

    arks = os.path.join(folder, ARKS)
    if os.path.isdir(arks):
        for f in os.listdir(arks):
            p = os.path.join(arks, f)
            if not os.path.isfile(p) or not f.startswith(mp + "_"):
                continue
            st = os.stat(p)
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

    cdir = os.path.join(folder, CONFIG_BACKUPS)
    if os.path.isdir(cdir):
        for name in os.listdir(cdir):
            p = os.path.join(cdir, name)
            files = _settings_files_in(p)
            if not files:
                continue
            t = None
            m = re.search(r"(\d{4})-(\d{2})-(\d{2})[-_](\d{2})[-.](\d{2})[-.](\d{2})", name)
            if m:
                t = datetime.datetime(*map(int, m.groups())).timestamp()  # type: ignore[arg-type]  # mypy cannot count *map() args
            t = t or os.stat(p).st_mtime
            size = sum(os.path.getsize(src) for src, _ in files)
            items.append(
                {
                    "id": "settings:" + name,
                    "kind": "settings",
                    "scope": "settings",
                    "name": name,
                    "time": t,
                    "size": size,
                    "restorable": True,
                    "note": ", ".join(sorted({os.path.basename(dst) for _, dst in files})),
                }
            )

    items.sort(key=lambda i: i["time"], reverse=True)
    return items


def _archive_has_world(path: str, mp: str) -> bool:
    """Only used for small archives (cheap to read): does it contain <time>/<Map>.ark?"""
    try:
        with tarfile.open(path, "r:*") as tar:
            return any(m.isfile() and m.name.replace("\\", "/").rstrip("/").split("/")[-1] == f"{mp}.ark" for m in tar)
    except (tarfile.TarError, OSError):
        return False


def _settings_files_in(path: str) -> list[tuple[str, str]]:
    """[(source path, destination relative to the server folder)] for a config-backups entry."""
    out: list[tuple[str, str]] = []
    if os.path.isdir(path):
        out.extend(
            (os.path.join(path, f), SETTINGS_FILES[f])
            for f in sorted(os.listdir(path))
            if f in SETTINGS_FILES and os.path.isfile(os.path.join(path, f))
        )
    elif os.path.isfile(path):
        for known, dst in SETTINGS_FILES.items():
            if os.path.basename(path).startswith(known):
                out.append((path, dst))
    return out


def find(folder: str, item_id: str) -> dict[str, Any]:
    """The backup item with this id; BackupError if it is gone."""
    for it in list_items(folder):
        if it["id"] == item_id:
            return it
    raise BackupError("That backup no longer exists. Reload the list.")


def item_path(folder: str, it: dict[str, Any]) -> str:
    """Path of a backup item's file or folder."""
    kind, name = it["id"].split(":", 1)
    base = {"backup": BACKUP_DIR, "aside": ASIDE_DIR, "save": ARKS, "bak": ARKS, "settings": CONFIG_BACKUPS}[kind]
    return os.path.join(folder, base, name)


# ---------- deleting undo points ----------
def delete_undo_points(folder: str, ids: Iterable[str], log: Log = print) -> dict[str, Any]:
    """Permanently delete undo points (saves-set-aside/<time>/).

    Nothing else can be deleted this way: every id must be an undo point that exists, and its folder must sit
    directly inside saves-set-aside/.
    """
    root = os.path.realpath(os.path.join(folder, ASIDE_DIR))
    items = {it["id"]: it for it in list_items(folder) if it["kind"] == "aside"}
    todo = []
    for i in dict.fromkeys(ids):
        if not str(i).startswith("aside:"):
            raise BackupError("Only undo points can be deleted here.")
        it = items.get(i)
        if not it:
            raise BackupError("That undo point no longer exists. Reload the list.")
        p = os.path.realpath(item_path(folder, it))
        if os.path.dirname(p) != root or not os.path.isdir(p) or os.path.islink(item_path(folder, it)):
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
        with open(os.path.join(root, "HISTORY.txt"), "a", encoding="utf-8") as f:
            f.write(f"{_now_stamp()}  deleted undo point{'s' if len(done) > 1 else ''} {', '.join(done)}\n")
    return {"deleted": done, "freed": freed}


# ---------- save format ----------
_FORMAT_CACHE: dict[tuple[str, float, int], dict[str, Any]] = {}


def world_format(folder: str, it: dict[str, Any]) -> dict[str, Any]:
    """{"format": "new"|"classic"|"unknown", "version"} of the world inside a backup item.

    Reads 2 bytes; for an archive it decompresses up to the world file (a few seconds for a big .tar.bz2), so
    results are cached.
    """
    mp = map_name(folder)
    src = item_path(folder, it)
    path = os.path.join(src, f"{mp}.ark") if it["kind"] == "aside" else src
    try:
        st = os.stat(path)
    except OSError:
        return {"format": "unknown", "version": None}
    key = (path, st.st_mtime, st.st_size)
    if key in _FORMAT_CACHE:
        return _FORMAT_CACHE[key]
    out = {"format": "unknown", "version": None}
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
                            out = {
                                "version": v,
                                "format": "new"
                                if v >= launchline.NEW_FORMAT_MIN
                                else "classic"
                                if 1 <= v <= launchline.CLASSIC_FORMAT_MAX
                                else "unknown",
                            }
                        break
        except (tarfile.TarError, OSError, EOFError):
            pass
    _FORMAT_CACHE[key] = out
    return out


def format_check(folder: str, item_id: str) -> dict[str, Any]:
    """Does the backup's world fit the launch options the next start will use? For the restore confirmation."""
    it = find(folder, item_id)
    if it["scope"] == "settings":
        return {"scope": "settings", "match": True}
    w = world_format(folder, it)
    has = launchline.has_flag(launchline.next_line(folder), launchline.NEWSAVE_FLAG)
    out = {
        "scope": it["scope"],
        "format": w["format"],
        "version": w["version"],
        "launchHas": has,
        "match": True,
        "text": "",
    }
    if w["format"] == "new" and not has:
        out.update(
            match=False,
            text=(
                f"This backup's world is in the new save format (version {w['version']}), but the launch "
                "options don't have -newsaveformat. Restored like that, the server can't load the world: "
                "it falls back to an older copy and crash-loops (start.sh refuses to start it)."
            ),
        )
    elif w["format"] == "classic" and has:
        out.update(
            match=False,
            text=(
                f"This backup's world is in the classic save format (version {w['version']}), but the "
                "launch options have -newsaveformat. ARK would load it and convert it to the new "
                "format at its next save, for good (one way)."
            ),
        )
    elif w["format"] == "unknown":
        out["text"] = (
            "Couldn't read the save format of this backup's world. Check the Launch line page after restoring."
        )
    return out


# ---------- create ----------
def create(folder: str, log: Log = print) -> str:
    """Write data/backup/<day>/main.<time>.tar.bz2 (same layout as arkmanager's backups) from the saved world."""
    mp = map_name(folder)
    arks = os.path.join(folder, ARKS)
    world = os.path.join(arks, f"{mp}.ark")
    if not os.path.isfile(world):
        raise BackupError(f"There is no saved world ({mp}.ark) to back up yet.")
    _wait_for_save(arks, mp, log)
    stamp = _now_stamp()
    day_dir = os.path.join(folder, BACKUP_DIR, stamp[:10])
    try:
        os.makedirs(day_dir, exist_ok=True)
    except OSError as e:
        raise BackupError(f"Can't create {day_dir}: {e}") from e
    if not os.access(day_dir, os.W_OK):
        raise BackupError(
            f"The manager can't write to {day_dir}. It must run as the same user as PUID in compose.yaml."
        )
    out = os.path.join(day_dir, f"main.{stamp}.tar.bz2")
    for attempt in (1, 2):
        before = os.stat(world).st_mtime
        fd, tmp = tempfile.mkstemp(dir=day_dir, prefix=".tmp-", suffix=".tar.bz2")
        os.close(fd)
        try:
            with tarfile.open(tmp, "w:bz2") as tar:
                tar.add(world, arcname=f"{stamp}/{mp}.ark")
                for f in sorted(os.listdir(arks)):
                    if f.endswith(PLAYER_EXT):
                        tar.add(os.path.join(arks, f), arcname=f"{stamp}/{f}")
                sg = os.path.join(folder, SAVEGAMES)
                if os.path.isdir(sg):
                    tar.add(sg, arcname=f"{stamp}/SaveGames")
                for name in ("GameUserSettings.ini", "Game.ini"):
                    p = os.path.join(folder, "config", name)
                    if os.path.isfile(p):
                        tar.add(p, arcname=f"{stamp}/{name}")
            if os.stat(world).st_mtime != before:
                raise BackupError("the world was saved again while the backup was being written")
            os.chmod(tmp, 0o664)
            os.replace(tmp, out)
            size = os.path.getsize(out)
            log(f"Backup written: {os.path.relpath(out, folder)} ({size / 1e6:.1f} MB)")
            return out
        except BackupError as e:
            os.unlink(tmp)
            if attempt == 2:
                raise
            log(f"Retrying: {e}.")
            _wait_for_save(arks, mp, log)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
    raise BackupError("the backup could not be written")  # not reached: the last attempt returns or raises


def _wait_for_save(arks: str, mp: str, log: Log, quiet_secs: float = 10, max_wait: float = 120) -> None:
    """Wait while ARK is writing a save (<Map>.tmp changed in the last few seconds)."""
    tmp = os.path.join(arks, f"{mp}.tmp")
    start, said = time.time(), False
    while time.time() - start < max_wait:
        try:
            age = time.time() - os.stat(tmp).st_mtime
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
def restore(folder: str, item_id: str, log: Log = print, match_format: bool = False) -> dict[str, Any]:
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


def _restore_settings(folder: str, it: dict[str, Any], log: Log) -> dict[str, Any]:
    """Put a config-backups entry's files back, keeping the current ones in <time>-before-restore/."""
    files = _settings_files_in(item_path(folder, it))
    stamp = _now_stamp()
    keep = os.path.join(folder, CONFIG_BACKUPS, f"{stamp}-before-restore")
    os.makedirs(keep, exist_ok=True)
    done = []
    for src, rel in files:
        dst = os.path.join(folder, rel)
        if os.path.isfile(dst):
            shutil.copy2(dst, os.path.join(keep, os.path.basename(dst)))
        _atomic_copy(src, dst)
        done.append(os.path.basename(dst))
    log(f"Restored {', '.join(done)} from {it['name']}. Previous versions: {CONFIG_BACKUPS}/{stamp}-before-restore")
    return {"restored": done, "previous": f"{CONFIG_BACKUPS}/{stamp}-before-restore"}


def _atomic_copy(src: str, dst: str) -> None:
    """Copy SRC over DST via a temporary file, keeping DST's permissions."""
    d = os.path.dirname(dst)
    st = os.stat(dst) if os.path.exists(dst) else None
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-")
    os.close(fd)
    try:
        shutil.copyfile(src, tmp)
        os.chmod(tmp, (st.st_mode & 0o7777) if st else 0o644)
        os.replace(tmp, dst)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _restore_world(folder: str, it: dict[str, Any], log: Log) -> dict[str, Any]:
    """Restore a world backup item with replace_world."""
    return replace_world(
        folder, it["name"], it["id"], it["scope"] == "full", lambda mp, stage: _stage(folder, it, mp, stage), log
    )


def replace_world(
    folder: str,
    label: str,
    ident: str,
    full: bool,
    stage_fn: Callable[[str, str], None],
    log: Log,
    create_dirs: bool = False,
) -> dict[str, Any]:
    """Put a world in place of the current one, safely. Used by restore and by worlds.py (import).

    stage_fn(map_name, staging_dir) must copy <Map>.ark (and for a full restore the .arkprofile/.arktribe files
    and SaveGames/) into staging_dir. Nothing is touched until that worked and the world file is there.
    The current world is moved to saves-set-aside/<time>/ (the undo point), never deleted.
    create_dirs: make SavedArks/ if the server has never been started (a new server's first world).
    """
    mp = map_name(folder)
    arks = os.path.join(folder, ARKS)
    saved = os.path.join(folder, SAVED)
    running = server_running(folder)
    if running is None:
        raise BackupError("Can't ask Docker whether the server is running, so nothing was changed.")
    if running:
        raise BackupError("The server is running. Stop it first (the Backups page does this for you).")
    if create_dirs and not os.path.isdir(arks):
        try:
            os.makedirs(arks)
            for d in (
                os.path.join(folder, "data", "server"),
                os.path.join(folder, "data", "server", "ShooterGame"),
                saved,
                arks,
            ):
                os.chmod(d, 0o775)  # noqa: S103  # the game runs as another user
        except OSError as e:
            raise BackupError(f"Can't create {arks}: {e}") from e
    for d in (arks, saved):
        if not os.path.isdir(d):
            raise BackupError(f"{d} doesn't exist. Has this server been started at least once?")
        if not os.access(d, os.W_OK | os.X_OK):
            raise BackupError(f"The manager can't write to {d}. It must run as the same user as PUID in compose.yaml.")
    stamp = _now_stamp()
    aside_root = os.path.join(folder, ASIDE_DIR)
    os.makedirs(aside_root, exist_ok=True)
    stage = tempfile.mkdtemp(dir=aside_root, prefix=f".staging-{stamp}-")
    try:
        # 1. Prepare and check the backup before touching anything.
        log(f"Preparing {label} ...")
        stage_fn(mp, stage)
        staged_world = os.path.join(stage, f"{mp}.ark")
        if not os.path.isfile(staged_world) or os.path.getsize(staged_world) == 0:
            raise BackupError(f"{label} doesn't contain a {mp}.ark world file. Nothing was changed.")
        staged = sorted(os.listdir(stage))
        log(
            f"  contains: {mp}.ark ({os.path.getsize(staged_world) / 1e6:.1f} MB)"
            + (f", {sum(f.endswith(PLAYER_EXT) for f in staged)} player/tribe files" if full else "")
            + (", mod data (SaveGames)" if "SaveGames" in staged else "")
        )

        # 2. Move the current world (and what belongs with it) aside.
        n = 2
        while os.path.exists(os.path.join(aside_root, stamp)):  # two restores/imports in the same second
            stamp = f"{_now_stamp()}-{n}"
            n += 1
        aside = os.path.join(aside_root, stamp)
        os.makedirs(aside)
        moved = []
        names = [f"{mp}.ark", f"{mp}.tmp"] + [f"{mp}_{k}.bak" for k in BAK_KINDS]
        if full:
            names += [f for f in os.listdir(arks) if f.endswith(PLAYER_EXT)]
        for f in names:
            p = os.path.join(arks, f)
            if os.path.isfile(p):
                shutil.move(p, os.path.join(aside, f))
                moved.append(f)
        if full and "SaveGames" in staged and os.path.isdir(os.path.join(saved, "SaveGames")):
            shutil.move(os.path.join(saved, "SaveGames"), os.path.join(aside, "SaveGames"))
            moved.append("SaveGames/")
        if moved:
            with open(os.path.join(aside, "INFO.txt"), "w", encoding="utf-8") as f:
                f.write(
                    f"Current world set aside on {stamp} before putting {label} in place\n"
                    f"Restored item: {ident}\nMoved here: {', '.join(moved)}\n"
                )
            log(
                f"Current world moved aside to {ASIDE_DIR}/{stamp}/ ({len(moved)} item(s)); restore it from the list "
                "to undo."
            )
        else:
            os.rmdir(aside)  # nothing to undo: there was no world yet
            log("There was no world here yet, so nothing needed to be moved aside.")

        # 3. Put the backup in place.
        try:
            for f in staged:
                src = os.path.join(stage, f)
                dst = os.path.join(saved, "SaveGames") if f == "SaveGames" else os.path.join(arks, f)
                shutil.move(src, dst)
                _open_perms(dst)
        except BaseException as e:
            log(f"Restore failed while copying ({e}); putting the previous world back.")
            for f in staged:
                dst = os.path.join(saved, "SaveGames") if f == "SaveGames" else os.path.join(arks, f)
                if os.path.lexists(dst) and f not in os.listdir(stage):
                    (shutil.rmtree if os.path.isdir(dst) else os.unlink)(dst)
            for entry in moved:
                f = entry.rstrip("/")
                dst = os.path.join(saved, f) if f == "SaveGames" else os.path.join(arks, f)
                shutil.move(os.path.join(aside, f), dst)
            raise
        with open(os.path.join(aside_root, "HISTORY.txt"), "a", encoding="utf-8") as f:
            f.write(
                f"{stamp}  restored {ident}  "
                + (f"(previous world in {stamp}/)\n" if moved else "(there was no world before)\n")
            )
        log(f"Put {label} in place as {mp}.ark" + ("" if full else " (players and tribes unchanged)") + ".")
        return {"aside": f"{ASIDE_DIR}/{stamp}" if moved else None}
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def _stage(folder: str, it: dict[str, Any], mp: str, stage: str) -> None:
    """stage_fn for a backup item: copy its world (and players, tribes, SaveGames) into STAGE."""
    src = item_path(folder, it)
    if it["kind"] in ("save", "bak"):
        shutil.copy2(src, os.path.join(stage, f"{mp}.ark"))
    elif it["kind"] == "aside":
        for f in os.listdir(src):
            p = os.path.join(src, f)
            if f == f"{mp}.ark" or f.endswith(PLAYER_EXT):
                shutil.copy2(p, os.path.join(stage, f))
            elif f == "SaveGames" and os.path.isdir(p):
                shutil.copytree(p, os.path.join(stage, f))
    elif it["kind"] == "backup":
        _extract(src, mp, stage)


def _extract(archive: str, mp: str, stage: str) -> None:
    """Copy the world, player/tribe files and SaveGames out of a backup archive.

    Ignores everything else (e.g. the INIs inside: settings are restored separately). Never writes outside the
    staging folder.
    """
    try:
        tar = tarfile.open(archive, "r:*")  # noqa: SIM115  # closed by the `with tar:` below
    except (tarfile.TarError, OSError) as e:
        raise BackupError(f"Can't open {os.path.basename(archive)}: {e}") from e
    with tar:
        for m in tar:
            parts = [p for p in m.name.replace("\\", "/").split("/") if p not in ("", ".")]
            if ".." in parts or m.name.startswith("/") or len(parts) < 2:
                continue
            rel = parts[1:]  # drop the archive's top folder (<time>/)
            name = rel[0]
            if len(rel) == 1 and m.isfile() and (name == f"{mp}.ark" or name.endswith(PLAYER_EXT)):
                dst = os.path.join(stage, name)
            elif name == "SaveGames" and len(rel) > 1 and m.isfile():
                dst = os.path.join(stage, *rel)
            else:
                continue
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with tar.extractfile(m) as fsrc, open(dst, "wb") as fdst:  # type: ignore[union-attr]  # None only for non-files
                shutil.copyfileobj(fsrc, fdst, 1024 * 1024)
            os.utime(dst, (m.mtime, m.mtime))


def _open_perms(path: str) -> None:
    """The game runs as the container's user; make sure it can read and overwrite what we put in place."""
    if os.path.isdir(path):
        os.chmod(path, 0o777)  # noqa: S103  # the game runs as another user
        for root, dirs, files in os.walk(path):
            for d in dirs:
                os.chmod(os.path.join(root, d), 0o777)  # noqa: S103  # the game runs as another user
            for f in files:
                os.chmod(os.path.join(root, f), 0o666)  # noqa: S103  # the game runs as another user
    else:
        os.chmod(path, 0o666)  # noqa: S103  # the game runs as another user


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
    folder = os.path.abspath(argv[2])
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
