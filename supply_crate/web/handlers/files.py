"""Settings files: GameUserSettings.ini, Game.ini and server.env, read and saved with a backup."""

import contextlib
import datetime
import os
import re
import tempfile
from pathlib import Path

from ... import StrPath, launchline
from ..base import SERVER, HandlerBase, Route
from ..errors import BadRequestError, ConflictError

FILES = {  # id -> path relative to the server folder
    "G": "config/GameUserSettings.ini",
    "M": "config/Game.ini",
    "env": "server.env",
}


# server.env settings that compose.yaml must not set itself (it would override server.env).
ENV_SETTINGS = (
    "ARK_EXTRA_OPTS",
    "DISABLE_BATTLEYE",
    "SESSION_NAME",
    "SERVER_PASSWORD",
    "ADMIN_PASSWORD",
    "MAX_PLAYERS",
    "GAME_MOD_IDS",
)


def compose_override_warnings(d: Path) -> list[str]:
    """Warnings for each server.env setting that the server's compose.yaml overrides."""
    warnings: list[str] = []
    try:
        comp = (d / "compose.yaml").read_text(encoding="utf-8")
    except OSError:
        return warnings
    warnings.extend(
        f"compose.yaml sets {var} itself, which overrides server.env. Remove that line from "
        "compose.yaml so changes here take effect."
        for var in ENV_SETTINGS
        if re.search(r"^\s+" + var + r"\s*[:=]", comp, re.M)
    )
    return warnings


class FileHandlers(HandlerBase):
    """Settings files: GameUserSettings.ini, Game.ini and server.env, read and saved with a backup."""

    def read_files(self, _sid: str, d: Path) -> None:
        """The settings files' text, plus compose.yaml override warnings."""
        files = {}
        for fid, rel in FILES.items():
            p = d / rel
            files[fid] = p.read_text(encoding="utf-8-sig", errors="replace") if p.is_file() else None
        return self.send_json(
            200,
            {
                "files": files,
                "warnings": compose_override_warnings(d),
                "names": {k: Path(v).name for k, v in FILES.items()},
            },
        )

    def save_files(self, _sid: str, d: Path) -> None:
        """Back up and write changed settings files (refused if changed on disk meanwhile)."""
        data = self.request_json()
        changes = {k: v for k, v in (data.get("files") or {}).items() if k in FILES and isinstance(v, str)}
        base = data.get("base") or {}
        if not changes:
            raise BadRequestError("Nothing to save")
        changed = changed_on_disk(d, changes, base)
        if changed:
            raise ConflictError(
                f"{changed} was changed on disk since you opened it. Reload the server to get the latest version."
            )
        # Never let a save make the world unloadable (a -newsaveformat world without -newsaveformat crash-loops).
        if "env" in changes and not data.get("allowSaveFormat"):
            problem = launchline.env_text_blocks_world(d, changes["env"])
            if problem:
                raise ConflictError(problem, code="newsaveformat")
        stamp = back_up_and_write(d, changes)
        return self.send_json(
            200, {"saved": [Path(FILES[f]).name for f in changes], "backup": f"config-backups/{stamp}"}
        )


def changed_on_disk(d: Path, changes: dict[str, str], base: dict[str, str | None]) -> str | None:
    """The name of the first file in changes that differs on disk from what the editor loaded (base), if any."""
    for fid in changes:
        p = d / FILES[fid]
        cur = p.read_text(encoding="utf-8-sig", errors="replace") if p.is_file() else None
        if (
            fid in base
            and base[fid] is not None
            and cur is not None
            and cur.replace("\r\n", "\n") != base[fid].replace("\r\n", "\n")  # type: ignore[union-attr]  # checked for None above
        ):
            return p.name
    return None


def back_up_and_write(d: Path, changes: dict[str, str]) -> str:
    """Copy the files about to change into config-backups/<stamp>/, then write the new text. Returns the stamp."""
    return back_up_and_write_paths(d, {FILES[fid]: text for fid, text in changes.items()})


def back_up_and_write_paths(d: Path, changes: dict[str, str]) -> str:
    """As back_up_and_write, for files given by their path in the server folder. Returns the stamp."""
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


ROUTES = [
    Route("GET", SERVER + r"/files", FileHandlers.read_files, server=True),
    Route("PUT", SERVER + r"/files", FileHandlers.save_files, server=True),
]
