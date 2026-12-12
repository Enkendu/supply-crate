"""Tests for gamedata.py (reading item names and normal recipes from the game files).

Game files can't be part of this repository, so the tests build small packages in the same layout as ARK's
(file version 405, legacy -3, 64-bit export size/offset, tagged properties), or as a Workshop mod's (file version
403, 32-bit export size/offset).
"""

import os
import shutil
import struct
import tempfile
import time
from pathlib import Path
from typing import Any

from supply_crate import gamedata

from .support import CheckCase, Sandbox

sandbox: Sandbox
TMP: str


def setUpModule():
    global sandbox, TMP
    sandbox = Sandbox()
    TMP = tempfile.mkdtemp()
    os.environ["ARK_MANAGER_CONFIG"] = os.path.join(TMP, "cfg")


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)
    sandbox.restore()


def fstr(s, wide=False):
    if wide:
        b = (s + "\0").encode("utf-16-le")
        return struct.pack("<i", -(len(b) // 2)) + b
    b = (s + "\0").encode("latin-1")
    return struct.pack("<i", len(b)) + b


def build(
    cls, parent, name=None, recipe=None, wide=False, extra_props=True, stack=None, engram=None, props=None, mod=False
):
    """A minimal item package: imports (parent class + resource classes), exports (class, CDO).

    MOD makes it in the layout of a Workshop mod made with the ARK dev kit (file version 403, 32-bit export fields).
    ENGRAM = (level, points, unlocked item class, can be unlocked with points) makes an engram file instead;
    None in it leaves that value out of the file.
    PROPS = [(name, kind, value)] adds any other properties; kind is int, float, bool, str, name, obj (a class name),
    objs, floats, strs, structs (a list of PROPS lists) or "struct:<StructType>" (one PROPS list).
    """
    props_in = props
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
    if engram and engram[2]:
        imports.append(("/Script/Engine", "BlueprintGeneratedClass", 0, engram[2]))
        item_idx = -len(imports)
    obj_idx = {}

    def find_objects(pl):
        for _, kind, v in pl:
            refs = [v] if kind == "obj" else v if kind == "objs" else []
            for r in refs:
                if r not in obj_idx:
                    imports.append(("/Script/Engine", "BlueprintGeneratedClass", 0, r))
                    obj_idx[r] = -len(imports)
            if kind == "structs":
                for el in v:
                    find_objects(el)
            elif kind.startswith("struct:"):
                find_objects(v)

    find_objects(props or [])

    def tag(nm, typ, payload, extra=b""):
        return fn(nm) + fn(typ) + struct.pack("<ii", len(payload), 0) + extra + payload

    def encode(pl):
        """PROPS list -> tagged properties ending in None."""
        out = b""
        for nm, kind, v in pl:
            if kind == "bool":
                out += fn(nm) + fn("BoolProperty") + struct.pack("<ii", 0, 0) + bytes([v])
            elif kind == "int":
                out += tag(nm, "IntProperty", struct.pack("<i", v))
            elif kind == "float":
                out += tag(nm, "FloatProperty", struct.pack("<f", v))
            elif kind == "str":
                out += tag(nm, "StrProperty", fstr(v))
            elif kind == "name":
                out += tag(nm, "NameProperty", fn(v))
            elif kind == "obj":
                out += tag(nm, "ObjectProperty", struct.pack("<i", obj_idx[v]))
            elif kind.startswith("struct:"):
                out += tag(nm, "StructProperty", encode(v), fn(kind[7:]))
            else:
                inner, body = {
                    "objs": ("ObjectProperty", lambda x: struct.pack("<i", obj_idx[x])),
                    "floats": ("FloatProperty", lambda x: struct.pack("<f", x)),
                    "strs": ("StrProperty", fstr),
                    "structs": ("StructProperty", encode),
                }[kind]
                out += tag(nm, "ArrayProperty", struct.pack("<i", len(v)) + b"".join(body(x) for x in v), fn(inner))
        return out + fn("None")

    props = b""
    if extra_props:
        props += tag("BlueprintTimeToCraft", "FloatProperty", struct.pack("<f", 2.0))
        props += tag("SomeVector", "StructProperty", b"\0" * 12, fn("Vector"))
    if name is not None:
        props += tag("DescriptiveNameBase", "StrProperty", fstr(name, wide))
    if stack is not None:
        props += tag("MaxItemQuantity", "IntProperty", struct.pack("<i", stack))
    if engram:
        level, points, item, manual = engram
        if level is not None:
            props += tag("RequiredCharacterLevel", "IntProperty", struct.pack("<i", level))
        if points is not None:
            props += tag("RequiredEngramPoints", "IntProperty", struct.pack("<i", points))
        if item:
            props += tag("BluePrintEntry", "ObjectProperty", struct.pack("<i", item_idx))
        if manual is not None:
            props += fn("bCanBeManuallyUnlocked") + fn("BoolProperty") + struct.pack("<ii", 0, 0) + bytes([manual])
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
    props += encode(props_in) if props_in else fn("None")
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
    exp_len = (68 if mod else 76) * 2
    data_off = eo + exp_len
    exports = [(0, -1, 0, cls, class_data), (0, 0, 0, "Default__" + cls, props)]
    exp_tab, blobs, off = b"", b"", data_off
    for c, sup, outer, nm, blob in exports:
        exp_tab += (
            struct.pack("<iii", c, sup, outer)
            + fn(nm)
            + struct.pack("<I", 0)
            + (struct.pack("<ii", len(blob), off) if mod else struct.pack("<iiii", len(blob), 0, off, 0))
        )
        exp_tab += b"\0" * (12 + 16 + 4) + struct.pack("<i", 0)
        blobs += blob
        off += len(blob)
    head = (
        struct.pack("<Iiiiii", gamedata.TAG, -3, 864, *((403, 9) if mod else (405, 10)), 0)
        + struct.pack("<i", data_off)
        + fstr("None")
        + struct.pack("<I", 0)
    )
    head += struct.pack("<iiiiii", len(names), no, 2, eo, len(imports), io)
    assert len(head) == head_len, (len(head), head_len)
    return head + name_tab + imp_tab + exp_tab + blobs


def read_item(data: bytes) -> gamedata.ItemRecord:
    """gamedata.read_item for a file that is an item (it returns None for other files)."""
    it = gamedata.read_item(data)
    assert it is not None
    return it


class ReadItemTest(CheckCase):
    """Reading one item file."""

    def test_read_item(self):
        it = read_item(
            build(
                "PrimalItemStructure_StoneWall_C",
                "PrimalItemStructure_BaseWall_C",
                "Stone Wall",
                [("PrimalItemResource_Stone_C", 40, False), ("PrimalItemResource_Wood_C", 20, True)],
            )
        )
        self.check(
            "item: class, parent, name",
            it["cls"] == "PrimalItemStructure_StoneWall_C"
            and it["parent"] == "PrimalItemStructure_BaseWall_C"
            and it["name"] == "Stone Wall",
            it,
        )
        self.check(
            "item: recipe with amounts and exact flag",
            it["recipe"] == [["PrimalItemResource_Stone_C", 40.0, False], ["PrimalItemResource_Wood_C", 20.0, True]],
            it,
        )
        it = read_item(build("PrimalItem_X_C", "PrimalItem_Base_C", "Épée ✓", None, wide=True))
        self.check(
            "item: UTF-16 name, no recipe in this file = inherited (None)",
            it["name"] == "Épée ✓" and it["recipe"] is None,
            it,
        )
        it = read_item(build("PrimalItem_Free_C", "PrimalItem_Base_C", "Free", []))
        self.check("item: empty recipe stays empty (not inherited)", it["recipe"] == [], it)
        for bad, label in ((b"nope" * 10, "not a package"), (build("A_C", "B_C", "A", [])[:60], "cut short")):
            try:
                gamedata.read_item(bad)
                self.check(f"bad file ({label}) -> AssetError", False)
            except gamedata.AssetError:
                self.check(f"bad file ({label}) -> AssetError", True)


class ReadFileTest(CheckCase):
    """Big creature files: only the tables and the class defaults are read."""

    def test_partial_read(self):
        data = build(
            "Rex_Character_BP_C",
            "Dino_Character_BP_C",
            props=[("DescriptiveName", "str", "Rex"), ("DinoNameTag", "name", "Rex")],
        )
        pkg = gamedata.read_package(data)
        cdo = next(e for e in pkg["exps"] if e["name"].startswith("Default__"))
        d = tempfile.mkdtemp()
        try:
            path = os.path.join(d, "Rex_Character_BP.uasset")
            Path(path).write_bytes(data)
            sb = Sandbox()
            try:
                sb.setattr(gamedata, "HEAD_READ", pkg["header"])  # the class defaults come after the head
                part = gamedata.read_file(path)
                skipped = [i for i in range(pkg["header"], len(data)) if not cdo["off"] <= i < cdo["off"] + cdo["size"]]
                self.check(
                    "creature file: same result as reading it all, from the head and the class defaults only",
                    gamedata.read_dino(part) == gamedata.read_dino(data)
                    and len(part) == len(data)
                    and part[cdo["off"] : cdo["off"] + cdo["size"]] == data[cdo["off"] : cdo["off"] + cdo["size"]]
                    and all(part[i] == 0 for i in skipped),
                    gamedata.read_dino(part),
                )
                sb.setattr(gamedata, "HEAD_READ", pkg["header"] - 1)
                self.check(
                    "creature file: tables longer than the head -> the whole file", gamedata.read_file(path) == data
                )
                other = os.path.join(d, "PrimalItem_X.uasset")
                Path(other).write_bytes(data)
                self.check("other files: read whole", gamedata.read_file(other) == data)
            finally:
                sb.restore()
        finally:
            shutil.rmtree(d)


srv: str
content: Path


def put(rel, data):
    p = os.path.join(content, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    Path(p).write_bytes(data)
    return p


class ScanTest(CheckCase):
    """Scanning a server folder. Each test starts with the same game files and nothing scanned yet."""

    def setUp(self):
        global srv, content
        srv = os.path.join(TMP, "Srv")
        shutil.rmtree(srv, ignore_errors=True)  # one test changes a file
        shutil.rmtree(os.path.join(os.environ["ARK_MANAGER_CONFIG"], "gamedata"), ignore_errors=True)  # the cache
        content = gamedata.content_dir(srv)
        put(
            "PrimalEarth/CoreBlueprints/Items/PrimalItemAmmo_Base.uasset",
            build("PrimalItemAmmo_Base_C", "PrimalItem_Base_C", None, None, stack=100),
        )
        put(
            "PrimalEarth/CoreBlueprints/Items/PrimalItemAmmo_ArrowBase.uasset",
            build(
                "PrimalItemAmmo_ArrowBase_C",
                "PrimalItemAmmo_Base_C",
                "Arrow",
                [("PrimalItemResource_Thatch_C", 2, False)],
            ),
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
            build(
                "PrimalItem_ModThing_C", "PrimalItem_Base_C", "Mod thing", [("PrimalItemResource_Stone_C", 1, False)]
            ),
        )
        put(
            "TestAssets/PrimalItem_Test.uasset",
            build("PrimalItem_Test_C", "PrimalItem_Base_C", "Test", [("PrimalItemResource_Stone_C", 1, False)]),
        )
        engrams = "PrimalEarth/CoreBlueprints/Engrams/"
        put(
            engrams + "EngramEntry_Arrow.uasset",
            build("EngramEntry_Arrow_C", "PrimalEngramEntry", engram=(5, 4, "PrimalItemAmmo_ArrowBase_C", None)),
        )
        put(
            engrams + "Tek/EngramEntry_TekThing.uasset",
            build("EngramEntry_TekThing_C", "PrimalEngramEntry", engram=(None, 0, "PrimalItem_TekThing_C", False)),
        )
        put(
            engrams + "EngramEntry_Base.uasset",
            build("EngramEntry_Base_C", "PrimalEngramEntry", engram=(10, 2, None, None)),
        )
        put(
            engrams + "EngramEntry_Child.uasset",
            build("EngramEntry_Child_C", "EngramEntry_Base_C", engram=(None, 7, "PrimalItemResource_Thatch_C", None)),
        )
        put(
            "ScorchedEarth/Engrams/EngramEntry_Wind.uasset",
            build("EngramEntry_Wind_C", "PrimalEngramEntry", engram=(60, 30, "PrimalItemStructure_Wind_C", True)),
        )

        def entry(items, mn=1.0, mx=1.0, weights=(), bp=False, strings=()):
            return [
                ("ItemEntryName", "str", "e"),
                ("EntryWeight", "float", 1.0),
                ("Items", "objs", list(items)),
                ("ItemClassStrings", "strs", list(strings)),
                ("ItemsWeights", "floats", list(weights)),
                ("MinQuantity", "float", mn),
                ("MaxQuantity", "float", mx),
                ("bForceBlueprint", "bool", bp),
                ("ChanceToBeBlueprintOverride", "float", 0.5 if bp else 0.0),
            ]

        def item_set(name, entries, ref=None, mn=1.0, mx=1.0):
            return [("SetName", "str", name), ("ItemEntries", "structs", entries), ("MinNumItems", "float", mn)] + (
                [("MaxNumItems", "float", mx)] + ([("ItemSetOverride", "obj", ref)] if ref else [])
            )

        crates = "PrimalEarth/Structures/"
        put(
            crates + "BuildingBases/SupplyCrateBaseBP.uasset",
            build("SupplyCrateBaseBP_C", "PrimalStructureItemContainer_SupplyCrate", props=[]),
        )
        put(
            crates + "SupplyCrate_Level03.uasset",
            build(
                "SupplyCrate_Level03_C",
                "SupplyCrateBaseBP_C",
                props=[
                    ("RequiredLevelToAccess", "int", 3),
                    ("bSetsRandomWithoutReplacement", "bool", True),
                    ("ItemSetsOverride", "obj", "LootItemSets_Drop03_C"),
                ],
            ),
        )
        put(
            "PrimalEarth/CoreBlueprints/ItemLootSets/LootItemSets_Drop03.uasset",
            build(
                "LootItemSets_Drop03_C",
                "PrimalSupplyCrateItemSets",
                props=[
                    (
                        "ItemSets",
                        "structs",
                        [item_set("Campsite", [entry(["PrimalItemResource_Thatch_C"], 5.0, 10.0)], mn=2.0, mx=2.0)],
                    )
                ],
            ),
        )
        put(
            crates + "SupplyCrate_Level03_Double.uasset",
            build(
                "SupplyCrate_Level03_Double_C",
                "SupplyCrate_Level03_C",
                props=[
                    ("MinItemSets", "float", 2.0),
                    ("MaxItemSets", "float", 2.0),
                    ("MinQualityMultiplier", "float", 2.0),
                ],
            ),
        )
        put(
            crates + "SupplyCrate_Level25.uasset",
            build(
                "SupplyCrate_Level25_C",
                "SupplyCrateBaseBP_C",
                props=[
                    ("RequiredLevelToAccess", "int", 25),
                    (
                        "ItemSets",
                        "structs",
                        [
                            item_set("", [], ref="LootItemSet_Drop25_C"),
                            item_set("Own", [entry([], strings=["PrimalItem_ModThing_C"], weights=[3.0])]),
                            item_set("Gone", [], ref="LootItemSet_Gone_C"),
                        ],
                    ),
                ],
            ),
        )
        put(
            "PrimalEarth/CoreBlueprints/ItemLootSets/LootItemSet_Drop25.uasset",
            build(
                "LootItemSet_Drop25_C",
                "PrimalSupplyCrateItemSet",
                props=[
                    (
                        "ItemSet",
                        "struct:SupplyCrateItemSet",
                        item_set(
                            "Lvl 25",
                            [
                                entry(
                                    ["PrimalItemAmmo_ArrowBase_C", "PrimalItemResource_Thatch_C"],
                                    weights=[1.0, 2.0],
                                    bp=True,
                                )
                            ],
                        ),
                    )
                ],
            ),
        )
        put(
            "Mods/Ragnarok/Structures/SupplyCrate_Rag.uasset",
            build(
                "SupplyCrate_Rag_C",
                "SupplyCrateBaseBP_C",
                props=[
                    (
                        "ItemSets",
                        "structs",
                        [
                            item_set("Rag", [entry(["PrimalItemResource_Thatch_C"])]),
                            item_set("", [], ref="Rag_LootItemSet_Ocean_C"),
                        ],
                    )
                ],
            ),
        )
        put(
            "Mods/Ragnarok/Loot/Rag_LootItemSet_Ocean.uasset",
            build(
                "Rag_LootItemSet_Ocean_C",
                "PrimalSupplyCrateItemSet",
                props=[
                    (
                        "ItemSet",
                        "struct:SupplyCrateItemSet",
                        item_set("Ocean", [entry(["PrimalItemResource_Thatch_C"])]),
                    )
                ],
            ),
        )
        dinos = "PrimalEarth/Dinos/Rex/"
        put(
            "PrimalEarth/CoreBlueprints/Dino_Character_BP.uasset",
            build("Dino_Character_BP_C", "PrimalDinoCharacter", props=[]),
        )
        put(
            dinos + "Rex_Character_BP.uasset",
            build(
                "Rex_Character_BP_C",
                "Dino_Character_BP_C",
                props=[("DescriptiveName", "str", "Rex"), ("DinoNameTag", "name", "Rex")],
            ),
        )
        put(
            dinos + "Rex_Character_BP_Aberrant.uasset",
            build(
                "Rex_Character_BP_Aberrant_C", "Rex_Character_BP_C", props=[("DescriptiveName", "str", "Aberrant Rex")]
            ),
        )
        put(
            "PrimalEarth/Dinos/Euryp/Euryp_Character.uasset",
            build("Euryp_Character_C", "PrimalDinoCharacter", props=[("DescriptiveName", "str", "Eurypterid")]),
        )
        spawners = "PrimalEarth/CoreBlueprints/Spawners/"
        put(
            spawners + "DinoSpawnEntriesBeach.uasset",
            build(
                "DinoSpawnEntriesBeach_C",
                "NPCSpawnEntriesContainer",
                props=[
                    (
                        "NPCSpawnEntries",
                        "structs",
                        [
                            [
                                ("AnEntryName", "str", "Rexes"),
                                ("NPCsToSpawn", "objs", ["Rex_Character_BP_C", "Rex_Character_BP_C"]),
                                ("NPCsSpawnOffsets", "structs", [[("X", "float", 1.0)]]),
                                ("NPCsToSpawnPercentageChance", "floats", [1.0, 0.5]),
                                ("EntryWeight", "float", 0.25),
                            ],
                            [("AnEntryName", "str", "Mod"), ("NPCsToSpawnStrings", "strs", ["Mod_Character_BP_C"])],
                        ],
                    ),
                    (
                        "NPCSpawnLimits",
                        "structs",
                        [
                            [
                                ("NPCClass", "obj", "Rex_Character_BP_C"),
                                ("MaxPercentageOfDesiredNumToAllow", "float", 0.1),
                            ]
                        ],
                    ),
                ],
            ),
        )
        put(
            spawners + "DinoSpawnEntriesBeach_PGM.uasset",
            build("DinoSpawnEntriesBeach_PGM_C", "DinoSpawnEntriesBeach_C", props=[]),
        )
        put(crates + "SupplyCrateEmitter.uasset", build("SupplyCrateEmitter_C", "PrimalEmitterSpawnable", props=[]))
        put("PrimalEarth/CoreBlueprints/Items/PrimalItem_Broken.uasset", b"\xc1\x83\x2a\x9e" + b"\xff" * 40)
        put("PrimalEarth/CoreBlueprints/Items/NotAnItem.uasset", build("Something_C", "Base_C", "x", []))

    def test_1_scan(self):
        res = gamedata.scan(srv, "Srv")
        by = {i["cls"]: i for i in res["items"]}
        self.check(
            "scan: craftable items found, sorted by name",
            [i["name"] for i in res["items"]] == ["Arrow", "Arrow", "Wind Turbine"],
            [i["name"] for i in res["items"]],
        )
        self.check(
            "scan: recipe inherited from the parent class",
            by["PrimalItemAmmo_ArrowChild_C"]["recipe"] == [["PrimalItemResource_Thatch_C", 2.0, False]]
            and by["PrimalItemAmmo_ArrowChild_C"]["own"] is False,
        )
        self.check("scan: name inherited too", by["PrimalItemAmmo_ArrowChild_C"]["name"] == "Arrow")
        self.check(
            "scan: expansion label",
            by["PrimalItemStructure_Wind_C"]["dlc"] == "Scorched Earth"
            and by["PrimalItemAmmo_ArrowBase_C"]["dlc"] == "",
        )
        self.check(
            "scan: Mods and test folders skipped", "PrimalItem_ModThing_C" not in by and "PrimalItem_Test_C" not in by
        )
        self.check(
            "scan: resource names known (not craftable)",
            res["names"].get("PrimalItemResource_Thatch_C") == "Thatch" and "PrimalItemResource_Thatch_C" not in by,
        )
        self.check("scan: broken file counted, not fatal", res["errors"] == 1, res["errors"])
        self.check(
            "scan: only item, engram, crate, loot-set, creature and spawn files read", res["files"] == 27, res["files"]
        )
        st = {x["cls"]: x for x in res["stacks"]}
        self.check(
            "stacks: own value",
            st["PrimalItemResource_Thatch_C"]["stack"] == 200 and st["PrimalItemResource_Thatch_C"]["set"],
        )
        self.check(
            "stacks: inherited two levels up (arrow child -> arrow base -> ammo base)",
            st["PrimalItemAmmo_ArrowChild_C"]["stack"] == 100,
            st.get("PrimalItemAmmo_ArrowChild_C"),
        )
        self.check(
            "stacks: not set anywhere = 1 (the game's default)",
            st["PrimalItem_WeaponPick_C"]["stack"] == 1 and st["PrimalItem_WeaponPick_C"]["set"] is False,
        )
        self.check("stacks: only named items listed", "PrimalItemAmmo_Base_C" not in st)
        self.check("stacks: engrams aren't items", not any(x.startswith("EngramEntry") for x in st))
        en = {x["cls"]: x for x in res["engrams"]}
        self.check(
            "engrams: level, points cost and unlocked item, named after the item",
            en.get("EngramEntry_Arrow_C")
            == {
                "cls": "EngramEntry_Arrow_C",
                "name": "Arrow",
                "item": "PrimalItemAmmo_ArrowBase_C",
                "dlc": "",
                "level": 5,
                "points": 4,
                "manual": True,
            },
            en.get("EngramEntry_Arrow_C"),
        )
        self.check(
            "engrams: boss-unlocked (Tek), level not set = 0, unnamed item = name from the class",
            en["EngramEntry_TekThing_C"]["manual"] is False
            and en["EngramEntry_TekThing_C"]["level"] == 0
            and en["EngramEntry_TekThing_C"]["name"] == "Tek Thing",
            en["EngramEntry_TekThing_C"],
        )
        self.check(
            "engrams: level inherited from the parent engram, own points kept",
            en["EngramEntry_Child_C"]["level"] == 10 and en["EngramEntry_Child_C"]["points"] == 7,
            en["EngramEntry_Child_C"],
        )
        cr = {x["cls"]: x for x in res["crates"]}
        self.check(
            "crates: real crates only (no base class, no emitter)",
            sorted(cr)
            == ["SupplyCrate_Level03_C", "SupplyCrate_Level03_Double_C", "SupplyCrate_Level25_C", "SupplyCrate_Rag_C"],
            sorted(cr),
        )
        c3 = cr["SupplyCrate_Level03_C"]
        self.check(
            "crates: sets from the crate's loot-set file, with entries, items and quantities",
            c3["level"] == 3
            and c3["noRepeat"] is True
            and [x["name"] for x in c3["sets"]] == ["Campsite"]
            and c3["sets"][0]["min"] == 2.0
            and c3["sets"][0]["entries"][0]["items"] == ["PrimalItemResource_Thatch_C"]
            and (c3["sets"][0]["entries"][0]["minQty"], c3["sets"][0]["entries"][0]["maxQty"]) == (5.0, 10.0),
            c3,
        )
        d = cr["SupplyCrate_Level03_Double_C"]
        self.check(
            "crates: a Double crate inherits level and sets, keeps its own set count and quality",
            d["level"] == 3
            and d["sets"] == c3["sets"]
            and d["minSets"] == 2.0
            and d["minQ"] == 2.0
            and d["maxQ"] == 1.0,
            d,
        )
        c25 = cr["SupplyCrate_Level25_C"]["sets"]
        self.check(
            "crates: a set replaced by its own loot-set file",
            c25[0]["name"] == "Lvl 25"
            and c25[0]["file"] == "LootItemSet_Drop25_C"
            and c25[0]["entries"][0]["items"] == ["PrimalItemAmmo_ArrowBase_C", "PrimalItemResource_Thatch_C"]
            and c25[0]["entries"][0]["weights"] == [1.0, 2.0]
            and c25[0]["entries"][0]["bp"] is True
            and c25[0]["entries"][0]["bpChance"] == 0.5,
            c25[0],
        )
        self.check(
            "crates: items by class name (ItemClassStrings) and their weights",
            c25[1]["entries"][0]["items"] == ["PrimalItem_ModThing_C"] and c25[1]["entries"][0]["weights"] == [3.0],
            c25[1],
        )
        self.check(
            "crates: official maps in Mods are read and labelled with the map",
            cr["SupplyCrate_Rag_C"]["dlc"] == "Ragnarok" and cr["SupplyCrate_Rag_C"]["sets"][1].get("name") == "Ocean",
            cr["SupplyCrate_Rag_C"],
        )
        self.check(
            "crates: a loot-set file that wasn't found is reported", c25[2].get("missing") == "LootItemSet_Gone_C"
        )
        dn: dict[str, dict[str, Any]] = {x["cls"]: dict(x) for x in res["dinos"]}
        self.check(
            "dinos: name and tag; a variant inherits the tag; the base class without a tag isn't listed",
            dn.get("Rex_Character_BP_C") == {"cls": "Rex_Character_BP_C", "name": "Rex", "tag": "Rex", "dlc": ""}
            and dn.get("Rex_Character_BP_Aberrant_C", {}).get("tag") == "Rex"
            and dn["Rex_Character_BP_Aberrant_C"]["name"] == "Aberrant Rex"
            and "Dino_Character_BP_C" not in dn
            and dn.get("Euryp_Character_C") == {"cls": "Euryp_Character_C", "name": "Eurypterid", "tag": "", "dlc": ""},
            res["dinos"],
        )
        sp: dict[str, dict[str, Any]] = {x["cls"]: dict(x) for x in res["spawns"]}
        beach = sp.get("DinoSpawnEntriesBeach_C") or {}
        self.check(
            "spawns: entries (group, chances, weight), creatures by class name, and limits",
            beach.get("entries")
            == [
                {"name": "Rexes", "weight": 0.25, "dinos": ["Rex_Character_BP_C"] * 2, "chances": [1.0, 0.5]},
                {"name": "Mod", "weight": 1.0, "dinos": ["Mod_Character_BP_C"], "chances": []},
            ]
            and beach.get("limits") == [{"dino": "Rex_Character_BP_C", "max": 0.1}],
            beach,
        )
        self.check(
            "spawns: a child area inherits its parent's entries",
            sp.get("DinoSpawnEntriesBeach_PGM_C", {}).get("entries") == beach.get("entries"),
            sorted(sp),
        )
        self.check("crates: aren't items or engrams", not any(x.startswith("Supply") for x in st) and len(en) == 4)
        self.check("engrams: a base class without an item isn't listed", "EngramEntry_Base_C" not in en)
        self.check("engrams: expansion label", en["EngramEntry_Wind_C"]["dlc"] == "Scorched Earth")
        self.check(
            "engrams: sorted by name",
            [x["name"] for x in res["engrams"]] == ["Arrow", "Tek Thing", "Thatch", "Wind Turbine"],
            [x["name"] for x in res["engrams"]],
        )
        self.check("cache: written to the config folder", os.path.isfile(gamedata.cache_path("Srv")))

    def test_2_cache(self):
        gamedata.scan(srv, "Srv")  # the first scan fills the cache
        calls = []
        orig = gamedata.read_item

        def counting_read_item(data):
            calls.append(1)
            return orig(data)

        gamedata.read_item = counting_read_item
        self.addCleanup(setattr, gamedata, "read_item", orig)
        gamedata.scan(srv, "Srv")
        self.check(
            "cache: unchanged files not re-read (broken ones neither, until they change)", len(calls) == 0, len(calls)
        )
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
        res = gamedata.scan(srv, "Srv")
        self.check(
            "cache: a changed file is read again (game update)",
            len(calls) == 1
            and {i["cls"]: i for i in res["items"]}["PrimalItemAmmo_ArrowChild_C"]["recipe"][0][1] == 3.0,
            len(calls),
        )
        self.check(
            "load_cached returns the summary",
            bool((cached := gamedata.load_cached("Srv")) and cached["items"]) and gamedata.load_cached("Nope") is None,
        )
        try:
            gamedata.scan(os.path.join(TMP, "NoGame"), "NoGame")
            self.check("scan without game files -> readable error", False)
        except gamedata.AssetError as e:
            self.check("scan without game files -> readable error", "start it once" in str(e))

    def test_3_background_scanner(self):
        sc = gamedata.Scanner()  # nothing cached yet (setUp)
        first = sc.get("Srv", srv)
        self.check("scanner: first call starts a scan", first["scanning"] is True)
        for _ in range(100):
            r = sc.get("Srv", srv)
            if not r["scanning"]:
                break
            time.sleep(0.05)
        self.check("scanner: result comes back", r["scanning"] is False and len(r["items"]) == 3, r.get("items"))
        self.check("scanner: second call served from memory", sc.get("Srv", srv)["scanning"] is False)
        self.check("scanner: rescan on request", sc.get("Srv", srv, rescan=True)["scanning"] is True)
        for _ in range(100):
            if not sc.get("Srv", srv)["scanning"]:
                break
            time.sleep(0.05)
        with self.assertLogs("supply_crate.gamedata", "WARNING") as logs:
            r = sc.get("Srv2", os.path.join(TMP, "NoGame"))
            for _ in range(100):
                if not sc.get("Srv2", os.path.join(TMP, "NoGame"))["scanning"]:
                    break
                time.sleep(0.05)
        self.check("scanner: error kept for the page", "start it once" in (sc.error("Srv2") or ""))
        self.check("scanner: error logged as a warning", "Srv2: game data scan failed" in logs.output[0], logs.output)
        r = sc.get("Srv2", os.path.join(TMP, "NoGame"))
        self.check(
            "scanner: no new scan after an error (until rescan)",
            r["scanning"] is False and "start it once" in r.get("error", ""),
            r,
        )


class ModScanTest(CheckCase):
    """A server's Workshop mods: read when the server loads them, labelled with the mod's name, game classes first."""

    def setUp(self):
        self.srv = Path(TMP, "ModSrv")
        shutil.rmtree(self.srv, ignore_errors=True)  # one test downloads a mod
        self.content = gamedata.content_dir(self.srv)
        self.content.mkdir(parents=True, exist_ok=True)
        self.mods = self.content / "Mods"

        def add(rel, data):
            p = self.content / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)

        add(
            "PrimalEarth/Resources/PrimalItemResource_Stone.uasset",
            build("PrimalItemResource_Stone_C", "PrimalItemResourceGeneric_C", "Stone", None, stack=100),
        )
        add(
            "Mods/456/Stairs/PrimalItemStructure_Stairs.uasset",
            build(
                "PrimalItemStructure_Stairs_C",
                "PrimalItemStructure_BaseFloor_C",
                "Metal Stairs",
                [("PrimalItemResource_Stone_C", 30, False)],
                mod=True,
            ),
        )
        add(  # a mod's class of the same name as the game's: the game's is used
            "Mods/456/PrimalItemResource_Stone.uasset",
            build("PrimalItemResource_Stone_C", "PrimalItemResourceGeneric_C", "Mod stone", None, stack=9, mod=True),
        )
        add(
            "Mods/456/EngramEntry_Stairs.uasset",
            build(
                "EngramEntry_Stairs_C",
                "PrimalEngramEntry",
                engram=(20, 8, "PrimalItemStructure_Stairs_C", True),
                mod=True,
            ),
        )
        add("Mods/456/mod.info", fstr("StairsMod") + struct.pack("<i", 0))
        add(  # a mod the server no longer loads
            "Mods/321/PrimalItem_Old.uasset",
            build("PrimalItem_Old_C", "PrimalItem_Base_C", "Old", [("PrimalItemResource_Stone_C", 1, False)], mod=True),
        )
        self.set_mods("456, 999")

    def set_mods(self, ids):
        (self.srv / "server.env").write_text(f"GAME_MOD_IDS={ids}\n")

    def test_mods(self):
        res = gamedata.scan(self.srv, "ModSrv")
        items = {i["cls"]: i for i in res["items"]}
        self.check(
            "the server's mods listed, with names; one not downloaded yet",
            res["mods"]
            == [{"id": "456", "name": "StairsMod", "found": True}, {"id": "999", "name": "Mod 999", "found": False}],
            res["mods"],
        )
        stairs = items.get("PrimalItemStructure_Stairs_C")
        self.check(
            "mod item read (dev kit layout), labelled with the mod",
            stairs is not None and stairs["name"] == "Metal Stairs" and stairs["dlc"] == "StairsMod",
            stairs,
        )
        self.check(
            "a mod's engram too", any(e["cls"] == "EngramEntry_Stairs_C" for e in res["engrams"]), res["engrams"]
        )
        stone = {x["cls"]: x for x in res["stacks"]}["PrimalItemResource_Stone_C"]
        self.check("game class wins over a mod's of the same name", stone["stack"] == 100 and stone["dlc"] == "", stone)
        self.check("a mod the server doesn't load is skipped", "PrimalItem_Old_C" not in items)

    def test_scanner_follows_the_mods(self):
        sc = gamedata.Scanner()

        def wait():
            for _ in range(200):
                r = sc.get("ModSrv", self.srv)
                if not r["scanning"]:
                    return r
                time.sleep(0.05)
            raise AssertionError("scan didn't finish")

        sc.get("ModSrv", self.srv, rescan=True)
        wait()
        self.check("same mods: served as it is", sc.get("ModSrv", self.srv)["scanning"] is False)
        self.set_mods("")
        self.check("other mods: read again", sc.get("ModSrv", self.srv)["scanning"] is True)
        r = wait()
        self.check(
            "no mods: no mod items", r["mods"] == [] and "PrimalItemStructure_Stairs_C" not in r["names"], r["mods"]
        )
        self.set_mods("456")
        wait()
        (self.mods / "999").mkdir()
        self.set_mods("456,999")
        sc.get("ModSrv", self.srv)
        r = wait()
        self.check("a mod downloaded since: read again", [m["found"] for m in r["mods"]] == [True, True], r["mods"])


class RealSampleFilesTest(CheckCase):
    """Real game files, only on a machine that has them (ARK_SAMPLE_ASSETS); never part of the repository."""

    def test_real_files(self):
        samples = os.environ.get("ARK_SAMPLE_ASSETS")
        if not (samples and os.path.isdir(samples)):
            self.skipTest("ARK_SAMPLE_ASSETS isn't set to a folder of game files")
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
                self.check(f"real file {fn_}: stack {want}", read_item(Path(p).read_bytes())["stack"] == want)
        for fn_, (nm, rec) in expect.items():
            p = os.path.join(samples, fn_)
            if os.path.isfile(p):
                it = read_item(Path(p).read_bytes())
                self.check(f"real file {fn_}", it["name"] == nm and it["recipe"] == rec, it)
