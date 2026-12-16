"""Launch line view for one server folder. Python 3 standard library only.

Shows the full ARK command line three ways and checks the world's save format against it:
  running  - read from the live ShooterGameServer process (exact; only while the server runs)
  logged   - the newest "Commandline:" line in ARK's own logs (often missing on Linux: ARK writes its log in 4 KB
             blocks, so a log cut off by a stop may never have received that line)
  next     - what the next start will use, built from compose.yaml + server.env the same way the container does
             (hermsi/ark-server's entrypoint turns server.env into arkmanager options; arkmanager builds the line)

Save format: ARK writes the save version as the first two bytes of <Map>.ark. Version 9 and older = the classic
format. Version 11 = written by a server launched with -newsaveformat. A version-11 world only loads with
-newsaveformat; without it ARK fails to load it, falls back to an older dated save and then crash-loops ("Can't load
world save file").

    python3 -m supply_crate.launchline show  <server-folder>   # print everything (passwords hidden)
    python3 -m supply_crate.launchline check <server-folder>   # exit 3 if the next start would not load the world
"""

import datetime
import json
import re
import shlex
import subprocess
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Literal, NotRequired, TypedDict

from . import StrPath
from .settings import load_settings

SAVED = Path("data", "server", "ShooterGame", "Saved")
ARKS = SAVED / "SavedArks"
LOGS = SAVED / "Logs"
AM_DIR = Path("data", "arkmanager")
SECRET_KEYS = {"serverpassword", "serveradminpassword", "spectatorpassword"}
NEW_FORMAT_MIN = 11
CLASSIC_FORMAT_MAX = 9  # save versions 1..9 are the classic format
NEWSAVE_FLAG = "-newsaveformat"
EXIT_BLOCK = 3

# What hermsi/ark-server's instance config (data/arkmanager/instances/main.cfg) contains; used before the
# container has created that file (first start).
DEFAULT_INSTANCE_CFG = """
ark_RCONEnabled="True"
ark_RCONPort=${RCON_PORT}
ark_SessionName=${SESSION_NAME}
ark_Port=${GAME_CLIENT_PORT}
ark_QueryPort=${SERVER_LIST_PORT}
ark_ServerPassword=${SERVER_PASSWORD}
ark_ServerAdminPassword=${ADMIN_PASSWORD}
ark_MaxPlayers=${MAX_PLAYERS}
ark_GameModIds=${GAME_MOD_IDS}
"""
# Image defaults (Dockerfile ENV) that matter for the line.
IMAGE_ENV = {
    "SERVER_MAP": "TheIsland",
    "SESSION_NAME": "Dockerized ARK Server by github.com/hermsi1337",
    "GAME_CLIENT_PORT": "7777",
    "SERVER_LIST_PORT": "27015",
    "RCON_PORT": "27020",
    "MAX_PLAYERS": "20",
    "ADMIN_PASSWORD": "",
    "SERVER_PASSWORD": "",
    "GAME_MOD_IDS": "",
    "ARK_EXTRA_OPTS": "",
    "DISABLE_BATTLEYE": "false",
    "ENABLE_CROSSPLAY": "false",
    "ARK_SERVER_VOLUME": "/app",
}

# Plain-language notes for switches people meet often.
KNOWN_FLAGS = {
    "-newsaveformat": "Newer, faster save format. Worlds saved with it only load with it.",
    "-nobattleye": "BattlEye anti-cheat off (DISABLE_BATTLEYE)",
    "-crossplay": "Epic Games players can join",
    "-forceallowcaveflyers": "Flyers allowed in caves",
    "-enableidleplayerkick": "Idle players are kicked",
    "-servergamelog": "Writes a server game log",
    "-servergamelogincludetribelogs": "Tribe logs in the game log",
    "-usecache": "Faster startup (cache)",
    "-preventhibernation": "Whole map stays active",
    "-forcerespawndinos": "Wild dino wipe at every start",
    "-exclusivejoin": "Whitelist only",
    "-autodestroystructures": "Auto-destroy abandoned structures",
    "-notransferfromfiltering": "Transfers from any server",
    "-usedynamicconfig": "Official dynamic config",
    "-activeevent": "Seasonal event",
    "-minimumtimebetweeninventoryretrieval": "Seconds between inventory retrievals",
    "-clusterid": "Cluster",
    "-clusterdiroverride": "Cluster folder",
}


