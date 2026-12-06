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
import logging
import os
import posixpath
import re
import struct
import sys
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any, NamedTuple, TypeAlias, TypedDict, cast

from . import StrPath, launchline
from .settings import load_settings

logger = logging.getLogger(__name__)

TAG = 0x9E2A83C1
CACHE_VERSION = 9  # 2: stack sizes, 3: engrams, 4: supply crates, 5: official maps in Mods, 6: map loot sets,
# 7: creatures and spawn areas, 8: more creature file names, 9: the server's Workshop mods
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
    "FjordurOfficial": "Fjordur",
    "TheCenter": "The Center",
}
WANT = ("DescriptiveNameBase", "BaseCraftingResourceRequirements", "ItemQuantity", "MaxItemQuantity")
TAGGED_STRUCTS = {"SupplyCrateItemSet", "SupplyCrateItemEntry"}  # stored as tagged lists, like arrays of structs
ARRAY_READERS = {"ObjectProperty", "FloatProperty", "IntProperty", "StrProperty"}
# Arrays of structs that are read (as tagged lists). Others are skipped: an array of a built-in struct such as
# Vector is stored without tags and can't be read that way.
STRUCT_ARRAYS = {
    "BaseCraftingResourceRequirements",
    "ItemSets",
    "ItemEntries",
    "AdditionalItemSets",
    "NPCSpawnEntries",
    "NPCSpawnLimits",
}
CRATE_WANT = (
    "RequiredLevelToAccess",
    "MinItemSets",
    "MaxItemSets",
    "NumItemSetsPower",
    "bSetsRandomWithoutReplacement",
    "MinQualityMultiplier",
    "MaxQualityMultiplier",
    "ItemSets",
    "ItemSetsOverride",
    "AdditionalItemSets",
    "bIsUnderWaterCrate",
    "ItemSet",  # in case a loot-set file's name starts like a crate's
)
CRATE_PREFIXES = ("SupplyCrate", "SupplyCreate")  # one of the game's own files is spelled "SupplyCreate"
LOOT_SET_PREFIXES = ("LootItemSet",)
WALK_PREFIXES = ("PrimalItem", "EngramEntry", *CRATE_PREFIXES, *LOOT_SET_PREFIXES)
# Creature files: Rex_Character_BP, Para_Character_BP_Aberrant, Euryp_Character, Pteroteuthis_Char_BP ...
DINO_MARKS = ("_Character", "Char_BP")


def _is_dino(base: str) -> bool:
    """A creature file, by its name (items are never named like this: they start with PrimalItem)."""
    return any(m in base for m in DINO_MARKS) and not base.startswith("PrimalItem")


SPAWN_MARK = "SpawnEntries"  # spawn-area files: DinoSpawnEntriesBeach ...
SPAWN_ROOTS = ("NPCSpawnEntriesContainer",)
MAX_STRING = 65536  # longest name string read from a game file (in characters); longer means the file is damaged
MAX_CUSTOM_VERSIONS = 1000  # sanity limits for a package header's tables
MAX_TABLE = 100000
MAX_ARRAY = 10000  # sanity limit for an array property's length
UE4_LEGACY_VERSION = -4  # "legacy file version" of a header that has no UE3 version number
UE4_CUSTOM_VERSIONS = -2  # from this one on (more negative) a header lists custom versions; at -2 in 8-byte entries
UE4_NOT_FOR_EDITOR_GAME = 365  # UE4 file version that added "not for editor game" to export entries
UE4_ARRAY_INNER_TAG = 282  # UE4 file version that added the inner type to array property tags
UE4_64BIT_EXPORT_SIZES = 405  # from this file version on, an export's size and offset are 64-bit (the game's files
# are 405; mods made with the ARK dev kit are 403 or 404, with 32-bit ones)
HEAD_READ = 65536  # bytes read first from a creature file; its tables are almost always inside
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
        v: int = struct.unpack_from("<i", self.b, self.o)[0]
        self.o += 4
        return v

    def u32(self) -> int:
        self.need(4)
        v: int = struct.unpack_from("<I", self.b, self.o)[0]
        self.o += 4
        return v

    def f32(self) -> float:
        self.need(4)
        v: float = struct.unpack_from("<f", self.b, self.o)[0]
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
            if n < -MAX_STRING:
                raise AssetError("bad string")
            self.need(-n * 2)
            v = self.b[self.o : self.o - n * 2].decode("utf-16-le", "replace")
            self.o += -n * 2
        else:
            if n > MAX_STRING:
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
    header: int


# Property values as decoded from a game file: numbers, text, class names, lists, and nested property lists.
Props: TypeAlias = dict[str, Any]
# A record read back from the scan cache (JSON); one of the *Record shapes below, plus "path" and "dlc".
CachedRecord: TypeAlias = dict[str, Any]
# One ingredient of a recipe: [resource class, amount, whether exactly that resource is needed].
RecipePart: TypeAlias = list[str | float | bool]


class LootEntry(TypedDict):
    """One entry of a loot set: which items (one is picked by weight), how many, what quality, blueprint chance."""

    name: str
    weight: float
    items: list[str]
    weights: list[float]
    minQty: float
    maxQty: float
    minQ: float
    maxQ: float
    bp: bool
    bpChance: float


