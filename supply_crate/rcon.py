"""Talk to an ARK server over RCON (Python 3 standard library only).

Usage (from the repo folder):
    python3 -m supply_crate.rcon <server-folder> <command...>     e.g. Servers/Island-Server ListPlayers
    python3 -m supply_crate.rcon <server-folder> --save-and-wait  SaveWorld, then wait until the save has been written
    python3 -m supply_crate.rcon <server-folder> --check          exit 0 if RCON answers (server up, accepting commands)

Reads the admin password from <server-folder>/server.env (ADMIN_PASSWORD) and the
RCON port and map from <server-folder>/compose.yaml (RCON_PORT, SERVER_MAP).
"""

import contextlib
import re
import socket
import struct
import sys
from pathlib import Path

from . import StrPath
from .interfaces import Clock, SystemClock
from .interfaces import Rcon as RconOpener
from .settings import load_settings

AUTH, EXEC = 3, 2


def server_info(folder: StrPath) -> tuple[int, str, Path]:
    """Return (RCON port, admin password, path of the map's .ark save) for a server folder.

    Values in server.env win over compose.yaml. Exits with a message if ADMIN_PASSWORD is not set.
    """
    env = {}
    with Path(folder, "server.env").open(encoding="utf-8") as f:
        for line in f:
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.rstrip("\n").split("=", 1)
                env[k.strip()] = v.strip()
    compose = Path(folder, "compose.yaml").read_text(encoding="utf-8")

    def cval(name: str, default: str) -> str:
        """Value of NAME from compose.yaml, or DEFAULT."""
        m = re.search(r"^\s*" + name + r"\s*:\s*\"?([^\"\n]+)\"?", compose, re.M)
        return m.group(1).strip() if m else default

    port = int(env.get("RCON_PORT") or cval("RCON_PORT", "27020"))
    mapname = env.get("SERVER_MAP") or cval("SERVER_MAP", "TheIsland")
    password = env.get("ADMIN_PASSWORD")
    if not password:
        raise SystemExit("ADMIN_PASSWORD is not set in server.env")
    save = Path(folder, "data", "server", "ShooterGame", "Saved", "SavedArks", f"{mapname}.ark")
    return port, password, save


class Rcon:
    """A logged-in Source RCON connection to one ARK server."""

    def __init__(self, port: int, password: str, host: str = "127.0.0.1", timeout: float = 10) -> None:
        """Connect to the RCON port and log in; raises PermissionError for a wrong password."""
        self.s = socket.create_connection((host, port), timeout=timeout)
        self.n = 0
        rid = self._send(AUTH, password)
        # Some servers send an empty RESPONSE_VALUE before the auth reply.
        for _ in range(2):
            got, _, _ = self._recv()
            if got == -1:
                raise PermissionError("RCON password rejected (check ADMIN_PASSWORD in server.env)")
            if got == rid:
                return
        raise ConnectionError("No RCON auth reply")

    def _send(self, kind: int, body: str) -> int:
        """Send one packet and return its request id."""
        self.n += 1
        data = struct.pack("<ii", self.n, kind) + body.encode("utf-8") + b"\x00\x00"
        self.s.sendall(struct.pack("<i", len(data)) + data)
        return self.n

    def _read(self, n: int) -> bytes:
        """Read exactly N bytes from the socket."""
        buf = b""
        while len(buf) < n:
            chunk = self.s.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("RCON connection closed")
            buf += chunk
        return buf

    def _recv(self) -> tuple[int, int, str]:
        """Read one packet: (request id, packet type, body text)."""
        size = struct.unpack("<i", self._read(4))[0]
        payload = self._read(size)
        rid, kind = struct.unpack("<ii", payload[:8])
        return rid, kind, payload[8:-2].decode("utf-8", "replace")

    def cmd(self, command: str, timeout: float | None = None) -> str:
        """Run a console command and return the server's reply (stripped)."""
        if timeout:
            self.s.settimeout(timeout)
        self._send(EXEC, command)
        _, _, body = self._recv()
        return body.strip()

    def close(self) -> None:
        """Close the connection, ignoring errors."""
        with contextlib.suppress(OSError):
            self.s.close()


