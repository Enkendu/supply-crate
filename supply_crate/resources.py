"""Disk and memory: free space on the servers' drive, the PC's memory and each running container's memory use."""

import re
import shutil
import subprocess
from pathlib import Path
from typing import TypedDict

from . import StrPath
from .settings import load_settings

GB = 1024**3
DISK_CHOICES = (5, 10, 20, 30, 50, 100)  # GB: the low-disk warning's choices
DISK_DEFAULT = 20
UNITS = {"b": 1, "kib": 1024, "mib": 1024**2, "gib": 1024**3, "tib": 1024**4, "kb": 1000, "mb": 1000**2, "gb": 1000**3}


class Space(TypedDict):
    """Free and total bytes (of a drive, or of the PC's memory)."""

    free: int
    total: int


def disk_space(path: StrPath) -> Space | None:
    """Free and total bytes of the drive PATH is on; None when it can't be read."""
    try:
        u = shutil.disk_usage(path)
    except OSError:
        return None
    return {"free": u.free, "total": u.total}


def memory_info(meminfo: StrPath | None = None) -> Space | None:
    """The PC's available (free) and total memory in bytes, from /proc/meminfo; None when it can't be read."""
    try:
        text = Path(meminfo or load_settings().meminfo).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    avail = re.search(r"^MemAvailable:\s+(\d+)\s*kB", text, re.M)
    total = re.search(r"^MemTotal:\s+(\d+)\s*kB", text, re.M)
    if not avail:
        return None
    return {"free": int(avail.group(1)) * 1024, "total": int(total.group(1)) * 1024 if total else 0}


def parse_size(text: str) -> int | None:
    """Bytes from a size Docker shows, such as "9.24GiB" or "512MB"; None when it isn't one."""
    m = re.fullmatch(r"\s*([\d.]+)\s*([KMGT]?i?B)\s*", text, re.I)
    if not m or m.group(2).lower() not in UNITS:
        return None
    try:
        return int(float(m.group(1)) * UNITS[m.group(2).lower()])
    except ValueError:
        return None


def container_memory() -> dict[str, int] | None:
    """{container name: memory used in bytes} for the running containers; None when Docker doesn't answer."""
    try:
        r = subprocess.run(
            ["docker", "stats", "--no-stream", "--format", "{{.Name}}\t{{.MemUsage}}"],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    out: dict[str, int] = {}
    for line in r.stdout.splitlines():
        name, _, usage = line.partition("\t")
        used = parse_size(usage.split("/")[0])
        if name and used is not None:
            out[name] = used
    return out


def disk_threshold(value: object) -> int:
    """The low-disk warning in GB from a saved or sent value; raises ValueError for one that isn't a choice."""
    try:
        gb = int(str(value))
    except ValueError:
        gb = -1
    if gb not in DISK_CHOICES:
        raise ValueError("The low disk space warning must be one of " + ", ".join(map(str, DISK_CHOICES)) + " GB.")
    return gb


def low_disk(path: StrPath, threshold_gb: int) -> Space | None:
    """The drive's space when less than THRESHOLD_GB is free, else None."""
    space = disk_space(path)
    return space if space and space["free"] < threshold_gb * GB else None
