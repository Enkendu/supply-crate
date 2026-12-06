"""Backups and undo points: list, check, download, create, restore, delete."""

import logging
import re
import shutil
import sys
import tarfile
from pathlib import Path
from typing import Any

from ... import backups as backuplib
from ... import module, module_command
from ..base import SERVER, HandlerBase, Route, warn_minutes
from ..discovery import admin_log, container_name, container_state
from ..errors import BadRequestError, ConflictError, NotFoundError, ServerFaultError

logger = logging.getLogger(__name__)


class BackupHandlers(HandlerBase):
    """Backups and undo points: list, check, download, create, restore, delete."""

    def list_backups(self, sid: str, d: Path) -> None:
        """GET …/backups: the current world and everything that can be restored."""
        ctr = container_name(d)
        try:
            items = backuplib.list_items(d)
        except OSError as e:
            raise ServerFaultError(f"Can't read backups: {e}") from e
        return self.send_json(
            200,
            {
                "current": backuplib.current_world(d),
                "items": items,
                "state": container_state(ctr) if ctr else None,
                "job": self.app.jobs.info(sid),
            },
        )

    def backup_format(self, sid: str, d: Path) -> None:
        """GET …/backups/format?id=: does the backup's save format fit the launch options?"""
        try:
            return self.send_json(200, backuplib.format_check(d, self.query_value("id")))  # type: ignore[arg-type]  # str default: never None
        except backuplib.BackupError as e:
            raise NotFoundError(str(e)) from e
        except Exception as e:  # never block a restore over a diagnostic
            logger.exception("%s: save format check failed", sid)
            return self.send_json(
                200, {"match": True, "format": "unknown", "text": f"Couldn't check the save format: {e}"}
            )

    def download_backup(self, sid: str, d: Path) -> None:
        """GET …/backups/download?id=: the backup file, or a folder as .tar.gz."""
        try:
            it = backuplib.find(d, self.query_value("id"))  # type: ignore[arg-type]  # str default: never None
        except backuplib.BackupError as e:
            raise NotFoundError(str(e)) from e
        path = backuplib.item_path(d, it)
        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", f"{sid}_{it['name']}")
        path = Path(path)
        if path.is_file():
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(path.stat().st_size))
            self.send_header("Content-Disposition", f'attachment; filename="{safe}"')
            self.end_headers()
            with path.open("rb") as f:
                shutil.copyfileobj(f, self.wfile, 1024 * 1024)
            return
        # A folder (set-aside world, settings backup): stream it as .tar.gz
        self.send_response(200)
        self.send_header("Content-Type", "application/gzip")
        self.send_header("Content-Disposition", f'attachment; filename="{safe}.tar.gz"')
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            with tarfile.open(fileobj=self.wfile, mode="w|gz") as tar:
                tar.add(path, arcname=it["name"])
        except (BrokenPipeError, ConnectionResetError):
            pass
        self.close_connection = True
        return

    def backup_action(self, sid: str, d: Path, action: str) -> None:
        """POST …/backups/create|restore|delete."""
        data = self.request_json()
        if action == "delete":
            return self.delete_undo_points(sid, d, data)
        if action == "restore":
            return self.restore_backup(sid, d, data)
        return self.create_backup(sid, d)

    def delete_undo_points(self, sid: str, d: Path, data: dict[str, Any]) -> None:
        """Undo points only; never while a restore/import may be writing one."""
        job = self.app.jobs.info(sid)
        if job and job["running"]:
            raise ConflictError(f"Wait until the {job['action']} has finished.")
        ids = data.get("ids") or []
        if not isinstance(ids, list) or not ids:
            raise BadRequestError("Nothing to delete.")
        lines: list[str] = []
        try:
            res = backuplib.delete_undo_points(d, [str(i) for i in ids], log=lines.append)
        except backuplib.BackupError as e:
            raise BadRequestError(str(e)) from e
        except OSError as e:
            raise ServerFaultError(f"Couldn't delete everything: {e}") from e
        for line in lines:
            admin_log(d, "backups", line)
        return self.send_json(200, res)

    def restore_backup(self, sid: str, d: Path, data: dict[str, Any]) -> None:
        """Settings: a quick file copy. World: stop (with warning) -> restore -> optional start, as a job."""
        try:
            it = backuplib.find(d, str(data.get("id") or ""))
        except backuplib.BackupError as e:
            raise NotFoundError(str(e)) from e
        if not it["restorable"]:
            raise BadRequestError(f"{it['name']} can't be restored: {it['note']}")
        if it["scope"] == "settings":  # quick file copy, no server stop needed
            try:
                res = backuplib.restore(d, it["id"], log=lambda *_: None)
            except (backuplib.BackupError, OSError) as e:
                raise BadRequestError(str(e)) from e
            return self.send_json(200, {"settings": res})
        if not (d / "stop.sh").is_file() or not (d / "start.sh").is_file():
            raise BadRequestError(f"stop.sh / start.sh not found in {sid}")
        start_after = "1" if data.get("startAfter") else "0"
        match = "--match-format" if data.get("matchFormat") else ""
        # stop.sh does nothing if the server is already stopped; it refuses to stop if the save fails.
        script = (
            'set -e; bash ./stop.sh "$1"; "$2" -m "$3" restore . "$4" $6; '
            'if [ "$5" = 1 ]; then bash ./start.sh; else echo "Restore finished. The server stays stopped."; fi'
        )
        bpy = module("backups")
        cmd = ["bash", "-c", script, "restore", warn_minutes(data), sys.executable, bpy, it["id"], start_after, match]
        note = f"{it['name']}" + (" (launch options matched to its save format)" if match else "")
        return self.start_job(sid, d, "restore", cmd, note=note)

    def create_backup(self, sid: str, d: Path) -> None:
        """Save first if the server is running, then write the archive."""
        bpy, rcon = module("backups"), module("rcon")
        ctr = container_name(d)
        if (container_state(ctr) if ctr else None) == "running":
            script = 'set -e; "$1" -m "$2" . --save-and-wait; "$1" -m "$3" create .'
            cmd = ["bash", "-c", script, "backup", sys.executable, rcon, bpy]
            self.app.jobs.saved_now(sid)
        else:
            cmd = module_command("backups", "create", ".")
        return self.start_job(sid, d, "backup", cmd)


ROUTES = [
    Route("GET", SERVER + r"/backups", BackupHandlers.list_backups, server=True),
    Route("GET", SERVER + r"/backups/format", BackupHandlers.backup_format, server=True),
    Route("GET", SERVER + r"/backups/download", BackupHandlers.download_backup, server=True),
    Route("POST", SERVER + r"/backups/(create|restore|delete)", BackupHandlers.backup_action, server=True),
]
