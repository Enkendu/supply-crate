"""Tests for the live log panel (GET /api/servers/<id>/logs, Server-Sent Events).

A fake `docker` plays a container that prints a few lines, stops, and is started again; the test also writes the
manager's action log while the panel is open.
"""

import contextlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

from .support import REPO, CheckCase, Sandbox, free_port, write_program

DOCKER = r"""#!/bin/bash
D="$(dirname "$0")"
case "$1" in
  inspect) s=$(cat "$D/state" 2>/dev/null); [ -z "$s" ] && exit 1; echo "$s" ;;
  logs)
    echo "$*" >> "$D/logs-calls"
    n=$(( $(cat "$D/round" 2>/dev/null || echo 0) + 1 )); echo $n > "$D/round"
    if [ $n = 1 ]; then printf 'line 1 \033[31mred\033[0m\nline 2\n'; else echo "line 3"; fi
    sleep 1
    echo exited > "$D/state" ;;
  *) exit 0 ;;
esac
"""

sandbox: Sandbox
tmp: str
bin_: str
srv: str
base: str
port: int
mgr: subprocess.Popen[bytes]


def make_server(name, compose):
    d = os.path.join(tmp, "root", name)
    os.makedirs(os.path.join(d, "config"))
    Path(os.path.join(d, "compose.yaml")).write_text(compose)
    return d


def setUpModule():
    global sandbox, tmp, bin_, srv, base, port, mgr
    sandbox = Sandbox()
    tmp = tempfile.mkdtemp()
    bin_ = os.path.join(tmp, "bin")
    write_program(bin_, "docker", DOCKER)
    Path(os.path.join(bin_, "state")).write_text("running\n")
    os.environ["PATH"] = bin_ + ":" + os.environ["PATH"]
    srv = make_server("Alpha", "services:\n  ark:\n    container_name: ark-alpha\n")
    Path(os.path.join(srv, "manager-last-action.log")).write_text("".join(f"old {i}\n" for i in range(25)))
    make_server("NoName", "services:\n  ark:\n    image: x\n")
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    cmd = [
        sys.executable,
        os.path.join(REPO, "ark-manager.py"),
        "--root",
        os.path.join(tmp, "root"),
        "--port",
        str(port),
    ]
    mgr = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(50):
        try:
            urllib.request.urlopen(base + "/api/servers", timeout=2).close()
            break
        except OSError:
            time.sleep(0.2)


def tearDownModule():
    mgr.terminate()
    mgr.wait()
    shutil.rmtree(tmp, ignore_errors=True)
    sandbox.restore()


class Panel:
    """An open log panel: collects (kind, text) events in the background."""

    def __init__(self, sid):
        self.events: list[tuple[str, str]] = []
        self.raw: list[str] = []
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=60)
        self.sock.sendall(f"GET /api/servers/{sid}/logs HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n".encode())
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        try:
            with self.sock.makefile("rb") as f:
                for line in f:  # headers first, then the event stream
                    text = line.decode().rstrip("\r\n")
                    self.raw.append(text)
                    if text.startswith("data: "):
                        self.events += [(e["k"], e["t"]) for e in json.loads(text[6:])]
        except (OSError, ValueError):
            pass

    def wait_for(self, kind, text, timeout=15):
        end = time.time() + timeout
        while time.time() < end:
            if (kind, text) in self.events:
                return True
            time.sleep(0.1)
        return False

    def close(self):
        """Close the panel at once (like closing the browser tab)."""
        with contextlib.suppress(OSError):
            self.sock.shutdown(socket.SHUT_RDWR)
        self.sock.close()


class LogPanelTest(CheckCase):
    def test_no_container_name(self):
        p = Panel("NoName")
        try:
            want = "compose.yaml has no container_name, so there are no server logs to show."
            self.check("no container_name: says so", p.wait_for("info", want), p.events)
        finally:
            p.close()

    def test_follows_server_and_action_log(self):
        p = Panel("Alpha")
        try:
            ok = p.wait_for("manager", "old 24")
            body = p.raw[p.raw.index("") + 1 :] if "" in p.raw else []
            self.check(
                "event stream: SSE headers, then the retry hint first", ok and body[:1] == ["retry: 3000"], p.raw[:10]
            )
            self.check("event stream: text/event-stream", "Content-Type: text/event-stream; charset=utf-8" in p.raw)
            olds = [t for k, t in p.events if k == "manager"]
            self.check("action log: last 20 lines shown", olds[:20] == [f"old {i}" for i in range(5, 25)], olds)
            self.check("server: first lines, colour codes removed", p.wait_for("server", "line 1 red"), p.events)
            self.check("server: second line", p.wait_for("server", "line 2"))
            self.check(
                "server: output ended note", p.wait_for("info", "— server output ended (stopped or restarting) —")
            )
            self.check("server: stopped note", p.wait_for("info", "Server is stopped. Waiting for it to start…"))
            with open(os.path.join(srv, "manager-last-action.log"), "a") as f:
                f.write("new line\n")
            self.check("action log: appended line", p.wait_for("manager", "new line"), p.events)
            Path(os.path.join(srv, "manager-last-action.log")).write_text("[2026-12-04 10:00:00] start requested\n")
            self.check(
                "action log: a new action's log is read from the start",
                p.wait_for("manager", "[2026-12-04 10:00:00] start requested"),
                p.events,
            )
            Path(os.path.join(bin_, "state")).write_text("running\n")
            self.check("server: output again after a restart", p.wait_for("server", "line 3"), p.events)
            calls = Path(os.path.join(bin_, "logs-calls")).read_text().splitlines()
            self.check("docker logs: first --tail 500", calls[0] == "logs -f --tail 500 ark-alpha", calls)
            self.check(
                "docker logs: then --since the end of the last read",
                len(calls) > 1 and calls[1].startswith("logs -f --since ") and calls[1].endswith(" ark-alpha"),
                calls,
            )
            before_restart = p.events[: p.events.index(("server", "line 3"))]
            stopped = [t for _, t in before_restart if t == "Server is stopped. Waiting for it to start…"]
            self.check("stopped note shown once while stopped", len(stopped) == 1, stopped)
        finally:
            p.close()
