#!/usr/bin/env python3
"""A tiny fake ARK RCON server for testing the manager without a real game server.

    python3 tests/fake_rcon.py <port> <password> [save-file]

Understands: ListPlayers, ServerChat, KickPlayer, BanPlayer, UnbanPlayer, GetChat,
SaveWorld (writes <save-file> slowly, like the real thing), DoExit (closes and quits).
Anything else gets "Server received, But no response!!" like ARK does.
Every command received is appended to fake-rcon-commands.log in the current folder.
"""

import os
import socket
import struct
import sys
import threading
import time

PLAYERS = [
    ["Rex Rider", "76561198000000001"],
    ["Dodo, the Brave", "76561198000000002"],
    ["EpicFriend", "0002a1b2c3d4e5f60718293a4b5c6d7e"],
]
BANNED: set[str] = set()
CHAT: list[str] = []


def read(c, n):
    b = b""
    while len(b) < n:
        x = c.recv(n - len(b))
        if not x:
            raise ConnectionError
        b += x
    return b


def send(c, rid, kind, body):
    data = struct.pack("<ii", rid, kind) + body.encode() + b"\x00\x00"
    c.sendall(struct.pack("<i", len(data)) + data)


def reply_for(cmd, save):
    word, _, rest = cmd.partition(" ")
    w = word.lower()
    if w == "listplayers":
        if not PLAYERS:
            return "No Players Connected"
        return "\n" + "\n".join(f"{i}. {n}, {p}" for i, (n, p) in enumerate(PLAYERS)) + "\n"
    if w == "serverchat":
        CHAT.append("SERVER: " + rest)
        return "Server received, But no response!!"
    if w in ("kickplayer", "banplayer"):
        for pl in list(PLAYERS):
            if pl[1] == rest.strip():
                PLAYERS.remove(pl)
                if w == "banplayer":
                    BANNED.add(pl[1])
                return f"{rest.strip()} {'Kicked' if w == 'kickplayer' else 'Banned'}"
        if w == "banplayer":
            BANNED.add(rest.strip())
            return f"{rest.strip()} Banned"
        return "Couldn't find player"
    if w == "unbanplayer":
        BANNED.discard(rest.strip())
        return f"{rest.strip()} Unbanned"
    if w == "getchat":
        out = "\n".join(CHAT) or "Server received, But no response!!"
        CHAT.clear()
        return out
    if w == "saveworld":
        if save:

            def slow():
                with open(save, "wb") as f:
                    for _ in range(5):
                        f.write(os.urandom(100000))
                        f.flush()
                        time.sleep(1)

            threading.Thread(target=slow, daemon=True).start()
        return "World Saved"
    return "Server received, But no response!!"


def handle(c, pw, save):
    try:
        authed = False
        while True:
            size = struct.unpack("<i", read(c, 4))[0]
            payload = read(c, size)
            rid, kind = struct.unpack("<ii", payload[:8])
            body = payload[8:-2].decode()
            if kind == 3:
                authed = body == pw
                send(c, rid if authed else -1, 2, "")
                if not authed:
                    return
                continue
            if not authed:
                return
            with open("fake-rcon-commands.log", "a") as f:
                f.write(body + "\n")
            if body.lower().startswith("doexit"):
                c.close()
                os._exit(0)
            send(c, rid, 0, reply_for(body, save))
    except (ConnectionError, OSError):
        pass
    finally:
        c.close()


def main():
    port, pw = int(sys.argv[1]), sys.argv[2]
    save = sys.argv[3] if len(sys.argv) > 3 else None
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("127.0.0.1", port))
    s.listen()
    print(f"fake RCON on {port}", flush=True)
    while True:
        c, _ = s.accept()
        threading.Thread(target=handle, args=(c, pw, save), daemon=True).start()


if __name__ == "__main__":
    main()
