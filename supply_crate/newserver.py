"""Create a new ARK server folder. Python 3 standard library only.

Writes exactly what a hand-made server folder has: compose.yaml, server.env, config/GameUserSettings.ini,
config/Game.ini, start.sh, stop.sh, README.md and an empty data/ folder. Nothing manager-only: the folder keeps
working with ./start.sh and ./stop.sh even if the manager is never run again.

Ports: every server needs four (game, game+1 raw socket, query, RCON). Suggestions are checked against every
other server folder (compose.yaml) and against ports in use on this PC (/proc/net and `docker ps`).

    python3 -m supply_crate.newserver ports  [<servers-root>]          # suggested free ports and what is taken
    python3 -m supply_crate.newserver check  [<servers-root>]          # disk / RAM check before a first start
    python3 -m supply_crate.newserver create <servers-root> --name "My Server" [--map TheIsland] [--map-mod-id ID]
                                [--copy-from <server-folder-name>] [--mods 1,2,3] [--folder My-Server]
                                [--admin-password X] [--join-password X] [--ports GAME,QUERY,RCON]
    python3 -m supply_crate.newserver remove <servers-root> --server <folder>
        stopped server -> Archive/<folder>-removed-<time>
"""

import argparse
import contextlib
import datetime
import os
import re
import secrets
import shutil
import string
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterable
from typing import Any

from . import REPO_DIR, launchline, worlds

TEMPLATE = os.path.join(REPO_DIR, "templates", "server")
PROC_NET = "/proc/net"  # tests point these somewhere else
MEMINFO = "/proc/meminfo"
NEED_DISK_GB = 30  # Linux game files ~20 GB + mods + saves and backups
NEED_RAM_GB = 12  # an ASE server needs about this much free memory
PORT_MIN, PORT_MAX = 1024, 65534  # ports a server may use (game+1 must fit too)
PORT_SEARCH_END = 65000  # the free-port search gives up above this
MAX_NAME = 80  # characters in a server name
GAME_PORT_FIRST, QUERY_PORT_FIRST, RCON_OFFSET = 7777, 27015, 10  # query 2701x pairs with RCON 2702x
RESERVED_FOLDERS = {"ark-server-manager", "archive", "servers"}

# Official ARK: Survival Evolved maps: (SERVER_MAP value, name shown)
MAPS = [
    ("TheIsland", "The Island"),
    ("TheCenter", "The Center"),
    ("ScorchedEarth_P", "Scorched Earth"),
    ("Ragnarok", "Ragnarok"),
    ("Aberration_P", "Aberration"),
    ("Extinction", "Extinction"),
    ("Valguero_P", "Valguero"),
    ("Genesis", "Genesis: Part 1"),
    ("CrystalIsles", "Crystal Isles"),
    ("Gen2", "Genesis: Part 2"),
    ("LostIsland", "Lost Island"),
    ("Fjordur", "Fjordur"),
]
SECRET_ENV = ("SERVER_PASSWORD", "ADMIN_PASSWORD")
# server.env lines never copied from another server (they belong to that server, or are set by the wizard)
NOT_COPIED_ENV = {
    "SESSION_NAME",
    "SERVER_PASSWORD",
    "ADMIN_PASSWORD",
    "GAME_MOD_IDS",
    "SERVER_MAP",
    "SERVER_MAP_MOD_ID",
    "GAME_CLIENT_PORT",
    "UDP_SOCKET_PORT",
    "SERVER_LIST_PORT",
    "RCON_PORT",
}
PASSWORD_RE = re.compile(r"[A-Za-z0-9_.@%+!:-]{1,64}")
PW_ALPHABET = string.ascii_letters + string.digits


class NewServerError(Exception):
    """A new server can't be created or removed; the message (often several lines) is for the user."""

    pass


