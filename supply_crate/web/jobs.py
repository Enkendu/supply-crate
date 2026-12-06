"""The job runner: each server's one job (start, stop, backup, restore ...) as a background process."""

import contextlib
import datetime
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from .. import StrPath
from . import context

JOBS: dict[str, dict[str, Any]] = {}  # server id -> {"action","started","proc","log"}
JOBS_LOCK = threading.Lock()
LAST_SAVE: dict[str, float] = {}  # server id -> time the last manual save started
SAVE_COOLDOWN = 60  # seconds between manual saves


def job_info(sid: str) -> dict[str, Any] | None:
    """The server's current or last job: action, start time, running, exit code, log tail; or None."""
    with JOBS_LOCK:
        j = JOBS.get(sid)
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


ANNOUNCED_ACTIONS = ("start", "stop", "forcestop", "restart")


def announce_when_done(sid: str, action: str, proc: subprocess.Popen[bytes], by: str) -> None:
    """Thread body: wait for a manual start/stop/restart job, then let the scheduler post it (if alerts are on)."""
    rc = proc.wait()
    if context.SCHED:
        with contextlib.suppress(Exception):
            context.SCHED.action_done(sid, action, rc, by)


class JobBusyError(RuntimeError):
    """The server already has a job running (start, stop, backup ...)."""

    pass


def launch_job(
    sid: str,
    d: Path,
    action: str,
    cmd: list[str],
    note: str = "",
    log: StrPath | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run cmd in the server folder as the server's one job; returns job_info. Raises JobBusyError."""
    with JOBS_LOCK:
        j = JOBS.get(sid)
        if j and j["proc"].poll() is None:
            raise JobBusyError(f"A {j['action']} is already running for this server.")
        log = Path(log or d / "manager-last-action.log")
        with log.open("w", encoding="utf-8") as lf:
            lf.write(
                f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {action} requested"
                + (f": {note}" if note else "")
                + "\n"
            )
            lf.flush()
            proc = subprocess.Popen(
                cmd, cwd=d, stdout=lf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True
            )
        JOBS[sid] = dict(extra or {}, action=action, started=time.time(), proc=proc, log=log, note=note)
    return job_info(sid)  # type: ignore[return-value]  # the job was just added


def cancel_scheduled(sid: str) -> bool:
    """SIGTERM a scheduled restart: it cancels during the countdown and ignores it once stopping has begun."""
    with JOBS_LOCK:
        j = JOBS.get(sid)
        if not j or j["proc"].poll() is not None or not j.get("scheduled"):
            return False
        try:
            j["proc"].send_signal(signal.SIGTERM)
        except OSError:
            return False
        return True
