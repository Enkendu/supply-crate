"""Find ARK worlds and import one into a server. Python 3 standard library only.

Where a world can come from (each has an id):
  server:<folder>                 another server's current world (waits for a save in progress, copies, checks)
  backup:<folder>:<backup id>     any backup of any server (the ids on its Backups page)
  folder:<path>:<Map>             a Saved/ folder somewhere under the ArkServers folder, e.g. an older
                                  install in Archive/ (<path> is relative to the ArkServers folder)

An import is a full restore: world, player profiles, tribes and mod save data (SaveGames). It uses the same steps
as a restore (backups.replace_world): the current world is moved to saves-set-aside/<time>/ first, never deleted,
so it can be undone from the Backups page. The server must be stopped. The world must be for the same map.

After the copy, the launch options are made to match the world's save format: a world saved with -newsaveformat
(save version 11) only loads with -newsaveformat, so it is added to ARK_EXTRA_OPTS in server.env; a classic world
gets it removed. server.env is backed up to config-backups/ before any change.

    python3 -m supply_crate.worlds list   [<servers-root>]
    python3 -m supply_crate.worlds import <server-folder> <source-id> [--root <servers-root>] [--mods]
                             --mods: also use the mod list the world was played with
"""

import datetime
import os
import re
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import NotRequired, TypedDict, cast

from . import StrPath, backups, launchline
from .settings import load_settings

PRUNE = {
    "content",
    "binaries",
    "engine",
    "steamapps",
    "mods",
    "logs",
    "config",
    "lgsm",
    "linux64",
    "staging",
    "backup",
    "log",
    "plugins",
    "win64",
    "linux",
    "deriveddatacache",
    "intermediate",
    "localization",
    "movies",
    "splash",
    "paks",
    "node_modules",
    ".git",
}
MAX_DEPTH = 9
DATED = re.compile(r"_\d{2}\.\d{2}\.\d{4}_\d{2}\.\d{2}\.\d{2}\.ark$")
MAX_BACKUPS_PER_SERVER = 12
MIN_WORLD_BYTES = 1024  # smaller .ark files are empty placeholders, not worlds


class WorldImportError(Exception):
    """A world can't be imported; the message is for the user."""


# ---------------------------------------------------------------- places
def ark_root(root: StrPath) -> Path:
    """The ArkServers folder.

    That is the one that holds Servers/ (or the servers themselves), ark-server-manager/ and Archive/.
    """
    root = Path(root).absolute()
    if (root / "Archive").is_dir() and not (root.parent / "Archive").is_dir():
        return root
    return root.parent


def archive_dir(root: StrPath) -> Path:
    """The Archive/ folder next to the servers (old installs)."""
    return ark_root(root) / "Archive"


def _inside(path: StrPath, base: StrPath) -> bool:
    """Whether PATH is BASE or inside it (after resolving links)."""
    path, base = os.path.realpath(path), os.path.realpath(base)
    return path == base or path.startswith(base + os.sep)


def _servers(root: StrPath) -> list[str]:
    """Names of the server folders in ROOT (those with compose.yaml and config/)."""
    root = Path(root)
    entries = sorted(root.iterdir(), key=lambda e: e.name) if root.is_dir() else []
    return [d.name for d in entries if d.is_dir() and (d / "compose.yaml").is_file() and (d / "config").is_dir()]


def _mods_list(text: str | None) -> list[str]:
    """Mod IDs from a comma- or space-separated text (anything that isn't an ID is dropped)."""
    return [m for m in re.split(r"[\s,]+", text or "") if re.fullmatch(r"\d{4,12}", m)]


def server_mods(folder: StrPath) -> list[str]:
    """The server's mod list (GAME_MOD_IDS in server.env)."""
    return _mods_list(launchline.read_env_file(Path(folder, "server.env")).get("GAME_MOD_IDS", ""))


def _session(folder: StrPath) -> str:
    """The server's session name, or its folder name."""
    return launchline.read_env_file(Path(folder, "server.env")).get("SESSION_NAME") or Path(folder).name


