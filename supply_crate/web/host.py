"""What the scheduler needs from the manager (see schedules.Scheduler)."""

from pathlib import Path
from typing import Any

from .. import StrPath
from .discovery import admin_log, container_name, docker_states, read_env, servers
from .jobs import cancel_scheduled, job_info, launch_job
from .players import PLAYERS_CACHE, get_players


class Host:
    """What the scheduler needs from the manager."""

    def __init__(self, root: StrPath) -> None:
        self.root = Path(root)

    def servers(self) -> list[str]:
        """The server ids (folder names)."""
        return servers(self.root)

    def folder(self, sid: str) -> Path:
        """A server's folder."""
        return self.root / sid

    def name(self, sid: str) -> str:
        """A server's session name (or its id)."""
        return read_env(self.folder(sid) / "server.env").get("SESSION_NAME") or sid

    def container(self, sid: str) -> str | None:
        """A server's container name, or None."""
        return container_name(self.folder(sid))

    def states(self) -> dict[str, str | None]:
        """{server id: container state}, None for each when Docker can't be asked."""
        ds = docker_states()
        out = {}
        for sid in self.servers():
            c = self.container(sid)
            out[sid] = ((ds or {}).get(c) or {}).get("state") if ds is not None else None  # type: ignore[arg-type]  # get(None) is just a miss
        return out

    def job(self, sid: str) -> dict[str, Any] | None:
        """The server's job (see job_info)."""
        return job_info(sid)

    def launch(
        self, sid: str, action: str, cmd: list[str], note: str = "", extra: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Start a job for the server (see launch_job); raises JobBusyError."""
        return launch_job(sid, self.folder(sid), action, cmd, note=note, extra=extra)

    def players(self, sid: str) -> tuple[bool, int]:
        """(answers RCON, players online), asked fresh."""
        PLAYERS_CACHE.pop(sid, None)
        res = get_players(sid, self.folder(sid))
        return bool(res.get("online")), len(res.get("players") or [])

    def cancel(self, sid: str) -> bool:
        """Cancel a scheduled restart's countdown (see cancel_scheduled)."""
        return cancel_scheduled(sid)

    def admin_log(self, sid: str, text: str) -> None:
        """Add a line to the server's admin log, as "schedules"."""
        admin_log(self.folder(sid), "schedules", text)
