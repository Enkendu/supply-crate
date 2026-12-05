"""Read item names, normal crafting recipes, normal stack sizes and engrams from a server's game files.

For ARK: Survival Evolved. Python 3 standard library only.

Every item is a small Unreal Engine package (<Content>/.../PrimalItem*.uasset). Its class default object holds
DescriptiveNameBase (the in-game name), BaseCraftingResourceRequirements (the normal recipe) and MaxItemQuantity
(the normal stack size; most items inherit it from a base item such as PrimalItemAmmo_Base or
PrimalItemResourceGeneric). Every engram is an EngramEntry*.uasset whose class default object holds
RequiredCharacterLevel, RequiredEngramPoints and BluePrintEntry (the item it unlocks). This reads only those
values. Nothing from the game is shipped with the manager:
each install reads its own files, and the result is cached in
~/.config/ark-server-manager/gamedata/<server>.json (re-read only for files that changed).

    python3 -m supply_crate.gamedata scan <server-folder>             # scan and print a summary
    python3 -m supply_crate.gamedata item <server-folder> <ClassName>  # one item's name and recipe
    python3 -m supply_crate.gamedata file <path.uasset>                # read one item file (for checking)

Format notes (ARK's engine is UE 4.5-era, file version 405): legacy version -3 with a UE3 version int; export
entries store SerialSize and SerialOffset as 64-bit numbers (later engines' layout); properties are tagged
(name, type, size, array index, type data, value); arrays of structs hold each element as a tagged list.
"""

import json
import os
import re
import struct
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any, TypedDict

from . import discordbot

TAG = 0x9E2A83C1
CACHE_VERSION = 3  # 2: stack sizes, 3: engrams
SKIP_TOP = {"Mods", "OldAssets", "TestAssets", "Repros", "ExampleContent", "Movies", "Ogg", "Localization", "Splash"}
EXPANSIONS = {
    "PrimalEarth": "",
    "ScorchedEarth": "Scorched Earth",
    "Aberration": "Aberration",
    "Extinction": "Extinction",
    "Genesis": "Genesis 1",
    "Genesis2": "Genesis 2",
    "Fjordur": "Fjordur",
    "LostIsland": "Lost Island",
    "Valguero": "Valguero",
    "EndGame": "Extinction",
    "Abyss": "Abyss",
    "Ragnarok": "Ragnarok",
    "CrystalIsles": "Crystal Isles",
}
WANT = ("DescriptiveNameBase", "BaseCraftingResourceRequirements", "ItemQuantity", "MaxItemQuantity")
ENGRAM_WANT = ("RequiredCharacterLevel", "RequiredEngramPoints", "BluePrintEntry", "bCanBeManuallyUnlocked")


class AssetError(Exception):
    """A game file could not be read (not an Unreal package, or not in the expected layout)."""

    pass


class _R:
    """Little-endian reader over a byte buffer; B is the data, O the current offset."""

    __slots__ = ("b", "o")

    def __init__(self, b: bytes, o: int = 0) -> None:
        self.b, self.o = b, o

    def need(self, n: int) -> None:
        """Raise AssetError unless N more bytes are available."""
        if n < 0 or self.o + n > len(self.b):
            raise AssetError("unexpected end of file")

    def i32(self) -> int:
        self.need(4)
        v = struct.unpack_from("<i", self.b, self.o)[0]
        self.o += 4
        return v

    def u32(self) -> int:
        self.need(4)
        v = struct.unpack_from("<I", self.b, self.o)[0]
        self.o += 4
        return v

    def f32(self) -> float:
        self.need(4)
        v = struct.unpack_from("<f", self.b, self.o)[0]
        self.o += 4
        return v

    def u8(self) -> int:
        self.need(1)
        v = self.b[self.o]
        self.o += 1
        return v

    def skip(self, n: int) -> None:
        self.need(n)
        self.o += n

    def fstr(self) -> str:
        """Read an Unreal FString (length-prefixed; negative length means UTF-16)."""
        n = self.i32()
        if n == 0:
            return ""
        if n < 0:
            if n < -65536:
                raise AssetError("bad string")
            self.need(-n * 2)
            v = self.b[self.o : self.o - n * 2].decode("utf-16-le", "replace")
            self.o += -n * 2
        else:
            if n > 65536:
                raise AssetError("bad string")
            self.need(n)
            v = self.b[self.o : self.o + n].decode("latin-1")
            self.o += n
        return v.rstrip("\0")


