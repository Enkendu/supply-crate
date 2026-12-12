"""Tests for workshop.py (Steam Workshop mod details) and the manager's /api/servers/<id>/mods and /api/workshop.

Uses a FAKE Steam Workshop API on this PC; nothing talks to the real Steam.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from supply_crate import workshop

from .support import REPO, CheckCase, Sandbox, free_port

NOW = int(time.time())
MODS = {  # id: (title, app, updated)
    "731604991": ("Structures Plus (S+)", 346110, NOW - 86400 * 30),
    "1404697612": ("Awesome Spyglass!", 346110, NOW - 3600),  # updated after the installed copy
    "609380111": ("StarGates", 346110, NOW - 86400 * 400),
    "1999447172": ("Super Structures", 346110, NOW - 86400 * 2),  # installed? no
    "2222222222": ("A Garry's Mod addon", 4000, NOW - 86400),  # another game
}
NOT_INSTALLED = "1999447172"  # in the server's list, not downloaded (one test installs it)
CALLS: list[tuple[str, list[str]]] = []
STEAM_DOWN = [False]
KEY = "0123456789ABCDEF0123456789ABCDEF"
SEARCHES: list[tuple[str, dict[str, str]]] = []
LIBRARY = [
    (str(5000000000 + i), f"Dino Storage {i}" if i % 2 else f"Structures Pack {i}", 1000000 - i * 1000)
    for i in range(30)
]


class FakeSteam(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        SEARCHES.append((u.path, q))
        if STEAM_DOWN[0]:
            self.send_response(503)
            self.end_headers()
            return
        if u.path != "/IPublishedFileService/QueryFiles/v1/":
            self.send_response(404)
            self.end_headers()
            return
        if q.get("key") != KEY:
            self.send_response(403)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        words = q.get("search_text", "").lower()
        hits = [m for m in LIBRARY if all(w in m[1].lower() for w in words.split())]
        if q.get("totalonly") == "true":
            body = {"response": {"total": len(hits)}}
        else:
            n = int(q.get("numperpage", 10))
            start = 0 if q.get("cursor") == "*" else int(q["cursor"][1:])
            page = hits[start : start + n]
            body = {
                "response": {
                    "total": len(hits),
                    "next_cursor": f"c{start + n}" if start + n < len(hits) else q.get("cursor"),
                    "publishedfiledetails": [
                        {
                            "result": 1,
                            "publishedfileid": i,
                            "title": t,
                            "preview_url": f"https://img/{i}.jpg",
                            "file_size": "52428800",
                            "time_updated": NOW - 100,
                            "time_created": NOW - 9999,
                            "lifetime_subscriptions": subs,
                            "subscriptions": subs // 3,
                            "short_description": "[b]Store[/b] your [url=x]dinos[/url] safely.",
                            "vote_data": {"score": 0.873, "votes_up": 900, "votes_down": 100},
                            "tags": [{"tag": "Mod", "display_name": "Mod"}],
                        }
                        for i, t, subs in page
                    ],
                }
            }
        b = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        if STEAM_DOWN[0]:
            self.send_response(503)
            self.end_headers()
            return
        n = int(self.headers.get("Content-Length") or 0)
        form = urllib.parse.parse_qs(self.rfile.read(n).decode())
        ids = [form[f"publishedfileids[{i}]"][0] for i in range(int(form["itemcount"][0]))]
        CALLS.append((self.path, ids))
        out = []
        for i in ids:
            if i in MODS:
                t, app, up = MODS[i]
                out.append(
                    {
                        "publishedfileid": i,
                        "result": 1,
                        "title": t,
                        "preview_url": f"https://images.example/{i}.jpg",
                        "file_size": str(123456789),
                        "time_updated": up,
                        "time_created": up - 1000,
                        "consumer_app_id": app,
                        "creator_app_id": app,
                        "banned": 0,
                        "lifetime_subscriptions": 4242,
                    }
                )
            else:
                out.append({"publishedfileid": i, "result": 9})
        b = json.dumps({"response": {"result": 1, "resultcount": len(out), "publishedfiledetails": out}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


sandbox: Sandbox
tmp: str
steam: ThreadingHTTPServer
root: str  # the servers folder
srv: str  # a server with installed mods
mods: str  # its mods folder
ws: workshop.SteamWorkshop  # Steam calls in this process go to the fake Steam


def setUpModule():
    global sandbox, tmp, steam, root, srv, mods, ws
    sandbox = Sandbox()
    os.environ["PYTHONPATH"] = REPO  # the module command lines below run `python3 -m supply_crate.…`
    tmp = tempfile.mkdtemp()
    sport = free_port()
    steam = ThreadingHTTPServer(("127.0.0.1", sport), FakeSteam)
    threading.Thread(target=steam.serve_forever, daemon=True).start()
    os.environ["ARK_STEAM_API"] = f"http://127.0.0.1:{sport}"
    os.environ["ARK_MANAGER_CONFIG"] = os.path.join(tmp, "cfg")
    ws = workshop.SteamWorkshop(os.environ["ARK_STEAM_API"])  # the fake Steam, for the calls in this process
    root = os.path.join(tmp, "Servers")
    os.makedirs(root)
    srv = os.path.join(root, "Srv")
    os.makedirs(os.path.join(srv, "config"))
    Path(os.path.join(srv, "compose.yaml")).write_text(
        "name: srv\nservices:\n  ark:\n    container_name: ark-srv\n    environment:\n      SERVER_MAP: TheIsland\n"
    )
    Path(os.path.join(srv, "server.env")).write_text(
        "SESSION_NAME=Srv\nADMIN_PASSWORD=x\nGAME_MOD_IDS=731604991,1404697612,1999447172,8888888888,2222222222\n"
    )
    mods = os.path.join(srv, workshop.MODS_DIR)
    os.makedirs(mods)
    inst("731604991", MODS["731604991"][2])  # same as Workshop: up to date
    inst("1404697612", NOW - 86400)  # older than Workshop: update
    inst("609380111", MODS["609380111"][2])  # installed but not in the list
    inst("111111111")  # ARK's own placeholder: ignored
    os.makedirs(os.path.join(mods, "TheCenter"))  # map folders: ignored


def tearDownModule():
    steam.shutdown()
    steam.server_close()
    shutil.rmtree(tmp, ignore_errors=True)
    sandbox.restore()


def inst(mid, version=None):
    os.makedirs(os.path.join(mods, mid), exist_ok=True)
    Path(os.path.join(mods, f"{mid}.mod")).write_bytes(b"x")
    if version is not None:
        Path(os.path.join(mods, mid, "__modversion__.info")).write_text(f"{version}\n")


class WorkshopTest(CheckCase):
    """The Workshop details, the server's mods and the search, against the fake Steam and one server folder."""

    def setUp(self):
        """Steam is up, nothing is cached or saved yet, and Super Structures isn't installed."""
        STEAM_DOWN[0] = False
        shutil.rmtree(os.environ["ARK_MANAGER_CONFIG"], ignore_errors=True)
        shutil.rmtree(os.path.join(mods, NOT_INSTALLED), ignore_errors=True)
        Path(mods, f"{NOT_INSTALLED}.mod").unlink(missing_ok=True)

    def test_1_parse_ids(self):
        self.check(
            "parse: ids, links, spaces/commas, duplicates",
            workshop.parse_ids(
                "731604991, https://steamcommunity.com/sharedfiles/filedetails/?id=1404697612\n731604991"
            )
            == ["731604991", "1404697612"],
        )
        try:
            workshop.parse_ids("12ab")
            self.check("parse: junk refused", False)
        except ValueError as e:
            self.check("parse: junk refused", "isn't a Steam Workshop mod ID" in str(e))

    def test_2_details_and_cache(self):
        d, err = ws.details(["731604991", "9999999"])
        self.check(
            "details from Steam",
            err is None
            and d["731604991"]["title"] == "Structures Plus (S+)"
            and d["731604991"]["size"] == 123456789
            and d["731604991"]["app"] == 346110
            and d["9999999"]["found"] is False,
            d,
        )
        self.check(
            "one request to the right Steam API path",
            CALLS and CALLS[-1][0] == "/ISteamRemoteStorage/GetPublishedFileDetails/v1/",
        )
        n = len(CALLS)
        d, err = ws.details(["731604991"])
        self.check(
            "second ask comes from the cache (no request)",
            len(CALLS) == n and d["731604991"]["title"] == "Structures Plus (S+)",
        )
        d, err = ws.details(["731604991"], refresh=True)
        self.check("refresh asks Steam again", len(CALLS) == n + 1)
        STEAM_DOWN[0] = True
        d, err = ws.details(["731604991", "1404697612"], refresh=True)
        self.check(
            "Steam down: cached details still shown, with a note",
            "731604991" in d
            and d["731604991"].get("title") == "Structures Plus (S+)"
            and err
            and "Couldn't reach the Steam Workshop" in err,
            (d, err),
        )
        STEAM_DOWN[0] = False
        ids = [str(4000000000 + i) for i in range(150)]
        CALLS.clear()
        ws.details(ids)
        self.check(
            "more than 100 mods are asked in batches of 100",
            [len(c[1]) for c in CALLS] == [100, 50],
            [len(c[1]) for c in CALLS],
        )

    def test_3_server_mods(self):
        r = ws.server_mods(srv)
        st = {m["id"]: m["status"] for m in r["mods"]}
        self.check(
            "statuses",
            st
            == {
                "731604991": "ok",
                "1404697612": "update",
                "1999447172": "not-installed",
                "8888888888": "missing",
                "2222222222": "wrong-game",
            },
            st,
        )
        self.check(
            "load order kept",
            [m["id"] for m in r["mods"]] == ["731604991", "1404697612", "1999447172", "8888888888", "2222222222"]
            and [m["position"] for m in r["mods"]] == [1, 2, 3, 4, 5],
        )
        self.check("counts: 1 update, 2 problems", r["updates"] == 1 and r["problems"] == 2, r)
        self.check(
            "installed but not in the list",
            [m["id"] for m in r["extra"]] == ["609380111"] and r["extra"][0]["title"] == "StarGates",
            r["extra"],
        )
        self.check(
            "details on each mod",
            r["mods"][0]["title"] == "Structures Plus (S+)"
            and str(r["mods"][0]["preview"]).endswith("731604991.jpg")
            and r["mods"][0]["url"].endswith("?id=731604991")
            and r["mods"][0]["installedVersion"] == MODS["731604991"][2],
        )

    def test_4_server_mods_more(self):
        inst(NOT_INSTALLED)  # installed without __modversion__.info: falls back to the .mod file time
        os.utime(os.path.join(mods, "1999447172.mod"), (NOW, NOW))
        self.check(
            "no version file: .mod time is used (newer than Workshop -> up to date)",
            {m["id"]: m["status"] for m in ws.server_mods(srv)["mods"]}["1999447172"] == "ok",
        )
        r = ws.server_mods(srv, ids=["609380111"])
        self.check(
            "unsaved list from the page is used",
            [m["id"] for m in r["mods"]] == ["609380111"] and "731604991" in [m["id"] for m in r["extra"]],
        )
        r = ws.server_mods(srv, ids=[])
        self.check("empty list from the page", r["mods"] == [] and len(r["extra"]) == 4)
        p = subprocess.run(
            [sys.executable, "-m", "supply_crate.workshop", "show", srv],
            check=False,
            capture_output=True,
            text=True,
            env=os.environ,
        )
        self.check(
            "CLI show",
            p.returncode == 0 and "Structures Plus" in p.stdout and "Update available" in p.stdout,
            p.stdout + p.stderr,
        )

    def test_5_search(self):
        try:
            ws.search("dino")
            self.check("search without a key refused", False)
        except workshop.SearchError as e:
            self.check("search without a key refused", e.code == "nokey")
        try:
            ws.check_key("F" * 32)
            self.check("wrong key refused by Steam", False)
        except workshop.SearchError as e:
            self.check(
                "wrong key refused by Steam (message has no key in it)", e.code == "badkey" and "F" * 32 not in str(e)
            )
        ws.check_key(KEY)
        self.check(
            "key check uses a tiny query",
            SEARCHES[-1][1].get("totalonly") == "true" and SEARCHES[-1][1].get("numperpage") == "1",
        )
        r = ws.search("dino storage", "relevance", key=KEY)
        q = SEARCHES[-1][1]
        self.check(
            "search asks for ARK mods (appid 346110), text, best match",
            q["appid"] == "346110"
            and q["creator_appid"] == "346110"
            and q["search_text"] == "dino storage"
            and q["query_type"] == "12"
            and q["return_short_description"] == "true",
            q,
        )
        self.check(
            "search results",
            r["total"] == 15
            and len(r["items"]) == 15
            and r["items"][0]["title"].startswith("Dino Storage")
            and r["items"][0]["score"] == 87
            and r["items"][0]["subscriptions"] > 0
            and r["items"][0]["tags"] == ["Mod"],
            r["items"][:1],
        )
        self.check(
            "BBCode removed from descriptions",
            r["items"][0]["description"] == "Store your dinos safely.",
            r["items"][0]["description"],
        )
        self.check("last page has no 'more'", r["next"] is None)
        r = ws.search("", "relevance", key=KEY)
        self.check(
            "no words + best match -> most subscribed",
            r["sort"] == "popular" and SEARCHES[-1][1]["query_type"] == "9" and "search_text" not in SEARCHES[-1][1],
        )
        r1 = ws.search("", "popular", key=KEY)
        r2 = ws.search("", "popular", cursor=r1["next"], key=KEY)
        self.check(
            "paging with Steam's cursor",
            r1["next"] == "c20"
            and len(r1["items"]) == 20
            and len(r2["items"]) == 10
            and r2["next"] is None
            and not {m["id"] for m in r1["items"]} & {m["id"] for m in r2["items"]},
        )
        ws.search("x", "trending", key=KEY)
        self.check("trending asks for 7 days", SEARCHES[-1][1]["query_type"] == "3" and SEARCHES[-1][1]["days"] == "7")
        ws.search("x", "nonsense", key=KEY)
        self.check("unknown sort -> best match", SEARCHES[-1][1]["query_type"] == "12")
        STEAM_DOWN[0] = True
        try:
            ws.search("x", key=KEY)
            self.check("Steam down -> clear message", False)
        except workshop.SearchError as e:
            self.check("Steam down -> clear message", e.code in ("offline", "steam"), str(e))
        STEAM_DOWN[0] = False

    def test_6_manager_api(self):
        bin_ = os.path.join(tmp, "bin")
        os.makedirs(bin_)
        Path(os.path.join(bin_, "docker")).write_text("#!/bin/bash\nexit 0\n")
        os.chmod(os.path.join(bin_, "docker"), 0o755)
        env = dict(os.environ, PATH=bin_ + ":" + os.environ["PATH"])
        mport = free_port()
        proc = subprocess.Popen(
            [sys.executable, os.path.join(REPO, "ark-manager.py"), "--root", root, "--port", str(mport)],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        base = f"http://127.0.0.1:{mport}"
        for _ in range(60):
            try:
                urllib.request.urlopen(base + "/api/servers", timeout=1)
                break
            except OSError:  # not listening yet
                time.sleep(0.1)

        def get(path):
            try:
                with urllib.request.urlopen(base + path, timeout=20) as r_:
                    return r_.status, json.loads(r_.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read() or b"{}")

        try:
            st_, j = get("/api/servers/Srv/mods")
            self.check(
                "API mods: from server.env",
                st_ == 200 and [m["id"] for m in j["mods"]][:2] == ["731604991", "1404697612"] and j["updates"] == 1,
                j,
            )
            st_, j = get("/api/servers/Srv/mods?ids=")
            self.check("API mods: empty unsaved list", st_ == 200 and j["mods"] == [], j)
            st_, j = get("/api/servers/Srv/mods?ids=609380111,731604991")
            self.check(
                "API mods: unsaved list", st_ == 200 and [m["id"] for m in j["mods"]] == ["609380111", "731604991"]
            )
            st_, j = get("/api/servers/Srv/mods?ids=abc")
            self.check("API mods: junk refused", st_ == 400)
            st_, j = get(
                "/api/workshop?ids=731604991,https%3A%2F%2Fsteamcommunity.com%2Fsharedfiles%2Ffiledetails%2F%3Fid%3D2222222222"
            )
            self.check(
                "API workshop lookup (for Add and the wizard)",
                st_ == 200
                and j["items"]["731604991"]["title"] == "Structures Plus (S+)"
                and j["items"]["2222222222"]["app"] == 4000,
                j,
            )
            st_, j = get("/api/servers/Nope/mods")
            self.check("API mods: unknown server", st_ == 404)

            def put(path, body, origin=None):
                rq = urllib.request.Request(
                    base + path,
                    method="PUT",
                    data=json.dumps(body).encode(),
                    headers=dict({"Content-Type": "application/json"}, **({"Origin": origin} if origin else {})),
                )
                try:
                    with urllib.request.urlopen(rq, timeout=20) as r_:
                        return r_.status, json.loads(r_.read())
                except urllib.error.HTTPError as e:
                    return e.code, json.loads(e.read() or b"{}")

            st_, j = get("/api/steamkey")
            self.check("API key: none yet", st_ == 200 and j["hasKey"] is False)
            st_, j = get("/api/workshop/search?q=dino")
            self.check("API search without a key -> 400 nokey", st_ == 400 and j["code"] == "nokey", j)
            st_, j = put("/api/steamkey", {"key": "not-a-key"})
            self.check("API key: wrong format refused", st_ == 400 and "32 letters" in j["error"], j)
            st_, j = put("/api/steamkey", {"key": "F" * 32})
            self.check(
                "API key: Steam refuses it -> not saved",
                st_ == 400 and j.get("code") == "badkey" and not os.path.exists(workshop.key_path()),
                j,
            )
            STEAM_DOWN[0] = True
            st_, j = put("/api/steamkey", {"key": KEY})
            self.check(
                "API key: Steam unreachable -> not saved, clear message",
                st_ == 502 and "not saved" in j["error"] and not os.path.exists(workshop.key_path()),
                j,
            )
            STEAM_DOWN[0] = False
            st_, j = put("/api/steamkey", {"key": KEY}, origin="http://evil.example")
            self.check("API key: cross-origin save blocked", st_ == 403)
            st_, j = put("/api/steamkey", {"key": " " + KEY + " "})
            self.check("API key: saved", st_ == 200 and j["hasKey"] and j["keyEnd"] == "CDEF", j)
            self.check(
                "key file private (0600) and the key is never sent back",
                (os.stat(workshop.key_path()).st_mode & 0o777) == 0o600
                and KEY not in json.dumps(get("/api/steamkey")[1]),
            )
            st_, j = get("/api/workshop/search?q=structures&sort=popular")
            self.check(
                "API search",
                st_ == 200
                and j["total"] == 15
                and j["sort"] == "popular"
                and j["items"][0]["title"].startswith("Structures"),
                j,
            )
            st_, j2 = get("/api/workshop/search?q=&sort=popular&cursor=c20")
            self.check("API search: next page", st_ == 200 and len(j2["items"]) == 10, j2)
            st_, j = put("/api/steamkey", {"clear": True})
            self.check("API key: removed", st_ == 200 and not j["hasKey"] and not os.path.exists(workshop.key_path()))
        finally:
            proc.terminate()
            proc.wait()
