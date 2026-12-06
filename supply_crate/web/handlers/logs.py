"""The live server log (Server-Sent Events) and opening it in a terminal window."""

import json
import os
import shutil
import subprocess
from pathlib import Path

from ..base import SERVER, HandlerBase, Route
from ..discovery import container_name
from ..logstream import LogStream


class LogHandlers(HandlerBase):
    """The live server log (Server-Sent Events) and opening it in a terminal window."""

    def stream_logs(self, _sid: str, d: Path) -> None:
        """Server-Sent Events: live `docker logs -f` plus the manager's action log (see LogStream).

        Ends when the browser disconnects.
        """
        stream = LogStream(d)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        stream.start()
        try:
            self.wfile.write(b"retry: 3000\n\n")
            self.wfile.flush()
            while True:
                items = stream.next_batch()
                if items:
                    payload = json.dumps([{"k": k, "t": t} for k, t in items])
                    self.wfile.write(b"data: " + payload.encode() + b"\n\n")
                else:
                    self.wfile.write(b": ping\n\n")  # keeps the connection alive and detects closed tabs
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            stream.close()

    def open_terminal(self, _sid: str, d: Path) -> None:
        """POST …/terminal: open a terminal window with the server log (only from this PC)."""
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            return self.send_json(400, {"error": "“Open in terminal” only works in a browser on the server PC itself."})
        ctr = container_name(d)
        if not ctr:
            return self.send_json(400, {"error": "No container_name in compose.yaml"})
        cmd = f"docker logs -f --tail 200 {ctr}; echo; read -rp 'Log ended. Press Enter to close.'"
        env = dict(os.environ)
        env.setdefault("DISPLAY", ":0")
        for term, args in (
            ("x-terminal-emulator", ["-e", "bash", "-c", cmd]),
            ("gnome-terminal", ["--", "bash", "-c", cmd]),
            ("konsole", ["-e", "bash", "-c", cmd]),
            ("xfce4-terminal", ["-x", "bash", "-c", cmd]),
            ("mate-terminal", ["-x", "bash", "-c", cmd]),
            ("xterm", ["-e", "bash", "-c", cmd]),
        ):
            exe = shutil.which(term)
            if exe:
                try:
                    subprocess.Popen(
                        [exe, *args],
                        env=env,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                    return self.send_json(200, {"terminal": term})
                except OSError:
                    continue
        return self.send_json(
            500,
            {
                "error": (
                    "No terminal program found (tried x-terminal-emulator, gnome-terminal, konsole, "
                    "xfce4-terminal, mate-terminal, xterm)."
                )
            },
        )


ROUTES = [
    Route("GET", SERVER + r"/logs", LogHandlers.stream_logs, server=True),
    Route("POST", SERVER + r"/terminal", LogHandlers.open_terminal, server=True),
]