class Import(TypedDict):
    """One entry of a package's import table."""

    cls: str
    outer: int
    name: str


class Export(TypedDict):
    """One entry of a package's export table (SIZE bytes of data at offset OFF)."""

    cls: int
    super: int
    outer: int
    name: str
    size: int
    off: int


class Package(TypedDict):
    """What read_package returns: the raw data plus its name, import and export tables."""

    data: bytes
    ver: int
    names: list[str]
    imps: list[Import]
    exps: list[Export]
    fname: Callable[[_R], str]


def read_package(data: bytes) -> Package:
    """Names, imports and exports of an Unreal package (the parts needed to find the class defaults)."""
    r = _R(data)
    if r.u32() != TAG:
        raise AssetError("not an Unreal package")
    legacy = r.i32()
    if legacy != -4:
        r.i32()  # UE3 version
    ver = r.i32()
    r.i32()  # UE4 file version, licensee version
    if legacy <= -2:
        n = r.i32()
        if not 0 <= n < 1000:
            raise AssetError("bad custom version count")
        r.skip(n * (8 if legacy == -2 else 20))
    r.i32()
    r.fstr()
    r.u32()  # header size, folder name, package flags
    nc, no, ec, eo, ic, io = (r.i32() for _ in range(6))
    if not (0 <= nc < 100000 and 0 <= ec < 100000 and 0 <= ic < 100000):
        raise AssetError("bad table sizes")
    r.o = no
    names = [r.fstr() for _ in range(nc)]

    def fname(rr: _R) -> str:
        """Read an FName (name-table index + number) as text."""
        i, n = rr.i32(), rr.i32()
        if not 0 <= i < len(names):
            raise AssetError("bad name index")
        return names[i] + (f"_{n - 1}" if n else "")

    r.o = io
    imps: list[Import] = []
    for _ in range(ic):
        fname(r)  # class package: read to move past it, not needed
        cls = fname(r)
        outer = r.i32()
        name = fname(r)
        imps.append({"cls": cls, "outer": outer, "name": name})
    r.o = eo
    exps: list[Export] = []
    for _ in range(ec):
        cls = r.i32()
        sup = r.i32()
        outer = r.i32()
        name = fname(r)
        r.u32()
        size = r.i32()
        r.i32()
        off = r.i32()
        r.i32()  # 64-bit SerialSize / SerialOffset
        r.skip(12 + 16 + 4)  # forced/notclient/notserver, guid, package flags
        if ver >= 365:
            r.i32()  # not for editor game
        if not (0 <= off <= len(data) and 0 <= size <= len(data) - off):
            raise AssetError("bad export offset")
        exps.append({"cls": cls, "super": sup, "outer": outer, "name": name, "size": size, "off": off})
    return {"data": data, "ver": ver, "names": names, "imps": imps, "exps": exps, "fname": fname}


def _ref(pkg: Package, i: int) -> str | None:
    """Name of the import (negative index) or export (positive index) I, or None for 0 / out of range."""
    if i < 0 and -i - 1 < len(pkg["imps"]):
        return pkg["imps"][-i - 1]["name"]
    if 0 < i <= len(pkg["exps"]):
        return pkg["exps"][i - 1]["name"]
    return None