# ---------------------------------------------------------------- reading the existing servers
def _read(path: str) -> str | None:
    """A text file's contents, or None if it can't be read."""
    try:
        with open(path, encoding="utf-8-sig", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def server_folders(root: str) -> list[str]:
    """Folders that are servers (same rule as the manager: compose.yaml + config/)."""
    out: list[str] = []
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return out
    for n in names:
        d = os.path.join(root, n)
        if (
            os.path.isdir(d)
            and os.path.isfile(os.path.join(d, "compose.yaml"))
            and os.path.isdir(os.path.join(d, "config"))
        ):
            out.append(n)
    return out


def _int(v: object) -> int | None:
    """V as a whole number (quotes and spaces allowed), or None."""
    try:
        return int(str(v).strip().strip("\"'"))
    except (TypeError, ValueError):
        return None


def compose_ports(folder: str) -> set[int]:
    """Every host port a server folder uses: its four ARK ports plus anything published under ports:."""
    env = launchline.container_env(folder)
    ports: set[int] = set()
    game = _int(env.get("GAME_CLIENT_PORT"))
    if game:
        ports.update((game, _int(env.get("UDP_SOCKET_PORT")) or game + 1))
    for k in ("SERVER_LIST_PORT", "RCON_PORT"):
        p = _int(env.get(k))
        if p:
            ports.add(p)
    text = _read(os.path.join(folder, "compose.yaml")) or ""
    # Port lines look like  "7777:7777/udp",  "0.0.0.0:7777:7777/udp"  or  "7777-7778:7777-7778/udp".
    for m in re.finditer(r"^\s*-\s*[\"']?(?:[\d.]+:|\[[^\]]*\]:)?(\d+)(?:-(\d+))?:\d+", text, re.M):
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        ports.update(range(a, min(b, a + 100) + 1))
    return ports


def compose_value(folder: str, key: str) -> str | None:
    """The first `KEY: value` in the folder's compose.yaml, or None."""
    m = re.search(
        r"^\s*" + re.escape(key) + r":\s*\"?([^\"\s#]+)", _read(os.path.join(folder, "compose.yaml")) or "", re.M
    )
    return m.group(1) if m else None


def taken(root: str) -> tuple[dict[int, str], dict[str, str], dict[str, str]]:
    """{port: "server folder name"} for every port used by a server folder, and the names in use."""
    ports: dict[int, str]
    containers: dict[str, str]
    projects: dict[str, str]
    ports, containers, projects = {}, {}, {}
    for n in server_folders(root):
        d = os.path.join(root, n)
        for p in compose_ports(d):
            ports.setdefault(p, n)
        c = launchline.container_name(d)
        if c:
            containers[c] = n
        pr = compose_value(d, "name")
        projects[(pr or n).lower()] = n
    return ports, containers, projects


def host_ports(proc_net: str | None = None) -> set[int]:
    """Ports in use on this PC: listening TCP and bound UDP sockets (all addresses), plus Docker-published ports."""
    proc_net = proc_net or PROC_NET
    used = set()
    for name in ("tcp", "tcp6", "udp", "udp6"):
        text = _read(os.path.join(proc_net, name))
        for line in (text or "").splitlines()[1:]:
            f = line.split()
            if len(f) < 4 or ":" not in f[1]:
                continue
            if name.startswith("tcp") and f[3] != "0A":  # only LISTEN for TCP
                continue
            with contextlib.suppress(ValueError):
                used.add(int(f[1].rsplit(":", 1)[1], 16))
    used.discard(0)
    try:
        r = subprocess.run(
            ["docker", "ps", "--format", "{{.Ports}}"], check=False, capture_output=True, text=True, timeout=10
        )
        if r.returncode == 0:
            for m in re.finditer(r":(\d+)(?:-(\d+))?->", r.stdout):
                a, b = int(m.group(1)), int(m.group(2) or m.group(1))
                used.update(range(a, min(b, a + 100) + 1))
    except (OSError, subprocess.SubprocessError):
        pass
    return used


def docker_names() -> set[str] | None:
    """Names of all Docker containers (running or not), or None if Docker can't be asked."""
    try:
        r = subprocess.run(
            ["docker", "ps", "-a", "--format", "{{.Names}}"], check=False, capture_output=True, text=True, timeout=10
        )
        return set(r.stdout.split()) if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


# ---------------------------------------------------------------- ports
def suggest_ports(root: str, extra_used: Iterable[int] = ()) -> dict[str, int]:
    """{"game","raw","query","rcon"} that no server folder uses and nothing on this PC listens on."""
    servers, _, _ = taken(root)
    busy = set(servers) | host_ports() | set(extra_used)
    game = GAME_PORT_FIRST
    while game in busy or game + 1 in busy:
        game += 2
        if game > PORT_SEARCH_END:
            raise NewServerError("No free game ports found.")
    busy |= {game, game + 1}
    query = rcon = None
    for q in range(QUERY_PORT_FIRST, 27100):  # keep the 2701x / 2702x pairing the existing servers use
        if q not in busy and q + RCON_OFFSET not in busy:
            query, rcon = q, q + RCON_OFFSET
            break
    if query is None:
        query = next(p for p in range(QUERY_PORT_FIRST, 65000) if p not in busy)
        busy.add(query)
        rcon = next(p for p in range(27020, 65000) if p not in busy)
    return {"game": game, "raw": game + 1, "query": query, "rcon": rcon}  # type: ignore[dict-item]  # rcon is set by now


def port_problems(
    root: str, game: int | None, query: int | None, rcon: int | None, check_host: bool = True
) -> list[str]:
    """Readable problems with a set of ports ([] = fine)."""
    out = []
    vals = {"Game port": game, "Query port": query, "RCON port": rcon}
    for label, v in vals.items():
        if not isinstance(v, int) or not PORT_MIN <= v <= PORT_MAX:
            out.append(f"{label} must be a number from {PORT_MIN} to {PORT_MAX}.")
    if out:
        return out
    mine = {"game port": game, "raw socket port (game+1)": game + 1, "query port": query, "RCON port": rcon}  # type: ignore[operator]  # checked above
    seen: dict[int | None, str] = {}
    for label, p in mine.items():
        if p in seen:
            out.append(f"The {label} ({p}) is the same as the {seen[p]}. Every server needs four different ports.")
        seen.setdefault(p, label)
    servers, _, _ = taken(root)
    host = host_ports() if check_host else set()
    for label, p in mine.items():
        if p in servers:
            out.append(f"The {label} {p} is already used by {servers[p]}.")
        elif p in host:
            out.append(f"The {label} {p} is in use on this PC by another program.")
    return out


# ---------------------------------------------------------------- names
def folder_from_name(name: str) -> str:
    """A folder name made from a server name (letters, digits and dashes)."""
    s = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-")[:48].strip("-")
    return s or "New-Server"


def container_from_folder(folder: str) -> str:
    """The Docker container name for a server folder: ark-<folder, lower-case>."""
    return "ark-" + re.sub(r"[^a-z0-9_.-]+", "-", folder.lower()).strip("-.")


def project_from_folder(folder: str) -> str:
    """The Docker Compose project name for a server folder."""
    return re.sub(r"[^a-z0-9_-]+", "-", folder.lower()).strip("-_") or "ark-server"


def generate_password(n: int = 16) -> str:
    """A random password of N letters and digits."""
    return "".join(secrets.choice(PW_ALPHABET) for _ in range(n))


def unique_folder(root: str, base: str) -> str:
    """BASE, or BASE-2, BASE-3 ... so it doesn't clash with a folder in ROOT or a reserved name."""
    names = {n.lower() for n in (os.listdir(root) if os.path.isdir(root) else [])}
    cand, i = base, 2
    while cand.lower() in names or cand.lower() in RESERVED_FOLDERS:
        cand, i = f"{base}-{i}", i + 1
    return cand


# ---------------------------------------------------------------- the plan (validated request)
def defaults(root: str) -> dict[str, Any]:
    """What the wizard starts with."""
    servers = server_folders(root)
    return {
        "maps": [{"id": m, "name": n} for m, n in MAPS],
        "servers": [
            {
                "id": s,
                "name": launchline.read_env_file(os.path.join(root, s, "server.env")).get("SESSION_NAME") or s,
                "map": compose_value(os.path.join(root, s), "SERVER_MAP") or "",
                "mods": launchline.read_env_file(os.path.join(root, s, "server.env")).get("GAME_MOD_IDS", ""),
            }
            for s in servers
        ],
        "ports": suggest_ports(root),
        "adminPassword": generate_password(),
        "preflight": preflight(root),
        "root": os.path.abspath(root),
    }


def _mods(value: object) -> list[str]:
    """'1,2, 3' or a list, Workshop links allowed -> ['1','2','3'] (order kept, duplicates dropped)."""
    items = value if isinstance(value, list) else re.split(r"[\s,]+", str(value or ""))
    out = []
    for item in items:
        it = str(item).strip()
        if not it:
            continue
        m = re.search(r"[?&]id=(\d+)", it)
        v = m.group(1) if m else it
        if not re.fullmatch(r"\d{4,12}", v):
            raise NewServerError(f"“{it}” isn't a Steam Workshop mod ID (a number) or Workshop link.")
        if v not in out:
            out.append(v)
    return out


def plan(root: str, req: dict[str, Any], check_host: bool = True) -> tuple[dict[str, Any], list[str]]:
    """Validate a wizard request. Returns (plan dict, [problems]). Never writes anything."""
    root = os.path.abspath(root)
    problems = []
    name = " ".join(str(req.get("name") or "").split())
    if not name:
        problems.append("Give the server a name.")
    elif len(name) > MAX_NAME:
        problems.append(f"The server name is too long ({MAX_NAME} characters at most).")
    elif re.search(r"[\"\\$`?]", name) or any(ord(c) < 32 for c in name):
        problems.append("The server name can't contain \" \\ $ ` or ?.")
    folder = str(req.get("folder") or "").strip() or (unique_folder(root, folder_from_name(name)) if name else "")
    if folder and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", folder):
        problems.append(
            "The folder name can only use letters, numbers, - _ and . (and must start with a letter or number)."
        )
    elif folder and (
        folder.lower() in RESERVED_FOLDERS
        or os.path.exists(os.path.join(root, folder))
        or folder.lower() in {n.lower() for n in os.listdir(root)}
    ):
        problems.append(f"There is already a folder called {folder} in {root}.")
    map_id = str(req.get("map") or "TheIsland").strip()
    if not re.fullmatch(r"[A-Za-z0-9_]{2,64}", map_id):
        problems.append("The map name can only use letters, numbers and _ (for example TheIsland or Ragnarok).")
    map_mod = str(req.get("mapModId") or "").strip()
    m = re.search(r"[?&]id=(\d+)", map_mod)
    map_mod = m.group(1) if m else map_mod
    if map_mod and not re.fullmatch(r"\d{4,12}", map_mod):
        problems.append("The map's mod ID must be a Steam Workshop ID (a number).")
    copy_from = str(req.get("copyFrom") or "").strip()
    world = str(req.get("world") or "").strip()
    world_src = None
    if world:
        try:
            world_src = worlds.resolve(root, world)
        except worlds.WorldImportError as e:
            problems.append(f"World to import: {e}")
        else:
            if world_src["map"] != map_id:
                problems.append(
                    f"The world to import is for the map {world_src['map']}; set the map to {world_src['map']}."
                )
    raw_mods = req.get("mods")
    if raw_mods is None and world_src:  # not given: the mods the world was played with
        raw_mods = ",".join(world_src["mods"])
    if raw_mods is None and copy_from in server_folders(root):  # not given: the copied server's mods
        raw_mods = launchline.read_env_file(os.path.join(root, copy_from, "server.env")).get("GAME_MOD_IDS", "")
    try:
        mods = _mods(raw_mods)
    except NewServerError as e:
        problems.append(str(e))
        mods = []
    if map_mod:  # a mod map is loaded from its mod, which goes first in the list
        mods = [map_mod] + [x for x in mods if x != map_mod]
    admin = str(req.get("adminPassword") or "")
    join = str(req.get("joinPassword") or "")
    if not admin:
        problems.append("Set an admin password (it is also the RCON password the manager uses).")
    for label, pw in (("admin password", admin), ("join password", join)):
        if pw and not PASSWORD_RE.fullmatch(pw):
            problems.append(
                f"The {label} can use letters, numbers and _ . @ % + ! : - only (no spaces), up to 64 characters."
            )
    if admin and join and admin == join:
        problems.append("Use a different admin password from the join password, or players could use admin commands.")
    if copy_from and copy_from not in server_folders(root):
        problems.append(f"Can't copy settings from {copy_from}: no such server.")
    ports = req.get("ports") or {}
    game, query, rcon = (_int(ports.get(k)) for k in ("game", "query", "rcon"))
    problems += port_problems(root, game, query, rcon, check_host=check_host)
    container = container_from_folder(folder) if folder else ""
    project = project_from_folder(folder) if folder else ""
    if folder:
        _, containers, projects = taken(root)
        if container in containers:
            problems.append(
                f"The container name {container} is already used by {containers[container]}. Pick another folder name."
            )
        elif container in (docker_names() or set()):
            problems.append(f"A Docker container called {container} already exists. Pick another folder name.")
        if project in projects:
            problems.append(
                f"The Docker Compose project name {project} is already used by {projects[project]}. Pick another "
                "folder name."
            )
    p = {
        "name": name,
        "folder": folder,
        "path": os.path.join(root, folder) if folder else "",
        "map": map_id,
        "world": world,
        "worldLabel": world_src["label"] if world_src else "",
        "mapModId": map_mod,
        "mods": mods,
        "adminPassword": admin,
        "joinPassword": join,
        "copyFrom": copy_from,
        "game": game,
        "raw": (game + 1) if game else None,
        "query": query,
        "rcon": rcon,
        "container": container,
        "project": project,
    }
    return p, problems


# ---------------------------------------------------------------- writing the folder
def _sub_once(text: str, pattern: str, repl: str, what: str, flags: int = re.M) -> str:
    """Replace PATTERN in TEXT; NewServerError unless it matched exactly once (WHAT names it)."""
    new, n = re.subn(pattern, repl, text, count=0, flags=flags)
    if n != 1:
        raise NewServerError(f"compose.yaml: expected exactly one {what}, found {n}")
    return new


def _host_tz(root: str) -> str:
    """Time zone for the new server: another server's TZ, else this PC's, else UTC."""
    for s in server_folders(root):
        tz = compose_value(os.path.join(root, s), "TZ")
        if tz:
            return tz
    tz = (_read("/etc/timezone") or "").strip()
    if tz:
        return tz
    try:
        link = os.readlink("/etc/localtime")
        if "zoneinfo/" in link:
            return link.split("zoneinfo/", 1)[1]
    except OSError:
        pass
    return "UTC"


def render_compose(base_text: str, p: dict[str, Any], tz: str | None = None, ids: dict[str, str] | None = None) -> str:
    """compose.yaml for the new server, from the template (or a server copied from) with this server's values."""
    t = base_text.replace("\r\n", "\n")
    lines = t.split("\n")
    i = 0
    while i < len(lines) and (lines[i].startswith("#") or not lines[i].strip()):
        i += 1
    header = [
        f"# {p['name']} - ARK: Survival Evolved (hermsi/ark-server, arkmanager inside)",
        f"# Created {datetime.date.today():%Y-%m-%d} by Supply Crate. Runs on its own: the manager is optional.",
        f"# Start:  ./start.sh        Stop safely: ./stop.sh        Logs: docker logs -f {p['container']}",
        "# Settings: edit config/GameUserSettings.ini and config/Game.ini, then ./stop.sh && ./start.sh",
    ]
    t = "\n".join(header + lines[i:])

    def q(v: object) -> str:
        """V in double quotes."""
        return f'"{v}"'

    t = _sub_once(t, r"^name:\s*.*$", f"name: {p['project']}", "name:")
    t = _sub_once(t, r"^(\s*)container_name:\s*.*$", rf"\g<1>container_name: {p['container']}", "container_name:")
    t = _sub_once(t, r"^(\s*)SERVER_MAP:\s*.*$", rf"\g<1>SERVER_MAP: {p['map']}", "SERVER_MAP:")
    for key, val in (
        ("GAME_CLIENT_PORT", p["game"]),
        ("UDP_SOCKET_PORT", p["raw"]),
        ("SERVER_LIST_PORT", p["query"]),
        ("RCON_PORT", p["rcon"]),
    ):
        t = _sub_once(t, rf"^(\s*){key}:\s*.*$", rf"\g<1>{key}: {q(val)}", f"{key}:")
    if tz:
        t = re.sub(r"^(\s*)TZ:\s*.*$", rf"\g<1>TZ: {tz}", t, count=1, flags=re.M)
    if ids:
        for key in ("PUID", "PGID"):
            if ids.get(key):
                t = re.sub(rf"^(\s*){key}:\s*.*$", rf"\g<1>{key}: {q(ids[key])}", t, count=1, flags=re.M)
    # ports: block -> exactly our four ports
    m = re.search(r"^(\s*)ports:\s*\n((?:\1\s+-.*\n?)+)", t, re.M)
    if not m:
        raise NewServerError("compose.yaml: no ports: list")
    ind = re.match(r"(\s*)", m.group(2)).group(1)  # type: ignore[union-attr]  # always matches
    block = "".join(
        f'{ind}- "{a}:{a}/{proto}"\n'
        for a, proto in ((p["game"], "udp"), (p["raw"], "udp"), (p["query"], "udp"), (p["rcon"], "tcp"))
    )
    t = t[: m.start(2)] + block + t[m.end(2) :]
    if not t.endswith("\n"):
        t += "\n"
    return t


def render_env(base_text: str, p: dict[str, Any]) -> str:
    """server.env: the example's (or the copied server's) lines, with this server's name, passwords and mods."""
    vals = {
        "SESSION_NAME": p["name"],
        "SERVER_PASSWORD": p["joinPassword"],
        "ADMIN_PASSWORD": p["adminPassword"],
        "GAME_MOD_IDS": ",".join(p["mods"]),
    }
    out, done = (
        [
            f"# Secrets and per-server values for {p['name']}. Keep this file private.",
            "# These are passed to the server on the command line and OVERRIDE the same keys in GameUserSettings.ini.",
        ],
        set(),
    )
    lines = base_text.replace("\r\n", "\n").split("\n")
    i = 0
    while (
        i < len(lines) and lines[i].startswith("#") and not re.match(r"#\s*Steam Workshop|#\s*Launch options", lines[i])
    ):
        i += 1  # replace the leading comment block
    for line in lines[i:]:
        k = (
            line.split("=", 1)[0].replace("export ", "").strip()
            if "=" in line and not line.lstrip().startswith("#")
            else None
        )
        if k in vals:
            if k not in done:
                out.append(f"{k}={vals[k]}")
                done.add(k)
        elif k in NOT_COPIED_ENV:
            continue
        else:
            out.append(line)
    missing = [k for k in ("SESSION_NAME", "SERVER_PASSWORD", "ADMIN_PASSWORD", "GAME_MOD_IDS") if k not in done]
    if missing:  # keep them near the top, in the usual order
        out[2:2] = [f"{k}={vals[k]}" for k in missing]
    while out and not out[-1].strip():
        out.pop()
    return "\n".join(out) + "\n"


def ini_set(text: str, section: str, key: str, value: str, add: bool = False) -> str:
    """Line-preserving INI edit: replace key's value in [section] (case-insensitive); add it only if add=True."""
    lines: list[Any] = text.replace("\r\n", "\n").split("\n")  # None marks a line to drop
    sec, start, end = section.lower(), None, None
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            if start is not None:
                end = i
                break
            if s[1:-1].lower() == sec:
                start = i
    if start is not None and end is None:
        end = len(lines)
    if start is not None:
        hit = False
        for i in range(start + 1, end):  # type: ignore[arg-type]  # end is set when start is
            s = lines[i].strip()
            if "=" in s and not s.startswith((";", "#")) and s.split("=", 1)[0].strip().lower() == key.lower():
                if hit:
                    lines[i] = None  # a duplicate of a single-value key would win in ARK: drop it
                else:
                    lines[i] = f"{s.split('=', 1)[0].strip()}={value}"
                    hit = True
        lines = [x for x in lines if x is not None]
        if hit or not add:
            return "\n".join(lines)
        e = start + 1
        while e < len(lines) and not (lines[e].strip().startswith("[") and lines[e].strip().endswith("]")):
            e += 1
        while e > start + 1 and not lines[e - 1].strip():
            e -= 1
        lines.insert(e, f"{key}={value}")
        return "\n".join(lines)
    if not add:
        return "\n".join(lines)
    while lines and not lines[-1].strip():
        lines.pop()
    return "\n".join([*lines, "", f"[{section}]", f"{key}={value}", ""])


def render_gus(base_text: str, p: dict[str, Any], max_players: str) -> str:
    """GameUserSettings.ini for the new server: its name, passwords, ports, mods and max players."""
    t = base_text
    t = ini_set(t, "SessionSettings", "SessionName", p["name"], add=True)
    t = ini_set(t, "ServerSettings", "RCONEnabled", "True", add=True)
    # Values that belong to the server copied from: replace them if they are in the file (server.env wins anyway).
    t = ini_set(t, "ServerSettings", "ServerAdminPassword", p["adminPassword"])
    t = ini_set(t, "ServerSettings", "ServerPassword", p["joinPassword"])
    t = ini_set(t, "ServerSettings", "RCONPort", str(p["rcon"]))
    t = ini_set(t, "SessionSettings", "Port", str(p["game"]))
    t = ini_set(t, "SessionSettings", "QueryPort", str(p["query"]))
    t = ini_set(t, "ServerSettings", "ActiveMods", ",".join(p["mods"]))
    # Written even when the base file has no [/Script/Engine.GameSession] yet, so the settings page shows the same
    # max players as server.env (MAX_PLAYERS wins at start-up anyway).
    t = ini_set(t, "/Script/Engine.GameSession", "MaxPlayers", max_players, add=True)
    return t if t.endswith("\n") else t + "\n"


def render_readme(p: dict[str, Any], manager_dir: str) -> str:
    """README.md for the new server folder."""
    rcon = f"PYTHONPATH={manager_dir} python3 -m supply_crate.rcon"
    mods = ",".join(p["mods"]) or "none"
    rows = [
        ("Map", p["map"] + (f" (mod {p['mapModId']})" if p["mapModId"] else "")),
        ("Game port", f"{p['game']}/udp (raw socket {p['raw']}/udp)"),
        ("Query port", f"{p['query']}/udp"),
        ("RCON", f"{p['rcon']}/tcp (LAN only, don't forward)"),
        ("Container", f"`{p['container']}`"),
        ("Mods", mods),
    ]
    if p["copyFrom"]:
        rows.append(("Settings", f"copied from {p['copyFrom']} when created"))
    if p.get("world"):
        rows.append(("World", f"imported from {p.get('worldLabel') or p['world']} when created"))
    out = [
        f"# {p['name']}",
        "",
        f"Created {datetime.date.today():%Y-%m-%d} with Supply Crate. This folder runs on its own with Docker: "
        "the manager is optional.",
        "",
        "| | |",
        "|---|---|",
    ]
    out += [f"| {a} | {b} |" for a, b in rows]
    out += [
        "",
        "For play from the internet, forward the game, raw socket and query ports (UDP) on your router. "
        "Never forward the RCON port.",
        "",
        "## Files",
        "- `start.sh`, `stop.sh`: one-line wrappers that find and call the shared scripts in "
        "`ark-server-manager/scripts/`",
        "- `compose.yaml`: the server definition (map, ports, container)",
        "- `server.env`: session name, passwords, max players, mod list and launch options. **These override the "
        "INI.** Keep it private.",
        "- `config/GameUserSettings.ini`, `config/Game.ini`: your settings. Copied into the server on every start.",
        "- `data/`: game files, saves (`data/server/ShooterGame/Saved/SavedArks`), backups (`data/backup`), logs",
        "",
        "## First start",
        f"`./start.sh` downloads the game files and mods first (about 20 GB or more), which can take a long time. "
        f"Follow along with `docker logs -f {p['container']}`.",
        "",
        "## Everyday",
        "- Start: `./start.sh`",
        "- Stop safely: `./stop.sh` (5-minute warning) or `./stop.sh 0` (no warning)",
        "- Stuck in a crash loop / not answering RCON: `./stop.sh --force` (no save)",
        f"- Save the world now: `{rcon} . --save-and-wait`",
        f"- Any RCON command: `{rcon} . ListPlayers` (uses ADMIN_PASSWORD from server.env)",
        "- Change settings: edit `config/` and `server.env` (or use the manager), then `./stop.sh` and `./start.sh`",
        "- Update game/mods: just restart. Updates run on start.",
        "",
        "Avoid `docker compose down` / `docker stop` while players are on. Use `./stop.sh`.",
        "",
    ]
    return "\n".join(out)


def _ids_from(root: str, copy_from: str) -> dict[str, str]:
    """PUID/PGID for the container: from the copied server, any other server, or this user."""
    order = ([copy_from] if copy_from else []) + server_folders(root)
    for s in order:
        d = os.path.join(root, s)
        puid, pgid = compose_value(d, "PUID"), compose_value(d, "PGID")
        if puid and pgid:
            return {"PUID": puid, "PGID": pgid}
    return {"PUID": str(os.getuid()), "PGID": str(os.getgid())}


def create(
    root: str, req: dict[str, Any], log: Callable[[str], object] = print, check_host: bool = True
) -> dict[str, Any]:
    """Write the new server folder. Returns the plan. Raises NewServerError with all problems."""
    root = os.path.abspath(root)
    p, problems = plan(root, req, check_host=check_host)
    if problems:
        raise NewServerError("\n".join(problems))
    src = os.path.join(root, p["copyFrom"]) if p["copyFrom"] else None
    tpl_compose = _read(os.path.join(TEMPLATE, "compose.yaml"))
    if tpl_compose is None:
        raise NewServerError(f"Template not found: {TEMPLATE}")
    tz = (compose_value(src, "TZ") if src else None) or _host_tz(root)
    ids = _ids_from(root, p["copyFrom"])
    notes = []
    compose = None
    if src:
        try:
            compose = render_compose(_read(os.path.join(src, "compose.yaml")) or "", p, tz, ids)
        except NewServerError as e:
            notes.append(f"{p['copyFrom']}'s compose.yaml has an unusual layout ({e}); used the standard one instead.")
    if compose is None:
        compose = render_compose(tpl_compose, p, tz, ids)
    env_base = (
        (_read(os.path.join(src, "server.env")) if src else None)
        or _read(os.path.join(TEMPLATE, "server.env.example"))
        or ""
    )
    env = render_env(env_base, p)
    gus_src = (
        (_read(os.path.join(src, "config", "GameUserSettings.ini")) if src else None)
        or _read(os.path.join(TEMPLATE, "config", "GameUserSettings.ini"))
        or "[ServerSettings]\n"
    )
    game_ini = (
        (_read(os.path.join(src, "config", "Game.ini")) if src else None)
        or _read(os.path.join(TEMPLATE, "config", "Game.ini"))
        or "[/script/shootergame.shootergamemode]\n"
    )
    maxp = launchline.read_env_file(os.path.join(src, "server.env")).get("MAX_PLAYERS") if src else None
    maxp = maxp or launchline.read_env_file(os.path.join(TEMPLATE, "server.env.example")).get("MAX_PLAYERS") or "70"
    gus = render_gus(gus_src, p, maxp)
    readme = render_readme(p, REPO_DIR)

    # Build in a hidden folder next to the final one, then rename: the manager never sees a half-made server.
    tmp = tempfile.mkdtemp(prefix=f".new-{p['folder']}-", dir=root)
    try:
        os.makedirs(os.path.join(tmp, "config"))
        os.makedirs(os.path.join(tmp, "data"))  # made by us, so Docker doesn't create it owned by root
        files = {
            "compose.yaml": compose,
            "server.env": env,
            "config/GameUserSettings.ini": gus,
            "config/Game.ini": game_ini,
            "README.md": readme,
        }
        for rel, text in files.items():
            with open(os.path.join(tmp, rel), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        os.chmod(os.path.join(tmp, "server.env"), 0o600)
        for s in ("start.sh", "stop.sh"):
            shutil.copyfile(os.path.join(TEMPLATE, s), os.path.join(tmp, s))
            os.chmod(os.path.join(tmp, s), 0o755)  # noqa: S103  # scripts must be executable
        os.chmod(tmp, 0o755)  # noqa: S103  # scripts must be executable
        if os.path.exists(p["path"]):
            raise NewServerError(f"{p['path']} appeared while the server was being created.")
        os.rename(tmp, p["path"])
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    log(f"Created {p['path']}")
    p["notes"] = notes
    return p


# ---------------------------------------------------------------- before a first start
def preflight(root: str) -> dict[str, Any]:
    """Disk and memory check for a first start. {"ok", "checks": [{"level","text"}], "diskFreeGB", "ramFreeGB"}."""
    checks = []
    disk = ram = None
    try:
        disk = shutil.disk_usage(root).free / 1024**3
        lvl = "ok" if disk >= NEED_DISK_GB else "bad"
        checks.append(
            {
                "level": lvl,
                "text": f"{disk:.0f} GB free on the servers' drive"
                + (
                    "."
                    if lvl == "ok"
                    else f": a new server needs about {NEED_DISK_GB} GB (game files, mods, saves, backups)."
                ),
            }
        )
    except OSError as e:
        checks.append({"level": "warn", "text": f"Couldn't check free disk space: {e}"})
    mem = _read(MEMINFO)
    m = re.search(r"^MemAvailable:\s+(\d+)\s*kB", mem or "", re.M)
    if m:
        ram = int(m.group(1)) / 1024**2
        lvl = "ok" if ram >= NEED_RAM_GB else "bad"
        checks.append(
            {
                "level": lvl,
                "text": f"{ram:.1f} GB of memory available"
                + (
                    "."
                    if lvl == "ok"
                    else f": an ARK server needs about {NEED_RAM_GB} GB. Stop another server first, "
                    "or the PC may run out of memory and kill a server mid-save."
                ),
            }
        )
    else:
        checks.append({"level": "warn", "text": "Couldn't check free memory."})
    if docker_names() is None:
        checks.append({"level": "bad", "text": "Docker isn't reachable, so the server can't be started from here."})
    return {
        "ok": not any(c["level"] == "bad" for c in checks),
        "checks": checks,
        "diskFreeGB": round(disk, 1) if disk is not None else None,
        "ramFreeGB": round(ram, 1) if ram is not None else None,
    }


# ---------------------------------------------------------------- removing a server
def archive_dir(root: str) -> str:
    """<ArkServers>/Archive: next to the Servers folder (or inside the servers root if that's where Archive is)."""
    root = os.path.abspath(root)
    parent = os.path.dirname(root)
    if os.path.isdir(os.path.join(root, "Archive")) and not os.path.isdir(os.path.join(parent, "Archive")):
        return os.path.join(root, "Archive")
    return os.path.join(parent, "Archive")


def container_state(ctr: str) -> str | None:
    """'running', 'exited', ... ; '' if there is no such container; None if Docker can't be asked."""
    try:
        r = subprocess.run(
            ["docker", "ps", "-a", "--format", "{{.Names}}"], check=False, capture_output=True, text=True, timeout=15
        )
        if r.returncode != 0:
            return None
        if ctr not in r.stdout.split():
            return ""
        r = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Status}}", ctr],
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def remove(root: str, folder: str, log: Callable[[str], object] = print) -> str:
    """Take a STOPPED server out of the manager.

    Removes its (stopped) container, then moves the whole folder to Archive/<folder>-removed-<time>/. Nothing is
    deleted: game files, world, backups and settings all move with it.
    To bring it back, move the folder back into the servers folder and run ./start.sh.
    """
    root = os.path.abspath(root)
    if folder not in server_folders(root):
        raise NewServerError(f"There is no server called {folder}.")
    d = os.path.join(root, folder)
    ctr = launchline.container_name(d)
    state = container_state(ctr) if ctr else ""
    if state is None:
        raise NewServerError("Can't ask Docker about the server's container, so nothing was changed.")
    if state in ("running", "restarting", "paused"):
        raise NewServerError(
            f"The server is still {state}. Stop it first (Remove does this for you); "
            "if it is stuck in a crash loop, use Force stop."
        )
    dest_root = archive_dir(root)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H.%M.%S")
    dest = os.path.join(dest_root, f"{folder}-removed-{stamp}")
    try:
        os.makedirs(dest_root, exist_ok=True)
    except OSError as e:
        raise NewServerError(f"Can't create {dest_root}: {e}") from e
    if os.stat(dest_root).st_dev != os.stat(d).st_dev:
        raise NewServerError(
            f"{dest_root} is on a different drive, so the folder can't simply be moved there. Nothing was changed."
        )
    if state:
        r = subprocess.run(["docker", "rm", ctr], check=False, capture_output=True, text=True, timeout=60)  # type: ignore[list-item]  # state is only set when ctr is
        if r.returncode != 0:
            raise NewServerError(
                f"Docker couldn't remove the container {ctr}: {(r.stderr or r.stdout).strip()}. Nothing was moved."
            )
        log(f"Removed the stopped container {ctr} (it is made again by ./start.sh if you bring the server back).")
        project = compose_value(d, "name") or folder.lower()
        subprocess.run(
            ["docker", "network", "rm", f"{project}_default"], check=False, capture_output=True, text=True, timeout=30
        )
    try:
        os.rename(d, dest)
    except OSError as e:
        raise NewServerError(
            f"Couldn't move {d} to {dest}: {e}. The container was removed; ./start.sh makes it again."
        ) from e
    try:
        with open(os.path.join(dest, "REMOVED.txt"), "w", encoding="utf-8") as f:
            f.write(
                f"Removed from the manager on {stamp}. It was {d}\n"
                "Nothing was deleted: the world, backups, settings and game files are all in this folder.\n"
                f"To bring it back: move this folder back to {root}/{folder} and run ./start.sh there.\n"
                "To free the disk space for good: delete this folder (the data/ folder holds the ~20 GB of game "
                "files).\n"
            )
    except OSError:
        pass
    log(f"Moved the server folder to {dest}. Nothing was deleted.")
    return dest