# ---------------------------------------------------------------- data shapes
class WorldStats(TypedDict):
    """What is in a SavedArks folder for one map: the world's time, size and save format, players and tribes."""

    map: str
    time: float
    size: int
    format: launchline.FormatName
    version: int | None
    players: int
    tribes: int
    saveGames: bool


class SavedConfig(TypedDict):
    """The session name and mods an old install's GameUserSettings.ini names."""

    session: str | None
    mods: list[str]


class WorldSource(TypedDict):
    """A world that can be imported, as the page lists it."""

    id: str  # server:<folder>, backup:<folder>:<backup id> or folder:<path>:<map>
    kind: str  # server, backup or folder
    group: str
    map: str
    time: float
    size: int
    format: launchline.FormatName
    version: int | None
    full: bool  # with players, tribes and mod data (else the world only)
    label: str
    mods: list[str]
    server: NotRequired[str]
    note: NotRequired[str]
    path: NotRequired[str]
    players: NotRequired[int]
    tribes: NotRequired[int]
    saveGames: NotRequired[bool]


# Copies the world into a staging folder: (target map, staging folder, log).
Stage = Callable[[str, StrPath, backups.Log], None]


class ResolvedWorld(TypedDict):
    """A world source ready to import: what it is, and how to copy it."""

    label: str
    map: str
    full: bool
    mods: list[str]
    stage: Stage


class Imported(TypedDict):
    """What import_world did: the undo point, the world's save format, launch-option changes, and the world."""

    aside: str | None
    format: launchline.FormatName
    changes: list[str]
    label: str


# ---------------------------------------------------------------- describing a world
def world_stats(arks: StrPath, mp: str) -> WorldStats:
    """What is in a SavedArks folder for map mp."""
    arks = Path(arks)
    p = arks / f"{mp}.ark"
    st = p.stat()
    fmt = launchline.save_format(p) or launchline.SaveFormat(version=None, format="unknown")
    names = [e.name for e in arks.iterdir()]
    return {
        "map": mp,
        "time": st.st_mtime,
        "size": st.st_size,
        "format": fmt["format"],
        "version": fmt["version"],
        "players": sum(f.endswith(".arkprofile") for f in names),
        "tribes": sum(f.endswith(".arktribe") for f in names),
        "saveGames": (arks.parent / "SaveGames").is_dir(),
    }


def _saved_config(saved: StrPath) -> SavedConfig:
    """SessionName and ActiveMods from <Saved>/Config/<platform>/GameUserSettings.ini, if there is one."""
    out: SavedConfig = {"session": None, "mods": []}
    for plat in ("WindowsServer", "LinuxServer", "WindowsNoEditor"):
        try:
            text = Path(saved, "Config", plat, "GameUserSettings.ini").read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        m = re.search(r"^\s*SessionName\s*=\s*(.+?)\s*$", text, re.M | re.I)
        if m and not out["session"]:
            out["session"] = m.group(1)
        m = re.search(r"^\s*ActiveMods\s*=\s*(.*?)\s*$", text, re.M | re.I)
        if m and not out["mods"]:
            out["mods"] = _mods_list(m.group(1))
    return out


def find_saved_folders(base: StrPath, max_depth: int = MAX_DEPTH) -> list[Path]:
    """Every <...>/SavedArks folder under base (skips game files, logs and mods so it stays quick)."""
    found = []
    base = str(Path(base).absolute())
    start_depth = base.rstrip(os.sep).count(os.sep)
    for dirpath, dirnames, _filenames in os.walk(base, onerror=lambda _e: None):
        depth = dirpath.count(os.sep) - start_depth
        if Path(dirpath).name == "SavedArks":
            found.append(Path(dirpath))
            dirnames[:] = []
            continue
        dirnames[:] = [
            d
            for d in dirnames
            if d.lower() not in PRUNE
            and not d.startswith(".")
            and depth < max_depth
            and not Path(dirpath, d).is_symlink()
        ]
        dirnames.sort()
    return found


def maps_in(arks: StrPath) -> list[str]:
    """Map names that have a main world file (<Map>.ark, not ARK's dated copies) in a SavedArks folder."""
    arks = Path(arks)
    out: list[str] = []
    try:
        names = sorted(e.name for e in arks.iterdir())
    except OSError:
        return out
    for f in names:
        m = re.fullmatch(r"([A-Za-z0-9_]+)\.ark", f)
        if m and not DATED.search(f) and (arks / f).is_file() and (arks / f).stat().st_size > MIN_WORLD_BYTES:
            out.append(m.group(1))
    return out


