"""What the scheduler's parts need from the manager: the SchedulerHost protocol."""

from pathlib import Path
from typing import Protocol

from ..interfaces import Job, JobExtra


class SchedulerHost(Protocol):
    """What the Scheduler needs from the manager (web/host.py's Host; fakes in the tests)."""

    def servers(self) -> list[str]:
        """Ids of all servers."""

    def folder(self, sid: str) -> Path:
        """The server's folder."""

    def name(self, sid: str) -> str:
        """The server's name, as shown on the page and in alerts."""

    def container(self, sid: str) -> str | None:
        """The server's Docker container name, or None."""

    def states(self) -> dict[str, str | None]:
        """{sid: container state} for every server."""

    def job(self, sid: str) -> Job | None:
        """The server's running job, or None."""

    def launch(self, sid: str, action: str, cmd: list[str], note: str, extra: JobExtra) -> Job:
        """Start a job for the server and return it; raises RuntimeError if it can't start."""

    def players(self, sid: str) -> tuple[bool, int]:
        """(whether the server answered, how many players are online)."""

    def cancel(self, sid: str) -> bool:
        """Cancel the server's running job; False if there was none."""

    def admin_log(self, sid: str, text: str) -> object:
        """Add a line to the server's admin log."""

    def rcon(self, sid: str, command: str) -> str:
        """Run one RCON command on the server; its reply. Raises RuntimeError when RCON doesn't answer."""


def job_running(host: SchedulerHost, sid: str) -> bool:
    """True while a job (start, stop, restart, ...) runs for the server."""
    job = host.job(sid)
    return bool(job and job["running"])