class _LootSetFields(TypedDict):
    name: str
    min: float
    max: float
    power: float
    weight: float
    noRepeat: bool
    entries: list[LootEntry]


class LootSet(_LootSetFields):
    """One item set of a crate: how many entries it gives and its entries. REF: a loot-set file that replaces it."""

    ref: str | None


class CrateSet(_LootSetFields, total=False):
    """A crate's item set as the page gets it: FILE is the loot-set file it came from; MISSING one not found."""

    file: str
    missing: str


class _Record(TypedDict):
    kind: str
    cls: str
    parent: str | None


class EngramRecord(_Record):
    """An engram file's own values (None: inherited from the parent engram)."""

    level: int | None
    points: int | None
    item: str | None
    manual: bool | None


class CrateRecord(_Record):
    """A supply crate file's own values (None: inherited from the parent crate)."""

    level: int | None
    minSets: float | None
    maxSets: float | None
    setsPower: float | None
    noRepeat: bool | None
    minQ: float | None
    maxQ: float | None
    water: bool | None
    sets: list[LootSet] | None
    setsRef: str | None
    extra: list[LootSet] | None
    set: LootSet | None


class LootSetRecord(_Record):
    """A loot-set file: a list of item sets or a single one that crates point to."""

    sets: list[LootSet] | None
    set: LootSet | None


class DinoRecord(_Record):
    """A creature file: its name and the tag ARK's per-creature spawn settings use."""

    name: str | None
    tag: str | None


class SpawnEntry(TypedDict):
    """One entry of a spawn area: a group of creatures (each with its chance to come along) and its weight."""

    name: str
    weight: float
    dinos: list[str]
    chances: list[float]


class SpawnLimit(TypedDict):
    """The most of one creature a spawn area allows, as a share of its creatures."""

    dino: str
    max: float


class SpawnsRecord(_Record):
    """A spawn area file: its entries and per-creature limits."""

    entries: list[SpawnEntry] | None
    limits: list[SpawnLimit] | None


class ItemRecord(TypedDict):
    """An item file's own values (None: inherited from the parent item)."""

    cls: str
    parent: str | None
    name: str | None
    recipe: list[RecipePart] | None
    qty: int | None
    stack: int | None


Record: TypeAlias = EngramRecord | CrateRecord | LootSetRecord | DinoRecord | SpawnsRecord | ItemRecord


class ItemSummary(TypedDict):
    """An item with a recipe, for Crafting costs. OWN: the recipe is set in its own file, not inherited."""

    cls: str
    name: str
    dlc: str
    folder: str
    recipe: list[RecipePart]
    own: bool


class StackSize(TypedDict):
    """A named item's stack size, for Stack sizes. SET: set in a file (else the game's default of 1)."""

    cls: str
    name: str
    dlc: str
    stack: int
    set: bool


class EngramSummary(TypedDict):
    """An engram with its effective level and points. MANUAL: False when a boss unlocks it, not points."""

    cls: str
    name: str
    item: str
    dlc: str
    level: int
    points: int
    manual: bool


class _CrateSummaryFields(TypedDict):
    cls: str
    dlc: str
    folder: str
    level: int
    minSets: float
    maxSets: float
    setsPower: float
    noRepeat: bool
    minQ: float
    maxQ: float
    water: bool
    sets: list[CrateSet]


class CrateSummary(_CrateSummaryFields, total=False):
    """A supply crate's loot with inherited values filled in. MISSING: its loot-set file that wasn't found."""

    missing: str


class DinoSummary(TypedDict):
    """A creature: its name and spawn tag ("" when it has none)."""

    cls: str
    name: str
    tag: str
    dlc: str


class SpawnSummary(TypedDict):
    """A spawn area with its entries and limits."""

    cls: str
    dlc: str
    entries: list[SpawnEntry]
    limits: list[SpawnLimit]


class ModInfo(TypedDict):
    """One of the server's Workshop mods: its ID, its name (from its mod.info) and whether its files are there."""

    id: str
    name: str
    found: bool


class Summary(TypedDict):
    """Everything the game-data pages get for a server."""

    items: list[ItemSummary]
    names: dict[str, str]
    stacks: list[StackSize]
    engrams: list[EngramSummary]
    crates: list[CrateSummary]
    dinos: list[DinoSummary]
    spawns: list[SpawnSummary]
    scanned: float | None
    errors: int
    files: int
    mods: list[ModInfo]


def _read_version(r: _R) -> int:
    """Check the package tag and read past the version block; returns the UE4 file version."""
    if r.u32() != TAG:
        raise AssetError("not an Unreal package")
    legacy = r.i32()
    if legacy != UE4_LEGACY_VERSION:
        r.i32()  # UE3 version
    ver = r.i32()
    r.i32()  # UE4 file version, licensee version
    if legacy <= UE4_CUSTOM_VERSIONS:
        n = r.i32()
        if not 0 <= n < MAX_CUSTOM_VERSIONS:
            raise AssetError("bad custom version count")
        r.skip(n * (8 if legacy == UE4_CUSTOM_VERSIONS else 20))
    return ver


def _name_reader(names: list[str]) -> Callable[[_R], str]:
    """A function that reads an FName (name-table index + number) as text, using the name table NAMES."""

    def fname(rr: _R) -> str:
        """Read an FName as text."""
        i, n = rr.i32(), rr.i32()
        if not 0 <= i < len(names):
            raise AssetError("bad name index")
        return names[i] + (f"_{n - 1}" if n else "")

    return fname


