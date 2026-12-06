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
from pathlib import Path
from typing import Any, cast

from . import REPO_DIR, backups, launchline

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
def ark_root(root: str) -> str:
    """The ArkServers folder.

    That is the one that holds Servers/ (or the servers themselves), ark-server-manager/ and Archive/.
    """
    root = os.path.abspath(root)
    parent = os.path.dirname(root)
    if os.path.isdir(os.path.join(root, "Archive")) and not os.path.isdir(os.path.join(parent, "Archive")):
        return root
    return parent


def archive_dir(root: str) -> str:
    """The Archive/ folder next to the servers (old installs)."""
    return os.path.join(ark_root(root), "Archive")


def _inside(path: str, base: str) -> bool:
    """Whether PATH is BASE or inside it (after resolving links)."""
    path, base = os.path.realpath(path), os.path.realpath(base)
    return path == base or path.startswith(base + os.sep)


def _servers(root: str) -> list[str]:
    """Names of the server folders in ROOT (those with compose.yaml and config/)."""
    out = []
    for n in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        d = os.path.join(root, n)
        if (
            os.path.isdir(d)
            and os.path.isfile(os.path.join(d, "compose.yaml"))
            and os.path.isdir(os.path.join(d, "config"))
        ):
            out.append(n)
    return out


def _mods_list(text: str | None) -> list[str]:
    """Mod IDs from a comma- or space-separated text (anything that isn't an ID is dropped)."""
    return [m for m in re.split(r"[\s,]+", text or "") if re.fullmatch(r"\d{4,12}", m)]


def server_mods(folder: str) -> list[str]:
    """The server's mod list (GAME_MOD_IDS in server.env)."""
    return _mods_list(launchline.read_env_file(os.path.join(folder, "server.env")).get("GAME_MOD_IDS", ""))


def _session(folder: str) -> str:
    """The server's session name, or its folder name."""
    return launchline.read_env_file(os.path.join(folder, "server.env")).get("SESSION_NAME") or os.path.basename(folder)


# ---------------------------------------------------------------- describing a world
def world_stats(arks: str, mp: str) -> dict[str, Any]:
    """What is in a SavedArks folder for map mp."""
    p = os.path.join(arks, f"{mp}.ark")
    st = os.stat(p)
    fmt = launchline.save_format(p) or {"version": None, "format": "unknown"}
    names = os.listdir(arks)
    return {
        "map": mp,
        "time": st.st_mtime,
        "size": st.st_size,
        "format": fmt["format"],
        "version": fmt["version"],
        "players": sum(f.endswith(".arkprofile") for f in names),
        "tribes": sum(f.endswith(".arktribe") for f in names),
        "saveGames": os.path.isdir(os.path.join(os.path.dirname(arks), "SaveGames")),
    }


def _saved_config(saved: str) -> dict[str, Any]:
    """SessionName and ActiveMods from <Saved>/Config/<platform>/GameUserSettings.ini, if there is one."""
    out: dict[str, Any] = {"session": None, "mods": []}
    cfg = os.path.join(saved, "Config")
    for plat in ("WindowsServer", "LinuxServer", "WindowsNoEditor"):
        p = os.path.join(cfg, plat, "GameUserSettings.ini")
        try:
            text = Path(p).read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        m = re.search(r"^\s*SessionName\s*=\s*(.+?)\s*$", text, re.M | re.I)
        if m and not out["session"]:
            out["session"] = m.group(1)
        m = re.search(r"^\s*ActiveMods\s*=\s*(.*?)\s*$", text, re.M | re.I)
        if m and not out["mods"]:
            out["mods"] = _mods_list(m.group(1))
    return out


