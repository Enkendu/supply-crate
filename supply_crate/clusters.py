"""Clusters: servers that share a cluster ID and folder, so players can carry characters, items and dinos between them.

The server image does the work once CLUSTER_ID is set in server.env: its arkmanager config then adds -clusterid,
-ClusterDirOverride=/cluster and -NoTransferFromFiltering to the launch line. A cluster needs the same folder at
/cluster in every member's container, or uploads stay inside one container and are lost when it is recreated. So
joining a server to a cluster changes three files, line by line, and nothing else:
    server.env                       CLUSTER_ID=<id>
    compose.yaml                     a volume  ../clusters/<id>:/cluster  (the folder <servers>/clusters/<id>)
    config/GameUserSettings.ini      PreventUpload*/PreventDownload* for survivors, items and dinos
Leaving a cluster takes the first two out again. A cluster's folder (the uploaded characters, items and dinos) is
never deleted. Nothing here starts or stops a server: the changes apply at each server's next start (start.sh
recreates the container).

The page asks for a plan first (every file's text before and after), shows it, and then applies the same plan; a
file that changed on disk in between is refused.
"""

import datetime
import re
import shutil
from pathlib import Path
from typing import TypedDict

from . import StrPath, backups, launchline, newserver
from .worlds import env_set

CLUSTERS_DIR = "clusters"  # inside the servers folder: one folder per cluster
CLUSTER_MOUNT = "/cluster"  # where the image expects the shared folder
CLUSTER_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}")
FILES = ("server.env", "compose.yaml", "config/GameUserSettings.ini")
TRANSFER_KEYS = {  # kind -> the GameUserSettings.ini keys that block it ([ServerSettings])
    "survivors": ("PreventUploadSurvivors", "PreventDownloadSurvivors"),
    "items": ("PreventUploadItems", "PreventDownloadItems"),
    "dinos": ("PreventUploadDinos", "PreventDownloadDinos"),
}


class ClusterError(ValueError):
    """The cluster change can't be made as asked; the message is for the user."""


class ChangedOnDiskError(ClusterError):
    """A file changed since the plan was shown."""


class Transfers(TypedDict):
    """What players may carry between the cluster's servers."""

    survivors: bool
    items: bool
    dinos: bool


class FileChange(TypedDict):
    """One file a cluster change writes: the server, the file (relative to its folder), its text before and after."""

    server: str
    file: str
    before: str
    after: str


class ClusterPlan(TypedDict):
    """What a cluster change would write, and what the user should know first."""

    changes: list[FileChange]
    warnings: list[str]


class ServerCluster(TypedDict):
    """A server as the Clusters page lists it."""

    id: str
    cluster: str
    mounted: bool
    mods: list[str]
    map: str
    transfers: Transfers


class ClusterInfo(TypedDict):
    """A cluster: its ID, its folder (relative to the servers folder) and members."""

    id: str
    folder: str
    exists: bool
    members: list[str]


class Overview(TypedDict):
    """Everything the Clusters page shows."""

    clusters: list[ClusterInfo]
    servers: list[ServerCluster]


# ---------------------------------------------------------------- reading
def _read(path: Path) -> str:
    """A text file's contents ("" if it doesn't exist)."""
    try:
        return path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return ""


def cluster_of(folder: StrPath) -> str:
    """The server's cluster ID ("" when it isn't in a cluster), as its container will get it."""
    return launchline.container_env(folder).get("CLUSTER_ID", "").strip()


def mount_line(cid: str) -> str:
    """The compose.yaml volume line for cluster CID."""
    return f"      - ../{CLUSTERS_DIR}/{cid}:{CLUSTER_MOUNT}"


def _is_cluster_mount(line: str) -> bool:
    """Whether a compose.yaml line is a volume mounted at /cluster."""
    return bool(re.match(r"\s*-\s*['\"]?[^'\"#]+:" + re.escape(CLUSTER_MOUNT) + r"(?::r[ow])?['\"]?\s*(#.*)?$", line))


def transfers_of(gus: str) -> Transfers:
    """What the GameUserSettings.ini text lets players carry (both upload and download allowed)."""

    def allowed(kind: str) -> bool:
        return all(
            (newserver.ini_get(gus, "ServerSettings", k) or "false").strip().lower() != "true"
            for k in TRANSFER_KEYS[kind]
        )

    return {"survivors": allowed("survivors"), "items": allowed("items"), "dinos": allowed("dinos")}