# ---------------------------------------------------------------- data shapes
FormatName = Literal["new", "classic", "unknown"]


class SaveFormat(TypedDict):
    """The save format of an .ark file: its save version and what that means."""

    version: int | None
    format: FormatName


class WorldInfo(TypedDict):
    """The map's .ark save: file name and whether it exists; when it does, its time, size and save format."""

    file: str
    exists: bool
    time: NotRequired[float]
    size: NotRequired[int]
    version: NotRequired[int | None]
    format: NotRequired[FormatName]


class LoggedLine(TypedDict):
    """The newest launch line found in ARK's logs: its arguments, log file, time, and how many logs are newer."""

    args: list[str]
    file: str
    time: float
    newer: int


class ParsedLine(TypedDict):
    """A launch line split up: the map, the ?key=value options (value None for a bare key) and the -switches."""

    map: str
    query: list[tuple[str, str | None]]
    opts: list[str]


# "from" is a Python keyword, so these use the functional form.
_ChangeBase = TypedDict("_ChangeBase", {"what": str, "from": str | None, "to": str | None})


class Change(_ChangeBase):
    """One difference between the running and the next launch line; SECRET: the values are hidden."""

    secret: NotRequired[bool]


class Check(TypedDict):
    """One message of the save-format check: level (danger, warn, info, ok), a fixed id and its text."""

    level: str
    id: str
    text: str


class LineView(TypedDict):
    """One launch line as the page shows it: masked arguments, as text and split up."""

    args: list[str]
    text: str
    parsed: ParsedLine


class LoggedView(LineView):
    """The logged launch line as the page shows it, with where and when it was found."""

    file: str
    time: float
    newer: int


class Report(TypedDict):
    """Everything the Launch line page shows."""

    world: WorldInfo
    state: str | None
    container: str | None
    next: LineView
    running: LineView | None
    logged: LoggedView | None
    pending: list[Change]
    checks: list[Check]
    flags: dict[str, str]


# ---------------------------------------------------------------- small helpers
def _read(path: StrPath, limit: int | None = None) -> bytes | None:
    """File contents (at most LIMIT bytes), or None if it can't be read."""
    try:
        with Path(path).open("rb") as f:
            return f.read(limit) if limit else f.read()
    except OSError:
        return None


def read_env_file(path: StrPath) -> dict[str, str]:
    """KEY=value lines of an env file as a dict (comments, `export` and surrounding quotes removed)."""
    out = {}
    data = _read(path)
    for line in (data or b"").decode("utf-8-sig", "replace").splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        k = k.replace("export ", "").strip()
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        out[k] = v
    return out


def compose_environment(folder: StrPath) -> dict[str, str]:
    """The environment: block of compose.yaml as a dict (map or list form). Simple YAML only."""
    text = (_read(Path(folder, "compose.yaml")) or b"").decode("utf-8", "replace")
    out, indent = {}, None
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        ind = len(line) - len(line.lstrip())
        if indent is None:
            if re.match(r"\s*environment:\s*$", line):
                indent = ind
            continue
        if ind <= indent:
            indent = None
            if re.match(r"\s*environment:\s*$", line):
                indent = ind
            continue
        s = line.strip()
        m = re.match(r"-\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$", s) or re.match(r"([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*)$", s)
        if m:
            v = re.sub(r"\s+#.*$", "", m.group(2)).strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            out[m.group(1)] = v
    return out


def container_env(folder: StrPath) -> dict[str, str]:
    """Environment the container gets: image defaults < server.env (env_file) < compose environment:."""
    env = dict(IMAGE_ENV)
    env.update(read_env_file(Path(folder, "server.env")))
    env.update(compose_environment(folder))
    return env


