"""The job runner: each server's one job (start, stop, backup, restore ...) as a background process."""

import contextlib
import datetime
import signal
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .. import StrPath

SAVE_COOLDOWN = 60  # seconds between manual saves
ANNOUNCED_ACTIONS = ("start", "stop", "forcestop", "restart")

# What to call when an announced job ends: (server id, action, exit code, who asked).
ActionDone = Callable[[str, str, int, str], object]


class JobBusyError(RuntimeError):
    """The server already has a job running (start, stop, backup ...)."""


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
        self._jobs: dict[str, dict[str, Any]] = {}  # server id -> {"action","started","proc","log",...}
        self._last_save: dict[str, float] = {}  # server id -> time the last manual save started

    def info(self, sid: str) -> dict[str, Any] | None:
        """The server's current or last job: action, start time, running, exit code, log tail; or None."""
        with self.lock:
            j = self._jobs.get(sid)
            if not j:
                return None
            rc = j["proc"].poll()
            try:
                tail = Path(j["log"]).read_text(encoding="utf-8", errors="replace")[-4000:]
            except OSError:
                tail = ""
            return {
                "action": j["action"],
                "started": j["started"],
                "running": rc is None,
                "exitCode": rc,
                "log": tail,
                "note": j.get("note", ""),
                "scheduled": j.get("scheduled"),
                "guard": bool(j.get("guard")),
            }

    def running(self, sid: str) -> str | None:
        """The action of the server's job if it is still running, else None."""
        with self.lock:
            j = self._jobs.get(sid)
            return j["action"] if j and j["proc"].poll() is None else None

    def launch(
        self,
        sid: str,
        d: Path,
        action: str,
        cmd: list[str],
        note: str = "",
        log: StrPath | None = None,
        extra: dict[str, Any] | None = None,
        first_line: str | None = None,
        announce_as: str | None = None,
    ) -> dict[str, Any]:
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
            self._jobs[sid] = dict(extra or {}, action=action, started=time.time(), proc=proc, log=log, note=note)
        if announce_as is not None and action in ANNOUNCED_ACTIONS:
            threading.Thread(target=self._announce, args=(sid, action, proc, announce_as), daemon=True).start()
        return self.info(sid)  # type: ignore[return-value]  # the job was just added

    def _announce(self, sid: str, action: str, proc: subprocess.Popen[bytes], by: str) -> None:
        """Thread body: wait for the job, then report it to on_action_done."""
        rc = proc.wait()
        if self.on_action_done:
            with contextlib.suppress(Exception):
                self.on_action_done(sid, action, rc, by)

    def cancel_scheduled(self, sid: str) -> bool:
        """SIGTERM a scheduled restart: it cancels during the countdown and ignores it once stopping has begun."""
        with self.lock:
            j = self._jobs.get(sid)
            if not j or j["proc"].poll() is not None or not j.get("scheduled"):
                return False
            try:
                j["proc"].send_signal(signal.SIGTERM)
            except OSError:
                return False
            return True

    def saved_now(self, sid: str) -> None:
        """Note that a manual save (or a backup's save) has just started."""
        self._last_save[sid] = time.time()

    def save_wait(self, sid: str) -> float:
        """Seconds until the next manual save is allowed (0 or less: now)."""
        return SAVE_COOLDOWN - (time.time() - self._last_save.get(sid, 0))