def _read_imports(r: _R, fname: Callable[[_R], str], count: int) -> list[Import]:
    """COUNT entries of the import table."""
    imps: list[Import] = []
    for _ in range(count):
        fname(r)  # class package: read to move past it, not needed
        cls = fname(r)
        outer = r.i32()
        name = fname(r)
        imps.append({"cls": cls, "outer": outer, "name": name})
    return imps


def _read_export(r: _R, fname: Callable[[_R], str], ver: int, data_size: int) -> Export:
    """One entry of the export table; its data must lie inside the DATA_SIZE bytes of the package."""
    cls = r.i32()
    sup = r.i32()
    outer = r.i32()
    name = fname(r)
    r.u32()
    if ver >= UE4_64BIT_EXPORT_SIZES:
        size = r.i32()
        r.i32()
        off = r.i32()
        r.i32()  # 64-bit SerialSize / SerialOffset
    else:
        size, off = r.i32(), r.i32()
    r.skip(12 + 16 + 4)  # forced/notclient/notserver, guid, package flags
    if ver >= UE4_NOT_FOR_EDITOR_GAME:
        r.i32()  # not for editor game
    if not (0 <= off <= data_size and 0 <= size <= data_size - off):
        raise AssetError("bad export offset")
    return {"cls": cls, "super": sup, "outer": outer, "name": name, "size": size, "off": off}


def read_package(data: bytes) -> Package:
    """Names, imports and exports of an Unreal package (the parts needed to find the class defaults)."""
    r = _R(data)
    ver = _read_version(r)
    header = r.i32()
    r.fstr()
    r.u32()  # folder name, package flags
    nc, no, ec, eo, ic, io = (r.i32() for _ in range(6))
    if not (0 <= nc < MAX_TABLE and 0 <= ec < MAX_TABLE and 0 <= ic < MAX_TABLE):
        raise AssetError("bad table sizes")
    r.o = no
    names = [r.fstr() for _ in range(nc)]
    fname = _name_reader(names)
    r.o = io
    imps = _read_imports(r, fname, ic)
    r.o = eo
    exps = [_read_export(r, fname, ver, len(data)) for _ in range(ec)]
    return {"data": data, "ver": ver, "names": names, "imps": imps, "exps": exps, "fname": fname, "header": header}


def _ref(pkg: Package, i: int) -> str | None:
    """Name of the import (negative index) or export (positive index) I, or None for 0 / out of range."""
    if i < 0 and -i - 1 < len(pkg["imps"]):
        return pkg["imps"][-i - 1]["name"]
    if 0 < i <= len(pkg["exps"]):
        return pkg["exps"][i - 1]["name"]
    return None


class _Tag(NamedTuple):
    """The tag in front of one property value: name, type, array index, type detail and where the value lies."""

    name: str
    typ: str
    idx: int
    extra: str | int | None  # struct or byte type name, bool value, or array element type
    start: int
    end: int


class _PropReader:
    """Reads the tagged properties of one export of PKG with the reader R."""

    def __init__(self, pkg: Package, r: _R) -> None:
        self.pkg, self.r = pkg, r
        fname = pkg["fname"]
        # Readers of the simple values (also used for the elements of arrays in ARRAY_READERS).
        self.simple: dict[str, Callable[[], Any]] = {
            "FloatProperty": r.f32,
            "IntProperty": r.i32,
            "ObjectProperty": lambda: _ref(pkg, r.i32()),
            "StrProperty": r.fstr,
            "NameProperty": lambda: fname(r),
        }

    def read_list(self, limit: int, want: set[str] | None) -> Props:
        """Read tagged properties up to byte offset LIMIT; keep only names in WANT (all when None)."""
        out = {}
        while self.r.o < limit:
            tag = self._read_tag(limit)
            if tag is None:
                break
            if want is None or tag.name in want:
                val = self._value(tag)
                if val is not None and tag.idx == 0:
                    out[tag.name] = val
            self.r.o = tag.end
        return out

    def _read_tag(self, limit: int) -> _Tag | None:
        """The next property's tag, or None at the "None" that ends the list."""
        r, fname = self.r, self.pkg["fname"]
        name = fname(r)
        if name == "None":
            return None
        typ = fname(r)
        size = r.i32()
        idx = r.i32()
        extra: str | int | None = None
        if typ in ("StructProperty", "ByteProperty"):
            extra = fname(r)
        elif typ == "BoolProperty":
            extra = r.u8()
        elif typ == "ArrayProperty" and self.pkg["ver"] >= UE4_ARRAY_INNER_TAG:
            extra = fname(r)
        if size < 0 or r.o + size > limit:
            raise AssetError(f"bad size for {name}")
        return _Tag(name, typ, idx, extra, r.o, r.o + size)

    def _value(self, tag: _Tag) -> Any:
        """The value after TAG, or None for a kind that isn't decoded."""
        if tag.typ == "BoolProperty":
            return bool(tag.extra)
        if tag.typ == "StructProperty":
            return self.read_list(tag.end, None) if tag.extra in TAGGED_STRUCTS else None
        if tag.typ == "ArrayProperty":
            return self._array(tag)
        read = self.simple.get(tag.typ)
        return read() if read else None

    def _array(self, tag: _Tag) -> list[Any] | None:
        """The array after TAG: simple values, or structs as tagged lists; None for other arrays."""
        inner = tag.extra
        is_struct = inner == "StructProperty" and tag.name in STRUCT_ARRAYS
        if not (inner in ARRAY_READERS or is_struct):
            return None
        n = self.r.i32()
        if not 0 <= n < MAX_ARRAY:
            raise AssetError("bad array length")
        if is_struct:
            return [self.read_list(tag.end, None) for _ in range(n)]
        read = self.simple[str(inner)]
        return [read() for _ in range(n)]