def read_props(pkg: Package, exp: Export, want: Iterable[str] | None = None) -> dict[str, Any]:
    """Tagged properties of one export as {name: value}. Only simple types and arrays of structs are decoded."""
    r = _R(pkg["data"], exp["off"])
    fname, ver = pkg["fname"], pkg["ver"]

    def read_list(limit: int, want: set[str] | None) -> dict[str, Any]:
        """Read tagged properties up to byte offset LIMIT; keep only names in WANT (all when None)."""
        out = {}
        while r.o < limit:
            name = fname(r)
            if name == "None":
                break
            typ = fname(r)
            size = r.i32()
            idx = r.i32()
            extra: str | int | None = None
            if typ in ("StructProperty", "ByteProperty"):
                extra = fname(r)
            elif typ == "BoolProperty":
                extra = r.u8()
            elif typ == "ArrayProperty" and ver >= 282:
                extra = fname(r)
            if size < 0 or r.o + size > limit:
                raise AssetError(f"bad size for {name}")
            start = r.o
            if want is None or name in want:
                val: Any = None
                if typ == "BoolProperty":
                    val = bool(extra)
                elif typ == "FloatProperty":
                    val = r.f32()
                elif typ == "IntProperty":
                    val = r.i32()
                elif typ == "ObjectProperty":
                    val = _ref(pkg, r.i32())
                elif typ in ("StrProperty", "NameProperty"):
                    val = r.fstr() if typ == "StrProperty" else fname(r)
                elif typ == "ArrayProperty" and extra == "StructProperty":
                    n = r.i32()
                    if not 0 <= n < 10000:
                        raise AssetError("bad array length")
                    val = [read_list(start + size, None) for _ in range(n)]
                if val is not None and idx == 0:
                    out[name] = val
            r.o = start + size
        return out

    return read_list(exp["off"] + exp["size"], set(want) if want else None)


def _class_defaults(data: bytes, want: Iterable[str]) -> tuple[str, str | None, dict[str, Any]] | None:
    """(class name, parent class, wanted properties of the class default object), or None if there is none."""
    pkg = read_package(data)
    cdo = next((e for e in pkg["exps"] if e["name"].startswith("Default__") and e["name"].endswith("_C")), None)
    if not cdo:
        return None
    cls = cdo["name"][len("Default__") :]
    gen = next((e for e in pkg["exps"] if e["name"] == cls), None)
    return cls, (_ref(pkg, gen["super"]) if gen else None), read_props(pkg, cdo, want)


def read_engram(data: bytes) -> dict[str, Any] | None:
    """Return {"kind": "engram", "cls", "parent", "level", "points", "item", "manual"}, or None.

    A value of None means it is not set in this file (inherited from the parent engram).
    """
    got = _class_defaults(data, ENGRAM_WANT)
    if not got:
        return None
    cls, parent, p = got
    manual = p.get("bCanBeManuallyUnlocked")
    return {
        "kind": "engram",
        "cls": cls,
        "parent": parent,
        "level": p.get("RequiredCharacterLevel"),
        "points": p.get("RequiredEngramPoints"),
        "item": p.get("BluePrintEntry"),
        "manual": manual if isinstance(manual, bool) else None,
    }


def read_asset(path: str, data: bytes) -> dict[str, Any] | None:
    """read_engram for EngramEntry files, read_item for the rest."""
    return read_engram(data) if os.path.basename(path).startswith("EngramEntry") else read_item(data)


def read_item(data: bytes) -> dict[str, Any] | None:
    """Return {"cls", "parent", "name", "recipe", "qty", "stack"}, or None if the file is not an item.

    A value of None means it is not set in this file (inherited from the parent item).
    """
    got = _class_defaults(data, WANT)
    if not got:
        return None
    cls, parent, p = got
    recipe: list[list[Any]] | None = None
    if "BaseCraftingResourceRequirements" in p:
        recipe = []
        for el in p["BaseCraftingResourceRequirements"]:
            res = el.get("ResourceItemType")
            if not res:
                continue
            amt = el.get("BaseResourceRequirement", 1.0)
            recipe.append([res, round(float(amt), 4), bool(el.get("bCraftingRequireExactResourceType", False))])
    stack = p.get("MaxItemQuantity")
    return {
        "cls": cls,
        "parent": parent,
        "name": p.get("DescriptiveNameBase"),
        "recipe": recipe,
        "qty": p.get("ItemQuantity"),
        "stack": int(stack) if isinstance(stack, (int, float)) else None,
    }


# ---------------------------------------------------------------- scanning a server's game files
def content_dir(folder: str) -> str:
    """The server's ShooterGame/Content folder (where the item files are)."""
    return os.path.join(folder, "data", "server", "ShooterGame", "Content")


def cache_path(server_id: str) -> str:
    """Path of the scan cache for one server."""
    return os.path.join(discordbot.config_dir(), "gamedata", f"{server_id}.json")