# ---------------------------------------------------------------- listing sources
def _current_world(d: Path, n: str) -> list[WorldSource]:
    """The current world of the server N in D, as a source (none if it has no world or can't be read)."""
    mp = backups.map_name(d)
    arks = d / backups.ARKS
    if not (arks / f"{mp}.ark").is_file():
        return []
    try:
        st = world_stats(arks, mp)
    except OSError:
        return []
    # cast: mypy wants the optional keys named in the stats, which never have them
    source = cast(
        "WorldSource",
        {
            **st,
            "id": f"server:{n}",
            "kind": "server",
            "group": "Your servers",
            "server": n,
            "full": True,
            "label": f"{_session(d)}: current world",
            "mods": server_mods(d),
        },
    )
    return [source]


def _backup_worlds(d: Path, n: str) -> list[WorldSource]:
    """The newest restorable backups, set-aside worlds and saves of the server N in D, as sources."""
    try:
        items = [
            i for i in backups.list_items(d) if i["restorable"] and i["kind"] in ("backup", "aside", "save", "bak")
        ]
    except OSError:
        items = []
    mp, name, mods = backups.map_name(d), _session(d), server_mods(d)
    out: list[WorldSource] = []
    for it in items[:MAX_BACKUPS_PER_SERVER]:
        e: WorldSource = {
            "id": f"backup:{n}:{it['id']}",
            "kind": "backup",
            "group": f"Backups of {name}",
            "server": n,
            "map": mp,
            "time": it["time"],
            "size": it["size"],
            "full": it["scope"] == "full",
            "label": f"{datetime.datetime.fromtimestamp(it['time']):%Y-%m-%d %H:%M} · {it['name']}",
            "note": it["note"],
            "mods": mods,
            "format": "unknown",
            "version": None,
        }
        if it["kind"] in ("save", "bak"):
            f = launchline.save_format(backups.item_path(d, it))
            if f:
                e["format"], e["version"] = f["format"], f["version"]
        out.append(e)
    return out


def _archive_worlds(root: Path) -> list[WorldSource]:
    """The worlds in the Archive folder's old installs (not in a server folder), as sources."""
    base = ark_root(root)
    arch = archive_dir(root)
    if not arch.is_dir():
        return []
    out: list[WorldSource] = []
    for arks in find_saved_folders(arch):
        saved = arks.parent
        if any(_inside(saved, root / s) for s in _servers(root)):
            continue
        cfg = _saved_config(saved)
        rel = str(saved.relative_to(base))
        for mp in maps_in(arks):
            try:
                st = world_stats(arks, mp)
            except OSError:
                continue
            out.append(
                cast(  # see _current_world
                    "WorldSource",
                    {
                        **st,
                        "id": f"folder:{rel}:{mp}",
                        "kind": "folder",
                        "group": "Old installs (Archive)",
                        "full": True,
                        "label": (f"{cfg['session']} · " if cfg["session"] else "") + rel,
                        "mods": cfg["mods"],
                        "path": str(saved),
                    },
                )
            )
    return out


def sources(root: StrPath, exclude: str | None = None, include_archive: bool = True) -> list[WorldSource]:
    """Every world that can be imported, grouped: servers, backups, other folders (Archive)."""
    root = Path(root).absolute()
    out = []
    for n in _servers(root):
        if n != exclude:
            out += _current_world(root / n, n) + _backup_worlds(root / n, n)
    if include_archive:
        out += _archive_worlds(root)
    return out