def read_props(pkg: Package, exp: Export, want: Iterable[str] | None = None) -> Props:
    """Tagged properties of one export as {name: value}.

    Decoded: simple values, arrays of simple values, the arrays of structs in STRUCT_ARRAYS and the structs in
    TAGGED_STRUCTS (both as tagged lists). Anything else is skipped.
    """
    reader = _PropReader(pkg, _R(pkg["data"], exp["off"]))
    return reader.read_list(exp["off"] + exp["size"], set(want) if want else None)


def _class_defaults(data: bytes, want: Iterable[str]) -> tuple[str, str | None, Props] | None:
    """(class name, parent class, wanted properties of the class default object), or None if there is none."""
    pkg = read_package(data)
    cdo = next((e for e in pkg["exps"] if e["name"].startswith("Default__") and e["name"].endswith("_C")), None)
    if not cdo:
        return None
    cls = cdo["name"][len("Default__") :]
    gen = next((e for e in pkg["exps"] if e["name"] == cls), None)
    return cls, (_ref(pkg, gen["super"]) if gen else None), read_props(pkg, cdo, want)


def read_engram(data: bytes) -> EngramRecord | None:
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


def _num(d: Props, k: str, default: float) -> float:
    v = d.get(k)
    return round(float(v), 4) if isinstance(v, (int, float)) and not isinstance(v, bool) else default


def _flag(d: Props, k: str, default: bool) -> bool:
    v = d.get(k)
    return v if isinstance(v, bool) else default


def _loot_entry(e: Props) -> LootEntry:
    """One entry of a loot set: which items (one is picked by weight), how many, what quality, blueprint chance."""
    items = [x for x in e.get("Items") or [] if x] + [x for x in e.get("ItemClassStrings") or [] if x]
    return {
        "name": e.get("ItemEntryName") or "",
        "weight": _num(e, "EntryWeight", 1.0),
        "items": items,
        "weights": [round(float(w), 4) for w in e.get("ItemsWeights") or []],
        "minQty": _num(e, "MinQuantity", 1.0),
        "maxQty": _num(e, "MaxQuantity", 1.0),
        "minQ": _num(e, "MinQuality", 0.0),
        "maxQ": _num(e, "MaxQuality", 0.0),
        "bp": _flag(e, "bForceBlueprint", False),
        "bpChance": _num(e, "ChanceToBeBlueprintOverride", 0.0),
    }


def _loot_set(st: Props) -> LootSet:
    """One item set of a crate: how many entries it gives and its entries. REF: a loot-set file that replaces it."""
    return {
        "name": st.get("SetName") or "",
        "min": _num(st, "MinNumItems", 1.0),
        "max": _num(st, "MaxNumItems", 1.0),
        "power": _num(st, "NumItemsPower", 1.0),
        "weight": _num(st, "SetWeight", 1.0),
        "noRepeat": _flag(st, "bItemsRandomWithoutReplacement", True),
        "ref": st.get("ItemSetOverride"),
        "entries": [_loot_entry(e) for e in st.get("ItemEntries") or []],
    }


def read_crate(data: bytes) -> CrateRecord | None:
    """A supply crate (beacon, cave or ocean loot crate): its own values; None means inherited from the parent."""
    got = _class_defaults(data, CRATE_WANT)
    if not got:
        return None
    cls, parent, p = got

    def opt(k: str) -> Any:
        v = p.get(k)
        return round(v, 4) if isinstance(v, float) else v

    return {
        "kind": "crate",
        "cls": cls,
        "parent": parent,
        "level": opt("RequiredLevelToAccess"),
        "minSets": opt("MinItemSets"),
        "maxSets": opt("MaxItemSets"),
        "setsPower": opt("NumItemSetsPower"),
        "noRepeat": opt("bSetsRandomWithoutReplacement"),
        "minQ": opt("MinQualityMultiplier"),
        "maxQ": opt("MaxQualityMultiplier"),
        "water": opt("bIsUnderWaterCrate"),
        "sets": [_loot_set(x) for x in p["ItemSets"]] if "ItemSets" in p else None,
        "setsRef": p.get("ItemSetsOverride"),
        "extra": [_loot_set(x) for x in p["AdditionalItemSets"]] if "AdditionalItemSets" in p else None,
        "set": _loot_set(p["ItemSet"]) if isinstance(p.get("ItemSet"), dict) else None,
    }


