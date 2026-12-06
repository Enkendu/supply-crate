"""Steam Workshop details for a server's mods. Python 3 standard library only.

Asks Steam's public GetPublishedFileDetails (no API key needed) for each mod's name, picture, size and last
update, and compares that with the copy installed in the server (arkmanager writes the Workshop update time
it installed into Content/Mods/<id>/__modversion__.info). Results are cached in
~/.config/ark-server-manager/workshop-cache.json so the page still works when Steam can't be reached.

    python3 -m supply_crate.workshop show <server-folder>        # the server's mods and their status
    python3 -m supply_crate.workshop info <id-or-link> ...       # Workshop details for mod IDs or links
    python3 -m supply_crate.workshop search <words> [--sort popular|relevance|trending|updated|newest]

Searching the Workshop needs a Steam Web API key (free, from https://steamcommunity.com/dev/apikey). It is kept
in ~/.config/ark-server-manager/steam.json (readable only by you) and never shown again or stored in the project.
"""

import contextlib
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterable
from http import HTTPStatus
from pathlib import Path
from typing import Any, TypedDict

from . import StrPath, launchline
from .interfaces import ModRow, ServerMods

API = os.environ.get("ARK_STEAM_API", "https://api.steampowered.com")  # the manager in the tests uses a fake
ARK_APP = 346110  # ARK: Survival Evolved (Workshop items list it as consumer_app_id)
MAX_AGE = 3600  # refresh cached details after an hour
MODS_DIR = Path("data", "server", "ShooterGame", "Content", "Mods")
_lock = threading.Lock()


def config_dir() -> Path:
    """The manager's settings folder (ARK_MANAGER_CONFIG, or ~/.config/ark-server-manager)."""
    return Path(os.environ.get("ARK_MANAGER_CONFIG") or Path.home() / ".config" / "ark-server-manager")


class _DetailsBase(TypedDict):
    found: bool
    fetched: float


class ModDetails(_DetailsBase, total=False):
    """A mod's Workshop details as cached (only FOUND and FETCHED when Steam doesn't know it)."""

    title: str | None
    preview: str | None
    size: int | None
    updated: int | None
    created: int | None
    app: int | None
    banned: bool
    subscriptions: int | None


class InstalledMod(TypedDict):
    """A mod the server has downloaded: the Workshop update time it came from (None if unknown) and its file time."""

    version: int | None
    time: float | None


class SearchItem(TypedDict):
    """One Workshop search result."""

    id: str
    title: str
    preview: str | None
    size: int | None
    updated: int | None
    created: int | None
    subscriptions: int
    current: int
    score: int | None
    votes: int
    tags: list[str | None]
    description: str
    url: str


class SearchResult(TypedDict):
    """A page of Workshop search results; NEXT: the cursor of the next page (None at the end)."""

    items: list[SearchItem]
    total: int
    next: str | None
    sort: str


def cache_path() -> Path:
    """Path of the Workshop details cache."""
    return config_dir() / "workshop-cache.json"


def parse_ids(value: str | list[Any] | None) -> list[str]:
    """'1,2 3', Workshop links (…?id=123), or a list -> ['1','2','3'] in order, no duplicates. Raises ValueError."""
    items = value if isinstance(value, list) else re.split(r"[\s,;]+", str(value or ""))
    out = []
    for item in items:
        it = str(item).strip()
        if not it:
            continue
        m = re.search(r"[?&]id=(\d+)", it)
        v = m.group(1) if m else it
        if not re.fullmatch(r"\d{4,12}", v):
            raise ValueError(f"“{it}” isn't a Steam Workshop mod ID (a number) or a Workshop link.")
        if v not in out:
            out.append(v)
    return out


def workshop_url(mod_id: str) -> str:
    """The mod's Steam Workshop page."""
    return f"https://steamcommunity.com/sharedfiles/filedetails/?id={mod_id}"