class RconConnector:
    """The real RCON: reads a server's port and password and opens connections (see interfaces.Rcon)."""

    def server_info(self, folder: StrPath) -> tuple[int, str, Path]:
        """(RCON port, admin password, the file the port came from); see server_info."""
        return server_info(folder)

    def connect(self, port: int, password: str, timeout: float = 10) -> Rcon:
        """Open a connection to this PC's server on port."""
        return Rcon(port, password, timeout=timeout)


def save_and_wait(
    folder: StrPath,
    timeout: float = 300,
    settle: float | None = None,
    rcon: RconOpener | None = None,
    clock: Clock | None = None,
) -> int:
    """Send SaveWorld, then wait until the .ark file is newer and has stopped changing for SETTLE seconds.

    SETTLE: 15 unless ARK_SAVE_SETTLE says otherwise (settings.py). Returns 0 when the save finished, 1 on
    timeout. RCON and CLOCK: the real ones unless the tests hand in fakes.
    """
    settle = load_settings().save_settle if settle is None else settle
    rcon = rcon or RconConnector()
    clock = clock or SystemClock()
    port, pw, save = rcon.server_info(folder)
    before = save.stat().st_mtime if save.exists() else 0
    r = rcon.connect(port, pw)
    try:
        print("SaveWorld:", r.cmd("SaveWorld", timeout=timeout) or "(no reply)", flush=True)
    finally:
        r.close()
    last, stable, start = None, 0.0, clock.time()
    while clock.time() - start < timeout:
        clock.sleep(2)
        try:
            st = save.stat()
            cur = (st.st_mtime, st.st_size)
        except OSError:
            cur = None
        if cur and cur[0] > before and cur == last:
            stable += 2
            if stable >= settle:
                print(f"Save finished: {cur[1] / 1e6:.1f} MB", flush=True)
                return 0
        else:
            stable = 0
        last = cur
    print(f"Save did not finish within {timeout} seconds ({save})", flush=True)
    return 1


def check(folder: StrPath, rcon: RconOpener | None = None) -> tuple[int, str]:
    """Whether RCON answers: (0, "") when it does, else (exit code, why). 3: the password was refused.

    Raises SystemExit without ADMIN_PASSWORD and OSError when the server folder's files can't be read.
    """
    rcon = rcon or RconConnector()
    port, pw, _ = rcon.server_info(folder)
    try:
        rcon.connect(port, pw, timeout=5).close()
    except PermissionError as e:
        return 3, str(e)
    except OSError as e:
        return 1, f"RCON not reachable on port {port}: {e}"
    return 0, ""


def send(folder: StrPath, command: str, rcon: RconOpener | None = None) -> str | None:
    """Run one console command on the server; returns the reply. Raises OSError when RCON fails.

    DoExit closes the connection without replying; that's expected and gives None.
    """
    rcon = rcon or RconConnector()
    port, pw, _ = rcon.server_info(folder)
    r = rcon.connect(port, pw)
    try:
        return r.cmd(command, timeout=60)
    except (TimeoutError, ConnectionError):
        if command.split(" ", 1)[0].lower() != "doexit":
            raise
        return None
    finally:
        r.close()


def main(argv: list[str]) -> int:
    """Command-line entry point; returns the exit code (see the module docstring)."""
    if len(argv) < 3:
        print(__doc__)
        return 2
    folder = Path(argv[1]).absolute()
    if argv[2] == "--save-and-wait":
        return save_and_wait(folder)
    if argv[2] == "--check":
        code, why = check(folder)
        if why:
            print(why)
        return code
    reply = send(folder, " ".join(argv[2:]))
    if reply is not None:
        print(reply)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except PermissionError as e:
        print(e)
        sys.exit(3)
    except OSError as e:
        print(f"RCON error: {e}")
        sys.exit(1)
