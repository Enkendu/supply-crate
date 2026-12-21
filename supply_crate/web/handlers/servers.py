"""Servers and their jobs: the server list, start, stop, restart, save, force stop."""

import json
from pathlib import Path
from typing import Any

from ... import module_command, resources, schedules
from ..app import App
from ..base import SERVER, HandlerBase, Route, requested_by, warn_minutes
from ..discovery import container_name, docker_states, read_env, servers
from ..errors import BadRequestError, ConflictError, TooSoonError


def crash_info(d: Path, state: str | None, base: float | None = None) -> dict[str, object]:
    """Signs of a crash loop (see schedules.crash_signals).

    base is the container's start time as the scheduler saw it, so restarts made with the manager don't count as
    crashes.
    """
    c = schedules.crash_signals(d, state, base)
    return {k: v for k, v in c.items() if k != "ends"}  # the log names stay here


def server_summary(app: App, sid: str, states: dict[str, dict[str, str]] | None) -> dict[str, Any]:
    """One server's line in /api/servers: name, container state, running job, save cooldown, crash signs."""
    d = app.root / sid
    env = read_env(d / "server.env")
    ctr = container_name(d)
    st = (states or {}).get(ctr) if ctr else None
    return {
        "id": sid,
        "name": env.get("SESSION_NAME") or sid,
        "container": ctr,
        "state": st["state"] if st else ("unknown" if states is None else "not created"),
        "status": st["status"] if st else "",
        "job": app.jobs.info(sid),
        "canStart": (d / "start.sh").is_file(),
        "canStop": (d / "stop.sh").is_file(),
        "saveCooldown": max(0, int(app.jobs.save_wait(sid) + 0.999)),
        "crash": crash_info(d, st["state"] if st else None, app.container_base(sid)),
    }


def low_disk_answer(app: App) -> dict[str, int] | None:
    """{free, total, level} in bytes when the servers' drive has less free space than the warning level, else None."""
    level = schedules.load()["alerts"]["diskGb"]
    space = resources.low_disk(app.root, level)
    return {"free": space["free"], "total": space["total"], "level": level * resources.GB} if space else None


class ServerHandlers(HandlerBase):
    """Servers and their jobs: the server list, start, stop, restart, save, force stop."""

    def list_servers(self) -> None:
        """Every server's summary, and whether Docker answers."""
        states = docker_states()
        out = [server_summary(self.app, sid, states) for sid in servers(self.root)]
        return self.send_json(200, {"servers": out, "docker": states is not None, "lowDisk": low_disk_answer(self.app)})

    def job_status(self, sid: str) -> None:
        """A server's current or last job; also works after the server was removed (its folder is gone)."""
        return self.send_json(200, {"job": self.app.jobs.info(sid)})

    def server_job(self, sid: str, _d: Path) -> None:
        """The server's current or last job."""
        return self.send_json(200, {"job": self.app.jobs.info(sid)})

    def server_action(self, sid: str, d: Path, action: str) -> None:
        """Start, stop, restart, save or force stop the server, as its job."""
        try:
            data = self.body_json()
        except (ValueError, json.JSONDecodeError):
            data = {}
        warn = warn_minutes(data)
        jobs = self.app.jobs
        with jobs.lock:  # nothing else may start between the check and the launch
            busy = jobs.running(sid)
            if busy:
                raise ConflictError(f"A {busy} is already running for this server.")
            cmd = self.server_action_command(sid, d, action, warn)
            job = jobs.launch(sid, d, action, cmd, announce_as=requested_by(data))
        return self.send_json(202, {"job": job})

    def server_action_command(self, sid: str, d: Path, action: str, warn: str) -> list[str]:
        """The command for start/stop/forcestop/save/restart. Raises an HttpError when it can't run now.

        Start, stop and restart run control.py (as the server folder's start.sh and stop.sh do); a server folder
        without those scripts still can't be started or stopped from here, as before.
        """
        if action == "save":
            wait = self.app.jobs.save_wait(sid)
            if wait > 0:
                raise TooSoonError(f"A save was just made. You can save again in {int(wait) + 1} seconds.")
            self.app.jobs.saved_now(sid)
            return module_command("rcon", d, "--save-and-wait")
        for s in SCRIPTS_NEEDED[action]:
            if not (d / s).is_file():
                raise BadRequestError(f"{s} not found in {sid}")
        if action == "start":
            return module_command("control", "start", d)
        if action == "forcestop":
            return module_command("control", "stop", d, "--force")
        return module_command("control", action, d, warn)  # stop or restart


# The server folder's own scripts an action needs (the page shows Start and Stop only for folders that have them).
SCRIPTS_NEEDED = {
    "start": ("start.sh",),
    "stop": ("stop.sh",),
    "forcestop": ("stop.sh",),
    "restart": ("start.sh", "stop.sh"),
}


ROUTES = [
    Route("GET", r"/api/servers", ServerHandlers.list_servers),
    Route("GET", r"/api/jobs/([^/]+)", ServerHandlers.job_status),
    Route("GET", SERVER + r"/job", ServerHandlers.server_job, server=True),
    Route("POST", SERVER + r"/(start|stop|restart|save|forcestop)", ServerHandlers.server_action, server=True),
]
