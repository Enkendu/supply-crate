"""The live log panel: the container's docker logs plus the manager's action log."""

import contextlib
import datetime
import queue
import re
import subprocess
import threading
from pathlib import Path

from .. import StrPath
from .discovery import container_name, container_state

# Terminal colour/cursor codes (arkmanager prints e.g. ESC[0;36m[INFO]ESC[0;39m) and other control characters.
ANSI_RE = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[()][0-9A-Za-z]|\x1b[ -~]|[\x00-\x08\x0b-\x1f\x7f]"
)


def clean_line(text: str) -> str:
    """TEXT without terminal colour codes and control characters."""
    return ANSI_RE.sub("", text)


class LogStream:
    """What the live log panel shows for one server folder.

    The container's `docker logs -f` (kind "server", plus "info" notes) and the manager's action log (kind
    "manager"), queued by two background threads.

    Following the container survives stops, starts and re-creation. `close()` stops both threads.
    """

    def __init__(self, folder: StrPath) -> None:
        self.folder = folder
        self.ctr = container_name(folder)
        self.queue: queue.Queue[tuple[str, str]] = queue.Queue(maxsize=20000)
        self.stop = threading.Event()
        self.procs: list[subprocess.Popen[bytes]] = []

    def start(self) -> None:
        """Start following the container and the action log."""
        for fn in (self.follow_server, self.follow_action_log):
            threading.Thread(target=fn, daemon=True).start()

    def close(self) -> None:
        """Stop following; kill any `docker logs` still running."""
        self.stop.set()
        for p in self.procs:
            if p.poll() is None:
                p.kill()

    def put(self, kind: str, text: str) -> None:
        """Queue one line for the browser (dropped if the queue is full)."""
        with contextlib.suppress(queue.Full):
            self.queue.put_nowait((kind, clean_line(text)))

    def next_batch(self, wait: float = 15, most: int = 300) -> list[tuple[str, str]]:
        """Up to MOST queued lines, waiting up to WAIT seconds for the first one; [] if none came."""
        try:
            items = [self.queue.get(timeout=wait)]
        except queue.Empty:
            return []
        while len(items) < most:
            try:
                items.append(self.queue.get_nowait())
            except queue.Empty:
                break
        return items

    def follow_server(self) -> None:
        """Thread body: follow `docker logs -f` across stops and restarts, with a note while it isn't running."""
        ctr = self.ctr
        if not ctr:
            self.put("info", "compose.yaml has no container_name, so there are no server logs to show.")
            return
        first, since, last_note = True, None, None
        while not self.stop.is_set():
            state = container_state(ctr)
            if not first and state != "running":
                note = waiting_note(state)
                if note != last_note:
                    self.put("info", note)
                    last_note = note
                self.stop.wait(3)
                continue
            if first and state is None:
                first = False
                continue
            first, last_note = False, None
            if not self.read_docker_logs(ctr, since):
                return
            since = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            if not self.stop.is_set():
                self.put("info", "— server output ended (stopped or restarting) —")
                self.stop.wait(2)

    def read_docker_logs(self, ctr: str, since: str | None) -> bool:
        """Queue `docker logs -f` until it ends. False if docker can't be run.

        Output since SINCE, or the last 500 lines if there was no earlier read (e.g. the container didn't exist
        when the panel opened).
        """
        args = ["docker", "logs", "-f"] + (["--tail", "500"] if since is None else ["--since", since]) + [ctr]
        try:
            p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
        except OSError as e:
            self.put("info", f"Can't run docker: {e}")
            return False
        self.procs.append(p)
        for raw in iter(p.stdout.readline, b""):  # type: ignore[union-attr]  # stdout=PIPE
            if self.stop.is_set():
                break
            self.put("server", raw.decode("utf-8", "replace").rstrip("\r\n"))
        p.wait()
        return True

    def follow_action_log(self) -> None:
        """Thread body: follow manager-last-action.log (rewritten by each job); starts with its last 20 lines."""
        path = Path(self.folder, "manager-last-action.log")
        pos, head, buf = None, b"", b""
        while not self.stop.is_set():
            try:
                data = Path(path).read_bytes()
            except OSError:
                self.stop.wait(1)
                continue
            if pos is None:
                for line in data.decode("utf-8", "replace").splitlines()[-20:]:
                    self.put("manager", line)
                pos, head = len(data), data[:40]
            elif not data.startswith(head) or len(data) < pos:
                pos, head, buf = 0, data[:40], b""  # a new action rewrote the log
            else:
                head = data[:40]  # the first line may still have been growing when we last looked
            if len(data) > pos:
                buf += data[pos:]
                pos = len(data)
                *lines, buf = buf.split(b"\n")
                for line in lines:
                    self.put("manager", line.decode("utf-8", "replace").rstrip("\r"))
            self.stop.wait(1)


def waiting_note(state: str | None) -> str:
    """The log panel's note while the container isn't running."""
    return {
        None: "Server container doesn't exist yet. Waiting for it to start…",
        "exited": "Server is stopped. Waiting for it to start…",
        "created": "Server container created. Waiting for it to start…",
    }.get(state, f"Server container is {state}. Waiting…")