# ---------------------------------------------------------------- cache
def _load_cache() -> dict[str, ModDetails]:
    """The details cache as a dict ({} if missing or unreadable)."""
    try:
        with cache_path().open(encoding="utf-8") as f:
            c = json.load(f)
            return c if isinstance(c, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_cache(c: dict[str, ModDetails]) -> None:
    """Write the details cache (atomically; errors are ignored, it is only a cache)."""
    try:
        config_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = cache_path().with_name(cache_path().name + ".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(c, f)
        tmp.replace(cache_path())
    except OSError:
        pass


# ---------------------------------------------------------------- Steam
def _fetch(ids: list[str], api: str = API) -> dict[str, ModDetails]:
    """{id: details} from Steam (at api) for up to 100 ids per request. Raises OSError-ish errors on network trouble."""
    out: dict[str, ModDetails] = {}
    for i in range(0, len(ids), 100):
        chunk = ids[i : i + 100]
        form = {"itemcount": str(len(chunk))}
        for n, mid in enumerate(chunk):
            form[f"publishedfileids[{n}]"] = mid
        req = urllib.request.Request(  # noqa: S310  # Steam's fixed https URL
            api + "/ISteamRemoteStorage/GetPublishedFileDetails/v1/",
            data=urllib.parse.urlencode(form).encode(),
            method="POST",
            headers={"User-Agent": "ark-server-manager"},
        )
        with urllib.request.urlopen(req, timeout=15) as r:  # noqa: S310  # Steam's fixed https URL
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


def details(
    ids: Iterable[str], refresh: bool = False, max_age: float = MAX_AGE, api: str = API
) -> tuple[dict[str, ModDetails], str | None]:
    """Return ({id: details}, error or None).

    Uses the cache; asks Steam (at api) for missing or old entries (all of them if refresh).
    """
    ids = [str(i) for i in ids]
    with _lock:
        cache = _load_cache()
        now = time.time()
        need = [i for i in ids if refresh or i not in cache or now - cache[i].get("fetched", 0) > max_age]
        error = None
        if need:
            try:
                got = _fetch(need, api)
                cache.update(got)
                for i in need:  # Steam didn't mention it at all: treat as not found
                    if i not in got:
                        cache[i] = {"found": False, "fetched": now}
                _save_cache(cache)
            except (urllib.error.URLError, OSError, ValueError) as e:
                error = (
                    f"Couldn't reach the Steam Workshop ({getattr(e, 'reason', e)}). Showing what was saved earlier."
                )
        return {i: cache[i] for i in ids if i in cache}, error


# ---------------------------------------------------------------- the server's installed copies
def installed(folder: StrPath) -> dict[str, InstalledMod]:
    """{id: {"version": workshop update time it was installed from (or None), "time": file time}} for Content/Mods."""
    mods = Path(folder, MODS_DIR)
    out: dict[str, InstalledMod] = {}
    try:
        names = [p.name for p in mods.iterdir()]
    except OSError:
        return out
    for n in names:
        m = re.fullmatch(r"(\d+)\.mod", n)
        if not m or m.group(1) == "111111111":
            continue
        mid = m.group(1)
        ver = None
        with contextlib.suppress(OSError, ValueError):
            ver = int((mods / mid / "__modversion__.info").read_text().strip())
        try:
            t = (mods / n).stat().st_mtime
        except OSError:
            t = None
        out[mid] = {"version": ver, "time": t}
    return out


def status(d: ModDetails | None, inst: InstalledMod | None) -> tuple[str, str]:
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
    updated = d.get("updated")
    if updated and have and updated > have + 60:
        return ("update", "Update available: restart the server to install it")
    return ("ok", "Up to date")


def server_mods(folder: StrPath, ids: list[str] | None = None, refresh: bool = False, api: str = API) -> ServerMods:
    """Everything the Mods page needs for one server.

    ids: the (maybe unsaved) list from the page; default: the list in server.env. api: Steam's address.
    """
    if ids is None:
        ids = parse_ids(launchline.read_env_file(Path(folder, "server.env")).get("GAME_MOD_IDS", ""))
    inst = installed(folder)
    extra = [i for i in sorted(inst, key=int) if i not in ids]
    det, error = details(ids + extra, refresh=refresh, api=api)

    def item(i: str, pos: int | None) -> ModRow:
        """One row of the Mods page; POS is its 1-based place in the list (None for extras)."""
        d = det.get(i) or ModDetails(found=False, fetched=0)  # only read with .get below
        have = inst.get(i)
        key, words = status(det.get(i), have)
        return {
            "id": i,
            "position": pos,
            "url": workshop_url(i),
            "title": d.get("title"),
            "preview": d.get("preview"),
            "size": d.get("size"),
            "updated": d.get("updated"),
            "installed": i in inst,
            "installedVersion": have["version"] if have else None,
            "status": key,
            "statusText": words,
        }

    mods = [item(i, n + 1) for n, i in enumerate(ids)]
    others = [item(i, None) for i in extra]
    for o in others:  # for mods not in the list "downloads on next start" makes no sense
        if o["status"] == "update":
            o["statusText"] = "Not in the list, so it isn't loaded or updated"
    return {
        "mods": mods,
        "extra": others,
        "error": error,
        "updates": sum(m["status"] == "update" for m in mods),
        "problems": sum(m["status"] in ("missing", "wrong-game") for m in mods),
    }


# ---------------------------------------------------------------- search (needs the user's Steam Web API key)
SORTS = {  # name: (QueryFiles query_type, words for the page)
    "relevance": (12, "Best match"),
    "popular": (9, "Most subscribed"),
    "trending": (3, "Trending this week"),
    "updated": (21, "Recently updated"),
    "newest": (1, "Newest"),
}
TRENDING = SORTS["trending"][0]  # the query type that takes a number of days
KEY_RE = re.compile(r"[0-9A-Fa-f]{32}")


class SearchError(Exception):
    """A Workshop search failed. CODE: nokey, badkey, busy, steam or offline (for the page)."""

    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.code = code


def key_path() -> Path:
    """Path of the file that holds the Steam Web API key."""
    return config_dir() / "steam.json"


def load_key() -> str:
    """The saved Steam Web API key, or ""."""
    try:
        with key_path().open(encoding="utf-8") as f:
            return str(json.load(f).get("apiKey") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def save_key(key: str) -> None:
    """Save the Steam Web API key in a file only the user can read (0600)."""
    config_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = key_path().with_name(key_path().name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"apiKey": key}, f)
    tmp.chmod(0o600)
    tmp.replace(key_path())


def _query(key: str, params: dict[str, str], api: str = API) -> dict[str, Any]:
    """Call QueryFiles (Steam at api). Never puts the key in an error message."""
    q = dict(params, key=key, appid=str(ARK_APP), creator_appid=str(ARK_APP))
    url = api + "/IPublishedFileService/QueryFiles/v1/?" + urllib.parse.urlencode(q)
    req = urllib.request.Request(url, headers={"User-Agent": "ark-server-manager"})  # noqa: S310  # Steam's fixed https URL
    try:
        with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310  # Steam's fixed https URL
            return json.loads(r.read()).get("response") or {}
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise SearchError(
                "Steam refused the API key. Check it on steamcommunity.com/dev/apikey and paste it again.", "badkey"
            ) from e
        if e.code == HTTPStatus.TOO_MANY_REQUESTS:
            raise SearchError("Steam says too many searches. Wait a minute and try again.", "busy") from e
        raise SearchError(f"Steam answered with an error ({e.code}). Try again in a moment.", "steam") from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise SearchError(
            f"Couldn't reach the Steam Workshop ({getattr(e, 'reason', e.__class__.__name__)}).", "offline"
        ) from e


def check_key(key: str, api: str = API) -> None:
    """Raises SearchError if Steam (at api) doesn't accept the key."""
    _query(key, {"query_type": "9", "numperpage": "1", "totalonly": "true", "cursor": "*"}, api)


def _search_params(text: str, qt: int, cursor: str | None, per_page: int) -> dict[str, str]:
    """The Steam query's parameters: query type QT, page size, cursor, and what to return."""
    params = {
        "query_type": str(qt),
        "numperpage": str(max(1, min(50, per_page))),
        "cursor": cursor or "*",
        "return_vote_data": "true",
        "return_tags": "true",
        "return_previews": "true",
        "return_short_description": "true",
        "return_metadata": "true",
        "filetype": "0",
    }
    if text:
        params["search_text"] = text
    if qt == TRENDING:
        params["days"] = "7"
        params["include_recent_votes_only"] = "true"
    return params


def _search_item(d: dict[str, Any]) -> SearchItem:
    """One Workshop item of a search answer, as the Mods page shows it."""
    votes = d.get("vote_data") or {}
    return {
        "id": str(d["publishedfileid"]),
        "title": d.get("title") or f"Mod {d['publishedfileid']}",
        "preview": d.get("preview_url"),
        "size": int(d.get("file_size") or 0) or None,
        "updated": int(d.get("time_updated") or 0) or None,
        "created": int(d.get("time_created") or 0) or None,
        "subscriptions": int(d.get("lifetime_subscriptions") or d.get("subscriptions") or 0),
        "current": int(d.get("subscriptions") or 0),
        "score": round(float(votes.get("score") or 0) * 100) if votes else None,
        "votes": int(votes.get("votes_up") or 0) + int(votes.get("votes_down") or 0) if votes else 0,
        "tags": [t.get("display_name") or t.get("tag") for t in d.get("tags") or [] if isinstance(t, dict)][:6],
        "description": re.sub(r"\[/?[a-zA-Z0-9*]+(=[^\]]*)?\]", "", d.get("short_description") or "")[:400],
        "url": workshop_url(d["publishedfileid"]),
    }


def search(
    text: str | None,
    sort: str = "relevance",
    cursor: str | None = "*",
    key: str | None = None,
    per_page: int = 20,
    api: str = API,
) -> SearchResult:
    """{items, total, next, sort} for ARK: Survival Evolved Workshop items matching text (Steam at api)."""
    key = key or load_key()
    if not key:
        raise SearchError("Add your Steam Web API key first.", "nokey")
    text = " ".join(str(text or "").split())[:200]
    if sort not in SORTS:
        sort = "relevance"
    if sort == "relevance" and not text:
        sort = "popular"  # "best match" needs words to match
    r = _query(key, _search_params(text, SORTS[sort][0], cursor, per_page), api)
    items = [
        _search_item(d)
        for d in r.get("publishedfiledetails") or []
        if d.get("result", 1) == 1 and d.get("publishedfileid")
    ]
    nxt = r.get("next_cursor")
    if not items or nxt == cursor:
        nxt = None
    return {"items": items, "total": int(r.get("total") or 0), "next": nxt, "sort": sort}


# ---------------------------------------------------------------- CLI
def _fmt_time(t: float | None) -> str:
    """A Unix time as YYYY-MM-DD, or "?"."""
    return time.strftime("%Y-%m-%d", time.localtime(t)) if t else "?"


class SteamWorkshop:
    """The Steam Workshop at one address (see interfaces.Steam): its mod details, search and key check.

    Args:
        api: Steam's Web API address (API unless given).
    """

    def __init__(self, api: str | None = None) -> None:
        self.api = API if api is None else api

    def server_mods(self, folder: StrPath, ids: list[str] | None = None, refresh: bool = False) -> ServerMods:
        """The server's mods with their Workshop details (see server_mods)."""
        return server_mods(folder, ids, refresh, self.api)

    def details(
        self, ids: Iterable[str], refresh: bool = False, max_age: float = MAX_AGE
    ) -> tuple[dict[str, ModDetails], str | None]:
        """Details of the mods (see details)."""
        return details(ids, refresh, max_age, self.api)

    def check_key(self, key: str) -> None:
        """Raises SearchError if Steam doesn't accept the key."""
        check_key(key, self.api)

    def search(
        self, text: str | None, sort: str = "relevance", cursor: str | None = "*", key: str | None = None
    ) -> SearchResult:
        """Workshop items matching text (see search)."""
        return search(text, sort, cursor, key, api=self.api)


def _cmd_show(args: list[str]) -> int:
    """The show command (<server folder>): the server's mods with their status."""
    r = server_mods(args[0])
    if r["error"]:
        print("NOTE:", r["error"])
    for m in r["mods"]:
        print(
            f"{m['position']:2d}. {m['id']:>11}  {(m['title'] or '?')[:40]:<40} updated {_fmt_time(m['updated'])} "
            f" {m['statusText']}"
        )
    if r["extra"]:
        print("Installed but not in the list:")
        for m in r["extra"]:
            print(f"    {m['id']:>11}  {(m['title'] or '?')[:40]}")
    return 0


def _cmd_info(args: list[str]) -> int:
    """The info command (<ids>): title and last update of Workshop items."""
    try:
        ids = parse_ids(args)
    except ValueError as e:
        print(e)
        return 2
    det, err = details(ids, refresh=True)
    if err:
        print("NOTE:", err)
    for i in ids:
        d = det.get(i) or ModDetails(found=False, fetched=0)
        print(f"{i:>11}  {d.get('title') or 'not found'}  updated {_fmt_time(d.get('updated'))}  {workshop_url(i)}")
    return 0


def _cmd_search(args: list[str]) -> int:
    """The search command ([--sort S] <words>): a Workshop search."""
    sort = "relevance"
    if "--sort" in args:
        i = args.index("--sort")
        sort = args[i + 1]
        del args[i : i + 2]
    try:
        r = search(" ".join(args), sort)
    except SearchError as e:
        print(e)
        return 1
    print(f"{r['total']} found ({SORTS[r['sort']][1]}):")
    for m in r["items"]:
        print(
            f"{m['id']:>11}  {m['title'][:50]:<50} {m['subscriptions']:>9} subscribers  updated "
            f"{_fmt_time(m['updated'])}"
        )
    return 0


COMMANDS = {"show": _cmd_show, "info": _cmd_info, "search": _cmd_search}


def main(argv: list[str]) -> int:
    """Command-line entry point; returns the exit code (see the module docstring)."""
    if len(argv) >= 3 and argv[1] in COMMANDS:
        return COMMANDS[argv[1]](argv[2:])
    print(__doc__.split("\n\n")[2])
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