def read_loot_set(data: bytes) -> LootSetRecord | None:
    """A loot-set file: a list of item sets (ItemSets) or a single one (ItemSet) that crates point to."""
    got = _class_defaults(data, ("ItemSets", "ItemSet"))
    if not got:
        return None
    cls, parent, p = got
    one = p.get("ItemSet")
    return {
        "kind": "lootset",
        "cls": cls,
        "parent": parent,
        "sets": [_loot_set(x) for x in p["ItemSets"]] if "ItemSets" in p else None,
        "set": _loot_set(one) if isinstance(one, dict) else None,
    }


def _is_loot_set(base: str) -> bool:
    """A loot-set file, also with a map's prefix (Fjo_LootItemSet_...)."""
    return base.startswith(LOOT_SET_PREFIXES) or "_LootItemSet" in base


def read_dino(data: bytes) -> DinoRecord | None:
    """A creature: its name and the tag ARK's per-creature spawn settings use; None means inherited."""
    got = _class_defaults(data, ("DescriptiveName", "DinoNameTag"))
    if not got:
        return None
    cls, parent, p = got
    return {"kind": "dino", "cls": cls, "parent": parent, "name": p.get("DescriptiveName"), "tag": p.get("DinoNameTag")}


def _spawn_entry(e: Props) -> SpawnEntry:
    """One entry of a spawn area: a group of creatures (each with its chance to come along) and its weight."""
    dinos = [x for x in e.get("NPCsToSpawn") or [] if x] + [x for x in e.get("NPCsToSpawnStrings") or [] if x]
    return {
        "name": e.get("AnEntryName") or "",
        "weight": _num(e, "EntryWeight", 1.0),
        "dinos": dinos,
        "chances": [round(float(c), 4) for c in e.get("NPCsToSpawnPercentageChance") or []],
    }


def read_spawns(data: bytes) -> SpawnsRecord | None:
    """A spawn area (NPC spawn entries container): its entries and per-creature limits; None means inherited."""
    got = _class_defaults(data, ("NPCSpawnEntries", "NPCSpawnLimits"))
    if not got:
        return None
    cls, parent, p = got
    limits: list[SpawnLimit] | None = None
    if "NPCSpawnLimits" in p:
        limits = [
            {
                "dino": x.get("NPCClass") or x.get("NPCClassString") or "",
                "max": _num(x, "MaxPercentageOfDesiredNumToAllow", 1.0),
            }
            for x in p["NPCSpawnLimits"]
        ]
    return {
        "kind": "spawns",
        "cls": cls,
        "parent": parent,
        "entries": [_spawn_entry(x) for x in p["NPCSpawnEntries"]] if "NPCSpawnEntries" in p else None,
        "limits": limits,
    }


def read_file(path: StrPath) -> bytes:
    """A game file's bytes.

    Of a creature file (often hundreds of KB) only the tables and the class defaults are read; the rest stays zeros.
    """
    path = Path(path)
    with path.open("rb") as f:
        if not _is_dino(path.name):
            return f.read()
        size = os.fstat(f.fileno()).st_size
        head = f.read(HEAD_READ)
        if len(head) >= size:
            return head
        buf = bytearray(size)
        buf[: len(head)] = head
        try:
            pkg = read_package(bytes(buf))
        except (AssetError, struct.error, UnicodeDecodeError, IndexError):
            pkg = None
        if not pkg or pkg["header"] > len(head):
            f.seek(0)
            return f.read()
        for e in pkg["exps"]:
            if e["name"].startswith("Default__") and e["off"] + e["size"] > len(head):
                f.seek(e["off"])
                buf[e["off"] : e["off"] + e["size"]] = f.read(e["size"])
        return bytes(buf)


def read_asset(path: StrPath, data: bytes) -> Record | None:
    """The right reader for the file's name: engram, supply crate, loot set or item."""
    base = Path(path).name
    if _is_dino(base):
        return read_dino(data)
    if SPAWN_MARK in base:
        return read_spawns(data)
    if base.startswith("EngramEntry"):
        return read_engram(data)
    if base.startswith(CRATE_PREFIXES):
        return read_crate(data)
    if _is_loot_set(base):
        return read_loot_set(data)
    return read_item(data)


def read_item(data: bytes) -> ItemRecord | None:
    """Return {"cls", "parent", "name", "recipe", "qty", "stack"}, or None if the file is not an item.

    A value of None means it is not set in this file (inherited from the parent item).
    """
    got = _class_defaults(data, WANT)
    if not got:
        return None
    cls, parent, p = got
    recipe: list[RecipePart] | None = None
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
def content_dir(folder: StrPath) -> Path:
    """The server's ShooterGame/Content folder (where the item files are)."""
    return Path(folder, "data", "server", "ShooterGame", "Content")


def cache_path(server_id: str) -> Path:
    """Path of the scan cache for one server."""
    return load_settings().config_dir / "gamedata" / f"{server_id}.json"


def _by_name(folder: Path) -> list[Path]:
    """The entries of a folder, sorted by name."""
    return sorted(folder.iterdir(), key=lambda p: p.name)


def mod_ids(folder: StrPath) -> list[str]:
    """The Workshop mods the server loads (GAME_MOD_IDS), in its order."""
    raw = launchline.container_env(folder).get("GAME_MOD_IDS", "")
    return [m for m in raw.replace(" ", "").split(",") if m.isdigit()]