def _walk(content: str) -> Iterator[str]:
    """Yield the paths of all PrimalItem*.uasset and EngramEntry*.uasset files, skipping mods, tests and art."""
    for top in sorted(os.listdir(content)):
        if top in SKIP_TOP or not os.path.isdir(os.path.join(content, top)):
            continue
        for dp, dns, fns in os.walk(os.path.join(content, top)):
            dns[:] = sorted(d for d in dns if d not in ("Icons", "Icon", "Textures", "Meshes", "Sounds", "Animations"))
            for fn in fns:
                if fn.startswith(("PrimalItem", "EngramEntry")) and fn.endswith(".uasset"):
                    yield os.path.join(dp, fn)


def scan(folder: str, server_id: str, progress: Callable[[int, int], object] | None = None) -> dict[str, Any]:
    """Read every item of the server's game install (cached per file). Returns the summary dict that the page uses."""
    content = content_dir(folder)
    if not os.path.isdir(content):
        raise AssetError("This server's game files aren't installed yet (start it once).")
    cp = cache_path(server_id)
    try:
        with open(cp, encoding="utf-8") as f:
            cache = json.load(f)
        if cache.get("version") != CACHE_VERSION:
            cache = {}
    except (OSError, ValueError):
        cache = {}
    old = cache.get("files", {})
    files, errors, n = {}, 0, 0
    paths = list(_walk(content))
    for p in paths:
        rel = os.path.relpath(p, content).replace(os.sep, "/")
        try:
            st = os.stat(p)
        except OSError:
            continue
        hit = old.get(rel)
        if hit and hit[0] == int(st.st_mtime) and hit[1] == st.st_size:
            files[rel] = hit
        else:
            try:
                with open(p, "rb") as f:
                    item = read_asset(p, f.read())
            except (AssetError, OSError, struct.error, UnicodeDecodeError, IndexError):
                item, errors = None, errors + 1
            files[rel] = [int(st.st_mtime), st.st_size, item]
        n += 1
        if progress and n % 200 == 0:
            progress(n, len(paths))
    out = {"version": CACHE_VERSION, "scanned": time.time(), "files": files, "errors": errors}
    os.makedirs(os.path.dirname(cp), mode=0o700, exist_ok=True)
    tmp = cp + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(out, f)
    os.replace(tmp, cp)
    return summarize(out)


def summarize(cache: dict[str, Any]) -> dict[str, Any]:
    """Items with their effective recipe and stack size, and engrams with their effective level and cost.

    A value not set in a file is inherited from the parent class.
    """
    by_cls: dict[str, dict[str, Any]] = {}
    for rel, (_, _, item) in cache.get("files", {}).items():
        if item and item.get("cls"):
            top = rel.split("/", 1)[0]
            by_cls.setdefault(item["cls"], dict(item, path=rel, dlc=EXPANSIONS.get(top, top)))

    def effective(cls: str, key: str, seen: tuple[str, ...] = ()) -> Any:
        """Value of KEY for CLS, following parent classes until one sets it."""
        it = by_cls.get(cls)
        if not it or cls in seen:
            return None
        v = it.get(key)
        if v is None and it.get("parent"):
            return effective(it["parent"], key, (*seen, cls))
        return v

    items, names, stacks = [], {}, []
    engram_list = []
    for cls, it in by_cls.items():
        if it.get("kind") == "engram":
            engram_list.append((cls, it))
            continue
        name = effective(cls, "name")
        if name:
            names[cls] = name
            # Not set anywhere up the chain = the game's built-in default of 1 (weapons, armor, saddles…).
            st = effective(cls, "stack")
            stacks.append({"cls": cls, "name": name, "dlc": it["dlc"], "stack": st if st else 1, "set": st is not None})
        recipe = effective(cls, "recipe")
        if recipe:
            items.append(
                {
                    "cls": cls,
                    "name": name or cls,
                    "dlc": it["dlc"],
                    "folder": os.path.dirname(it["path"]),
                    "recipe": recipe,
                    "own": it.get("recipe") is not None,
                }
            )
    items.sort(key=lambda x: (x["name"].lower(), x["cls"]))
    engrams = []
    for cls, it in engram_list:
        unlocks = effective(cls, "item")
        if not unlocks:  # a base class, not a real engram
            continue
        level, points, manual = effective(cls, "level"), effective(cls, "points"), effective(cls, "manual")
        engrams.append(
            {
                "cls": cls,
                "name": names.get(unlocks) or _engram_name(cls),
                "item": unlocks,
                "dlc": it["dlc"],
                "level": int(level or 0),
                "points": int(points or 0),
                "manual": manual is not False,  # False: unlocked by beating a boss, not with points
            }
        )
    engrams.sort(key=lambda x: (x["name"].lower(), x["cls"]))
    stacks.sort(key=lambda x: (x["name"].lower(), x["cls"]))
    return {
        "items": items,
        "names": names,
        "stacks": stacks,
        "engrams": engrams,
        "scanned": cache.get("scanned"),
        "errors": cache.get("errors", 0),
        "files": len(cache.get("files", {})),
    }