def find_saved_folders(base: str, max_depth: int = MAX_DEPTH) -> list[str]:
    """Every <...>/SavedArks folder under base (skips game files, logs and mods so it stays quick)."""
    found = []
    base = os.path.abspath(base)
    start_depth = base.rstrip(os.sep).count(os.sep)
    for dirpath, dirnames, _filenames in os.walk(base, onerror=lambda _e: None):
        depth = dirpath.count(os.sep) - start_depth
        if os.path.basename(dirpath) == "SavedArks":
            found.append(dirpath)
            dirnames[:] = []
            continue
        dirnames[:] = [
            d
            for d in dirnames
            if d.lower() not in PRUNE
            and not d.startswith(".")
            and depth < max_depth
            and not os.path.islink(os.path.join(dirpath, d))
        ]
        dirnames.sort()
    return found


def maps_in(arks: str) -> list[str]:
    """Map names that have a main world file (<Map>.ark, not ARK's dated copies) in a SavedArks folder."""
    out: list[str] = []
    try:
        names = sorted(os.listdir(arks))
    except OSError:
        return out
    for f in names:
        m = re.fullmatch(r"([A-Za-z0-9_]+)\.ark", f)
        if (
            m
            and not DATED.search(f)
            and os.path.isfile(os.path.join(arks, f))
            and os.path.getsize(os.path.join(arks, f)) > MIN_WORLD_BYTES
        ):
            out.append(m.group(1))
    return out