def mod_list(folder: StrPath) -> list[ModInfo]:
    """The server's Workshop mods with their names; a mod the server hasn't downloaded yet has found False."""
    mods = content_dir(folder) / "Mods"
    out: list[ModInfo] = []
    for mid in mod_ids(folder):
        try:
            name = _R((mods / mid / "mod.info").read_bytes()).fstr()
        except (OSError, AssetError, UnicodeDecodeError):
            name = ""
        out.append({"id": mid, "name": name or f"Mod {mid}", "found": (mods / mid).is_dir()})
    return out


def _roots(content: Path, mods: Iterable[str] = ()) -> list[Path]:
    """The folders to scan: the game's own folders and official maps first, then the Workshop mods in MODS.

    The official maps are the named folders in Mods (Ragnarok, Valguero...); Workshop mods are the numbered ones.
    Mods come last so a game class wins over a mod's class of the same name; numbered folders of mods the server
    no longer loads are left out.
    """
    out = []
    for path in _by_name(content):
        if not path.is_dir():
            continue
        if path.name == "Mods":
            out += [m for m in _by_name(path) if not m.name.isdigit() and m.is_dir()]
        elif path.name not in SKIP_TOP:
            out.append(path)
    return out + [content / "Mods" / m for m in mods if (content / "Mods" / m).is_dir()]


def _dlc(rel: str, mod_names: dict[str, str]) -> str:
    """The expansion, map or mod label for a file's path inside Content ("" for the base game)."""
    parts = rel.split("/")
    if parts[0] == "Mods" and len(parts) > 2 and parts[1].isdigit():
        return mod_names.get(parts[1], f"Mod {parts[1]}")
    top = parts[1] if parts[0] == "Mods" and len(parts) > 2 else parts[0]
    return EXPANSIONS.get(top, top)


def _walk(content: Path, mods: Iterable[str] = ()) -> Iterator[Path]:
    """Yield the paths of the item, engram, crate and loot-set files of the game and of MODS, skipping tests and art."""
    for root in _roots(content, mods):
        for dp, dns, fns in os.walk(root):
            dns[:] = sorted(d for d in dns if d not in ("Icons", "Icon", "Textures", "Meshes", "Sounds", "Animations"))
            for fn in fns:
                wanted = fn.startswith(WALK_PREFIXES) or _is_loot_set(fn) or _is_dino(fn) or SPAWN_MARK in fn
                if wanted and fn.endswith(".uasset"):
                    yield Path(dp, fn)