# ---------------------------------------------------------------- resolving a source
def _copy_world(arks: StrPath, mp: str, saved: StrPath, stage: StrPath, log: backups.Log, src_label: str) -> None:
    """Copy <Map>.ark, players, tribes and SaveGames from a live folder, making sure no save was written meanwhile."""
    arks, stage = Path(arks), Path(stage)
    world = arks / f"{mp}.ark"
    for _attempt in (1, 2):
        backups._wait_for_save(arks, mp, log)
        before = world.stat().st_mtime
        for p in stage.iterdir():
            if p.is_dir():
                shutil.rmtree(p)
            else:
                p.unlink()
        shutil.copy2(world, stage / f"{mp}.ark")
        for p in sorted(arks.iterdir(), key=lambda e: e.name):
            if p.name.endswith(backups.PLAYER_EXT) and p.is_file():
                shutil.copy2(p, stage / p.name)
        sg = Path(saved, "SaveGames")
        if sg.is_dir():
            shutil.copytree(sg, stage / "SaveGames", symlinks=True)
        if world.stat().st_mtime == before:
            return
        log(f"{src_label} saved again while it was being copied; copying again.")
    raise backups.BackupError(f"{src_label} kept saving while it was being copied. Try again in a minute.")


def _resolve_server(root: Path, n: str) -> ResolvedWorld:
    """resolve() for "server:<N>": the server's current world."""
    if n not in _servers(root):
        raise WorldImportError(f"There is no server called {n}.")
    d = root / n
    mp = backups.map_name(d)
    arks = d / backups.ARKS
    if not (arks / f"{mp}.ark").is_file():
        raise WorldImportError(f"{_session(d)} has no saved world yet.")
    label = f"{_session(d)}'s current world"

    def stage(target_mp: str, st: StrPath, log: backups.Log) -> None:
        _copy_world(arks, mp, d / backups.SAVED, st, log, _session(d))
        _rename_map(mp, target_mp)

    return {"label": label, "map": mp, "full": True, "mods": server_mods(d), "stage": stage}


def _resolve_backup(root: Path, rest: str) -> ResolvedWorld:
    """resolve() for "backup:<server>:<backup id>": a backup, set-aside world or save of a server."""
    n, _, bid = rest.partition(":")
    if n not in _servers(root):
        raise WorldImportError(f"There is no server called {n}.")
    d = root / n
    try:
        it = backups.find(d, bid)
    except backups.BackupError as e:
        raise WorldImportError(str(e)) from e
    if not it["restorable"] or it["scope"] not in ("full", "world"):
        raise WorldImportError(f"{it['name']} can't be imported: {it['note']}")
    mp = backups.map_name(d)

    def stage(target_mp: str, st: StrPath, log: backups.Log) -> None:  # noqa: ARG001  # same signature as the others
        backups._stage(d, it, mp, st)
        _rename_map(mp, target_mp)

    return {
        "label": f"{it['name']} (backup of {_session(d)})",
        "map": mp,
        "full": it["scope"] == "full",
        "mods": server_mods(d),
        "stage": stage,
    }


def _resolve_folder(root: Path, rest: str) -> ResolvedWorld:
    """resolve() for "folder:<path>:<map>": a world in an old install inside the ArkServers folder."""
    rel, _, mp = rest.rpartition(":")
    base = ark_root(root)
    saved = Path(os.path.normpath(base / rel))  # ".." is folded away before the inside-check below
    if not rel or not _inside(saved, base) or not re.fullmatch(r"[A-Za-z0-9_]+", mp or ""):
        raise WorldImportError("That folder is outside the ArkServers folder.")
    arks = saved / "SavedArks"
    if not (arks / f"{mp}.ark").is_file():
        raise WorldImportError(f"No {mp}.ark in {rel}/SavedArks.")
    cfg = _saved_config(saved)

    def stage(target_mp: str, st: StrPath, log: backups.Log) -> None:
        _copy_world(arks, mp, saved, st, log, rel)
        _rename_map(mp, target_mp)

    return {"label": f"{rel}/SavedArks/{mp}.ark", "map": mp, "full": True, "mods": cfg["mods"], "stage": stage}


RESOLVERS = {"server": _resolve_server, "backup": _resolve_backup, "folder": _resolve_folder}


def resolve(root: StrPath, source_id: str) -> ResolvedWorld:
    """{label, map, full, mods, stage(target_map, stage_dir, log)} for a source id. Raises WorldImportError."""
    kind, _, rest = source_id.partition(":")
    if kind not in RESOLVERS:
        raise WorldImportError(f"Unknown world source: {source_id}")
    return RESOLVERS[kind](Path(root).absolute(), rest)


