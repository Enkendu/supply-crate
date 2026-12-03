#!/usr/bin/env python3
"""Steam Workshop details for a server's mods. Python 3 standard library only.

Asks Steam's public GetPublishedFileDetails (no API key needed) for each mod's name, picture, size and last
update, and compares that with the copy installed in the server (arkmanager writes the Workshop update time
it installed into Content/Mods/<id>/__modversion__.info). Results are cached in
~/.config/ark-server-manager/workshop-cache.json so the page still works when Steam can't be reached.

    python3 workshop.py show <server-folder>        # the server's mods and their status
    python3 workshop.py info <id-or-link> ...       # Workshop details for mod IDs or links
"""
import json, os, re, sys, threading, time, urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import launchline  # noqa: E402

API = os.environ.get("ARK_STEAM_API", "https://api.steampowered.com")      # tests point this at a fake
ARK_APP = 346110          # ARK: Survival Evolved (Workshop items list it as consumer_app_id)
MAX_AGE = 3600            # refresh cached details after an hour
MODS_DIR = os.path.join("data", "server", "ShooterGame", "Content", "Mods")
_lock = threading.Lock()


def config_dir():
    return os.environ.get("ARK_MANAGER_CONFIG") or os.path.join(os.path.expanduser("~"), ".config", "ark-server-manager")


def cache_path():
    return os.path.join(config_dir(), "workshop-cache.json")


def parse_ids(value):
    """'1,2 3', Workshop links (…?id=123), or a list -> ['1','2','3'] in order, no duplicates. Raises ValueError."""
    items = value if isinstance(value, list) else re.split(r"[\s,;]+", str(value or ""))
    out = []
    for it in items:
        it = str(it).strip()
        if not it:
            continue
        m = re.search(r"[?&]id=(\d+)", it)
        v = m.group(1) if m else it
        if not re.fullmatch(r"\d{4,12}", v):
            raise ValueError(f"“{it}” isn't a Steam Workshop mod ID (a number) or a Workshop link.")
        if v not in out:
            out.append(v)
    return out


def workshop_url(mod_id):
    return f"https://steamcommunity.com/sharedfiles/filedetails/?id={mod_id}"


