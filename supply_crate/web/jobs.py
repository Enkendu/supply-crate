"""The job runner: each server's one job (start, stop, backup, restore ...) as a background process."""

import datetime
import logging
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .. import StrPath
from ..interfaces import Job, JobExtra
from .errors import ConflictError

logger = logging.getLogger(__name__)

SAVE_COOLDOWN = 60  # seconds between manual saves
ANNOUNCED_ACTIONS = ("start", "stop", "forcestop", "restart")

# What to call when an announced job ends: (server id, action, exit code, who asked).
ActionDone = Callable[[str, str, int, str], object]


class JobBusyError(ConflictError, RuntimeError):
    """The server already has a job running (start, stop, backup ...)."""


@dataclass
class _Running:
    """A job as Jobs keeps it: what it is, its process and its log file."""

    action: str
    started: float
    proc: subprocess.Popen[bytes]
    log: Path
    note: str
    scheduled: str | None
    guard: bool


class Jobs:
    """Each server's one job: started here, followed by the page, cancelled by the scheduler.

    Args:
        on_action_done: called (in a thread of its own) when an announced job ends; see launch's announce_as.
    """

    def __init__(self, on_action_done: ActionDone | None = None) -> None:
        self.on_action_done = on_action_done
        # Held while checking that a server is free and starting its job. Reentrant, so a handler can hold it
        # while it decides what to run and then call launch.
        self.lock = threading.RLock()
        self._jobs: dict[str, _Running] = {}  # server id -> its current or last job
        self._last_save: dict[str, float] = {}  # server id -> time the last manual save started

    def info(self, sid: str) -> Job | None:
        """The server's current or last job: action, start time, running, exit code, log tail; or None."""
        with self.lock:
            j = self._jobs.get(sid)
            if not j:
                return None
            rc = j.proc.poll()
            try:
                tail = j.log.read_text(encoding="utf-8", errors="replace")[-4000:]
            except OSError:
                tail = ""
            return {
                "action": j.action,
                "started": j.started,
                "running": rc is None,
                "exitCode": rc,
                "log": tail,
                "note": j.note,
                "scheduled": j.scheduled,
                "guard": j.guard,
            }

    def running(self, sid: str) -> str | None:
        """The action of the server's job if it is still running, else None."""
        with self.lock:
            j = self._jobs.get(sid)
            return j.action if j and j.proc.poll() is None else None

    def launch(
        self,
        sid: str,
        d: Path,
        action: str,
        cmd: list[str],
        note: str = "",
        log: StrPath | None = None,
        extra: JobExtra | None = None,
        first_line: str | None = None,
        announce_as: str | None = None,
    ) -> Job:
        """Run cmd in the server folder as the server's one job; returns its info. Raises JobBusyError.

        The log (the folder's manager-last-action.log unless given) starts with first_line, by default
        "<action> requested[: note]". announce_as (who asked, "" for the manager page) reports the end of a
        start/stop/restart to on_action_done.
        """
        with self.lock:
            busy = self.running(sid)
            if busy:
                raise JobBusyError(f"A {busy} is already running for this server.")
            log = Path(log or d / "manager-last-action.log")
            if first_line is None:
                first_line = f"{action} requested" + (f": {note}" if note else "")
            with log.open("w", encoding="utf-8") as lf:
                lf.write(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {first_line}\n")
                lf.flush()
                proc = subprocess.Popen(
                    cmd, cwd=d, stdout=lf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True
                )
            extra = extra or {}
            self._jobs[sid] = _Running(
                action, time.time(), proc, log, note, extra.get("scheduled"), bool(extra.get("guard"))
            )
        if announce_as is not None and action in ANNOUNCED_ACTIONS:
            threading.Thread(target=self._announce, args=(sid, action, proc, announce_as), daemon=True).start()
        return self.info(sid)  # type: ignore[return-value]  # the job was just added

    def _announce(self, sid: str, action: str, proc: subprocess.Popen[bytes], by: str) -> None:
        """Thread body: wait for the job, then report it to on_action_done."""
        rc = proc.wait()
        if self.on_action_done:
            try:
                self.on_action_done(sid, action, rc, by)
            except Exception:  # a failed announcement must not end the thread with a bare traceback
                logger.exception("%s: couldn't announce the %s", sid, action)

    def cancel_scheduled(self, sid: str) -> bool:
        """SIGTERM a scheduled restart: it cancels during the countdown and ignores it once stopping has begun."""
        with self.lock:
            j = self._jobs.get(sid)
            if not j or j.proc.poll() is not None or not j.scheduled:
                return False
            try:
                j.proc.send_signal(signal.SIGTERM)
            except OSError:
                return False
            return True

    def saved_now(self, sid: str) -> None:
        """Note that a manual save (or a backup's save) has just started."""
        self._last_save[sid] = time.time()

    def save_wait(self, sid: str) -> float:
        """Seconds until the next manual save is allowed (0 or less: now)."""
        return SAVE_COOLDOWN - (time.time() - self._last_save.get(sid, 0))
