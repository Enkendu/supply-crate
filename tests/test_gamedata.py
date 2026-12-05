#!/usr/bin/env python3
"""Tests for gamedata.py (reading item names and normal recipes from the game files).

    python3 tests/test_gamedata.py

Game files can't be part of this repository, so the tests build small packages in the same layout as ARK's
(file version 405, legacy -3, 64-bit export size/offset, tagged properties).
"""

import os
import shutil
import struct
import sys
import tempfile
import time
from pathlib import Path

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp()
os.environ["ARK_MANAGER_CONFIG"] = os.path.join(TMP, "cfg")
sys.path.insert(0, REPO)
from supply_crate import gamedata as G

fails = 0


def check(name, ok, extra=""):
    global fails
    print(("PASS " if ok else "FAIL ") + name + (f"  [{extra}]" if extra and not ok else ""))
    fails += 0 if ok else 1


def fstr(s, wide=False):
    if wide:
        b = (s + "\0").encode("utf-16-le")
        return struct.pack("<i", -(len(b) // 2)) + b
    b = (s + "\0").encode("latin-1")
    return struct.pack("<i", len(b)) + b


def build(cls, parent, name=None, recipe=None, wide=False, extra_props=True, stack=None):
    """A minimal item package: imports (parent class + resource classes), exports (class, CDO)."""
    names = []

    def n(x):
        if x not in names:
            names.append(x)
        return names.index(x)

    def fn(x):
        return struct.pack("<ii", n(x), 0)

    imports = [("/Script/Engine", "BlueprintGeneratedClass", 0, parent)]
    res_idx = {}
    for r, _, _ in recipe or []:
        if r not in res_idx:
            imports.append(("/Script/Engine", "BlueprintGeneratedClass", 0, r))
            res_idx[r] = -len(imports)

    def tag(nm, typ, payload, extra=b""):
        return fn(nm) + fn(typ) + struct.pack("<ii", len(payload), 0) + extra + payload

    props = b""
    if extra_props:
        props += tag("BlueprintTimeToCraft", "FloatProperty", struct.pack("<f", 2.0))
        props += tag("SomeVector", "StructProperty", b"\0" * 12, fn("Vector"))
    if name is not None:
        props += tag("DescriptiveNameBase", "StrProperty", fstr(name, wide))
    if stack is not None:
        props += tag("MaxItemQuantity", "IntProperty", struct.pack("<i", stack))
    if recipe is not None:
        body = struct.pack("<i", len(recipe))
        for r, amt, exact in recipe:
            el = tag("BaseResourceRequirement", "FloatProperty", struct.pack("<f", amt))
            el += tag("ResourceItemType", "ObjectProperty", struct.pack("<i", res_idx[r]))
            el += (
                fn("bCraftingRequireExactResourceType")
                + fn("BoolProperty")
                + struct.pack("<ii", 0, 0)
                + bytes([1 if exact else 0])
            )
            body += el + fn("None")
        props += tag("BaseCraftingResourceRequirements", "ArrayProperty", body, fn("StructProperty"))
    props += fn("None")
    class_data = fn("None")
    for x in (
        "None",
        "BlueprintGeneratedClass",
        "/Script/Engine",
        "StrProperty",
        "FloatProperty",
        "ObjectProperty",
        "BoolProperty",
        "ArrayProperty",
        "StructProperty",
        "Vector",
        "IntProperty",
        cls,
        "Default__" + cls,
    ):
        n(x)
    for imp in imports:  # every name must be in the table before it is written
        for x in (imp[0], imp[1], imp[3]):
            n(x)
    head_len = 4 * 7 + len(fstr("None")) + 4 + 4 * 6
    name_tab = b"".join(fstr(x) for x in names)
    imp_tab = b"".join(fn(a) + fn(b) + struct.pack("<i", c) + fn(d) for a, b, c, d in imports)
    no = head_len
    io = no + len(name_tab)
    eo = io + len(imp_tab)
    exp_len = 76 * 2
    data_off = eo + exp_len
    exports = [(0, -1, 0, cls, class_data), (0, 0, 0, "Default__" + cls, props)]
    exp_tab, blobs, off = b"", b"", data_off
    for c, sup, outer, nm, blob in exports:
        exp_tab += (
            struct.pack("<iii", c, sup, outer)
            + fn(nm)
            + struct.pack("<I", 0)
            + struct.pack("<iiii", len(blob), 0, off, 0)
        )
        exp_tab += b"\0" * (12 + 16 + 4) + struct.pack("<i", 0)
        blobs += blob
        off += len(blob)
    head = (
        struct.pack("<Iiiiii", G.TAG, -3, 864, 405, 10, 0)
        + struct.pack("<i", data_off)
        + fstr("None")
        + struct.pack("<I", 0)
    )
    head += struct.pack("<iiiiii", len(names), no, 2, eo, len(imports), io)
    assert len(head) == head_len, (len(head), head_len)
    return head + name_tab + imp_tab + exp_tab + blobs


# 1. reading one item
it = G.read_item(
    build(
        "PrimalItemStructure_StoneWall_C",
        "PrimalItemStructure_BaseWall_C",
        "Stone Wall",
        [("PrimalItemResource_Stone_C", 40, False), ("PrimalItemResource_Wood_C", 20, True)],
    )
)
check(
    "item: class, parent, name",
    it["cls"] == "PrimalItemStructure_StoneWall_C"
    and it["parent"] == "PrimalItemStructure_BaseWall_C"
    and it["name"] == "Stone Wall",
    it,
)
check(
    "item: recipe with amounts and exact flag",
    it["recipe"] == [["PrimalItemResource_Stone_C", 40.0, False], ["PrimalItemResource_Wood_C", 20.0, True]],
    it,
)
it = G.read_item(build("PrimalItem_X_C", "PrimalItem_Base_C", "Épée ✓", None, wide=True))
check(
    "item: UTF-16 name, no recipe in this file = inherited (None)", it["name"] == "Épée ✓" and it["recipe"] is None, it
)
it = G.read_item(build("PrimalItem_Free_C", "PrimalItem_Base_C", "Free", []))
check("item: empty recipe stays empty (not inherited)", it["recipe"] == [], it)
for bad, label in ((b"nope" * 10, "not a package"), (build("A_C", "B_C", "A", [])[:60], "cut short")):
    try:
        G.read_item(bad)
        check(f"bad file ({label}) -> AssetError", False)
    except G.AssetError:
        check(f"bad file ({label}) -> AssetError", True)

# 2. scanning a server folder
srv = os.path.join(TMP, "Srv")
content = G.content_dir(srv)


def put(rel, data):
    p = os.path.join(content, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    Path(p).write_bytes(data)
    return p


put(
    "PrimalEarth/CoreBlueprints/Items/PrimalItemAmmo_Base.uasset",
    build("PrimalItemAmmo_Base_C", "PrimalItem_Base_C", None, None, stack=100),
)
put(
    "PrimalEarth/CoreBlueprints/Items/PrimalItemAmmo_ArrowBase.uasset",
    build("PrimalItemAmmo_ArrowBase_C", "PrimalItemAmmo_Base_C", "Arrow", [("PrimalItemResource_Thatch_C", 2, False)]),
)
put(
    "PrimalEarth/CoreBlueprints/Items/PrimalItem_WeaponPick.uasset",
    build("PrimalItem_WeaponPick_C", "PrimalItemWeaponGeneric_C", "Pick", None),
)
put(
    "PrimalEarth/CoreBlueprints/Items/PrimalItemAmmo_ArrowChild.uasset",
    build("PrimalItemAmmo_ArrowChild_C", "PrimalItemAmmo_ArrowBase_C", None, None),
)
put(
    "PrimalEarth/CoreBlueprints/Resources/PrimalItemResource_Thatch.uasset",
    build("PrimalItemResource_Thatch_C", "PrimalItemResourceGeneric_C", "Thatch", None, stack=200),
)
put(
    "ScorchedEarth/Items/PrimalItemStructure_Wind.uasset",
    build(
        "PrimalItemStructure_Wind_C",
        "PrimalItemStructureGeneric_C",
        "Wind Turbine",
        [("PrimalItemResource_MetalIngot_C", 120, False)],
    ),
)
put(
    "Mods/123/PrimalItem_ModThing.uasset",
    build("PrimalItem_ModThing_C", "PrimalItem_Base_C", "Mod thing", [("PrimalItemResource_Stone_C", 1, False)]),
)
put(
    "TestAssets/PrimalItem_Test.uasset",
    build("PrimalItem_Test_C", "PrimalItem_Base_C", "Test", [("PrimalItemResource_Stone_C", 1, False)]),
)
put("PrimalEarth/CoreBlueprints/Items/PrimalItem_Broken.uasset", b"\xc1\x83\x2a\x9e" + b"\xff" * 40)
put("PrimalEarth/CoreBlueprints/Items/NotAnItem.uasset", build("Something_C", "Base_C", "x", []))
res = G.scan(srv, "Srv")
by = {i["cls"]: i for i in res["items"]}
check(
    "scan: craftable items found, sorted by name",
    [i["name"] for i in res["items"]] == ["Arrow", "Arrow", "Wind Turbine"],
    [i["name"] for i in res["items"]],
)
check(
    "scan: recipe inherited from the parent class",
    by["PrimalItemAmmo_ArrowChild_C"]["recipe"] == [["PrimalItemResource_Thatch_C", 2.0, False]]
    and by["PrimalItemAmmo_ArrowChild_C"]["own"] is False,
)
check("scan: name inherited too", by["PrimalItemAmmo_ArrowChild_C"]["name"] == "Arrow")
check(
    "scan: expansion label",
    by["PrimalItemStructure_Wind_C"]["dlc"] == "Scorched Earth" and by["PrimalItemAmmo_ArrowBase_C"]["dlc"] == "",
)
check("scan: Mods and test folders skipped", "PrimalItem_ModThing_C" not in by and "PrimalItem_Test_C" not in by)
check(
    "scan: resource names known (not craftable)",
    res["names"].get("PrimalItemResource_Thatch_C") == "Thatch" and "PrimalItemResource_Thatch_C" not in by,
)
check("scan: broken file counted, not fatal", res["errors"] == 1, res["errors"])
check("scan: only PrimalItem* files read", res["files"] == 7, res["files"])
st = {x["cls"]: x for x in res["stacks"]}
check(
    "stacks: own value", st["PrimalItemResource_Thatch_C"]["stack"] == 200 and st["PrimalItemResource_Thatch_C"]["set"]
)
check(
    "stacks: inherited two levels up (arrow child -> arrow base -> ammo base)",
    st["PrimalItemAmmo_ArrowChild_C"]["stack"] == 100,
    st.get("PrimalItemAmmo_ArrowChild_C"),
)
check(
    "stacks: not set anywhere = 1 (the game's default)",
    st["PrimalItem_WeaponPick_C"]["stack"] == 1 and st["PrimalItem_WeaponPick_C"]["set"] is False,
)
check("stacks: only named items listed", "PrimalItemAmmo_Base_C" not in st)
check("cache: written to the config folder", os.path.isfile(G.cache_path("Srv")))
# cache reuse: unchanged files aren't read again
calls = []
orig = G.read_item
G.read_item = lambda data: (calls.append(1), orig(data))[1]
G.scan(srv, "Srv")
check("cache: unchanged files not re-read (broken ones neither, until they change)", len(calls) == 0, len(calls))
p = put(
    "PrimalEarth/CoreBlueprints/Items/PrimalItemAmmo_ArrowBase.uasset",
    build(
        "PrimalItemAmmo_ArrowBase_C",
        "PrimalItemAmmo_Base_C",
        "Arrow",
        [("PrimalItemResource_Thatch_C", 3, False), ("PrimalItemResource_Fibers_C", 1, False)],
    ),
)
os.utime(p, (time.time() + 5, time.time() + 5))
calls.clear()
res = G.scan(srv, "Srv")
G.read_item = orig
check(
    "cache: a changed file is read again (game update)",
    len(calls) == 1 and {i["cls"]: i for i in res["items"]}["PrimalItemAmmo_ArrowChild_C"]["recipe"][0][1] == 3.0,
    len(calls),
)
check("load_cached returns the summary", G.load_cached("Srv")["items"] and G.load_cached("Nope") is None)
try:
    G.scan(os.path.join(TMP, "NoGame"), "NoGame")
    check("scan without game files -> readable error", False)
except G.AssetError as e:
    check("scan without game files -> readable error", "start it once" in str(e))

# 3. background scanner
sc = G.Scanner()
shutil.rmtree(os.path.join(os.environ["ARK_MANAGER_CONFIG"], "gamedata"))
first = sc.get("Srv", srv)
check("scanner: first call starts a scan", first["scanning"] is True)
for _ in range(100):
    r = sc.get("Srv", srv)
    if not r["scanning"]:
        break
    time.sleep(0.05)
check("scanner: result comes back", r["scanning"] is False and len(r["items"]) == 3, r.get("items"))
check("scanner: second call served from memory", sc.get("Srv", srv)["scanning"] is False)
check("scanner: rescan on request", sc.get("Srv", srv, rescan=True)["scanning"] is True)
for _ in range(100):
    if not sc.get("Srv", srv)["scanning"]:
        break
    time.sleep(0.05)
r = sc.get("Srv2", os.path.join(TMP, "NoGame"))
for _ in range(100):
    if not sc.get("Srv2", os.path.join(TMP, "NoGame"))["scanning"]:
        break
    time.sleep(0.05)
check("scanner: error kept for the page", "start it once" in (sc.error("Srv2") or ""))
r = sc.get("Srv2", os.path.join(TMP, "NoGame"))
check(
    "scanner: no new scan after an error (until rescan)",
    r["scanning"] is False and "start it once" in r.get("error", ""),
    r,
)

# 4. real sample files (only on a machine that has them; never part of the repository)
samples = os.environ.get("ARK_SAMPLE_ASSETS")
if samples and os.path.isdir(samples):
    expect = {
        "PrimalItemStructure_StoneWall.uasset": (
            "Stone Wall",
            [
                ["PrimalItemResource_Stone_C", 40.0, False],
                ["PrimalItemResource_Wood_C", 20.0, False],
                ["PrimalItemResource_Thatch_C", 15.0, False],
            ],
        ),
        "PrimalItemAmmo_AdvancedBullet.uasset": (
            "Advanced Bullet",
            [["PrimalItemResource_MetalIngot_C", 1.0, False], ["PrimalItemResource_Gunpowder_C", 3.0, False]],
        ),
    }
    for fn_, want in (("PrimalItemAmmo_Base.uasset", 100), ("PrimalItemResourceGeneric.uasset", 100)):
        p = os.path.join(samples, fn_)
        if os.path.isfile(p):
            check(f"real file {fn_}: stack {want}", G.read_item(Path(p).read_bytes())["stack"] == want)
    for fn_, (nm, rec) in expect.items():
        p = os.path.join(samples, fn_)
        if os.path.isfile(p):
            it = G.read_item(Path(p).read_bytes())
            check(f"real file {fn_}", it["name"] == nm and it["recipe"] == rec, it)

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'ALL PASSED' if not fails else f'{fails} FAILED'}")
sys.exit(1 if fails else 0)