def overview(root: StrPath) -> Overview:
    """Every server's cluster, and every cluster (from its members and the folders in clusters/)."""
    root = Path(root)
    found: list[ServerCluster] = []
    for sid in newserver.server_folders(root):
        d = root / sid
        env = launchline.container_env(d)
        found.append(
            {
                "id": sid,
                "cluster": env.get("CLUSTER_ID", "").strip(),
                "mounted": any(_is_cluster_mount(x) for x in _read(d / "compose.yaml").splitlines()),
                "mods": [m for m in env.get("GAME_MOD_IDS", "").replace(" ", "").split(",") if m],
                "map": env.get("SERVER_MAP", ""),
                "transfers": transfers_of(_read(d / "config" / "GameUserSettings.ini")),
            }
        )
    ids = {s["cluster"] for s in found if s["cluster"]}
    cdir = root / CLUSTERS_DIR
    if cdir.is_dir():
        ids |= {p.name for p in cdir.iterdir() if p.is_dir() and CLUSTER_ID_RE.fullmatch(p.name)}
    clusters: list[ClusterInfo] = [
        {
            "id": cid,
            "folder": f"{CLUSTERS_DIR}/{cid}",
            "exists": (cdir / cid).is_dir(),
            "members": [s["id"] for s in found if s["cluster"] == cid],
        }
        for cid in sorted(ids, key=str.lower)
    ]
    return {"clusters": clusters, "servers": found}


# ---------------------------------------------------------------- changing the files
def env_with_cluster(text: str, cid: str) -> str:
    """server.env with CLUSTER_ID=CID, or without any CLUSTER_ID line when CID is ""."""
    if cid:
        return env_set(text, "CLUSTER_ID", cid)
    kept = [x for x in text.splitlines() if not re.match(r"\s*(export\s+)?CLUSTER_ID\s*=", x)]
    return "\n".join(kept) + "\n" if kept else ""


def compose_with_cluster(text: str, cid: str) -> str:
    """compose.yaml with the cluster folder mounted at /cluster (or no such volume when CID is "").

    The line goes at the end of the service's volumes list. ClusterError if there is no volumes list to add it to.
    """
    lines = [x for x in text.splitlines() if not _is_cluster_mount(x)]
    if cid:
        at = _end_of_volumes(lines)
        if at is None:
            raise ClusterError("compose.yaml has no volumes: list for the game server. Add one, then try again.")
        lines.insert(at, mount_line(cid))
    return "\n".join(lines) + "\n"


def _end_of_volumes(lines: list[str]) -> int | None:
    """The index after the last item of the first indented volumes: list (the service's), or None."""
    for i, line in enumerate(lines):
        m = re.match(r"(\s+)volumes:\s*(#.*)?$", line)
        if not m:
            continue
        end = i + 1
        for j in range(i + 1, len(lines)):
            s = lines[j]
            if not s.strip() or s.lstrip().startswith("#"):
                continue
            if len(s) - len(s.lstrip()) <= len(m.group(1)):
                break
            end = j + 1
        return end
    return None


def gus_with_transfers(text: str, transfers: Transfers) -> str:
    """GameUserSettings.ini with the cluster transfer settings (line by line; [ServerSettings] is added if missing)."""
    out = text
    for kind, keys in TRANSFER_KEYS.items():
        blocked = "False" if transfers[kind] else "True"  # type: ignore[literal-required]  # kind is a Transfers key
        for k in keys:
            out = newserver.ini_set(out, "ServerSettings", k, blocked, add=True)
    return out if out.endswith("\n") else out + "\n"


# ---------------------------------------------------------------- planning and applying
def _check_request(root: Path, cid: str, members: list[str]) -> None:
    """ClusterError unless CID is a valid ID and every member is a server here."""
    if not CLUSTER_ID_RE.fullmatch(cid):
        raise ClusterError(
            "The cluster name can have letters, digits, - and _ (no spaces), up to 40 characters, "
            "starting with a letter or digit."
        )
    known = set(newserver.server_folders(root))
    unknown = [m for m in members if m not in known]
    if unknown:
        raise ClusterError(f"Unknown server: {', '.join(unknown)}")
    if len(set(members)) != len(members):
        raise ClusterError("A server is listed twice.")