# ---------------------------------------------------------------- listing sources
def sources(root: str, exclude: str | None = None, include_archive: bool = True) -> list[dict[str, Any]]:
    """Every world that can be imported, grouped: servers, backups, other folders (Archive)."""
    root = os.path.abspath(root)
    out = []
    for n in _servers(root):
        if n == exclude:
            continue
        d = os.path.join(root, n)
        mp = backups.map_name(d)
        arks = os.path.join(d, backups.ARKS)
        name = _session(d)
        mods = server_mods(d)
        if os.path.isfile(os.path.join(arks, f"{mp}.ark")):
            try:
                st = world_stats(arks, mp)
                out.append(
                    dict(
                        st,
                        id=f"server:{n}",
                        kind="server",
                        group="Your servers",
                        server=n,
                        full=True,
                        label=f"{name}: current world",
                        mods=mods,
                    )
                )
            except OSError:
                pass
        try:
            items = [
                i for i in backups.list_items(d) if i["restorable"] and i["kind"] in ("backup", "aside", "save", "bak")
            ]
        except OSError:
            items = []
        for it in items[:MAX_BACKUPS_PER_SERVER]:
            e = {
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
                f = launchline.save_format(backups.item_path(d, it)) or {}
                e.update(format=f.get("format", "unknown"), version=f.get("version"))
            out.append(e)
    if include_archive:
        base = ark_root(root)
        arch = archive_dir(root)
        if os.path.isdir(arch):
            for arks in find_saved_folders(arch):
                saved = os.path.dirname(arks)
                if any(_inside(saved, os.path.join(root, s)) for s in _servers(root)):
                    continue
                cfg = _saved_config(saved)
                rel = os.path.relpath(saved, base)
                for mp in maps_in(arks):
                    try:
                        st = world_stats(arks, mp)
                    except OSError:
                        continue
                    out.append(
                        dict(
                            st,
                            id=f"folder:{rel}:{mp}",
                            kind="folder",
                            group="Old installs (Archive)",
                            full=True,
                            label=(f"{cfg['session']} · " if cfg["session"] else "") + rel,
                            mods=cfg["mods"],
                            path=saved,
                        )
                    )
    return out


# ---------------------------------------------------------------- resolving a source
def _copy_world(arks: str, mp: str, saved: str, stage: str, log: backups.Log, src_label: str) -> None:
    """Copy <Map>.ark, players, tribes and SaveGames from a live folder, making sure no save was written meanwhile."""
    world = os.path.join(arks, f"{mp}.ark")
    for _attempt in (1, 2):
        backups._wait_for_save(arks, mp, log)
        before = os.stat(world).st_mtime
        for f in os.listdir(stage):
            p = os.path.join(stage, f)
            (shutil.rmtree if os.path.isdir(p) else os.unlink)(p)
        shutil.copy2(world, os.path.join(stage, f"{mp}.ark"))
        for f in sorted(os.listdir(arks)):
            if f.endswith(backups.PLAYER_EXT) and os.path.isfile(os.path.join(arks, f)):
                shutil.copy2(os.path.join(arks, f), os.path.join(stage, f))
        sg = os.path.join(saved, "SaveGames")
        if os.path.isdir(sg):
            shutil.copytree(sg, os.path.join(stage, "SaveGames"), symlinks=True)
        if os.stat(world).st_mtime == before:
            return
        log(f"{src_label} saved again while it was being copied; copying again.")
    raise backups.BackupError(f"{src_label} kept saving while it was being copied. Try again in a minute.")


def resolve(root: str, source_id: str) -> dict[str, Any]:
    """{label, map, full, mods, stage(target_map, stage_dir, log)} for a source id. Raises WorldImportError."""
    root = os.path.abspath(root)
    kind, _, rest = source_id.partition(":")
    if kind == "server":
        if rest not in _servers(root):
            raise WorldImportError(f"There is no server called {rest}.")
        d = os.path.join(root, rest)
        mp = backups.map_name(d)
        arks = os.path.join(d, backups.ARKS)
        if not os.path.isfile(os.path.join(arks, f"{mp}.ark")):
            raise WorldImportError(f"{_session(d)} has no saved world yet.")
        label = f"{_session(d)}'s current world"

        def stage(target_mp: str, st: str, log: backups.Log) -> None:
            _copy_world(arks, mp, os.path.join(d, backups.SAVED), st, log, _session(d))
            _rename_map(mp, target_mp)

        return {"label": label, "map": mp, "full": True, "mods": server_mods(d), "stage": stage}
    if kind == "backup":
        n, _, bid = rest.partition(":")
        if n not in _servers(root):
            raise WorldImportError(f"There is no server called {n}.")
        d = os.path.join(root, n)
        try:
            it = backups.find(d, bid)
        except backups.BackupError as e:
            raise WorldImportError(str(e)) from e
        if not it["restorable"] or it["scope"] not in ("full", "world"):
            raise WorldImportError(f"{it['name']} can't be imported: {it['note']}")
        mp = backups.map_name(d)

        def stage(target_mp: str, st: str, log: backups.Log) -> None:  # noqa: ARG001  # same signature as the others
            backups._stage(d, it, mp, st)
            _rename_map(mp, target_mp)

        return {
            "label": f"{it['name']} (backup of {_session(d)})",
            "map": mp,
            "full": it["scope"] == "full",
            "mods": server_mods(d),
            "stage": stage,
        }
    if kind == "folder":
        rel, _, mp = rest.rpartition(":")
        base = ark_root(root)
        saved = os.path.normpath(os.path.join(base, rel))
        if not rel or not _inside(saved, base) or not re.fullmatch(r"[A-Za-z0-9_]+", mp or ""):
            raise WorldImportError("That folder is outside the ArkServers folder.")
        arks = os.path.join(saved, "SavedArks")
        if not os.path.isfile(os.path.join(arks, f"{mp}.ark")):
            raise WorldImportError(f"No {mp}.ark in {rel}/SavedArks.")
        cfg = _saved_config(saved)

        def stage(target_mp: str, st: str, log: backups.Log) -> None:
            _copy_world(arks, mp, saved, st, log, rel)
            _rename_map(mp, target_mp)

        return {"label": f"{rel}/SavedArks/{mp}.ark", "map": mp, "full": True, "mods": cfg["mods"], "stage": stage}
    raise WorldImportError(f"Unknown world source: {source_id}")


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


def _backup_env(folder: str, stamp: str) -> str:
    """Copy server.env to config-backups/<stamp>-before-import/; returns that folder, relative."""
    keep = os.path.join(folder, backups.CONFIG_BACKUPS, f"{stamp}-before-import")
    os.makedirs(keep, exist_ok=True)
    shutil.copy2(os.path.join(folder, "server.env"), os.path.join(keep, "server.env"))
    return os.path.relpath(keep, folder)


def match_launch_options(folder: str, fmt: str, log: backups.Log, stamp: str) -> str | None:
    """Make ARK_EXTRA_OPTS fit the world's save format. Returns a short description of the change, or None."""
    envp = os.path.join(folder, "server.env")
    try:
        text = Path(envp).read_text(encoding="utf-8-sig")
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
    if os.path.isfile(envp):
        _backup_env(folder, stamp)
    with open(envp + ".tmp", "w", encoding="utf-8", newline="\n") as f:
        f.write(env_set(text, "ARK_EXTRA_OPTS", new))
    os.chmod(envp + ".tmp", (os.stat(envp).st_mode & 0o777) if os.path.exists(envp) else 0o600)
    os.replace(envp + ".tmp", envp)
    log("Launch options: " + change + ".")
    if compose_sets:
        log("WARNING: compose.yaml also sets ARK_EXTRA_OPTS, which overrides server.env. Edit compose.yaml to match.")
    return change


def set_mods(folder: str, mods: list[str], log: backups.Log, stamp: str) -> None:
    """Set GAME_MOD_IDS in server.env (backed up first, once per import)."""
    envp = os.path.join(folder, "server.env")
    text = Path(envp).read_text(encoding="utf-8-sig") if os.path.isfile(envp) else ""
    if os.path.isfile(envp) and not os.path.isdir(
        os.path.join(folder, backups.CONFIG_BACKUPS, f"{stamp}-before-import")
    ):
        _backup_env(folder, stamp)
    with open(envp + ".tmp", "w", encoding="utf-8", newline="\n") as f:
        f.write(env_set(text, "GAME_MOD_IDS", ",".join(mods)))
    os.chmod(envp + ".tmp", (os.stat(envp).st_mode & 0o777) if os.path.exists(envp) else 0o600)
    os.replace(envp + ".tmp", envp)
    log("Mods set to the ones this world was played with: " + (",".join(mods) or "none") + ".")


# ---------------------------------------------------------------- import
def check(root: str, folder: str, source_id: str) -> tuple[list[str], dict[str, Any] | None]:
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
    if source_id == f"server:{os.path.basename(os.path.abspath(folder))}":
        probs.append("That is this server's own world.")
    return probs, src


def import_world(
    folder: str, source_id: str, root: str | None = None, log: backups.Log = print, copy_mods: bool = False
) -> dict[str, Any]:
    """Import the world SOURCE_ID into the server FOLDER (stopped), then fit the launch options to it.

    With COPY_MODS, also take over the mod list the world was played with. Raises WorldImportError.
    Returns {aside, format, changes, label}.
    """
    folder = os.path.abspath(folder)
    root = os.path.abspath(root or os.path.dirname(folder))
    # src is only None when there are problems, and then this raises
    probs, src = cast("tuple[list[str], dict[str, Any]]", check(root, folder, source_id))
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
    world = os.path.join(folder, backups.ARKS, f"{mp}.ark")
    fmt = (launchline.save_format(world) or {}).get("format", "unknown")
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
    return {"aside": res.get("aside"), "format": fmt, "changes": changes, "label": src["label"]}


def _stage_full(src: dict[str, Any], mp: str, stage: str, log: backups.Log) -> None:
    """stage_fn for replace_world: copy the source's world into STAGE."""
    src["stage"](mp, stage, log)
    if src["full"]:
        os.makedirs(os.path.join(stage, "SaveGames"), exist_ok=True)  # replaces the old world's mod data too


# ---------------------------------------------------------------- CLI
def main(argv: list[str]) -> int:
    """Command-line entry point; returns the exit code (see the module docstring)."""
    if len(argv) >= 2 and argv[1] == "list":
        root = (
            argv[2]
            if len(argv) > 2
            else os.environ.get("ARK_SERVERS_ROOT") or os.path.join(os.path.dirname(REPO_DIR), "Servers")
        )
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
