"""What the scheduler needs from the manager (see scheduler.SchedulerHost)."""

from pathlib import Path

from ..interfaces import Job, JobExtra
from .app import App
from .discovery import admin_log, container_name, docker_states, read_env, servers


class Host:
    """What the scheduler needs from the manager: the App's servers, jobs and players."""

    def __init__(self, app: App) -> None:
        self.app = app
        self.root = app.root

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

    def job(self, sid: str) -> Job | None:
        """The server's job (see Jobs.info)."""
        return self.app.jobs.info(sid)

    def launch(self, sid: str, action: str, cmd: list[str], note: str = "", extra: JobExtra | None = None) -> Job:
        """Start a job for the server (see Jobs.launch); raises JobBusyError."""
        return self.app.jobs.launch(sid, self.folder(sid), action, cmd, note=note, extra=extra)

    def players(self, sid: str) -> tuple[bool, int]:
        """(answers RCON, players online), asked fresh."""
        self.app.players.forget(sid)
        res = self.app.players.get(sid, self.folder(sid))
        return bool(res.get("online")), len(res.get("players") or [])

    def cancel(self, sid: str) -> bool:
        """Cancel a scheduled restart's countdown (see Jobs.cancel_scheduled)."""
        return self.app.jobs.cancel_scheduled(sid)

    def rcon(self, sid: str, command: str) -> str:
        """Run one RCON command on the server (see Players.run); raises RuntimeError."""
        return self.app.players.run(sid, self.folder(sid), command)

    def admin_log(self, sid: str, text: str) -> None:
        """Add a line to the server's admin log, as "schedules"."""
        admin_log(self.folder(sid), "schedules", text)
