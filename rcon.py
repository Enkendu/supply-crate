#!/usr/bin/env python3
"""Talk to an ARK server over RCON (Python 3 standard library only).

Usage:
    python3 rcon.py <server-folder> <command...>     e.g.  rcon.py Island-Server ListPlayers
    python3 rcon.py <server-folder> --save-and-wait  SaveWorld, then wait until the save file has finished writing
    python3 rcon.py <server-folder> --check          exit 0 if RCON answers (server is up and accepting commands)

Reads the admin password from <server-folder>/server.env (ADMIN_PASSWORD) and the
RCON port and map from <server-folder>/compose.yaml (RCON_PORT, SERVER_MAP).
"""

import contextlib
import os
import re
import socket
import struct
import sys
import time
from pathlib import Path

AUTH, EXEC = 3, 2


def server_info(folder):
    env = {}
    with open(os.path.join(folder, "server.env"), encoding="utf-8") as f:
        for line in f:
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.rstrip("\n").split("=", 1)
                env[k.strip()] = v.strip()
    compose = Path(os.path.join(folder, "compose.yaml")).read_text(encoding="utf-8")

    def cval(name, default=None):
        m = re.search(r"^\s*" + name + r"\s*:\s*\"?([^\"\n]+)\"?", compose, re.M)
        return m.group(1).strip() if m else default

    port = int(env.get("RCON_PORT") or cval("RCON_PORT", "27020"))
    mapname = env.get("SERVER_MAP") or cval("SERVER_MAP", "TheIsland")
    password = env.get("ADMIN_PASSWORD")
    if not password:
        raise SystemExit("ADMIN_PASSWORD is not set in server.env")
    save = os.path.join(folder, "data", "server", "ShooterGame", "Saved", "SavedArks", f"{mapname}.ark")
    return port, password, save


class Rcon:
    def __init__(self, port, password, host="127.0.0.1", timeout=10):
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

    def _send(self, kind, body):
        self.n += 1
        data = struct.pack("<ii", self.n, kind) + body.encode("utf-8") + b"\x00\x00"
        self.s.sendall(struct.pack("<i", len(data)) + data)
        return self.n

    def _read(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.s.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("RCON connection closed")
            buf += chunk
        return buf

    def _recv(self):
        size = struct.unpack("<i", self._read(4))[0]
        payload = self._read(size)
        rid, kind = struct.unpack("<ii", payload[:8])
        return rid, kind, payload[8:-2].decode("utf-8", "replace")

    def cmd(self, command, timeout=None):
        if timeout:
            self.s.settimeout(timeout)
        self._send(EXEC, command)
        _, _, body = self._recv()
        return body.strip()

    def close(self):
        with contextlib.suppress(OSError):
            self.s.close()


def save_and_wait(folder, timeout=300, settle=15):
    port, pw, save = server_info(folder)
    before = os.stat(save).st_mtime if os.path.exists(save) else 0
    r = Rcon(port, pw)
    try:
        print("SaveWorld:", r.cmd("SaveWorld", timeout=timeout) or "(no reply)", flush=True)
    finally:
        r.close()
    last, stable, start = None, 0.0, time.time()
    while time.time() - start < timeout:
        time.sleep(2)
        try:
            st = os.stat(save)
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


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    folder = os.path.abspath(argv[1])
    if argv[2] == "--save-and-wait":
        return save_and_wait(folder)
    port, pw, _ = server_info(folder)
    if argv[2] == "--check":
        try:
            Rcon(port, pw, timeout=5).close()
            return 0
        except PermissionError as e:
            print(e)
            return 3
        except OSError as e:
            print(f"RCON not reachable on port {port}: {e}")
            return 1
    r = Rcon(port, pw)
    try:
        print(r.cmd(" ".join(argv[2:]), timeout=60))
    except (TimeoutError, ConnectionError):
        # DoExit closes the connection without replying; that's expected.
        if argv[2].lower() != "doexit":
            raise
    finally:
        r.close()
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