def scan(folder: StrPath, server_id: str, progress: Callable[[int, int], object] | None = None) -> Summary:
    """Read every item of the server's game install (cached per file). Returns the summary dict that the page uses."""
    content = content_dir(folder)
    if not content.is_dir():
        raise AssetError("This server's game files aren't installed yet (start it once).")
    cp = cache_path(server_id)
    try:
        with cp.open(encoding="utf-8") as f:
            cache = json.load(f)
        if cache.get("version") != CACHE_VERSION:
            cache = {}
    except (OSError, ValueError):
        cache = {}
    old = cache.get("files", {})
    files, errors, n = {}, 0, 0
    mods = mod_list(folder)
    paths = list(_walk(content, [m["id"] for m in mods if m["found"]]))
    for p in paths:
        rel = p.relative_to(content).as_posix()
        try:
            st = p.stat()
        except OSError:
            continue
        hit = old.get(rel)
        if hit and hit[0] == int(st.st_mtime) and hit[1] == st.st_size:
            files[rel] = hit
        else:
            try:
                item = read_asset(p, read_file(p))
            except (AssetError, OSError, struct.error, UnicodeDecodeError, IndexError):
                item, errors = None, errors + 1
            files[rel] = [int(st.st_mtime), st.st_size, item]
        n += 1
        if progress and n % 200 == 0:
            progress(n, len(paths))
    out = {"version": CACHE_VERSION, "scanned": time.time(), "files": files, "errors": errors, "mods": mods}
    cp.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = cp.with_name(cp.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(out, f)
    tmp.replace(cp)
    return summarize(out)


class _Classes:
    """The scanned classes of a cache by class name, with values inherited from parent classes."""

    def __init__(self, cache: dict[str, Any]) -> None:
        self.by_cls: dict[str, CachedRecord] = {}
        mod_names = {m["id"]: m["name"] for m in cache.get("mods", [])}
        for rel, (_, _, item) in cache.get("files", {}).items():
            if item and item.get("cls"):
                self.by_cls.setdefault(item["cls"], dict(item, path=rel, dlc=_dlc(rel, mod_names)))

    def __contains__(self, cls: str) -> bool:
        return cls in self.by_cls

    def effective(self, cls: str, key: str, seen: tuple[str, ...] = ()) -> Any:
        """Value of KEY for CLS, following parent classes until one sets it."""
        it = self.by_cls.get(cls)
        if not it or cls in seen:
            return None
        v = it.get(key)
        if v is None and it.get("parent"):
            return self.effective(it["parent"], key, (*seen, cls))
        return v

    def root(self, cls: str) -> str:
        """The first parent of CLS that wasn't scanned ("" when the chain ends without one)."""
        seen, c = set(), cls
        while c in self.by_cls and c not in seen:
            seen.add(c)
            c = self.by_cls[c].get("parent") or ""
        return c

    def of_kind(self, kind: str | None) -> list[tuple[str, CachedRecord]]:
        """(class, item) of every class of KIND ("engram", "crate", "dino", "spawns"; None for items)."""
        return [(cls, it) for cls, it in self.by_cls.items() if (it.get("kind") or None) == kind]


def summarize(cache: dict[str, Any]) -> Summary:
    """Items with their effective recipe and stack size, and engrams with their effective level and cost.

    A value not set in a file is inherited from the parent class.
    """
    classes = _Classes(cache)
    items, names, stacks = _items(classes)
    return {
        "items": items,
        "names": names,
        "stacks": stacks,
        "engrams": _engrams(classes, names),
        "crates": _crates(classes),
        "dinos": _dinos(classes),
        "spawns": _spawns(classes),
        "scanned": cache.get("scanned"),
        "errors": cache.get("errors", 0),
        "files": len(cache.get("files", {})),
        "mods": cache.get("mods", []),
    }


def _items(classes: _Classes) -> tuple[list[ItemSummary], dict[str, str], list[StackSize]]:
    """(items with a recipe, {class: name}, stack sizes of the named items), each list sorted by name."""
    items: list[ItemSummary] = []
    names: dict[str, str] = {}
    stacks: list[StackSize] = []
    for cls, it in classes.of_kind(None):
        name = classes.effective(cls, "name")
        if name:
            names[cls] = name
            # Not set anywhere up the chain = the game's built-in default of 1 (weapons, armor, saddles…).
            st = classes.effective(cls, "stack")
            stacks.append({"cls": cls, "name": name, "dlc": it["dlc"], "stack": st if st else 1, "set": st is not None})
        recipe = classes.effective(cls, "recipe")
        if recipe:
            items.append(
                {
                    "cls": cls,
                    "name": name or cls,
                    "dlc": it["dlc"],
                    "folder": posixpath.dirname(it["path"]),
                    "recipe": recipe,
                    "own": it.get("recipe") is not None,
                }
            )
    items.sort(key=lambda x: (x["name"].lower(), x["cls"]))
    stacks.sort(key=lambda x: (x["name"].lower(), x["cls"]))
    return items, names, stacks


def _engrams(classes: _Classes, names: dict[str, str]) -> list[EngramSummary]:
    """The engrams with their effective level, points and item (named from NAMES), sorted by name."""
    engrams: list[EngramSummary] = []
    for cls, it in classes.of_kind("engram"):
        unlocks = classes.effective(cls, "item")
        if not unlocks:  # a base class, not a real engram
            continue
        level, points = classes.effective(cls, "level"), classes.effective(cls, "points")
        engrams.append(
            {
                "cls": cls,
                "name": names.get(unlocks) or _engram_name(cls),
                "item": unlocks,
                "dlc": it["dlc"],
                "level": int(level or 0),
                "points": int(points or 0),
                # False: unlocked by beating a boss, not with points
                "manual": classes.effective(cls, "manual") is not False,
            }
        )
    engrams.sort(key=lambda x: (x["name"].lower(), x["cls"]))
    return engrams


def _crates(classes: _Classes) -> list[CrateSummary]:
    """The supply crates with their loot resolved, sorted by DLC and class."""
    crates = [c for cls, it in classes.of_kind("crate") if (c := _resolve_crate(cls, it, classes))]
    crates.sort(key=lambda x: (x["dlc"], x["cls"].lower()))
    return crates


def _dinos(classes: _Classes) -> list[DinoSummary]:
    """The creatures with a name or spawn tag, sorted by name."""
    dinos: list[DinoSummary] = []
    for cls, it in classes.of_kind("dino"):
        tag, name = classes.effective(cls, "tag"), classes.effective(cls, "name")
        if tag or name:  # a creature without a tag still gets its name ("" tag: it can't have a spawn multiplier)
            dinos.append({"cls": cls, "name": name or tag, "tag": tag or "", "dlc": it["dlc"]})
    dinos.sort(key=lambda x: (x["name"].lower(), x["cls"]))
    return dinos


def _spawns(classes: _Classes) -> list[SpawnSummary]:
    """The spawn areas (classes under a spawn root) with entries, sorted by DLC and class."""
    spawns: list[SpawnSummary] = []
    for cls, it in classes.of_kind("spawns"):
        root = classes.root(cls)
        entries = classes.effective(cls, "entries")
        if entries and (root in SPAWN_ROOTS or SPAWN_MARK in root):
            limits = classes.effective(cls, "limits") or []
            spawns.append({"cls": cls, "dlc": it["dlc"], "entries": entries, "limits": limits})
    spawns.sort(key=lambda x: (x["dlc"], x["cls"].lower()))
    return spawns


CRATE_ROOTS = ("SupplyCrateBaseBP_C", "PrimalStructureItemContainer_SupplyCrate")


def _crate_sets(cls: str, classes: _Classes) -> tuple[list[CrateSet], str | None]:
    """(the crate's item sets with loot-set files filled in, the class of its missing sets file or None).

    A set whose loot-set file wasn't found keeps its own entries and gets "missing": <class>.
    """

    def from_file(ref: str, key: str) -> Any:
        """KEY ("sets" or "set") of the loot-set file REF, following its parents; None if it wasn't read."""
        return classes.effective(ref, key) if ref in classes else None

    def resolve(st: LootSet) -> CrateSet:
        """The set ST without its "ref", replaced by the loot-set file it points to when that was found."""
        ref = st.get("ref")
        own = cast("CrateSet", {k: v for k, v in st.items() if k != "ref"})
        if not ref:
            return own
        one = from_file(ref, "set")
        if one:
            return cast("CrateSet", {**{k: v for k, v in one.items() if k != "ref"}, "file": ref})
        return {**own, "missing": ref}

    sets_ref = classes.effective(cls, "setsRef")
    missing = None
    if sets_ref:
        sets = from_file(sets_ref, "sets")
        if sets is None:
            missing, sets = sets_ref, []
    else:
        sets = classes.effective(cls, "sets") or []
    extra = classes.effective(cls, "extra") or []
    return [resolve(x) for x in sets] + [resolve(x) for x in extra], missing


def _resolve_crate(cls: str, it: CachedRecord, classes: _Classes) -> CrateSummary | None:
    """A crate's normal loot with inherited values and loot-set files filled in; None for a base class or non-crate."""
    root = classes.root(cls)
    if root not in CRATE_ROOTS and not root.startswith(CRATE_PREFIXES):
        return None
    sets, missing = _crate_sets(cls, classes)
    if not sets and not missing:
        return None

    def val(k: str, default: Any) -> Any:
        v = classes.effective(cls, k)
        return default if v is None else v

    out: CrateSummary = {
        "cls": cls,
        "dlc": it["dlc"],
        "folder": posixpath.dirname(it["path"]),
        "level": val("level", 0),
        "minSets": val("minSets", 1.0),
        "maxSets": val("maxSets", 1.0),
        "setsPower": val("setsPower", 1.0),
        "noRepeat": val("noRepeat", False),
        "minQ": val("minQ", 1.0),
        "maxQ": val("maxQ", 1.0),
        "water": val("water", False),
        "sets": sets,
    }
    if missing:
        out["missing"] = missing
    return out


def _engram_name(cls: str) -> str:
    """A name for an engram whose item has none: EngramEntry_MetalWall_C -> Metal Wall."""
    base = cls.removeprefix("EngramEntry").removesuffix("_C").replace("_", " ")
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", base).strip() or cls


def load_cached(server_id: str) -> Summary | None:
    """Summary from the cache file, or None if there is none or it is from an older cache version."""
    try:
        with cache_path(server_id).open(encoding="utf-8") as f:
            cache = json.load(f)
    except (OSError, ValueError):
        return None
    return summarize(cache) if cache.get("version") == CACHE_VERSION else None


def _mods_changed(result: Summary, folder: StrPath) -> bool:
    """Whether the server's mods differ from those of the scan RESULT (other mods, or a mod downloaded since)."""
    try:
        now = mod_list(folder)
    except OSError:
        return False
    return [(m["id"], m["found"]) for m in now] != [(m["id"], m["found"]) for m in result.get("mods", [])]


class _ScanState(TypedDict, total=False):
    """A server's scan: running (with progress), or its result or error."""

    running: bool
    done: int
    total: int
    error: str
    result: Summary | None


class Scanner:
    """Background scans for the manager: one at a time per server, with progress."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.state: dict[str, _ScanState] = {}

    def get(self, sid: str, folder: StrPath, rescan: bool = False) -> dict[str, Any]:
        """Cached result for a server, or start a background scan and return its progress.

        With RESCAN, or when the server's mods changed since the last scan (other mods, or a mod downloaded since),
        start a new scan. Returns {"scanning": True, "done", "total"} while one runs.
        """
        with self.lock:
            st = self.state.get(sid)
            if st and st.get("running"):
                return {"scanning": True, "done": st["done"], "total": st["total"]}
            if not rescan:
                result = st.get("result") if st else None
                failed = bool(st and st.get("error"))
                if not result and not failed:
                    result = load_cached(sid)
                    if result:
                        self.state[sid] = {"result": result}
                # after a failed scan, keep serving what there is instead of starting over on every page refresh
                if result and (failed or not _mods_changed(result, folder)):
                    return dict(result, scanning=False)
                if failed and st:
                    return {"scanning": False, "items": [], "names": {}, "error": st["error"]}
            self.state[sid] = {"running": True, "done": 0, "total": 0}
        threading.Thread(target=self._run, args=(sid, folder), daemon=True).start()
        return {"scanning": True, "done": 0, "total": 0}

    def _run(self, sid: str, folder: StrPath) -> None:
        """Thread body: scan one server and store the result or the error."""

        def prog(done: int, total: int) -> None:
            with self.lock:
                st = self.state[sid]
                st["done"], st["total"] = done, total

        try:
            res = scan(folder, sid, prog)
            with self.lock:
                self.state[sid] = {"result": res}
        except (AssetError, OSError) as e:  # files missing or unreadable
            logger.warning("%s: game data scan failed: %s", sid, e)
            self._failed(sid, e)
        except Exception as e:  # a bug in the reader
            logger.exception("%s: game data scan failed", sid)
            self._failed(sid, e)

    def _failed(self, sid: str, e: Exception) -> None:
        """Keep a failed scan's error for the page; the old cache (if any) stays usable."""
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
        folder = Path(argv[2]).absolute()
        sid = folder.name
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