def _rename_map(src_mp: str, target_mp: str) -> None:
    """Refuse a world for another map (import_world already checks; kept as a safety net)."""
    if src_mp != target_mp:  # never happens: import_world refuses a different map; kept for safety
        raise backups.BackupError(f"This world is for {src_mp}, not {target_mp}.")


# ---------------------------------------------------------------- server.env edits
def env_set(text: str, key: str, value: str) -> str:
    """Line-preserving KEY=value in a server.env text (replaces the first, drops later duplicates, else appends)."""
    lines = text.replace("\r\n", "\n").split("\n")
    out, done = [], False
    for line in lines:
        k = (
            line.split("=", 1)[0].replace("export ", "").strip()
            if "=" in line and not line.lstrip().startswith("#")
            else None
        )
        if k == key:
            if not done:
                out.append(f"{key}={value}")
                done = True
            continue
        out.append(line)
    if not done:
        while out and not out[-1].strip():
            out.pop()
        out.append(f"{key}={value}")
    return "\n".join(out).rstrip("\n") + "\n"


def _backup_env(folder: StrPath, stamp: str) -> str:
    """Copy server.env to config-backups/<stamp>-before-import/; returns that folder, relative."""
    rel = Path(backups.CONFIG_BACKUPS, f"{stamp}-before-import")
    keep = Path(folder, rel)
    keep.mkdir(parents=True, exist_ok=True)
    shutil.copy2(Path(folder, "server.env"), keep / "server.env")
    return str(rel)