def _member_changes(d: Path, sid: str, cid: str, transfers: Transfers | None) -> list[FileChange]:
    """The file changes that put server SID in cluster CID (or take it out of its cluster when CID is "")."""
    if launchline.compose_environment(d).get("CLUSTER_ID") is not None:
        raise ClusterError(f"{sid}: compose.yaml sets CLUSTER_ID itself. Remove that line, then try again.")
    texts = {f: _read(d / f) for f in FILES}
    new = {
        "server.env": env_with_cluster(texts["server.env"], cid),
        "compose.yaml": compose_with_cluster(texts["compose.yaml"], cid),
        "config/GameUserSettings.ini": gus_with_transfers(texts["config/GameUserSettings.ini"], transfers)
        if transfers is not None
        else texts["config/GameUserSettings.ini"],
    }
    return [
        {"server": sid, "file": f, "before": texts[f], "after": new[f]}
        for f in FILES
        if new[f].replace("\r\n", "\n") != texts[f].replace("\r\n", "\n")
    ]


def _warnings(root: Path, cid: str, members: list[str]) -> list[str]:
    """What the user should know about the change: servers moving from another cluster, different mods."""
    out = []
    for sid in members:
        other = cluster_of(root / sid)
        if other and other != cid:
            out.append(f"{sid} leaves the cluster {other}.")
    mods = {sid: launchline.container_env(root / sid).get("GAME_MOD_IDS", "").replace(" ", "") for sid in members}
    if len(set(mods.values())) > 1:
        out.append(
            "The servers have different mods. Items and dinos from a mod that another server doesn't have are lost "
            "when they are downloaded there."
        )
    return out


def plan(root: StrPath, cid: str, members: list[str], transfers: Transfers) -> ClusterPlan:
    """What making MEMBERS the cluster CID would write: joining, staying (transfer settings) and leaving servers."""
    root = Path(root)
    cid = cid.strip()
    _check_request(root, cid, members)
    leaving = [s for s in newserver.server_folders(root) if s not in members and cluster_of(root / s) == cid]
    changes: list[FileChange] = []
    for sid in members:
        changes += _member_changes(root / sid, sid, cid, transfers)
    for sid in leaving:
        changes += _member_changes(root / sid, sid, "", None)
    return {"changes": changes, "warnings": _warnings(root, cid, members)}


def _write(path: Path, text: str) -> None:
    """Replace a file with TEXT (atomically), keeping its permissions (a new server.env is private: 0600)."""
    tmp = path.with_name(path.name + ".cluster-tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    tmp.chmod((path.stat().st_mode & 0o777) if path.exists() else (0o600 if path.name == "server.env" else 0o644))
    tmp.replace(path)


def apply(root: StrPath, cid: str, members: list[str], transfers: Transfers, seen: dict[str, str]) -> ClusterPlan:
    """Write the plan's changes, if every file still reads as in SEEN ({"server/file": text before}).

    Each server's old files are kept in config-backups/<time>-cluster/ first. Creates the cluster's folder when it
    has members. Returns the plan that was written. ChangedOnDiskError if a file changed since the plan was made.
    """
    root = Path(root)
    done = plan(root, cid, members, transfers)
    for c in done["changes"]:
        key = f"{c['server']}/{c['file']}"
        if seen.get(key, "").replace("\r\n", "\n") != c["before"].replace("\r\n", "\n"):
            raise ChangedOnDiskError(f"{key} changed since you looked at the changes. Look at them again.")
    stamp = datetime.datetime.now().strftime("%Y-%m-%d-%H-%M-%S")
    if members:
        (root / CLUSTERS_DIR / cid.strip()).mkdir(parents=True, exist_ok=True)
    for c in done["changes"]:
        d = root / c["server"]
        keep = d / backups.CONFIG_BACKUPS / f"{stamp}-cluster"
        keep.mkdir(parents=True, exist_ok=True)
        if (d / c["file"]).exists():
            shutil.copy2(d / c["file"], keep / Path(c["file"]).name)
        _write(d / c["file"], c["after"])
    return done
