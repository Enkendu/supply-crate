"""Server discovery: the server folders, their settings and their Docker containers."""

import datetime
import os
import re
import subprocess
from pathlib import Path

from .. import REPO_DIR, StrPath


def admin_log(folder: StrPath, who: str, text: str) -> None:
    """Keep a record of admin actions (kick, ban, broadcast, console) in <server>/manager-admin.log."""
    try:
        with Path(folder, "manager-admin.log").open("a", encoding="utf-8") as f:
            f.write(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {who} {text}\n")
    except OSError:
        pass


def default_root() -> str:
    """ARK_SERVERS_ROOT, else <parent of this repo>/Servers if it exists, else the parent of this repo.

    Works for both  ArkServers/{ark-server-manager, Servers/<server>...}
    and  ArkServers/{ark-server-manager, <server>...}.
    """
    env = os.environ.get("ARK_SERVERS_ROOT")
    if env:
        return env
    parent = REPO_DIR.parent
    nested = parent / "Servers"
    return str(nested if nested.is_dir() else parent)


def servers(root: StrPath) -> list[str]:
    """Names of the server folders in ROOT (each has compose.yaml and a config/ folder)."""
    return [
        d.name
        for d in sorted(Path(root).iterdir(), key=lambda p: p.name)
        if d.is_dir() and (d / "compose.yaml").is_file() and (d / "config").is_dir()
    ]


def read_env(path: StrPath) -> dict[str, str]:
    """KEY=value lines of an env file as a dict (values kept as written); {} if it can't be read."""
    vals = {}
    try:
        with Path(path).open(encoding="utf-8") as f:
            for line in f:
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.rstrip("\n").split("=", 1)
                    vals[k.strip()] = v
    except OSError:
        pass
    return vals


def container_name(folder: StrPath) -> str | None:
    """container_name: from the folder's compose.yaml, or None."""
    try:
        m = re.search(r"^\s*container_name:\s*(\S+)", Path(folder, "compose.yaml").read_text(encoding="utf-8"), re.M)
        return m.group(1) if m else None
    except OSError:
        return None


def docker_states() -> dict[str, dict[str, str]] | None:
    """{container_name: status text} or None if docker isn't reachable."""
    try:
        r = subprocess.run(
            ["docker", "ps", "-a", "--format", "{{.Names}}\t{{.State}}\t{{.Status}}"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        if r.returncode != 0:
            return None
        out = {}
        for line in r.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) == 3:
                out[parts[0]] = {"state": parts[1], "status": parts[2]}
        return out
    except (OSError, subprocess.SubprocessError):
        return None


def container_state(ctr: str) -> str | None:
    """'running', 'exited', 'created', ... or None if it doesn't exist / docker unavailable."""
    try:
        r = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Status}}", ctr],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None