def _engram_name(cls: str) -> str:
    """A name for an engram whose item has none: EngramEntry_MetalWall_C -> Metal Wall."""
    base = cls.removeprefix("EngramEntry").removesuffix("_C").replace("_", " ")
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", base).strip() or cls


def load_cached(server_id: str) -> dict[str, Any] | None:
    """Summary from the cache file, or None if there is none or it is from an older cache version."""
    try:
        with open(cache_path(server_id), encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        return None
    return summarize(cache) if cache.get("version") == CACHE_VERSION else None


class Scanner:
    """Background scans for the manager: one at a time per server, with progress."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.state: dict[str, dict[str, Any]] = {}  # sid -> {"running", "done", "total", "error", "result"}

    def get(self, sid: str, folder: str, rescan: bool = False) -> dict[str, Any]:
        """Cached result for a server, or start a background scan and return its progress.

        With RESCAN, always start a new scan. Returns {"scanning": True, "done", "total"} while one runs.
        """
        with self.lock:
            st = self.state.get(sid)
            if st and st.get("running"):
                return {"scanning": True, "done": st["done"], "total": st["total"]}
            if not rescan:
                if st and st.get("result"):
                    return dict(st["result"], scanning=False)
                if st and st.get("error"):  # don't start over on every page refresh
                    return {"scanning": False, "items": [], "names": {}, "error": st["error"]}
                cached = load_cached(sid)
                if cached:
                    self.state[sid] = {"result": cached}
                    return dict(cached, scanning=False)
            self.state[sid] = {"running": True, "done": 0, "total": 0}
        threading.Thread(target=self._run, args=(sid, folder), daemon=True).start()
        return {"scanning": True, "done": 0, "total": 0}

    def _run(self, sid: str, folder: str) -> None:
        """Thread body: scan one server and store the result or the error."""

        def prog(done: int, total: int) -> None:
            with self.lock:
                self.state[sid].update(done=done, total=total)

        try:
            res = scan(folder, sid, prog)
            with self.lock:
                self.state[sid] = {"result": res}
        except Exception as e:  # shown on the page; the old cache (if any) stays usable
            with self.lock:
                self.state[sid] = {"error": str(e), "result": load_cached(sid)}

    def error(self, sid: str) -> str | None:
        """The last scan error for a server, if any."""
        with self.lock:
            return (self.state.get(sid) or {}).get("error")


def main(argv: list[str]) -> int:
    """Command-line entry point; returns the exit code (see the module docstring)."""
    if len(argv) >= 3 and argv[1] == "file":
        print(json.dumps(read_asset(argv[2], Path(argv[2]).read_bytes()), indent=1))
        return 0
    if len(argv) >= 3 and argv[1] in ("scan", "item"):
        folder = os.path.abspath(argv[2])
        sid = os.path.basename(folder)
        t = time.time()
        res = scan(folder, sid, lambda d, n: print(f"  {d}/{n}", file=sys.stderr))
        if argv[1] == "scan":
            print(
                f"{len(res['items'])} craftable items and {len(res['engrams'])} engrams from {res['files']} files"
                f" in {time.time() - t:.1f} s"
                f" ({res['errors']} unreadable)"
            )
        else:
            it = next((i for i in res["items"] if i["cls"].lower() == argv[3].lower()), None)
            print(json.dumps(it, indent=1) if it else "Not found (or not craftable).")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