def container_name(folder: StrPath) -> str | None:
    """container_name: from compose.yaml, or None."""
    m = re.search(
        r"^\s*container_name:\s*\"?([^\"\s]+)",
        (_read(Path(folder, "compose.yaml")) or b"").decode("utf-8", "replace"),
        re.M,
    )
    return m.group(1) if m else None


def _expand(value: str, env: dict[str, str]) -> str:
    """${VAR}, ${VAR:-default}, $VAR, like the shell would for arkmanager's config files."""

    def rep(m: re.Match[str]) -> str:
        """Replacement for one $VAR / ${VAR:-default} match."""
        name, default = m.group(1) or m.group(3), m.group(2)
        v = env.get(name, "")
        return v if v or default is None else default

    return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}|\$([A-Za-z_][A-Za-z0-9_]*)", rep, value)


def _cfg_assignments(text: str, env: dict[str, str]) -> Iterator[tuple[str, str]]:
    """Yield (varname, value) for ark_/arkopt_/arkflag_ assignments in an arkmanager config file, in file order.

    Understands  NAME=value  # comment  and  [ -z "${X}" ] || NAME=value  (skipped when X is empty).
    """
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        g = re.match(r'\[\s*-z\s+"?\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?"?\s*\]\s*\|\|\s*(.*)$', s)
        if g:
            if not env.get(g.group(1)):
                continue
            s = g.group(2)
        m = re.match(r"((?:ark|arkopt|arkflag)_[A-Za-z0-9_]+)=(.*)$", s)
        if not m:
            continue
        v = m.group(2)
        if v[:1] in "\"'":
            q = v[0]
            end = v.find(q, 1)
            v = v[1:end] if end > 0 else v[1:]
        else:
            v = re.split(r"\s", v, maxsplit=1)[0]
        yield m.group(1), _expand(v, env)


def _arkopt(token: str) -> tuple[str, str]:
    """Split a launch option the way arkmanager's addArkOpt does.

    '-Flag' -> ('arkflag_Flag','true'); '-Name=val' -> ('arkopt_Name','val').
    """
    name, sep, val = token.partition("=")
    dash = name.startswith("-")
    name = re.sub(r"[^A-Za-z0-9_]", "_", name.lstrip("-") if dash else name)
    if not dash:
        return "ark_" + name, val
    return ("arkflag_" + name, "true") if not sep or val == "" else ("arkopt_" + name, val)


