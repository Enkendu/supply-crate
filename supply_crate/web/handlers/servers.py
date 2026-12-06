"""Servers and their jobs: the server list, start, stop, restart, save, force stop."""

import json
from pathlib import Path
from typing import Any

from ... import module_command, schedules
from ..app import App
from ..base import SERVER, HandlerBase, Route, requested_by, warn_minutes
from ..discovery import container_name, docker_states, read_env, servers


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


class ServerHandlers(HandlerBase):
    """Servers and their jobs: the server list, start, stop, restart, save, force stop."""

    def list_servers(self) -> None:
        """GET /api/servers: every server's summary, and whether Docker answers."""
        states = docker_states()
        out = [server_summary(self.app, sid, states) for sid in servers(self.root)]
        return self.send_json(200, {"servers": out, "docker": states is not None})

    def job_status(self, sid: str) -> None:
        """Also works after a server was removed (its folder is gone)."""
        return self.send_json(200, {"job": self.app.jobs.info(sid)})

    def server_job(self, sid: str, _d: Path) -> None:
        """GET …/job: the server's job."""
        return self.send_json(200, {"job": self.app.jobs.info(sid)})

    def server_action(self, sid: str, d: Path, action: str) -> None:
        """POST …/start|stop|restart|save|forcestop: run it as the server's job."""
        try:
            data = self.body_json()
        except (ValueError, json.JSONDecodeError):
            data = {}
        warn = warn_minutes(data)
        jobs = self.app.jobs
        with jobs.lock:  # nothing else may start between the check and the launch
            busy = jobs.running(sid)
            if busy:
                return self.send_json(409, {"error": f"A {busy} is already running for this server."})
            cmd = self.server_action_command(sid, d, action, warn)
            if not cmd:
                return None
            job = jobs.launch(sid, d, action, cmd, announce_as=requested_by(data))
        return self.send_json(202, {"job": job})

    def server_action_command(self, sid: str, d: Path, action: str, warn: str) -> list[str] | None:
        """The command for start/stop/forcestop/save/restart, or None after answering why it can't run."""
        if action == "start":
            cmd = ["bash", "./start.sh"]
        elif action == "stop":
            cmd = ["bash", "./stop.sh", warn]
        elif action == "forcestop":
            cmd = ["bash", "./stop.sh", "--force"]
        elif action == "save":
            wait = self.app.jobs.save_wait(sid)
            if wait > 0:
                self.send_json(429, {"error": f"A save was just made. You can save again in {int(wait) + 1} seconds."})
                return None
            cmd = module_command("rcon", d, "--save-and-wait")
            self.app.jobs.saved_now(sid)
        else:
            cmd = ["bash", "-c", f"bash ./stop.sh {warn} && bash ./start.sh"]
        for s in ("start.sh", "stop.sh"):
            if s in " ".join(cmd) and not (d / s).is_file():
                self.send_json(400, {"error": f"{s} not found in {sid}"})
                return None
        return cmd


ROUTES = [
    Route("GET", r"/api/servers", ServerHandlers.list_servers),
    Route("GET", r"/api/jobs/([^/]+)", ServerHandlers.job_status),
    Route("GET", SERVER + r"/job", ServerHandlers.server_job, server=True),
    Route("POST", SERVER + r"/(start|stop|restart|save|forcestop)", ServerHandlers.server_action, server=True),
]
