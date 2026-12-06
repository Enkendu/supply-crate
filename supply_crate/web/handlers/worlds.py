"""Worlds, new servers and removing servers."""

import datetime
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from ... import module, worlds
from ... import newserver as newsrv
from ..base import SERVER, HandlerBase, Route, warn_minutes
from ..discovery import admin_log, read_env
from ..jobs import JOBS, JOBS_LOCK, job_info

NEW_SERVER_LOCK = threading.Lock()  # one server created at a time (ports and names are checked, then written)


# What the new-server wizard shows back about the server it planned or created.
NEW_SERVER_SUMMARY = (
    "name",
    "folder",
    "map",
    "mapModId",
    "mods",
    "copyFrom",
    "game",
    "raw",
    "query",
    "rcon",
    "container",
    "world",
    "worldLabel",
)


class WorldHandlers(HandlerBase):
    """Worlds, new servers and removing servers."""

    def list_worlds(self) -> None:
        """GET /api/worlds: every world that can be imported."""
        try:
            return self.send_json(
                200, {"sources": worlds.sources(self.root, exclude=self.query_value("exclude", None))}
            )
        except OSError as e:
            return self.send_json(500, {"error": f"Can't look for worlds: {e}"})

    def import_world(self, sid: str, d: Path) -> None:
        """Stop (with warning) -> import a world (current one moved aside as an undo point) -> optional start."""
        data = self.request_json()
        src = str(data.get("source") or "")
        probs, _ = worlds.check(self.root, d, src)
        if probs:
            return self.send_json(400, {"error": "\n".join(probs)})
        for s in ("stop.sh", "start.sh"):
            if not (d / s).is_file():
                return self.send_json(400, {"error": f"{s} not found in {sid}"})
        script = (
            'set -e; bash ./stop.sh "$1"; "$2" -m "$3" import . "$4" --root "$5" $6; '
            'if [ "$7" = 1 ]; then bash ./start.sh; else echo "Import finished. The server stays stopped."; fi'
        )
        cmd = [
            "bash",
            "-c",
            script,
            "import",
            warn_minutes(data),
            sys.executable,
            module("worlds"),
            src,
            self.root,
            "--mods" if data.get("copyMods") else "",
            "1" if data.get("startAfter") else "0",
        ]
        admin_log(d, self.client_address[0], f"imported a world: {src}")
        return self.start_job(sid, d, "import", cmd, note=src)

    def new_server_defaults(self) -> None:
        """GET /api/new-server: what the new-server wizard starts with."""
        try:
            return self.send_json(200, newsrv.defaults(self.root))
        except (OSError, newsrv.NewServerError) as e:
            return self.send_json(500, {"error": f"Can't prepare a new server: {e}"})

    def new_server(self) -> None:
        """Wizard: {..., dryRun} -> problems only; otherwise create the folder (and optionally start it)."""
        data = self.request_json()
        if not isinstance(data, dict):
            return self.send_json(400, {"error": "Bad request"})
        with NEW_SERVER_LOCK:
            try:
                p, problems = newsrv.plan(self.root, data)
            except OSError as e:
                return self.send_json(500, {"error": str(e)})
            summary = {k: p[k] for k in NEW_SERVER_SUMMARY}
            if data.get("dryRun"):
                return self.send_json(200, {"plan": summary, "problems": problems})
            if problems:
                return self.send_json(400, {"error": "\n".join(problems), "problems": problems})
            start = bool(data.get("start"))
            if start and not data.get("startAnyway"):
                pre = newsrv.preflight(self.root)
                if not pre["ok"]:
                    return self.send_json(
                        409,
                        {
                            "error": "Not enough room to start a new server right now.",
                            "code": "preflight",
                            "checks": pre["checks"],
                        },
                    )
            try:
                p = newsrv.create(self.root, data, log=lambda *_: None)
            except newsrv.NewServerError as e:
                return self.send_json(400, {"error": str(e), "problems": str(e).split("\n")})
            except OSError as e:
                return self.send_json(500, {"error": f"Couldn't write the server folder: {e}"})
        admin_log(
            p["path"],
            self.client_address[0],
            "created this server" + (f" (settings copied from {p['copyFrom']})" if p["copyFrom"] else ""),
        )
        out = {"server": p["folder"], "path": p["path"], "plan": summary, "notes": p.get("notes", []), "job": None}
        out["job"] = self.first_job(p, start)
        return self.send_json(201, out)

    def first_job(self, p: dict[str, Any], start: bool) -> dict[str, Any] | None:
        """After creating a server: copy its world in (then start if asked), or just start it. Returns the job."""
        sid = p["folder"]
        if p.get("world"):  # copy the world in (can take a while: a job), then start if asked
            script = (
                'set -e; "$1" -m "$2" import . "$3" --root "$4"; '
                'if [ "$5" = 1 ]; then bash ./start.sh; else echo "World imported. Start the server when you are '
                'ready."; fi'
            )
            cmd = [
                "bash",
                "-c",
                script,
                "import",
                sys.executable,
                module("worlds"),
                p["world"],
                self.root,
                "1" if start else "0",
            ]
            first_line = f"import requested: {p['world']}" + (" (then first start)" if start else "")
            action = "import"
        elif start:
            cmd = ["bash", "./start.sh"]
            first_line = "start requested (first start: downloads the game and mods)"
            action = "start"
        else:
            return None
        with JOBS_LOCK:
            log = Path(p["path"], "manager-last-action.log")
            with log.open("w", encoding="utf-8") as lf:
                lf.write(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {first_line}\n")
                lf.flush()
                proc = subprocess.Popen(
                    cmd,
                    cwd=p["path"],
                    stdout=lf,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    start_new_session=True,
                )
            JOBS[sid] = {"action": action, "started": time.time(), "proc": proc, "log": log}
        return job_info(sid)

    def remove_server(self, sid: str, d: Path) -> None:
        """Stop (with warning) -> remove the stopped container -> move the folder to Archive/. Nothing deleted."""
        data = self.request_json()
        name = read_env(d / "server.env").get("SESSION_NAME") or sid
        if str(data.get("confirm") or "").strip() not in (name, sid):
            return self.send_json(400, {"error": f"Type the server's name ({name}) to confirm."})
        if not (d / "stop.sh").is_file():
            return self.send_json(400, {"error": f"stop.sh not found in {sid}"})
        warn = warn_minutes(data)
        log = Path(tempfile.gettempdir(), f"ark-manager-remove-{re.sub(r'[^A-Za-z0-9._-]', '_', sid)}.log")
        script = 'set -e; bash ./stop.sh "$1"; "$2" -m "$3" remove "$4" --server "$5"'
        cmd = ["bash", "-c", script, "remove", warn, sys.executable, module("newserver"), self.root, sid]
        admin_log(d, self.client_address[0], "removed this server (moved to Archive)")
        return self.start_job(sid, d, "remove", cmd, log=log)


ROUTES = [
    Route("GET", r"/api/worlds", WorldHandlers.list_worlds),
    Route("POST", SERVER + r"/import", WorldHandlers.import_world, server=True),
    Route("GET", r"/api/new-server", WorldHandlers.new_server_defaults),
    Route("POST", r"/api/new-server", WorldHandlers.new_server),
    Route("POST", SERVER + r"/remove", WorldHandlers.remove_server, server=True),
]