# ---------------------------------------------------------------- the three lines
def _config_variables(folder: StrPath, env: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """({varname: value} from arkmanager.cfg and the instance file, the instance file's names in file order)."""
    inst = _read(Path(folder, AM_DIR, "instances", "main.cfg"))
    inst_text = inst.decode("utf-8", "replace") if inst is not None else DEFAULT_INSTANCE_CFG
    glob = (_read(Path(folder, AM_DIR, "arkmanager.cfg")) or b"").decode("utf-8", "replace")
    variables = dict(_cfg_assignments(glob, env))  # varname -> value
    order = []  # instance-file order (what arkmanager uses first)
    for name, val in _cfg_assignments(inst_text, env):
        variables[name] = val
        order.append(name)
    return variables, order


def _entrypoint_options(env: dict[str, str]) -> list[str]:
    """The image's entrypoint: ARK_EXTRA_OPTS, DISABLE_BATTLEYE, ENABLE_CROSSPLAY become --arkopt arguments."""
    extra = env.get("ARK_EXTRA_OPTS", "").split()
    if env.get("DISABLE_BATTLEYE", "").lower() == "true":
        extra.append("-NoBattlEye")
    if env.get("ENABLE_CROSSPLAY", "").lower() == "true":
        extra.append("-crossplay")
    return extra


def next_line(folder: StrPath) -> list[str]:
    """Arguments (without the program) that the next start will use, plus where each part comes from."""
    env = container_env(folder)
    variables, order = _config_variables(folder, env)
    for tok in _entrypoint_options(env):
        n, v = _arkopt(tok)
        variables[n] = v
    # arkmanager doRun: map, then ark_ options (config order, then the rest), ?listen, then flags/options.
    names = list(order)
    for prefix in ("ark_", "arkflag_", "arkopt_"):
        names += sorted(v for v in variables if v.startswith(prefix))
    url, opts = env.get("SERVER_MAP") or "TheIsland", []
    for name in dict.fromkeys(names):  # each once, first place kept
        val = variables[name]
        if name.startswith("ark_"):
            key = name[4:]
            url += f"?{key}={val}" if val else f"?{key}"
        elif name.startswith("arkflag_"):
            opts.append("-" + name[8:])
        elif val:
            opts.append(f"-{name[7:]}={val}")
    return [url + "?listen", *opts]


def running_line(container: str | None, docker: str = "docker") -> list[str] | None:
    """Arguments of the live ShooterGameServer (program name dropped), or None if it isn't running / can't be read."""
    if not container:
        return None
    pid = None
    try:
        r = subprocess.run(
            [docker, "top", container, "-eo", "pid,comm"], check=False, capture_output=True, text=True, timeout=10
        )
        if r.returncode == 0:
            for line in r.stdout.splitlines()[1:]:
                parts = line.split(None, 1)
                if len(parts) == 2 and parts[1].strip().startswith("ShooterGameServ"):
                    pid = parts[0]
                    break
    except (OSError, subprocess.SubprocessError):
        return None
    raw = _read(load_settings().proc / pid / "cmdline") if pid and pid.isdigit() else None
    if raw is None and pid:  # e.g. the manager runs in its own container: ask inside the server's container
        try:
            r = subprocess.run(
                [
                    docker,
                    "exec",
                    container,
                    "sh",
                    "-c",
                    'p=$(pgrep -x ShooterGameServ | head -n 1); [ -n "$p" ] && cat /proc/$p/cmdline',
                ],
                check=False,
                capture_output=True,
                timeout=10,
            )
            raw = r.stdout if r.returncode == 0 and r.stdout else None
        except (OSError, subprocess.SubprocessError):
            raw = None
    if not raw:
        return None
    argv = raw.decode("utf-8", "replace").rstrip("\0").split("\0")
    return argv[1:] if argv and "ShooterGame" in argv[0] else argv


def logged_line(folder: StrPath, max_files: int = 40) -> LoggedLine | None:
    """Newest 'Commandline:' line in ARK's logs: {"args", "file", "time"} or None."""
    d = Path(folder, LOGS)
    try:
        names = [p.name for p in d.iterdir() if re.fullmatch(r"ShooterGame(-backup-[\d.\-]+)?\.log", p.name)]
    except OSError:
        return None
    files = sorted((((d / n).stat().st_mtime, n) for n in names), reverse=True)[:max_files]
    for newer, (mtime, n) in enumerate(files):
        data = _read(d / n, 256 * 1024) or b""
        m = re.search(rb"\]Commandline:\s*(.*)", data)
        if m:
            # ARK's log timestamps are UTC: [2026.11.29-06.25.34:490]
            stamp = re.search(
                rb"\[(\d{4})\.(\d\d)\.(\d\d)-(\d\d)\.(\d\d)\.(\d\d)", data[max(0, m.start() - 40) : m.start() + 1]
            )
            started = None
            if stamp:
                parts = map(int, stamp.groups())
                started = datetime.datetime(*parts, tzinfo=datetime.UTC).timestamp()  # type: ignore[misc, arg-type]
            return {
                "args": split_line(m.group(1).decode("utf-8", "replace").strip()),
                "file": n,
                "time": started or mtime,
                "newer": newer,
            }
    return None


def split_line(text: str) -> list[str]:
    """Split a logged command line into args. Linux quotes the map URL (it has spaces); Windows logs don't."""
    text = text.strip()
    if text.startswith('"'):
        try:
            return shlex.split(text)
        except ValueError:
            pass
    m = re.match(r"(\S.*?)(?=\s+-[A-Za-z]|$)(.*)$", text)
    if not m:
        return [text]
    return [m.group(1), *m.group(2).split()]


# ---------------------------------------------------------------- parse, mask, compare
def parse(args: Sequence[str] | None) -> ParsedLine:
    """Split launch arguments into {"map", "query": [[key, value|None]], "opts": [tokens]}."""
    args = list(args or [])
    url = next((a for a in args if not a.startswith("-")), "")
    parts = url.split("?")
    query: list[tuple[str, str | None]] = []
    for p in parts[1:]:
        k, sep, v = p.partition("=")
        query.append((k, v if sep else None))
    return {"map": parts[0], "query": query, "opts": [a for a in args if a.startswith("-")]}


def masked(args: Sequence[str] | None) -> list[str]:
    """Copy of ARGS with password values in the map URL replaced by dots."""
    out = []
    for arg in args or []:
        a = arg
        if not a.startswith("-") and "?" in a:
            a = "?".join(
                p
                if p.partition("=")[0].lower() not in SECRET_KEYS or not p.partition("=")[2]
                else p.partition("=")[0] + "=••••"
                for p in a.split("?")
            )
        out.append(a)
    return out


def text_of(args: Sequence[str] | None) -> str:
    """One readable line, map URL quoted like the Linux log does."""
    return " ".join((f'"{a}"') if (" " in a and not a.startswith("-")) else a for a in args or [])


def _flagkey(tok: str) -> str:
    """A switch's name without its value, lower-case: '-Foo=1' -> '-foo'."""
    return tok.split("=", 1)[0].lower()


def has_flag(args: Sequence[str] | None, flag: str) -> bool:
    """Whether the command line has the switch FLAG (case-insensitive, with or without a value)."""
    return any(_flagkey(t) == flag.lower() for t in parse(args)["opts"])


def diff(old: Sequence[str] | None, new: Sequence[str] | None) -> list[Change]:
    """What changes going from old to new (case-insensitive like ARK). Secrets are compared, never shown."""
    a, b = parse(old), parse(new)
    out: list[Change] = []
    if a["map"].lower() != b["map"].lower():
        out.append({"what": "map", "from": a["map"], "to": b["map"]})
    qa = {k.lower(): (k, v) for k, v in a["query"]}
    qb = {k.lower(): (k, v) for k, v in b["query"]}
    for k in list(qa) + [k for k in qb if k not in qa]:
        va, vb = qa.get(k), qb.get(k)
        if va and vb and va[1] == vb[1]:
            continue
        name = (vb or va)[0]  # type: ignore[index]  # k is in qa or qb, so one is set
        secret = k in SECRET_KEYS
        out.append(
            {
                "what": name,
                "from": None if not va else ("••••" if secret and va[1] else va[1] or "(on)"),
                "to": None if not vb else ("••••" if secret and vb[1] else vb[1] or "(on)"),
                "secret": secret,
            }
        )
    oa = {_flagkey(t): t for t in a["opts"]}
    ob = {_flagkey(t): t for t in b["opts"]}
    for k in list(oa) + [k for k in ob if k not in oa]:
        if oa.get(k) is not None and ob.get(k) is not None and oa[k].lower() == ob[k].lower():
            continue
        what = (ob.get(k) or oa.get(k)).split("=", 1)[0]  # type: ignore[union-attr]  # k is in oa or ob
        out.append({"what": what, "from": oa.get(k), "to": ob.get(k)})
    return out


# ---------------------------------------------------------------- save format
def save_format(path: StrPath) -> SaveFormat | None:
    """{"version", "format": "new"|"classic"|"unknown"} from the first two bytes of an .ark file, or None."""
    head = _read(path, 2)
    if not head or len(head) < 2:
        return None
    v = int.from_bytes(head, "little", signed=True)
    return {"version": v, "format": format_name(v)}


def format_name(version: int) -> FormatName:
    """The save format a save VERSION (the first two bytes of an .ark file) stands for."""
    return "new" if version >= NEW_FORMAT_MIN else "classic" if 1 <= version <= CLASSIC_FORMAT_MAX else "unknown"


def map_name(folder: StrPath) -> str:
    """The map the server starts (SERVER_MAP), TheIsland by default."""
    return container_env(folder).get("SERVER_MAP") or "TheIsland"


def world_info(folder: StrPath) -> WorldInfo:
    """The map's .ark save: file name, whether it exists, and its time, size and save format."""
    mp = map_name(folder)
    path = Path(folder, ARKS, mp + ".ark")
    info: WorldInfo = {"file": mp + ".ark", "exists": path.is_file()}
    if info["exists"]:
        st = path.stat()
        fmt = save_format(path) or SaveFormat(version=None, format="unknown")
        info["time"], info["size"] = st.st_mtime, st.st_size
        info["version"], info["format"] = fmt["version"], fmt["format"]
    return info


# ---------------------------------------------------------------- the report
def report(folder: StrPath, state: str | None = None, docker: str = "docker") -> Report:
    """Everything the Launch line page shows. state = docker container state ('running', 'exited', None...)."""
    ctr = container_name(folder)
    nxt = next_line(folder)
    run = running_line(ctr, docker) if state == "running" else None
    logged = None if run else logged_line(folder)
    world = world_info(folder)
    checks = save_format_checks(world, nxt, run)
    pending = diff(run, nxt) if run else []
    if run and pending:
        checks.append(
            {
                "level": "info",
                "id": "pending",
                "text": "Your saved launch settings differ from what the server is running with (listed below). "
                "Restart the server to apply them.",
            }
        )
    if state == "running" and not run:
        checks.append(
            {
                "level": "info",
                "id": "noproc",
                "text": "The container is running but the game process isn't up yet (still updating or starting), "
                "so the live launch line can't be shown yet.",
            }
        )

    def view(args: Sequence[str]) -> LineView:
        """One command line as the page shows it: masked args, text and parsed parts."""
        return {"args": masked(args), "text": text_of(masked(args)), "parsed": parse(masked(args))}

    return {
        "world": world,
        "state": state,
        "container": ctr,
        "next": view(nxt),
        "running": view(run) if run else None,
        "logged": LoggedView(**view(logged["args"]), file=logged["file"], time=logged["time"], newer=logged["newer"])
        if logged
        else None,
        "pending": pending,
        "checks": checks,
        "flags": dict(KNOWN_FLAGS.items()),
    }


# What save_format_checks says, by id: {file} is the world file, {ver} its save version.
SAVE_FORMAT_TEXTS = {
    "noworld": "No saved world yet ({file}). The first save sets the format: with -newsaveformat the world is "
    "written in the new format and will always need that switch.",
    "newsave-missing": "{file} is in the new save format (version {ver}), but the next start won't have "
    "-newsaveformat. The server would fail to load this world, fall back to an older copy and crash-loop. Add "
    "-newsaveformat under Administration > Launch options > Other launch options. start.sh refuses to start the "
    "server until it's there.",
    "newsave-running": "The server is running WITHOUT -newsaveformat on a world in the new save format. It has "
    "probably not loaded this world. Check the Server log before anyone plays, and stop it.",
    "newsave-convert": "{file} is in the classic save format (version {ver}) and the next start has -newsaveformat. "
    "ARK will write the new format at its next save, and from then on the world only loads with -newsaveformat "
    "(one way). Back up first, or remove the switch if you didn't mean to convert.",
    "format-unknown": "Couldn't tell the save format of {file} (version {ver}). Not checked.",
    "newsave-ok": "{file} is in the new save format (version {ver}) and the launch line has -newsaveformat.",
    "classic-ok": "{file} is in the classic save format (version {ver}); no -newsaveformat needed.",
}


def save_format_checks(world: WorldInfo, nxt: Sequence[str], run: Sequence[str] | None) -> list[Check]:
    """Messages ({level, id, text}) comparing the world's save format with the launch lines.

    NXT is the next start's line, RUN the live one (None when not running).
    """
    if not world.get("exists"):
        found = [("info", "noworld")]
    else:
        fmt = world.get("format")
        nxt_has, run_has = has_flag(nxt, NEWSAVE_FLAG), (has_flag(run, NEWSAVE_FLAG) if run else None)
        rules = (
            (fmt == "new" and not nxt_has, "danger", "newsave-missing"),
            (fmt == "new" and run is not None and not run_has, "danger", "newsave-running"),
            (fmt == "classic" and nxt_has, "warn", "newsave-convert"),
            (fmt == "unknown", "info", "format-unknown"),
            (fmt == "new" and nxt_has and (run is None or run_has), "ok", "newsave-ok"),
            (fmt == "classic" and not nxt_has, "ok", "classic-ok"),
        )
        found = [(level, ident) for applies, level, ident in rules if applies]
    return [
        {
            "level": level,
            "id": ident,
            "text": SAVE_FORMAT_TEXTS[ident].format(file=world["file"], ver=world.get("version")),
        }
        for level, ident in found
    ]


def env_text_blocks_world(folder: StrPath, env_text: str) -> str | None:
    """For the editor's Save: would this server.env make the world unloadable? Returns a message or None."""
    world = world_info(folder)
    if world.get("format") != "new":
        return None
    opts = {}
    for line in env_text.replace("\r\n", "\n").split("\n"):
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            opts[k.replace("export ", "").strip()] = v.strip().strip("\"'")
    if opts.get("ARK_EXTRA_OPTS") is not None and any(
        _flagkey(t) == NEWSAVE_FLAG for t in opts["ARK_EXTRA_OPTS"].split()
    ):
        return None
    if any(_flagkey(t) == NEWSAVE_FLAG for t in compose_environment(folder).get("ARK_EXTRA_OPTS", "").split()):
        return None
    return (
        f"{world['file']} is in the new save format (version {world['version']}), and this server.env has no "
        "-newsaveformat in ARK_EXTRA_OPTS. The server would not be able to load the world."
    )


# ---------------------------------------------------------------- CLI
def check_before_start(folder: Path) -> int:
    """The check before a start: print the save-format problems; EXIT_BLOCK when one must stop the start."""
    checks = save_format_checks(world_info(folder), next_line(folder), None)
    for c in checks:
        if c["level"] in ("danger", "warn"):
            print(("REFUSING TO START: " if c["level"] == "danger" else "Note: ") + c["text"])
    return EXIT_BLOCK if any(c["level"] == "danger" for c in checks) else 0


def _container_state(folder: Path) -> str | None:
    """The state of the server's container ("running", ...), or None when Docker can't tell."""
    try:
        ctr = container_name(folder)
        r = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Status}}", ctr],  # type: ignore[list-item]  # None: TypeError below
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError, TypeError):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def _print_report(rep: Report) -> None:
    """The show command's text: world, running or last logged line, next line, checks and pending changes."""
    w = rep["world"]
    print(
        f"World:   {w['file']}"
        + (f"  save version {w['version']} ({w['format']} format)" if w.get("exists") else "  (not saved yet)")
    )
    if rep["running"]:
        print("Running: " + rep["running"]["text"])
    elif rep["logged"]:
        when = datetime.datetime.fromtimestamp(rep["logged"]["time"]).strftime("%Y-%m-%d %H:%M")
        print(f"Logged:  {rep['logged']['text']}   ({rep['logged']['file']}, {when})")
    print("Next:    " + rep["next"]["text"])
    for c in rep["checks"]:
        print(f"[{c['level']}] {c['text']}")
    for d in rep["pending"]:
        print(f"  changes at restart: {d['what']}: {d['from']} -> {d['to']}")


def main(argv: list[str]) -> int:
    """Command-line entry point; returns the exit code (see the module docstring)."""
    if len(argv) != 3 or argv[1] not in ("show", "check", "json"):
        sys.exit(__doc__)
    folder = Path(argv[2]).absolute()
    if argv[1] == "check":
        return check_before_start(folder)
    rep = report(folder, _container_state(folder))
    if argv[1] == "json":
        print(json.dumps(rep, indent=2))
    else:
        _print_report(rep)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
