"""All-server actions: save, back up or restart every server, one server after another, through its normal job.

A server that is busy (a job runs) or stopped (for a save or a restart) is skipped; every server's result is kept for
the page. One action for all servers runs at a time. Restarts are staggered: after each restart the next waits a few
minutes, so the servers don't all load at once.
"""

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import TypedDict

from .actions import action_command, backup_command
from .discovery import container_name, container_state, read_env, servers
from .errors import ConflictError, HttpError
from .jobs import Jobs

logger = logging.getLogger(__name__)

ACTIONS = ("save", "backup", "restart")
NEEDS_RUNNING = ("save", "restart")  # a stopped server has nothing to save, and isn't started by "restart all"
STAGGER_SECONDS = 180  # after a restart, before the next server's: it loads in about 2.5 minutes
WAIT_STEP = 2.0  # seconds between looks at a running job


class AllRow(TypedDict):
    """One server's line: its result so far (waiting, running, done, skipped: ..., failed: ...)."""

    id: str
    name: str
    result: str
    ok: bool | None  # True done, False failed, None waiting, running or skipped


class AllRun(TypedDict):
    """The current or last all-server action."""

    action: str
    warnMinutes: str
    started: float
    running: bool
    rows: list[AllRow]


CommandFor = Callable[[Jobs, str, Path, str, str], list[str]]


def job_command(jobs: Jobs, sid: str, d: Path, action: str, warn: str) -> list[str]:
    """The server's normal job command for the action (raises an HttpError when it can't run now)."""
    return backup_command(jobs, sid, d) if action == "backup" else action_command(jobs, sid, d, action, warn)


class AllServers:
    """Runs one all-server action at a time in a background thread.

    Args:
        root: the folder that holds the server folders.
        jobs: the servers' jobs (each server's action is its normal job).
        command: the job command for (jobs, sid, folder, action, warn minutes); the real ones unless given.
        state: a container's state ('running', ...); asked through Docker unless given.
    """

    def __init__(
        self,
        root: Path,
        jobs: Jobs,
        command: CommandFor = job_command,
        state: Callable[[str], str | None] = container_state,
    ) -> None:
        self.root = root
        self.jobs = jobs
        self.command = command
        self.state = state
        self.lock = threading.Lock()
        self.run: AllRun | None = None
        self.stagger: float = STAGGER_SECONDS
        self.wait_step: float = WAIT_STEP
        self.stop_flag = threading.Event()

    def status(self) -> AllRun | None:
        """A copy of the current or last action, or None."""
        with self.lock:
            if not self.run:
                return None
            return {**self.run, "rows": [AllRow(**r) for r in self.run["rows"]]}

    def start(self, action: str, warn: str) -> AllRun:
        """Start ACTION for every server in the background; raises ConflictError while one runs."""
        with self.lock:
            if self.run and self.run["running"]:
                raise ConflictError(f"A {self.run['action']} of all servers is already running.")
            rows = [AllRow(id=sid, name=self._name(sid), result="waiting", ok=None) for sid in servers(self.root)]
            self.run = {"action": action, "warnMinutes": warn, "started": time.time(), "running": True, "rows": rows}
        threading.Thread(target=self._run_all, name=f"all-{action}", daemon=True).start()
        return self.status()  # type: ignore[return-value]  # just set

    def _name(self, sid: str) -> str:
        """The server's name (its session name, else its folder)."""
        return read_env(self.root / sid / "server.env").get("SESSION_NAME") or sid

    def _set(self, i: int, result: str, ok: bool | None = None) -> None:
        """Note row I's result."""
        with self.lock:
            if self.run:
                row = self.run["rows"][i]
                row["result"], row["ok"] = result, ok

    def _run_all(self) -> None:
        """Thread body: each server in turn, then the run is over."""
        run = self.run
        if run is None:
            return
        try:
            restarted = False
            for i, row in enumerate(run["rows"]):
                if restarted and run["action"] == "restart" and self.stop_flag.wait(self.stagger):
                    return
                restarted = self._run_one(i, row["id"], run["action"], run["warnMinutes"])
        except Exception:  # never leave the run marked as running
            logger.exception("all-server %s failed", run["action"])
        finally:
            with self.lock:
                run["running"] = False
                for r in run["rows"]:
                    if r["result"] in ("waiting", "running"):
                        r["result"] = "not done"

    def _skip_reason(self, sid: str, d: Path, action: str) -> str | None:
        """Why the server is skipped, or None when its job can start."""
        busy = self.jobs.running(sid)
        if busy:
            return f"skipped: a {busy} is running"
        if action in NEEDS_RUNNING:
            ctr = container_name(d)
            if not ctr or self.state(ctr) != "running":
                return "skipped: not running"
        return None

    def _run_one(self, i: int, sid: str, action: str, warn: str) -> bool:
        """Run the server's job and wait for it; True when a job ran (for the stagger)."""
        d = self.root / sid
        reason = self._skip_reason(sid, d, action)
        if reason:
            self._set(i, reason)
            return False
        try:
            cmd = self.command(self.jobs, sid, d, action, warn)
            self.jobs.launch(sid, d, action, cmd, note="all servers", announce_as="")
        except HttpError as e:  # busy after all, a save made a moment ago, a missing script
            self._set(i, f"skipped: {e}")
            return False
        self._set(i, "running")
        while self.jobs.running(sid) and not self.stop_flag.wait(self.wait_step):
            pass
        job = self.jobs.info(sid)
        code = job["exitCode"] if job else None
        if code == 0:
            self._set(i, "done", True)
        else:
            self._set(i, f"failed: exit code {code}", False)
        return True
