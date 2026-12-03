#!/usr/bin/env python3
"""Tests for workshop.py (Steam Workshop mod details) and the manager's /api/servers/<id>/mods and /api/workshop.

    python3 tests/test_workshop.py

Uses a FAKE Steam Workshop API on this PC; nothing talks to the real Steam.
"""
import json, os, shutil, socket, subprocess, sys, tempfile, threading, time, urllib.error, urllib.parse, urllib.request
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
fails = 0
def check(name, ok, extra=""):
    global fails; print(("PASS " if ok else "FAIL ") + name + (f"  [{extra}]" if extra and not ok else "")); fails += 0 if ok else 1
def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p

tmp = tempfile.mkdtemp()
NOW = int(time.time())
MODS = {   # id: (title, app, updated)
    "731604991": ("Structures Plus (S+)", 346110, NOW - 86400 * 30),
    "1404697612": ("Awesome Spyglass!", 346110, NOW - 3600),          # updated after the installed copy
    "609380111": ("StarGates", 346110, NOW - 86400 * 400),
    "1999447172": ("Super Structures", 346110, NOW - 86400 * 2),       # installed? no
    "2222222222": ("A Garry's Mod addon", 4000, NOW - 86400),           # another game
}
CALLS = []
STEAM_DOWN = [False]
class FakeSteam(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        if STEAM_DOWN[0]:
            self.send_response(503); self.end_headers(); return
        n = int(self.headers.get("Content-Length") or 0)
        form = urllib.parse.parse_qs(self.rfile.read(n).decode())
        ids = [form[f"publishedfileids[{i}]"][0] for i in range(int(form["itemcount"][0]))]
        CALLS.append((self.path, ids))
        out = []
        for i in ids:
            if i in MODS:
                t, app, up = MODS[i]
                out.append({"publishedfileid": i, "result": 1, "title": t, "preview_url": f"https://images.example/{i}.jpg",
                            "file_size": str(123456789), "time_updated": up, "time_created": up - 1000, "consumer_app_id": app,
                            "creator_app_id": app, "banned": 0, "lifetime_subscriptions": 4242})
            else:
                out.append({"publishedfileid": i, "result": 9})
        b = json.dumps({"response": {"result": 1, "resultcount": len(out), "publishedfiledetails": out}}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
sport = free_port()
threading.Thread(target=ThreadingHTTPServer(("127.0.0.1", sport), FakeSteam).serve_forever, daemon=True).start()
os.environ["ARK_STEAM_API"] = f"http://127.0.0.1:{sport}"
os.environ["ARK_MANAGER_CONFIG"] = os.path.join(tmp, "cfg")
sys.path.insert(0, REPO)
import workshop as W

# ---------------------------------------------------------------- parsing
check("parse: ids, links, spaces/commas, duplicates", W.parse_ids("731604991, https://steamcommunity.com/sharedfiles/filedetails/?id=1404697612\n731604991")
      == ["731604991", "1404697612"])
try:
    W.parse_ids("12ab"); check("parse: junk refused", False)
except ValueError as e:
    check("parse: junk refused", "isn't a Steam Workshop mod ID" in str(e))

# ---------------------------------------------------------------- details + cache
d, err = W.details(["731604991", "9999999"])
check("details from Steam", err is None and d["731604991"]["title"] == "Structures Plus (S+)" and d["731604991"]["size"] == 123456789
      and d["731604991"]["app"] == 346110 and d["9999999"]["found"] is False, d)
check("one request to the right Steam API path", CALLS and CALLS[-1][0] == "/ISteamRemoteStorage/GetPublishedFileDetails/v1/")
n = len(CALLS)
d, err = W.details(["731604991"])
check("second ask comes from the cache (no request)", len(CALLS) == n and d["731604991"]["title"] == "Structures Plus (S+)")
d, err = W.details(["731604991"], refresh=True)
check("refresh asks Steam again", len(CALLS) == n + 1)
STEAM_DOWN[0] = True
d, err = W.details(["731604991", "1404697612"], refresh=True)
check("Steam down: cached details still shown, with a note", d.get("731604991", {}).get("title") == "Structures Plus (S+)" and err and "Couldn't reach the Steam Workshop" in err, (d, err))
STEAM_DOWN[0] = False
ids = [str(4000000000 + i) for i in range(150)]
CALLS.clear(); W.details(ids)
check("more than 100 mods are asked in batches of 100", [len(c[1]) for c in CALLS] == [100, 50], [len(c[1]) for c in CALLS])

# ---------------------------------------------------------------- a server with installed mods
root = os.path.join(tmp, "Servers"); os.makedirs(root)
srv = os.path.join(root, "Srv"); os.makedirs(os.path.join(srv, "config"))
open(os.path.join(srv, "compose.yaml"), "w").write("name: srv\nservices:\n  ark:\n    container_name: ark-srv\n    environment:\n      SERVER_MAP: TheIsland\n")
open(os.path.join(srv, "server.env"), "w").write("SESSION_NAME=Srv\nADMIN_PASSWORD=x\nGAME_MOD_IDS=731604991,1404697612,1999447172,8888888888,2222222222\n")
mods = os.path.join(srv, W.MODS_DIR); os.makedirs(mods)
def inst(mid, version=None):
    os.makedirs(os.path.join(mods, mid), exist_ok=True)
    open(os.path.join(mods, f"{mid}.mod"), "wb").write(b"x")
    if version is not None:
        open(os.path.join(mods, mid, "__modversion__.info"), "w").write(f"{version}\n")
inst("731604991", MODS["731604991"][2])          # same as Workshop: up to date
inst("1404697612", NOW - 86400)                   # older than Workshop: update
inst("609380111", MODS["609380111"][2])           # installed but not in the list
inst("111111111")                                 # ARK's own placeholder: ignored
os.makedirs(os.path.join(mods, "TheCenter"))      # map folders: ignored
r = W.server_mods(srv)
st = {m["id"]: m["status"] for m in r["mods"]}
check("statuses", st == {"731604991": "ok", "1404697612": "update", "1999447172": "not-installed", "8888888888": "missing", "2222222222": "wrong-game"}, st)
check("load order kept", [m["id"] for m in r["mods"]] == ["731604991", "1404697612", "1999447172", "8888888888", "2222222222"]
      and [m["position"] for m in r["mods"]] == [1, 2, 3, 4, 5])
check("counts: 1 update, 2 problems", r["updates"] == 1 and r["problems"] == 2, r)
check("installed but not in the list", [m["id"] for m in r["extra"]] == ["609380111"] and r["extra"][0]["title"] == "StarGates", r["extra"])
check("details on each mod", r["mods"][0]["title"] == "Structures Plus (S+)" and r["mods"][0]["preview"].endswith("731604991.jpg")
      and r["mods"][0]["url"].endswith("?id=731604991") and r["mods"][0]["installedVersion"] == MODS["731604991"][2])
inst("1999447172")                                 # installed without __modversion__.info: falls back to the .mod file time
os.utime(os.path.join(mods, "1999447172.mod"), (NOW, NOW))
check("no version file: .mod time is used (newer than Workshop -> up to date)",
      {m["id"]: m["status"] for m in W.server_mods(srv)["mods"]}["1999447172"] == "ok")
r = W.server_mods(srv, ids=["609380111"])
check("unsaved list from the page is used", [m["id"] for m in r["mods"]] == ["609380111"] and "731604991" in [m["id"] for m in r["extra"]])
r = W.server_mods(srv, ids=[])
check("empty list from the page", r["mods"] == [] and len(r["extra"]) == 4)
p = subprocess.run([sys.executable, os.path.join(REPO, "workshop.py"), "show", srv], capture_output=True, text=True, env=os.environ)
check("CLI show", p.returncode == 0 and "Structures Plus" in p.stdout and "Update available" in p.stdout, p.stdout + p.stderr)

# ---------------------------------------------------------------- manager API
bin_ = os.path.join(tmp, "bin"); os.makedirs(bin_)
open(os.path.join(bin_, "docker"), "w").write("#!/bin/bash\nexit 0\n"); os.chmod(os.path.join(bin_, "docker"), 0o755)
env = dict(os.environ, PATH=bin_ + ":" + os.environ["PATH"])
mport = free_port()
proc = subprocess.Popen([sys.executable, os.path.join(REPO, "ark-manager.py"), "--root", root, "--port", str(mport)], env=env,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
base = f"http://127.0.0.1:{mport}"
for _ in range(60):
    try: urllib.request.urlopen(base + "/api/servers", timeout=1); break
    except Exception: time.sleep(0.1)
def get(path):
    try:
        with urllib.request.urlopen(base + path, timeout=20) as r_:
            return r_.status, json.loads(r_.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")
try:
    st_, j = get("/api/servers/Srv/mods")
    check("API mods: from server.env", st_ == 200 and [m["id"] for m in j["mods"]][:2] == ["731604991", "1404697612"] and j["updates"] == 1, j)
    st_, j = get("/api/servers/Srv/mods?ids=")
    check("API mods: empty unsaved list", st_ == 200 and j["mods"] == [], j)
    st_, j = get("/api/servers/Srv/mods?ids=609380111,731604991")
    check("API mods: unsaved list", st_ == 200 and [m["id"] for m in j["mods"]] == ["609380111", "731604991"])
    st_, j = get("/api/servers/Srv/mods?ids=abc")
    check("API mods: junk refused", st_ == 400)
    st_, j = get("/api/workshop?ids=731604991,https%3A%2F%2Fsteamcommunity.com%2Fsharedfiles%2Ffiledetails%2F%3Fid%3D2222222222")
    check("API workshop lookup (for Add and the wizard)", st_ == 200 and j["items"]["731604991"]["title"] == "Structures Plus (S+)"
          and j["items"]["2222222222"]["app"] == 4000, j)
    st_, j = get("/api/servers/Nope/mods")
    check("API mods: unknown server", st_ == 404)
finally:
    proc.terminate(); proc.wait()

shutil.rmtree(tmp, ignore_errors=True)
print(f"\n{'ALL PASSED' if not fails else str(fails) + ' FAILED'}")
sys.exit(1 if fails else 0)
