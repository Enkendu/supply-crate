"""A server's settings files: where they are, and writing them safely (a backup first, then an atomic write)."""

import contextlib
import datetime
import os
import tempfile
from pathlib import Path

from . import StrPath

INI_FILES = {  # id -> path in the server folder (the manager edits these; the server copies them in at start)
    "G": "config/GameUserSettings.ini",
    "M": "config/Game.ini",
}


def back_up_and_write_paths(d: Path, changes: dict[str, str]) -> str:
    """Copy the files about to change into config-backups/<stamp>/, then write the new text. Returns the stamp.

    CHANGES: path in the server folder -> new text.
    """
    stamp = datetime.datetime.now().strftime("%Y-%m-%d-%H-%M-%S")
    bdir = d / "config-backups" / stamp
    bdir.mkdir(parents=True, exist_ok=True)
    for rel in changes:
        p = d / rel
        if p.is_file():
            (bdir / p.name).write_bytes(p.read_bytes())
    for rel, text in changes.items():
        atomic_write(d / rel, text)
    return stamp


def atomic_write(path: StrPath, text: str) -> None:
    """Write TEXT to PATH via a temporary file, keeping the old file's mode and owner."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    st = path.stat() if path.exists() else None
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", text=True)
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        if st:
            tmp.chmod(st.st_mode & 0o7777)
            with contextlib.suppress(PermissionError):
                os.chown(tmp, st.st_uid, st.st_gid)
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