# ---------------------------------------------------------------- CLI
def _default_root() -> str:
    """The servers folder: ARK_SERVERS_ROOT, else ../Servers next to the manager, else the parent folder."""
    env = os.environ.get("ARK_SERVERS_ROOT")
    if env:
        return env
    parent = os.path.dirname(REPO_DIR)
    nested = os.path.join(parent, "Servers")
    return nested if os.path.isdir(nested) else parent


def main(argv: list[str]) -> int:
    """Command-line entry point; returns the exit code (see the module docstring)."""
    ap = argparse.ArgumentParser(description="Create a new ARK server folder.", usage=__doc__)
    ap.add_argument("cmd", choices=("ports", "check", "create", "remove"))
    ap.add_argument("--server", help="remove: the server folder name (it must be stopped)")
    ap.add_argument("root", nargs="?", default=_default_root())
    ap.add_argument("--name")
    ap.add_argument("--folder")
    ap.add_argument("--map", default="TheIsland")
    ap.add_argument("--map-mod-id", default="")
    ap.add_argument("--copy-from", default="")
    ap.add_argument("--mods", default=None, help="default: none, or the --copy-from server's mods")
    ap.add_argument("--admin-password")
    ap.add_argument("--join-password", default="")
    ap.add_argument("--ports", help="GAME,QUERY,RCON (raw socket = GAME+1)")
    a = ap.parse_args(argv[1:])
    if a.cmd == "ports":
        used, _, _ = taken(a.root)
        s = suggest_ports(a.root)
        print(f"Suggested: game {s['game']}/udp, raw {s['raw']}/udp, query {s['query']}/udp, RCON {s['rcon']}/tcp")
        for p in sorted(used):
            print(f"  {p:5d}  {used[p]}")
        return 0
    if a.cmd == "remove":
        if not a.server:
            ap.error("remove needs --server <folder name>")
        try:
            remove(a.root, a.server, log=lambda *x: print(*x, flush=True))
        except NewServerError as e:
            print(f"ERROR: {e}", flush=True)
            return 1
        return 0
    if a.cmd == "check":
        r = preflight(a.root)
        for c in r["checks"]:
            print(f"[{c['level']}] {c['text']}")
        return 0 if r["ok"] else 1
    if not a.name:
        ap.error("create needs --name")
    if a.ports:
        g, q, r = (int(x) for x in a.ports.split(","))
        ports = {"game": g, "query": q, "rcon": r}
    else:
        ports = suggest_ports(a.root)
    admin = a.admin_password or generate_password()
    try:
        p = create(
            a.root,
            {
                "name": a.name,
                "folder": a.folder,
                "map": a.map,
                "mapModId": a.map_mod_id,
                "copyFrom": a.copy_from,
                "mods": a.mods,
                "adminPassword": admin,
                "joinPassword": a.join_password,
                "ports": ports,
            },
        )
    except NewServerError as e:
        print("Not created:\n" + str(e))
        return 2
    for n in p["notes"]:
        print("Note: " + n)
    print(
        f"Ports: game {p['game']}, raw {p['raw']}, query {p['query']}, RCON {p['rcon']}. "
        f"Admin password is in {os.path.join(p['path'], 'server.env')}."
    )
    print(f"Start it with: cd '{p['path']}' && ./start.sh")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