def _write_env(envp: Path, text: str) -> None:
    """Replace server.env with TEXT (atomically), keeping its permissions (0600 for a new file)."""
    tmp = envp.with_name(envp.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    tmp.chmod((envp.stat().st_mode & 0o777) if envp.exists() else 0o600)
    tmp.replace(envp)


def match_launch_options(folder: StrPath, fmt: str, log: backups.Log, stamp: str) -> str | None:
    """Make ARK_EXTRA_OPTS fit the world's save format. Returns a short description of the change, or None."""
    envp = Path(folder, "server.env")
    try:
        text = envp.read_text(encoding="utf-8-sig")
    except OSError:
        text = ""
    opts = launchline.read_env_file(envp).get("ARK_EXTRA_OPTS", "")
    toks = opts.split()
    has = any(t.lower() == "-newsaveformat" for t in toks)
    compose_sets = "ARK_EXTRA_OPTS" in launchline.compose_environment(folder)
    if fmt == "new" and not has:
        new = " ".join([*toks, "-newsaveformat"])
        change = "added -newsaveformat to the launch options (this world was saved in the new save format)"
    elif fmt == "classic" and has:
        new = " ".join(t for t in toks if t.lower() != "-newsaveformat")
        change = "removed -newsaveformat from the launch options (this world uses the classic save format)"
    else:
        return None
    if envp.is_file():
        _backup_env(folder, stamp)
    _write_env(envp, env_set(text, "ARK_EXTRA_OPTS", new))
    log("Launch options: " + change + ".")
    if compose_sets:
        log("WARNING: compose.yaml also sets ARK_EXTRA_OPTS, which overrides server.env. Edit compose.yaml to match.")
    return change


def set_mods(folder: StrPath, mods: list[str], log: backups.Log, stamp: str) -> None:
    """Set GAME_MOD_IDS in server.env (backed up first, once per import)."""
    envp = Path(folder, "server.env")
    text = envp.read_text(encoding="utf-8-sig") if envp.is_file() else ""
    if envp.is_file() and not Path(folder, backups.CONFIG_BACKUPS, f"{stamp}-before-import").is_dir():
        _backup_env(folder, stamp)
    _write_env(envp, env_set(text, "GAME_MOD_IDS", ",".join(mods)))
    log("Mods set to the ones this world was played with: " + (",".join(mods) or "none") + ".")


# ---------------------------------------------------------------- import
def check(root: StrPath, folder: StrPath, source_id: str) -> tuple[list[str], ResolvedWorld | None]:
    """Problems with importing source_id into folder ([] = fine), plus the resolved source (or None)."""
    try:
        src = resolve(root, source_id)
    except WorldImportError as e:
        return [str(e)], None
    mp = backups.map_name(folder)
    probs = []
    if src["map"] != mp:
        probs.append(
            f"That world is for the map {src['map']}, but this server runs {mp}. "
            "Import it into a server for the same map (the new-server wizard sets the map for you)."
        )
    if source_id == f"server:{Path(folder).absolute().name}":
        probs.append("That is this server's own world.")
    return probs, src


def import_world(
    folder: StrPath, source_id: str, root: StrPath | None = None, log: backups.Log = print, copy_mods: bool = False
) -> Imported:
    """Import the world SOURCE_ID into the server FOLDER (stopped), then fit the launch options to it.

    With COPY_MODS, also take over the mod list the world was played with. Raises WorldImportError.
    Returns {aside, format, changes, label}.
    """
    folder = Path(folder).absolute()
    root = Path(root).absolute() if root else folder.parent
    # src is only None when there are problems, and then this raises
    probs, src = cast("tuple[list[str], ResolvedWorld]", check(root, folder, source_id))
    if probs:
        raise WorldImportError("\n".join(probs))
    stamp = backups._now_stamp()
    try:
        res = backups.replace_world(
            folder,
            src["label"],
            source_id,
            src["full"],
            lambda mp, st: _stage_full(src, mp, st, log),
            log,
            create_dirs=True,
        )
    except backups.BackupError as e:
        raise WorldImportError(str(e)) from e
    mp = backups.map_name(folder)
    world = folder / backups.ARKS / f"{mp}.ark"
    found = launchline.save_format(world)
    fmt: launchline.FormatName = found["format"] if found else "unknown"
    changes = []
    if fmt == "unknown":
        log("WARNING: couldn't tell this world's save format. Check the Launch line page before starting.")
    else:
        c = match_launch_options(folder, fmt, log, stamp)
        if c:
            changes.append(c)
    have = server_mods(folder)
    if copy_mods and src["mods"] and src["mods"] != have:
        set_mods(folder, src["mods"], log, stamp)
        changes.append("mods set to the world's mod list")
    else:
        missing = [m for m in src["mods"] if m not in have]
        if missing:
            log(
                "NOTE: this world was played with mods this server doesn't load: "
                + ", ".join(missing)
                + ". Anything from those mods (items, dinos, structures) disappears when the world loads. "
                "Add them in the editor's mod list before starting if you want to keep them."
            )
    log(f"Import finished: {src['label']} is now this server's world ({fmt} save format).")
    return {"aside": res["aside"], "format": fmt, "changes": changes, "label": src["label"]}


def _stage_full(src: ResolvedWorld, mp: str, stage: StrPath, log: backups.Log) -> None:
    """stage_fn for replace_world: copy the source's world into STAGE."""
    src["stage"](mp, stage, log)
    if src["full"]:
        Path(stage, "SaveGames").mkdir(parents=True, exist_ok=True)  # replaces the old world's mod data too


# ---------------------------------------------------------------- CLI
def main(argv: list[str]) -> int:
    """Command-line entry point; returns the exit code (see the module docstring)."""
    if len(argv) >= 2 and argv[1] == "list":
        root = argv[2] if len(argv) > 2 else load_settings().servers_root
        for s in sources(root):
            t = datetime.datetime.fromtimestamp(s["time"]).strftime("%Y-%m-%d %H:%M")
            extra = f"  {s['players']} players, {s['tribes']} tribes" if "players" in s else ""
            print(f"{t}  {s['map']:<16} {s['size'] / 1e6:7.1f} MB  {s['format']:<8} {s['id']}{extra}")
        return 0
    if len(argv) >= 4 and argv[1] == "import":
        args = argv[2:]
        copy_mods = "--mods" in args
        args = [a for a in args if a != "--mods"]
        root = None
        if "--root" in args:
            i = args.index("--root")
            root = args[i + 1]
            del args[i : i + 2]
        try:
            import_world(args[0], args[1], root=root, copy_mods=copy_mods, log=lambda *a: print(*a, flush=True))
        except (WorldImportError, OSError) as e:
            print(f"ERROR: {e}", flush=True)
            return 1
        return 0
    print(__doc__.split("\n\n")[-1])
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