# ---------------------------------------------------------------- cache
def _load_cache():
    try:
        with open(cache_path(), encoding="utf-8") as f:
            c = json.load(f)
            return c if isinstance(c, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_cache(c):
    try:
        os.makedirs(config_dir(), mode=0o700, exist_ok=True)
        tmp = cache_path() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(c, f)
        os.replace(tmp, cache_path())
    except OSError:
        pass


# ---------------------------------------------------------------- Steam
def _fetch(ids):
    """{id: details} from Steam for up to 100 ids per request. Raises OSError-ish errors on network trouble."""
    out = {}
    for i in range(0, len(ids), 100):
        chunk = ids[i:i + 100]
        form = {"itemcount": str(len(chunk))}
        for n, mid in enumerate(chunk):
            form[f"publishedfileids[{n}]"] = mid
        req = urllib.request.Request(API + "/ISteamRemoteStorage/GetPublishedFileDetails/v1/",
                                     data=urllib.parse.urlencode(form).encode(), method="POST",
                                     headers={"User-Agent": "ark-server-manager"})
        with urllib.request.urlopen(req, timeout=15) as r:
            j = json.loads(r.read())
        for d in (j.get("response") or {}).get("publishedfiledetails") or []:
            mid = str(d.get("publishedfileid") or "")
            if not mid:
                continue
            ok = d.get("result") == 1
            out[mid] = {
                "found": ok,
                "title": d.get("title") if ok else None,
                "preview": d.get("preview_url") if ok else None,
                "size": int(d.get("file_size") or 0) if ok else None,
                "updated": int(d.get("time_updated") or 0) if ok else None,
                "created": int(d.get("time_created") or 0) if ok else None,
                "app": int(d.get("consumer_app_id") or 0) if ok else None,
                "banned": bool(d.get("banned")) if ok else False,
                "subscriptions": int(d.get("lifetime_subscriptions") or d.get("subscriptions") or 0) if ok else None,
                "fetched": time.time(),
            }
    return out


def details(ids, refresh=False, max_age=MAX_AGE):
    """({id: details}, error or None). Uses the cache; asks Steam for missing or old entries (all of them if refresh)."""
    ids = [str(i) for i in ids]
    with _lock:
        cache = _load_cache()
        now = time.time()
        need = [i for i in ids if refresh or i not in cache or now - cache[i].get("fetched", 0) > max_age]
        error = None
        if need:
            try:
                got = _fetch(need)
                cache.update(got)
                for i in need:          # Steam didn't mention it at all: treat as not found
                    if i not in got:
                        cache[i] = {"found": False, "fetched": now}
                _save_cache(cache)
            except (urllib.error.URLError, OSError, ValueError) as e:
                error = f"Couldn't reach the Steam Workshop ({getattr(e, 'reason', e)}). Showing what was saved earlier."
        return {i: cache[i] for i in ids if i in cache}, error


# ---------------------------------------------------------------- the server's installed copies
def installed(folder):
    """{id: {"version": workshop update time it was installed from (or None), "time": file time}} for Content/Mods."""
    mods = os.path.join(folder, MODS_DIR)
    out = {}
    try:
        names = os.listdir(mods)
    except OSError:
        return out
    for n in names:
        m = re.fullmatch(r"(\d+)\.mod", n)
        if not m or m.group(1) == "111111111":
            continue
        mid = m.group(1)
        ver = None
        try:
            ver = int(open(os.path.join(mods, mid, "__modversion__.info")).read().strip())
        except (OSError, ValueError):
            pass
        try:
            t = os.stat(os.path.join(mods, n)).st_mtime
        except OSError:
            t = None
        out[mid] = {"version": ver, "time": t}
    return out


def status(d, inst):
    """(key, words) for one mod: what the page shows."""
    if d is None:
        return ("unknown", "Workshop details not loaded yet")
    if not d.get("found"):
        return ("missing", "Not on the Workshop: removed, private or a wrong ID. The server can't download it.")
    if d.get("app") and d["app"] != ARK_APP:
        return ("wrong-game", "This is not an ARK: Survival Evolved mod")
    if not inst:
        return ("not-installed", "Not downloaded yet: it downloads on the next start")
    have = inst.get("version") or inst.get("time")
    if d.get("updated") and have and d["updated"] > have + 60:
        return ("update", "Update available: restart the server to install it")
    return ("ok", "Up to date")


def server_mods(folder, ids=None, refresh=False):
    """Everything the Mods page needs for one server. ids: the (maybe unsaved) list from the page; default server.env."""
    if ids is None:
        ids = parse_ids(launchline.read_env_file(os.path.join(folder, "server.env")).get("GAME_MOD_IDS", ""))
    inst = installed(folder)
    extra = [i for i in sorted(inst, key=lambda x: int(x)) if i not in ids]
    det, error = details(ids + extra, refresh=refresh)
    def item(i, pos):
        d = det.get(i)
        key, words = status(d, inst.get(i))
        return {"id": i, "position": pos, "url": workshop_url(i), "title": (d or {}).get("title"),
                "preview": (d or {}).get("preview"), "size": (d or {}).get("size"), "updated": (d or {}).get("updated"),
                "installed": i in inst, "installedVersion": (inst.get(i) or {}).get("version"),
                "status": key, "statusText": words}
    mods = [item(i, n + 1) for n, i in enumerate(ids)]
    others = [item(i, None) for i in extra]
    for o in others:      # for mods not in the list "downloads on next start" makes no sense
        if o["status"] == "update":
            o["statusText"] = "Not in the list, so it isn't loaded or updated"
    return {"mods": mods, "extra": others, "error": error,
            "updates": sum(m["status"] == "update" for m in mods),
            "problems": sum(m["status"] in ("missing", "wrong-game") for m in mods)}


# ---------------------------------------------------------------- CLI
def _fmt_time(t):
    return time.strftime("%Y-%m-%d", time.localtime(t)) if t else "?"


def main(argv):
    if len(argv) >= 3 and argv[1] == "show":
        r = server_mods(argv[2])
        if r["error"]:
            print("NOTE:", r["error"])
        for m in r["mods"]:
            print(f"{m['position']:2d}. {m['id']:>11}  {(m['title'] or '?')[:40]:<40} updated {_fmt_time(m['updated'])}  {m['statusText']}")
        if r["extra"]:
            print("Installed but not in the list:")
            for m in r["extra"]:
                print(f"    {m['id']:>11}  {(m['title'] or '?')[:40]}")
        return 0
    if len(argv) >= 3 and argv[1] == "info":
        try:
            ids = parse_ids(argv[2:])
        except ValueError as e:
            print(e)
            return 2
        det, err = details(ids, refresh=True)
        if err:
            print("NOTE:", err)
        for i in ids:
            d = det.get(i) or {}
            print(f"{i:>11}  {d.get('title') or 'not found'}  updated {_fmt_time(d.get('updated'))}  {workshop_url(i)}")
        return 0
    print(__doc__.split("\n\n")[-1])
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
