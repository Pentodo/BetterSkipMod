"""Build Better Skip Mod Fluffy Mod Manager suite using the SkipOrphanage chapter-scene-replacement method.

Produces 3 conflict-free Fluffy mod folders inside this directory:
  1. Better Skip Mod                       (main mod: skips Chap1_00 + Chap1_01 -> Chap1_10, grants 1x Green Herb + 2x Antique Coins)
  2. Better Skip Mod - Skip Leon Intro     (Fluffy AddonFor main mod: skips Chap1_10 -> Chap3_01, preserves Leon's starting gear + street collectibles)
  3. Better Skip Mod - Skip Orphanage      (Fluffy AddonFor main mod: skips FF_02 using Kussy's SkipOrphanage files, no maingame.scn.21 edit)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import struct
import uuid
import zipfile
from pathlib import Path

VERSION = "1.0.2"
HOMEPAGE = "https://www.nexusmods.com/games/residentevilrequiem/mods/3570"
CATEGORY = "!Other > RE Framework"
ROOT = Path(__file__).resolve().parent
WORKSPACE = ROOT.parent
SKIP_ORPHANAGE_SRC = WORKSPACE / "SkipOrphanageLMD_b2d11f78" / "SkipOrphanage" / "natives" / "stm"

SCHEMA: dict = {}
TYPES_BY_NAME: dict[str, tuple[int, int, dict]] = {}


def init_schema(schema_path: Path) -> None:
    if not schema_path.is_file():
        raise FileNotFoundError(
            f"RSZ schema file not found: {schema_path}\n"
            "Pass --schema path/to/rszre9.json or set the RE9_SCHEMA_PATH environment variable."
        )
    global SCHEMA
    with schema_path.open("r", encoding="utf-8") as f:
        SCHEMA = json.load(f)
    TYPES_BY_NAME.clear()
    for h, info in SCHEMA.items():
        name = info.get("name")
        if name:
            TYPES_BY_NAME[name] = (int(h, 16), int(info["crc"], 16), info)


def load_orphanage_sources(skip_orphanage_arg: str | None, m3: Path) -> tuple[bytes, bytes]:
    candidates = []
    if skip_orphanage_arg:
        candidates.append(Path(skip_orphanage_arg))
    env_src = os.environ.get("SKIP_ORPHANAGE_SRC")
    if env_src:
        candidates.append(Path(env_src))
    candidates.append(SKIP_ORPHANAGE_SRC)

    for src_root in candidates:
        ff02_path = src_root / "gameassets" / "content" / "maingame" / "scene" / "chap_orphanage_skip.scn.21"
        orph_path = src_root / "leveldesign" / "chapter" / "ff_02" / "orphanage_skip.scn.21"
        if ff02_path.is_file() and orph_path.is_file():
            return ff02_path.read_bytes(), orph_path.read_bytes()

    fallback_ff02 = m3 / "natives/stm/gameassets/content/maingame/scene/ff_02.scn.21"
    fallback_orph = m3 / "natives/stm/leveldesign/chapter/ff_02/orphanage_skip.scn.21"
    if fallback_ff02.is_file() and fallback_orph.is_file():
        return fallback_ff02.read_bytes(), fallback_orph.read_bytes()

    raise FileNotFoundError(
        "SkipOrphanage source files not found.\n"
        "Pass --skip-orphanage path/to/SkipOrphanage/natives/stm, set SKIP_ORPHANAGE_SRC, "
        "or keep the existing files inside 'Better Skip Mod - Skip Orphanage'."
    )


def load_chap1_10_main_source(chap1_10_main_arg: str | None, m2: Path) -> bytes:
    candidates: list[Path] = []
    if chap1_10_main_arg:
        candidates.append(Path(chap1_10_main_arg))
    env_src = os.environ.get("CHAP1_10_MAIN_SRC")
    if env_src:
        candidates.append(Path(env_src))
    candidates.append(m2 / "natives/stm/leveldesign/chapter/chap1_10/levelflow/scene/chap1_10_main.scn.21")

    for path in candidates:
        if path.is_file():
            return path.read_bytes()

    raise FileNotFoundError(
        "chap1_10_main.scn.21 source file not found.\n"
        "Pass --chap1-10-main path/to/chap1_10_main.scn.21, set CHAP1_10_MAIN_SRC, "
        "or keep the existing file inside 'Better Skip Mod - Skip Leon Intro'."
    )


def align_up(buf: bytearray, alignment: int) -> None:
    rem = len(buf) % alignment
    if rem:
        buf.extend(b"\x00" * (alignment - rem))


class RSZBuilder:
    """Minimal, alignment-exact RE Engine RSZ v16 serializer driven by rszre9.json."""

    def __init__(self) -> None:
        # Instance 0 is always null (type=0, crc=0).
        self.type_table: list[tuple[int, int]] = [(0, 0)]
        self.object_table: list[int] = []
        self.userdata_entries: list[tuple[int, int, str]] = []  # (inst_id, type_hash, path)
        self.data = bytearray()

    def _w_align(self, align: int) -> None:
        align_up(self.data, align)

    def _w_str(self, s: str) -> None:
        self._w_align(4)
        enc = (s + "\x00").encode("utf-16-le")
        self.data.extend(struct.pack("<I", len(s) + 1))
        self.data.extend(enc)

    def _w_bool(self, v: bool) -> None:
        self.data.extend(struct.pack("<B", 1 if v else 0))

    def _w_u32(self, v: int) -> None:
        self._w_align(4)
        self.data.extend(struct.pack("<I", v & 0xFFFFFFFF))

    def _w_s32(self, v: int) -> None:
        self._w_align(4)
        self.data.extend(struct.pack("<i", v))

    def _w_f32(self, v: float) -> None:
        self._w_align(4)
        self.data.extend(struct.pack("<f", v))

    def _w_guid(self, g: bytes) -> None:
        assert len(g) == 16
        self._w_align(8)
        self.data.extend(g)

    def _w_vec3_padded(self, x: float, y: float, z: float, w: float = 0.0) -> None:
        # In RE9 via.Transform, Position/Rotation/Scale are 16-byte aligned 4-float slots.
        self._w_align(16)
        self.data.extend(struct.pack("<4f", x, y, z, w))

    def _w_position(self, x: float, y: float, z: float) -> None:
        self._w_align(8)
        self.data.extend(struct.pack("<3d", x, y, z))

    def _w_int2(self, x: int, y: int) -> None:
        self._w_align(4)
        self.data.extend(struct.pack("<2i", x, y))

    def add_instance(self, type_name: str, values: dict) -> int:
        th, crc, info = TYPES_BY_NAME[type_name]
        inst_id = len(self.type_table)
        self.type_table.append((th, crc))

        for field in info["fields"]:
            fname = field["name"]
            ftype = field["type"]
            falign = int(field["align"])
            is_arr = bool(field["array"])
            val = values[fname]

            if is_arr:
                self._w_align(4)
                arr = list(val)
                self.data.extend(struct.pack("<I", len(arr)))
                for elem in arr:
                    self._write_scalar(ftype, elem, falign)
            else:
                self._write_scalar(ftype, val, falign)
        return inst_id

    def add_userdata(self, type_name: str, path: str) -> int:
        th, crc, _info = TYPES_BY_NAME[type_name]
        inst_id = len(self.type_table)
        self.type_table.append((th, crc))
        # External RSZ UserData instances emit NO bytes in the data stream.
        self.userdata_entries.append((inst_id, th, path))
        return inst_id

    def _write_scalar(self, ftype: str, val, falign: int) -> None:
        if ftype == "Bool":
            self._w_bool(bool(val))
        elif ftype == "S32":
            self._w_s32(int(val))
        elif ftype in ("U32", "Object", "UserData"):
            self._w_u32(int(val))
        elif ftype == "F32":
            self._w_f32(float(val))
        elif ftype in ("String", "Resource"):
            self._w_str(str(val))
        elif ftype in ("Guid", "GameObjectRef"):
            self._w_guid(bytes(val))
        elif ftype in ("Vec3", "Quaternion"):
            self._w_vec3_padded(*val)
        elif ftype == "Position":
            self._w_position(*val)
        elif ftype == "Int2":
            self._w_int2(*val)
        elif ftype == "AABB":
            self._w_align(16)
            raw = bytes(val)
            assert len(raw) == 32
            self.data.extend(raw)
        elif ftype == "OBB":
            self._w_align(16)
            raw = bytes(val)
            assert len(raw) == 80
            self.data.extend(raw)
        elif ftype == "Mat4":
            self._w_align(16)
            raw = bytes(val)
            assert len(raw) == 64
            self.data.extend(raw)
        else:
            raise ValueError(f"Unsupported RSZ field type: {ftype} (align={falign})")

    def add_object_ref(self, inst_id: int) -> int:
        obj_id = len(self.object_table)
        self.object_table.append(inst_id)
        return obj_id

    def build(self, rsz_off: int = 0) -> bytes:
        # RSZ header: 48 bytes (magic, ver=16, obj_cnt, inst_cnt, rud_cnt, reserved, inst_off, data_off, rud_off)
        header_size = 48
        obj_table_bytes = struct.pack(f"<{len(self.object_table)}I", *self.object_table) if self.object_table else b""

        inst_off = header_size + len(obj_table_bytes)
        if inst_off % 8:
            obj_pad = 8 - (inst_off % 8)
            inst_off += obj_pad
        else:
            obj_pad = 0

        inst_table_bytes = b"".join(struct.pack("<II", th, crc) for th, crc in self.type_table)

        rud_off = inst_off + len(inst_table_bytes)
        if rud_off % 8:
            rud_pad_before = 8 - (rud_off % 8)
            rud_off += rud_pad_before
        else:
            rud_pad_before = 0

        rud_table_size = len(self.userdata_entries) * 16
        rud_str_blob = bytearray()
        rud_entries_bytes = bytearray()

        if self.userdata_entries:
            str_cursor = rud_off + rud_table_size
            for inst_id, th, path in self.userdata_entries:
                rud_entries_bytes.extend(struct.pack("<IIQ", inst_id, th, str_cursor))
                enc = (path + "\x00").encode("utf-16-le")
                rud_str_blob.extend(enc)
                str_cursor += len(enc)
            data_off = str_cursor
        else:
            data_off = rud_off + rud_table_size

        # In RE9 SCN.21 and USR.3 files, (rsz_off + data_off) is ALWAYS 16-byte aligned in the file.
        abs_data = rsz_off + data_off
        if abs_data % 16:
            pad_len = 16 - (abs_data % 16)
            rud_str_blob.extend(b"\x00" * pad_len)
            data_off += pad_len
        assert (rsz_off + data_off) % 16 == 0

        header = struct.pack(
            "<4s5I3Q",
            b"RSZ\x00",
            16,
            len(self.object_table),
            len(self.type_table),
            len(self.userdata_entries),
            0,
            inst_off,
            data_off,
            rud_off,
        )
        out = bytearray()
        out.extend(header)
        out.extend(obj_table_bytes)
        out.extend(b"\x00" * obj_pad)
        out.extend(inst_table_bytes)
        out.extend(b"\x00" * rud_pad_before)
        out.extend(rud_entries_bytes)
        out.extend(rud_str_blob)
        out.extend(self.data)
        return bytes(out)


def build_usr(rsz: RSZBuilder, resource_paths: list[str] | None = None, userdata_refs: list[tuple[int, str]] | None = None) -> bytes:
    """Serialize a USR.3 file (RE9)."""
    res_list = resource_paths or []
    ud_list = userdata_refs or []
    header_size = 48
    res_off = header_size
    ud_off = res_off + len(res_list) * 8
    str_start = ud_off + len(ud_list) * 16

    str_blob = bytearray()
    res_tbl = bytearray()
    for p in res_list:
        res_tbl.extend(struct.pack("<Q", str_start + len(str_blob)))
        str_blob.extend((p + "\x00").encode("utf-16-le"))
    ud_tbl = bytearray()
    for th, p in ud_list:
        ud_tbl.extend(struct.pack("<IIQ", th, 0, str_start + len(str_blob)))
        str_blob.extend((p + "\x00").encode("utf-16-le"))

    rsz_off = str_start + len(str_blob)
    if rsz_off % 16:
        pad = 16 - (rsz_off % 16)
        str_blob.extend(b"\x00" * pad)
        rsz_off += pad

    header = struct.pack(
        "<4sIIIQQQ8x",
        b"USR\x00",
        len(res_list),
        len(ud_list),
        0,
        res_off,
        ud_off,
        rsz_off,
    )
    return header + bytes(res_tbl) + bytes(ud_tbl) + bytes(str_blob) + rsz.build(rsz_off)


def build_scn(
    game_objects: list[tuple[bytes, int, int, int, int]],  # (guid16, oid, parent_oid, comp_cnt, pfb_id)
    folders: list[tuple[int, int]],  # (oid, parent_oid)
    resources: list[str],
    prefabs: list[str],
    userdata_refs: list[tuple[str, str]],  # (type_name, path)
    rsz: RSZBuilder,
) -> bytes:
    """Serialize an SCN.21 file (RE9)."""
    header_size = 0x40
    go_bytes = b"".join(
        struct.pack("<16siihhi", guid, oid, parent, comp_cnt, 0, pfb_id)
        for guid, oid, parent, comp_cnt, pfb_id in game_objects
    )
    folder_off = header_size + len(go_bytes)
    folder_bytes = b"".join(struct.pack("<ii", oid, parent) for oid, parent in folders)

    res_off = folder_off + len(folder_bytes)
    if res_off % 8:
        res_pad = 8 - (res_off % 8)
        res_off += res_pad
    else:
        res_pad = 0

    pfb_off = res_off + len(resources) * 8
    ud_off = pfb_off + len(prefabs) * 8
    str_start = ud_off + len(userdata_refs) * 16

    str_blob = bytearray()
    res_tbl = bytearray()
    for p in resources:
        res_tbl.extend(struct.pack("<Q", str_start + len(str_blob)))
        str_blob.extend((p + "\x00").encode("utf-16-le"))
    pfb_tbl = bytearray()
    for p in prefabs:
        pfb_tbl.extend(struct.pack("<Q", str_start + len(str_blob)))
        str_blob.extend((p + "\x00").encode("utf-16-le"))
    ud_tbl = bytearray()
    for type_name, p in userdata_refs:
        th, _, _ = TYPES_BY_NAME[type_name]
        ud_tbl.extend(struct.pack("<IIQ", th, 0, str_start + len(str_blob)))
        str_blob.extend((p + "\x00").encode("utf-16-le"))

    rsz_off = str_start + len(str_blob)
    if rsz_off % 2:
        str_blob.extend(b"\x00")
        rsz_off += 1

    header = struct.pack(
        "<4s5I5Q",
        b"SCN\x00",
        len(game_objects),
        len(resources),
        len(folders),
        len(prefabs),
        len(userdata_refs),
        folder_off,
        res_off,
        pfb_off,
        ud_off,
        rsz_off,
    )
    assert len(header) == header_size
    return (
        header
        + go_bytes
        + folder_bytes
        + (b"\x00" * res_pad)
        + bytes(res_tbl)
        + bytes(pfb_tbl)
        + bytes(ud_tbl)
        + bytes(str_blob)
        + rsz.build(rsz_off)
    )


def det_guid(label: str) -> bytes:
    """Deterministic GUID so builds are reproducible."""
    return uuid.uuid5(uuid.NAMESPACE_DNS, f"re9.clean.skip.{label}").bytes_le


def default_transform_vals() -> dict:
    return {
        "Position": (0.0, 0.0, 0.0, 0.0),
        "Rotation": (0.0, 0.0, 0.0, 1.0),
        "Scale": (1.0, 1.0, 1.0, 1.0),
        "ParentJoint": "",
        "SameJointsConstraint": True,
        "AbsoluteScaling": False,
        "JointSegmentScale": False,
        "JointFastLockScene": False,
        "FrameSkip": 0,
    }


def add_folder(rsz: RSZBuilder, name: str, scene_path: str = "", startup: bool = False) -> int:
    inst = rsz.add_instance("via.Folder", {
        "Name": name,
        "Tag": "",
        "Update": True,
        "Draw": True,
        "Startup": startup,
        "ScenePath": scene_path,
        "UniversalOffset": (0.0, 0.0, 0.0),
    })
    return rsz.add_object_ref(inst)


def build_grace_items_user() -> bytes:
    """1x Green Herb (it00_00_000) + 2x Antique Coins (it99_50_005, separate slots for safety)."""
    rsz = RSZBuilder()
    herb = rsz.add_instance("app.InventorySetupUserData.ItemData", {
        "_IsLoadableItem": False,
        "_ItemIDStr": "it00_00_000",
        "_Stock": 1,
        "_LoadingCount": -1,
        "STRUCT__SlotPos__HasValue": False,
        "STRUCT__SlotPos__Value": (0, 0),
        "_RotateType": 0,
    })
    coin1 = rsz.add_instance("app.InventorySetupUserData.ItemData", {
        "_IsLoadableItem": False,
        "_ItemIDStr": "it99_50_005",
        "_Stock": 1,
        "_LoadingCount": -1,
        "STRUCT__SlotPos__HasValue": False,
        "STRUCT__SlotPos__Value": (1, 0),
        "_RotateType": 0,
    })
    coin2 = rsz.add_instance("app.InventorySetupUserData.ItemData", {
        "_IsLoadableItem": False,
        "_ItemIDStr": "it99_50_005",
        "_Stock": 1,
        "_LoadingCount": -1,
        "STRUCT__SlotPos__HasValue": False,
        "STRUCT__SlotPos__Value": (2, 0),
        "_RotateType": 0,
    })
    root = rsz.add_instance("app.InventorySetupUserData", {
        "_Moneys": 0,
        "_HandItems": [herb, coin1, coin2],
        "_Equipments": [],
        "_Shortcuts": [],
        "_Attachments": [],
    })
    rsz.add_object_ref(root)
    return build_usr(rsz)


def _add_inventory_item(
    rsz: RSZBuilder,
    item_id: str,
    stock: int,
    loading_count: int = -1,
    is_loadable: bool = False,
    slot_has_value: bool = False,
    slot_pos: tuple[int, int] = (0, 0),
    rotate_type: int = 0,
) -> int:
    return rsz.add_instance("app.InventorySetupUserData.ItemData", {
        "_IsLoadableItem": is_loadable,
        "_ItemIDStr": item_id,
        "_Stock": stock,
        "_LoadingCount": loading_count,
        "STRUCT__SlotPos__HasValue": slot_has_value,
        "STRUCT__SlotPos__Value": slot_pos,
        "_RotateType": rotate_type,
    })


def _add_leon_street_collectibles(rsz: RSZBuilder) -> list[int]:
    """Main Campaign collectibles found in Chap1_10_Item.scn.21 (auto-placed in attaché case)."""
    return [
        _add_inventory_item(rsz, "it00_00_000", stock=1),   # 1x Green Herb
        _add_inventory_item(rsz, "it40_00_000", stock=10),  # 10x Handgun Ammo (separate stack)
        _add_inventory_item(rsz, "it20_00_000", stock=1),   # 1x Hand Grenade (Mode001 crate drop)
    ]


def build_leon_items_user() -> bytes:
    """Vanilla Chap1_10_InventorySetupUserData.user.3 + the 3 Chap1_10 Main Campaign collectibles."""
    rsz = RSZBuilder()
    hand_items = [
        _add_inventory_item(rsz, "it10_00_006", stock=1, loading_count=9, is_loadable=True, slot_has_value=True, slot_pos=(0, 0)),
        _add_inventory_item(rsz, "it10_02_000", stock=1, loading_count=5, is_loadable=True, slot_has_value=True, slot_pos=(2, 0)),
        _add_inventory_item(rsz, "it10_20_001", stock=1, loading_count=300, is_loadable=True, slot_has_value=True, slot_pos=(5, 0)),
        _add_inventory_item(rsz, "it40_00_000", stock=30, slot_has_value=True, slot_pos=(8, 0)),
        _add_inventory_item(rsz, "it00_01_000", stock=1, slot_has_value=True, slot_pos=(5, 1)),
        _add_inventory_item(rsz, "it99_05_001", stock=1),
    ]
    hand_items.extend(_add_leon_street_collectibles(rsz))

    eq_primary = rsz.add_instance("app.InventorySetupUserData.EquipmentData", {"_EquipSlot": "Primary", "_ItemIndex": 0})
    eq_secondary = rsz.add_instance("app.InventorySetupUserData.EquipmentData", {"_EquipSlot": "Secondary", "_ItemIndex": 2})
    sc_down = rsz.add_instance("app.InventorySetupUserData.ShortcutData", {"_UseEmptySlot": False, "_ShortcutSlot": "Equip_Down", "_ItemIndex": 1})
    sc_right = rsz.add_instance("app.InventorySetupUserData.ShortcutData", {"_UseEmptySlot": False, "_ShortcutSlot": "Equip_Right", "_ItemIndex": 0})

    root = rsz.add_instance("app.InventorySetupUserData", {
        "_Moneys": 0,
        "_HandItems": hand_items,
        "_Equipments": [eq_primary, eq_secondary],
        "_Shortcuts": [sc_down, sc_right],
        "_Attachments": [],
    })
    rsz.add_object_ref(root)
    return build_usr(rsz)


def build_chapter_root_scn(
    char_sys_folder: str,
    char_sys_path: str,
    char_pool_folder: str,
    char_pool_path: str,
    level_folder: str,
    level_path: str,
    guid_tag: str,
    template: bytes,
) -> bytes:
    """Clone the exact minimal structure of SkipOrphanage's chap_orphanage_skip.scn.21."""
    # Extract the exact Floor_Collider component instance bytes from chap_orphanage_skip.scn.21
    # so physics collider parameters match Kussy's tested floor 100%.
    t_go_cnt, t_res_cnt, t_fold_cnt, t_pfb_cnt, t_ud_cnt = struct.unpack_from("<5I", template, 4)
    _, _, _, _, t_rsz_off = struct.unpack_from("<5Q", template, 24)
    _, _, t_oc, t_ic, t_ruc, _ = struct.unpack_from("<4s5I", template, t_rsz_off)
    t_ioff, t_doff, _ = struct.unpack_from("<3Q", template, t_rsz_off + 24)
    t_insts = [struct.unpack_from("<II", template, t_rsz_off + t_ioff + i * 8) for i in range(t_ic)]

    rsz = RSZBuilder()
    f0 = add_folder(rsz, char_sys_folder, char_sys_path, startup=False)
    f1 = add_folder(rsz, char_pool_folder, char_pool_path, startup=False)

    # Parse exact instance boundaries from chap_orphanage_skip.scn.21 (insts 3..9 = Floor_Collider GO + Transform + physics)
    t_data = template[t_rsz_off + t_doff:]
    # Walk t_insts[1] and t_insts[2] (via.Folder) to find offset where inst 3 starts:
    # Safer: use schema-aware reader on template to slice insts 3..9 verbatim!
    pos = 0
    for idx in (1, 2):
        th, _ = t_insts[idx]
        info = SCHEMA[f"{th:x}"]
        pos = _skip_instance(t_data, pos, info)
    floor_start = pos
    for idx in range(3, 10):
        th, _ = t_insts[idx]
        info = SCHEMA[f"{th:x}"]
        pos = _skip_instance(t_data, pos, info)
    floor_end = pos

    # Append Floor_Collider instances (remap internal instance IDs +5? Wait: insts 3..9 become 3..9 — SAME IDs!)
    assert len(rsz.type_table) == 3, f"expected 3, got {len(rsz.type_table)}"
    floor_go_oid = len(rsz.object_table)
    for idx in range(3, 10):
        rsz.type_table.append(t_insts[idx])
    rsz.data.extend(t_data[floor_start:floor_end])
    # Object refs for Floor_Collider: GameObject (3), Transform (4), PhysicsCollider (9)
    rsz.add_object_ref(3)
    rsz.add_object_ref(4)
    rsz.add_object_ref(9)

    f2 = add_folder(rsz, level_folder, level_path, startup=False)

    game_objects = [(det_guid(f"{guid_tag}.floor"), floor_go_oid, -1, 2, -1)]
    folders = [(f0, -1), (f1, -1), (f2, -1)]
    return build_scn(
        game_objects=game_objects,
        folders=folders,
        resources=["Config/Physics/Filter/TerrainDefault.cfil"],
        prefabs=[],
        userdata_refs=[],
        rsz=rsz,
    )


def _align_pos(pos: int, align: int) -> int:
    return (pos + align - 1) & ~(align - 1)


def _skip_scalar(buf: bytes, pos: int, ftype: str) -> int:
    if ftype in ("Bool", "U8", "S8"):
        return pos + 1
    if ftype in ("U16", "S16"):
        return _align_pos(pos, 2) + 2
    if ftype in ("S32", "U32", "F32", "Object", "UserData"):
        return _align_pos(pos, 4) + 4
    if ftype in ("S64", "U64", "F64"):
        return _align_pos(pos, 8) + 8
    if ftype in ("String", "Resource"):
        pos = _align_pos(pos, 4)
        n = struct.unpack_from("<I", buf, pos)[0]
        return pos + 4 + n * 2
    if ftype in ("Guid",):
        return _align_pos(pos, 8) + 16
    if ftype in ("Vec3", "Quaternion", "Vec4"):
        return _align_pos(pos, 16) + 16
    if ftype == "Position":
        return _align_pos(pos, 8) + 24
    if ftype == "Int2":
        return _align_pos(pos, 4) + 8
    if ftype == "AABB":
        return _align_pos(pos, 16) + 32
    if ftype == "OBB":
        return _align_pos(pos, 16) + 80
    if ftype == "Data":
        # Raw byte array / struct handled via size
        raise ValueError("Data type requires field size")
    raise ValueError(f"Unhandled RSZ type in skip: {ftype}")


def _skip_instance(buf: bytes, pos: int, info: dict) -> int:
    for f in info["fields"]:
        ft = f["type"]
        if f["array"]:
            pos = _align_pos(pos, 4)
            cnt = struct.unpack_from("<I", buf, pos)[0]
            pos += 4
            for _ in range(cnt):
                if ft == "Data":
                    pos = _align_pos(pos, int(f["align"])) + int(f["size"])
                else:
                    pos = _skip_scalar(buf, pos, ft)
        else:
            if ft == "Data":
                pos = _align_pos(pos, int(f["align"])) + int(f["size"])
            else:
                pos = _skip_scalar(buf, pos, ft)
    return pos


def build_level_scn(
    chara_id: str,
    start_item_user: str,
    lmode_item_user: str,
    chapter_count_user: str,
    levelflow_folder: str,
    levelflow_path: str,
    guid_tag: str,
) -> bytes:
    """Build minimal *_level.scn.21 matching vanilla chap1_10_level.scn.21 / chap3_06_level.scn.21."""
    rsz = RSZBuilder()

    # GO[0]: LevelPlayerCreateController
    p_go = rsz.add_instance("via.GameObject", {
        "Name": "LevelPlayerCreateController",
        "Tag": "",
        "UpdateSelf": True,
        "DrawSelf": True,
        "TimeScale": -1.0,
    })
    p_tr = rsz.add_instance("via.Transform", default_transform_vals())

    ud_std = rsz.add_userdata("app.InventorySetupUserData", start_item_user)
    ud_lmode = rsz.add_userdata("app.InventorySetupUserData", lmode_item_user)

    lmode_data = rsz.add_instance("app.LevelPlayerCreateController.StartItemData", {
        "_StartItemUserData": ud_lmode,
        "_StartItemBoxUserData": 0,
    })
    common_msg = rsz.add_instance("app.PlayerAdditionalCommonMessageKind", {"_Name": ""})
    start_pose = rsz.add_instance("app.PlayerStartPose.Data", {
        "_IsLight": False,
        "_IsHandDown": False,
        "_IsBikeStop": False,
        "_IsPickup": False,
    })
    create_setting = rsz.add_instance("app.LevelPlayerCreateController.CreateSetting", {
        "_ControlCharaId": chara_id,
        "_IsApplyMontageFromBackup": False,
        "_MontageModelID": 100 if chara_id == "cp_A000" else 200,
        "_MontagePresetID": 2,
        "_IsSetAfterFFMontage": False,
        "_AfterFFMontageModelID": 100,
        "_AfterFFMontagePresetID": 100,
        "_IsStartItem": True,
        "_StartItemUserData": ud_std,
        "_StartItemBoxUserData": 0,
        "_StartItemData_LMode": lmode_data,
        "_IsEnableSetAdditionalCommonMessage": False,
        "_CommonMessageKind": common_msg,
        "_IsSetStartPose": False,
        "_StartPose": start_pose,
        "_OnOtherCharacterInitSuspend": False,
    })
    p_ctrl = rsz.add_instance("app.LevelPlayerCreateController", {
        "Enabled": True,
        "_GameObjectGuid": det_guid(f"{guid_tag}.player_ctrl_field"),
        "_DefaultPlayer": create_setting,
        "_OtherInitPlayerArray": [],
    })
    p_go_oid = rsz.add_object_ref(p_go)
    rsz.add_object_ref(p_tr)
    rsz.add_object_ref(p_ctrl)

    # GO[1]: LevelChapterCounter
    c_go = rsz.add_instance("via.GameObject", {
        "Name": "LevelChapterCounter",
        "Tag": "",
        "UpdateSelf": True,
        "DrawSelf": True,
        "TimeScale": -1.0,
    })
    c_tr = rsz.add_instance("via.Transform", default_transform_vals())
    ud_cnt = rsz.add_userdata("app.LevelChapterCountUserData", chapter_count_user)
    c_comp = rsz.add_instance("app.LevelChapterCounter", {
        "Enabled": True,
        "_LevelChapterCountUserData": ud_cnt,
    })
    c_go_oid = rsz.add_object_ref(c_go)
    rsz.add_object_ref(c_tr)
    rsz.add_object_ref(c_comp)

    # Folder[0]: LevelFlow
    lf_oid = add_folder(rsz, levelflow_folder, levelflow_path, startup=True)

    return build_scn(
        game_objects=[
            (det_guid(f"{guid_tag}.player_ctrl"), p_go_oid, -1, 2, 0),
            (det_guid(f"{guid_tag}.chapter_cnt"), c_go_oid, -1, 2, 1),
        ],
        folders=[(lf_oid, -1)],
        resources=[levelflow_path],
        prefabs=[
            "LevelDesign/Player/Prefab/LevelPlayerCreateController.pfb",
            "AppSystem/LevelFlow/Prefab/LevelChapterCounter.pfb",
        ],
        userdata_refs=[
            ("app.InventorySetupUserData", start_item_user),
            ("app.InventorySetupUserData", lmode_item_user),
            ("app.LevelChapterCountUserData", chapter_count_user),
        ],
        rsz=rsz,
    )


def build_levelflow_scn(main_folder_name: str, main_scene_path: str) -> bytes:
    rsz = RSZBuilder()
    f0 = add_folder(rsz, main_folder_name, main_scene_path, startup=True)
    return build_scn(
        game_objects=[],
        folders=[(f0, -1)],
        resources=[main_scene_path],
        prefabs=[],
        userdata_refs=[],
        rsz=rsz,
    )


def build_skip_main_scn(
    main_name: str,
    fsm_main: str,
    state0_folder: str,
    state1_folder: str,
    target_level_id: str,
    wait_seconds: float,
    guid_tag: str,
) -> bytes:
    """2-state LevelFlow using the chapter's own native FSMv2:
      state0_folder: Simple_Wait_Progress (waits wait_seconds so StartItemData initializes)
      state1_folder: Simple_GameJump (jumps cleanly to target_level_id)
    """
    fsm_wait = "GameAssets/LevelFlow/Template/FSM/Simple_Wait_Progress.fsmv2"
    fsm_jump = "GameAssets/LevelFlow/Template/FSM/Simple_GameJump.fsmv2"

    rsz = RSZBuilder()

    # GO[0]: LevelFlowController + BehaviorTree
    m_go = rsz.add_instance("via.GameObject", {
        "Name": main_name,
        "Tag": "",
        "UpdateSelf": True,
        "DrawSelf": True,
        "TimeScale": -1.0,
    })
    m_tr = rsz.add_instance("via.Transform", default_transform_vals())
    m_ctrl = rsz.add_instance("app.LevelFlowController", {
        "Enabled": True,
        "_IsOneSideLModeOnly": False,
    })
    m_core = rsz.add_instance("via.behaviortree.BehaviorTree.CoreHandle", {
        "Enabled": True,
        "Resource": fsm_main,
        "DynamicReference": False,
        "ReferenceTreeReleaseTime": 0,
        "DebugGuid": b"\x00" * 16,
        "AttachedTool": False,
        "OwnerExecLine": 0,
    })
    m_bt = rsz.add_instance("via.behaviortree.BehaviorTree", {
        "Enabled": True,
        "Trees": [m_core],
        "UserVariables": "",
        "ExecLine": 1,
        "ExecGroup": 0,
        "PuppetMode": False,
        "PuppetKeepActivation": False,
        "DevelopOwnerGameObject": 0,
    })
    m_go_oid = rsz.add_object_ref(m_go)
    rsz.add_object_ref(m_tr)
    rsz.add_object_ref(m_ctrl)
    rsz.add_object_ref(m_bt)

    # Folder[0]: state 0
    f0_oid = add_folder(rsz, state0_folder, "", startup=True)

    # GO[1]: Simple_Wait_Progress (child of state0_folder)
    w_go = rsz.add_instance("via.GameObject", {
        "Name": "Simple_Wait_Progress",
        "Tag": "Level",
        "UpdateSelf": False,
        "DrawSelf": True,
        "TimeScale": -1.0,
    })
    w_tr = rsz.add_instance("via.Transform", default_transform_vals())
    w_mo = rsz.add_instance("app.LevelFlowManagedObject", {
        "Enabled": True,
        "_LevelFlowEndType": 0,
        "_EndNo": 0,
    })
    w_core = rsz.add_instance("via.behaviortree.BehaviorTree.CoreHandle", {
        "Enabled": True,
        "Resource": fsm_wait,
        "DynamicReference": False,
        "ReferenceTreeReleaseTime": 0,
        "DebugGuid": b"\x00" * 16,
        "AttachedTool": False,
        "OwnerExecLine": 0,
    })
    w_bt = rsz.add_instance("via.behaviortree.BehaviorTree", {
        "Enabled": True,
        "Trees": [w_core],
        "UserVariables": "",
        "ExecLine": 1,
        "ExecGroup": 0,
        "PuppetMode": False,
        "PuppetKeepActivation": False,
        "DevelopOwnerGameObject": 0,
    })
    w_data = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_WaitAction.WaitData", {
        "_CountMode": 0,
        "_WaitTime": wait_seconds,
    })
    w_param = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_WaitAction.LevelFlowWaitActionParam", {
        "Enabled": True,
        "_ParamArray": [w_data],
    })
    w_nh = rsz.add_instance("app.NameHash", {"_Hash": 0x81F16F39})
    w_pdata = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_ProgressAction.ProgressData", {
        "_IsFlowSelf": True,
        "_FlowNameHash": w_nh,
    })
    w_pparam = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_ProgressAction.LevelFlowProgressActionParam", {
        "Enabled": True,
        "_ParamArray": [w_pdata],
    })
    w_go_oid = rsz.add_object_ref(w_go)
    rsz.add_object_ref(w_tr)
    rsz.add_object_ref(w_mo)
    rsz.add_object_ref(w_bt)
    rsz.add_object_ref(w_param)
    rsz.add_object_ref(w_pparam)

    # Folder[1]: state 1
    f1_oid = add_folder(rsz, state1_folder, "", startup=True)

    # GO[2]: Simple_GameJump (child of state1_folder)
    j_go = rsz.add_instance("via.GameObject", {
        "Name": "Simple_GameJump",
        "Tag": "Level",
        "UpdateSelf": False,
        "DrawSelf": True,
        "TimeScale": -1.0,
    })
    j_tr = rsz.add_instance("via.Transform", default_transform_vals())
    j_mo = rsz.add_instance("app.LevelFlowManagedObject", {
        "Enabled": True,
        "_LevelFlowEndType": 0,
        "_EndNo": 0,
    })
    j_core = rsz.add_instance("via.behaviortree.BehaviorTree.CoreHandle", {
        "Enabled": True,
        "Resource": fsm_jump,
        "DynamicReference": False,
        "ReferenceTreeReleaseTime": 0,
        "DebugGuid": b"\x00" * 16,
        "AttachedTool": False,
        "OwnerExecLine": 0,
    })
    j_bt = rsz.add_instance("via.behaviortree.BehaviorTree", {
        "Enabled": True,
        "Trees": [j_core],
        "UserVariables": "",
        "ExecLine": 0,
        "ExecGroup": 0,
        "PuppetMode": False,
        "PuppetKeepActivation": False,
        "DevelopOwnerGameObject": 0,
    })
    j_data = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_GameJumpAction.GameJumpData", {
        "_LevelIDStr": target_level_id,
        "_IsOverride": False,
        "_JumpName": "",
    })
    j_param = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_GameJumpAction.LevelFlowGameJumpActionParam", {
        "Enabled": True,
        "_ParamArray": [j_data],
    })
    j_go_oid = rsz.add_object_ref(j_go)
    rsz.add_object_ref(j_tr)
    rsz.add_object_ref(j_mo)
    rsz.add_object_ref(j_bt)
    rsz.add_object_ref(j_param)

    return build_scn(
        game_objects=[
            (det_guid(f"{guid_tag}.main"), m_go_oid, -1, 3, 0),
            (det_guid(f"{guid_tag}.wait"), w_go_oid, f0_oid, 5, 1),
            (det_guid(f"{guid_tag}.jump"), j_go_oid, f1_oid, 4, 2),
        ],
        folders=[
            (f0_oid, -1),
            (f1_oid, -1),
        ],
        resources=[fsm_main, fsm_wait, fsm_jump],
        prefabs=[
            "AppSystem/LevelFlow/Prefab/LevelFlowController.pfb",
            "GameAssets/LevelFlow/Template/Prefab/Simple_Wait_Progress.pfb",
            "GameAssets/LevelFlow/Template/Prefab/Simple_GameJump.pfb",
        ],
        userdata_refs=[],
        rsz=rsz,
    )


def build_chap3_06_compat_main_scn() -> bytes:
    """Build Chap3_06_Main.scn.21 with identical vanilla GameObjects under both
    Chap3_06_Main_0 (new/vanilla saves) and Chap3_06_Main_100 (legacy v1.0.0/v1.0.1 saves).
    """
    fsm_main = "LevelDesign/Chapter/Chap3_06/LevelFlow/FSM/Chap3_06_Main.fsmv2"
    fsm_unique = "GameAssets/LevelFlow/Template/FSM/Simple_Chap3_06_Unique_00.fsmv2"
    fsm_obj = "GameAssets/LevelFlow/Template/FSM/Simple_Objective.fsmv2"
    fsm_pause = "GameAssets/LevelFlow/Template/FSM/Simple_PauseLockUpdate.fsmv2"
    fsm_state = "GameAssets/LevelFlow/Template/FSM/Simple_GameObjectStateChange.fsmv2"

    rsz = RSZBuilder()

    def chap3_06_tr_vals() -> dict:
        return {
            "Position": (0.0, 0.0, 0.0, 0.0),
            "Rotation": (0.0, 0.0, 0.0, 1.0),
            "Scale": (1.0, 1.0, 1.0, 0.0),
            "ParentJoint": "",
            "SameJointsConstraint": False,
            "AbsoluteScaling": False,
            "JointSegmentScale": False,
            "JointFastLockScene": False,
            "FrameSkip": 0,
        }

    # GO[0]: Chap3_06_Main
    m_go = rsz.add_instance("via.GameObject", {
        "Name": "Chap3_06_Main",
        "Tag": "",
        "UpdateSelf": True,
        "DrawSelf": True,
        "TimeScale": -1.0,
    })
    m_tr = rsz.add_instance("via.Transform", chap3_06_tr_vals())
    m_ctrl = rsz.add_instance("app.LevelFlowController", {
        "Enabled": True,
        "_IsOneSideLModeOnly": False,
    })
    m_core = rsz.add_instance("via.behaviortree.BehaviorTree.CoreHandle", {
        "Enabled": True,
        "Resource": fsm_main,
        "DynamicReference": False,
        "ReferenceTreeReleaseTime": 0,
        "DebugGuid": b"\x00" * 16,
        "AttachedTool": False,
        "OwnerExecLine": 0,
    })
    m_bt = rsz.add_instance("via.behaviortree.BehaviorTree", {
        "Enabled": True,
        "Trees": [m_core],
        "UserVariables": "",
        "ExecLine": 1,
        "ExecGroup": 0,
        "PuppetMode": False,
        "PuppetKeepActivation": False,
        "DevelopOwnerGameObject": 0,
    })
    m_go_oid = rsz.add_object_ref(m_go)
    rsz.add_object_ref(m_tr)
    rsz.add_object_ref(m_ctrl)
    rsz.add_object_ref(m_bt)

    game_objects = [(bytes.fromhex("a8c2a43731ae814a84b8dc21a203a763"), m_go_oid, -1, 3, 0)]
    folders = []

    def add_chap3_06_state_gos(folder_oid: int, guids: tuple[bytes, bytes, bytes, bytes]) -> None:
        # 1. Simple_Chap3_06_Unique_00
        u_go = rsz.add_instance("via.GameObject", {
            "Name": "Simple_Chap3_06_Unique_00",
            "Tag": "Level",
            "UpdateSelf": False,
            "DrawSelf": True,
            "TimeScale": -1.0,
        })
        u_tr = rsz.add_instance("via.Transform", chap3_06_tr_vals())
        u_mo = rsz.add_instance("app.LevelFlowManagedObject", {
            "Enabled": True,
            "_LevelFlowEndType": 0,
            "_EndNo": 0,
        })
        u_core = rsz.add_instance("via.behaviortree.BehaviorTree.CoreHandle", {
            "Enabled": True,
            "Resource": fsm_unique,
            "DynamicReference": False,
            "ReferenceTreeReleaseTime": 0,
            "DebugGuid": b"\x00" * 16,
            "AttachedTool": False,
            "OwnerExecLine": 0,
        })
        u_bt = rsz.add_instance("via.behaviortree.BehaviorTree", {
            "Enabled": True,
            "Trees": [u_core],
            "UserVariables": "",
            "ExecLine": 0,
            "ExecGroup": 0,
            "PuppetMode": False,
            "PuppetKeepActivation": False,
            "DevelopOwnerGameObject": 0,
        })
        u_dlg_id = rsz.add_instance("app.GuiDialogBoxID", {"_Name": "ID0198"})
        u_dlg_data = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_DialogBoxOpenAction.DialogBoxOpenData", {"_ID": u_dlg_id})
        u_dlg_param = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_DialogBoxOpenAction.LevelFlowDialogBoxOpenActionParam", {
            "Enabled": True,
            "_ParamArray": [u_dlg_data],
        })
        u_save_data = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_SaveMenuOpenAction.SaveMenuOpenData", {
            "_PlaceIDStr": "Place_0401",
            "_ThumbnailIDStr": "Thumb_1_0305_01",
        })
        u_save_param = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_SaveMenuOpenAction.LevelFlowSaveMenuOpenActionParam", {
            "Enabled": True,
            "_ParamArray": [u_save_data],
        })
        u_fade_data = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_EventFadeAction.EventFadeData", {
            "_FadeType": 0,
            "_FadeTime": 0.0,
            "_FadeColor": 0,
        })
        u_fade_param = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_EventFadeAction.LevelFlowEventFadeActionParam", {
            "Enabled": True,
            "_ParamArray": [u_fade_data],
        })
        u_pnh = rsz.add_instance("app.NameHash", {"_Hash": 0x81F16F39})
        u_pdata = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_ProgressAction.ProgressData", {
            "_IsFlowSelf": True,
            "_FlowNameHash": u_pnh,
        })
        u_pparam = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_ProgressAction.LevelFlowProgressActionParam", {
            "Enabled": True,
            "_ParamArray": [u_pdata],
        })
        u_cnh = rsz.add_instance("app.NameHash", {"_Hash": 4251677296})
        u_cdata = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_CountCheck.CountData", {
            "_KeyHash": u_cnh,
            "_CheckCount": 1,
            "_CheckType": 3,
        })
        u_cparam = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_CountCheck.LevelFlowCountCheckParam", {
            "Enabled": True,
            "_ParamArray": [u_cdata],
        })
        u_anh = rsz.add_instance("app.NameHash", {"_Hash": 4251677296})
        u_adata = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_AddCountAction.AddCountData", {
            "_KeyHash": u_anh,
            "_AddCount": 1,
        })
        u_aparam = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_AddCountAction.LevelFlowAddCountActionParam", {
            "Enabled": True,
            "_ParamArray": [u_adata],
        })
        u_jdata = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_GameJumpAction.GameJumpData", {
            "_LevelIDStr": "Invalid",
            "_IsOverride": False,
            "_JumpName": "",
        })
        u_jparam = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_GameJumpAction.LevelFlowGameJumpActionParam", {
            "Enabled": True,
            "_ParamArray": [u_jdata],
        })
        u_go_oid = rsz.add_object_ref(u_go)
        rsz.add_object_ref(u_tr)
        rsz.add_object_ref(u_mo)
        rsz.add_object_ref(u_bt)
        rsz.add_object_ref(u_dlg_param)
        rsz.add_object_ref(u_save_param)
        rsz.add_object_ref(u_fade_param)
        rsz.add_object_ref(u_pparam)
        rsz.add_object_ref(u_cparam)
        rsz.add_object_ref(u_aparam)
        rsz.add_object_ref(u_jparam)
        game_objects.append((guids[0], u_go_oid, folder_oid, 10, 1))

        # 2. Simple_Objective
        o_go = rsz.add_instance("via.GameObject", {
            "Name": "Simple_Objective",
            "Tag": "Level",
            "UpdateSelf": False,
            "DrawSelf": True,
            "TimeScale": -1.0,
        })
        o_tr = rsz.add_instance("via.Transform", chap3_06_tr_vals())
        o_mo = rsz.add_instance("app.LevelFlowManagedObject", {
            "Enabled": True,
            "_LevelFlowEndType": 0,
            "_EndNo": 0,
        })
        o_core = rsz.add_instance("via.behaviortree.BehaviorTree.CoreHandle", {
            "Enabled": True,
            "Resource": fsm_obj,
            "DynamicReference": False,
            "ReferenceTreeReleaseTime": 0,
            "DebugGuid": b"\x00" * 16,
            "AttachedTool": False,
            "OwnerExecLine": 0,
        })
        o_bt = rsz.add_instance("via.behaviortree.BehaviorTree", {
            "Enabled": True,
            "Trees": [o_core],
            "UserVariables": "",
            "ExecLine": 0,
            "ExecGroup": 0,
            "PuppetMode": False,
            "PuppetKeepActivation": False,
            "DevelopOwnerGameObject": 0,
        })
        o_req = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_ObjectiveAction.ObjectiveData.RequestData", {
            "_ObjectiveID": "Ob_306_010",
            "_Type": 0,
            "_IsSilent": True,
            "_IsMapOpen": False,
        })
        o_data = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_ObjectiveAction.ObjectiveData", {
            "_RequestList": [o_req],
        })
        o_param = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_ObjectiveAction.LevelFlowObjectiveActionParam", {
            "Enabled": True,
            "_ParamArray": [o_data],
        })
        o_go_oid = rsz.add_object_ref(o_go)
        rsz.add_object_ref(o_tr)
        rsz.add_object_ref(o_mo)
        rsz.add_object_ref(o_bt)
        rsz.add_object_ref(o_param)
        game_objects.append((guids[1], o_go_oid, folder_oid, 4, 2))

        # 3. Simple_PauseLockUpdate
        p_go = rsz.add_instance("via.GameObject", {
            "Name": "Simple_PauseLockUpdate",
            "Tag": "",
            "UpdateSelf": False,
            "DrawSelf": True,
            "TimeScale": -1.0,
        })
        p_tr = rsz.add_instance("via.Transform", chap3_06_tr_vals())
        p_mo = rsz.add_instance("app.LevelFlowManagedObject", {
            "Enabled": True,
            "_LevelFlowEndType": 0,
            "_EndNo": 0,
        })
        p_core = rsz.add_instance("via.behaviortree.BehaviorTree.CoreHandle", {
            "Enabled": True,
            "Resource": fsm_pause,
            "DynamicReference": False,
            "ReferenceTreeReleaseTime": 0,
            "DebugGuid": b"\x00" * 16,
            "AttachedTool": False,
            "OwnerExecLine": 0,
        })
        p_bt = rsz.add_instance("via.behaviortree.BehaviorTree", {
            "Enabled": True,
            "Trees": [p_core],
            "UserVariables": "",
            "ExecLine": 0,
            "ExecGroup": 0,
            "PuppetMode": False,
            "PuppetKeepActivation": False,
            "DevelopOwnerGameObject": 0,
        })
        p_data = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_PauseLockUpdateAction.PauseLockUpdateData", {})
        p_param = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_PauseLockUpdateAction.LevelFlowPauseLockUpdateActionParam", {
            "Enabled": True,
            "_ParamArray": [p_data],
        })
        p_go_oid = rsz.add_object_ref(p_go)
        rsz.add_object_ref(p_tr)
        rsz.add_object_ref(p_mo)
        rsz.add_object_ref(p_bt)
        rsz.add_object_ref(p_param)
        game_objects.append((guids[2], p_go_oid, folder_oid, 4, 3))

        # 4. Simple_GameObjectStateChange
        s_go = rsz.add_instance("via.GameObject", {
            "Name": "Simple_GameObjectStateChange",
            "Tag": "Level",
            "UpdateSelf": False,
            "DrawSelf": True,
            "TimeScale": -1.0,
        })
        s_tr = rsz.add_instance("via.Transform", chap3_06_tr_vals())
        s_mo = rsz.add_instance("app.LevelFlowManagedObject", {
            "Enabled": True,
            "_LevelFlowEndType": 0,
            "_EndNo": 0,
        })
        s_core = rsz.add_instance("via.behaviortree.BehaviorTree.CoreHandle", {
            "Enabled": True,
            "Resource": fsm_state,
            "DynamicReference": False,
            "ReferenceTreeReleaseTime": 0,
            "DebugGuid": b"\x00" * 16,
            "AttachedTool": False,
            "OwnerExecLine": 0,
        })
        s_bt = rsz.add_instance("via.behaviortree.BehaviorTree", {
            "Enabled": True,
            "Trees": [s_core],
            "UserVariables": "",
            "ExecLine": 0,
            "ExecGroup": 0,
            "PuppetMode": False,
            "PuppetKeepActivation": False,
            "DevelopOwnerGameObject": 0,
        })
        s_target = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_GameObjectStateChangeAction.GameObjectStateChangeData.TargetParam", {
            "_TargetObject": bytes.fromhex("d5d9427b806425489aba0aedd9aa8636"),
            "_IsUpdateSelf": True,
            "_IsDrawSelf": False,
        })
        s_data = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_GameObjectStateChangeAction.GameObjectStateChangeData", {
            "_TargetList": [s_target],
        })
        s_param = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_GameObjectStateChangeAction.LevelFlowGameObjectStateChangeActionParam", {
            "Enabled": True,
            "_ParamArray": [s_data],
        })
        s_go_oid = rsz.add_object_ref(s_go)
        rsz.add_object_ref(s_tr)
        rsz.add_object_ref(s_mo)
        rsz.add_object_ref(s_bt)
        rsz.add_object_ref(s_param)
        game_objects.append((guids[3], s_go_oid, folder_oid, 4, 4))

    f0_oid = add_folder(rsz, "Chap3_06_Main_0", "", startup=True)
    folders.append((f0_oid, -1))
    add_chap3_06_state_gos(f0_oid, (
        bytes.fromhex("51a233b9b72d8647a35830ad1a3f2479"),
        bytes.fromhex("0bd703f1c3fb184c868bcf10a6a29bbb"),
        bytes.fromhex("de7b96aeb0a70c459ed5f60aeb94b3d8"),
        bytes.fromhex("99e5d7755b94214389e8fd94d6bfb5ee"),
    ))

    f1_oid = add_folder(rsz, "Chap3_06_Main_100", "", startup=True)
    folders.append((f1_oid, -1))
    add_chap3_06_state_gos(f1_oid, (
        det_guid("chap3_06_compat.100.unique"),
        det_guid("chap3_06_compat.100.objective"),
        det_guid("chap3_06_compat.100.pause"),
        det_guid("chap3_06_compat.100.state"),
    ))

    return build_scn(
        game_objects=game_objects,
        folders=folders,
        resources=[fsm_main, fsm_unique, fsm_obj, fsm_pause, fsm_state],
        prefabs=[
            "AppSystem/LevelFlow/Prefab/LevelFlowController.pfb",
            "GameAssets/LevelFlow/Template/Prefab/Simple_Chap3_06_Unique_00.pfb",
            "GameAssets/LevelFlow/Template/Prefab/Simple_Objective.pfb",
            "GameAssets/LevelFlow/Template/Prefab/Simple_PauseLockUpdate.pfb",
            "GameAssets/LevelFlow/Template/Prefab/Simple_GameObjectStateChange.pfb",
        ],
        userdata_refs=[],
        rsz=rsz,
    )


def build_leon_skip_main_scn(src_scn: bytes, wait_seconds: float = 0.25) -> bytes:
    """Build Chap1_10_Main.scn.21 that skips Main Campaign states 0 -> 20 -> lp110_000
    while preserving states 400..700 verbatim so Leon Must Die (SubGame1/LMode) is untouched.
    """
    go_cnt, res_cnt, fold_cnt, pfb_cnt, ud_cnt = struct.unpack_from("<5I", src_scn, 4)
    fold_off, res_off, pfb_off, ud_off, rsz_off = struct.unpack_from("<5Q", src_scn, 24)

    def read_wstr_at(off: int) -> str:
        end = src_scn.find(b"\x00\x00", off)
        if (end - off) % 2:
            end += 1
        return src_scn[off:end].decode("utf-16-le")

    src_prefabs = [read_wstr_at(struct.unpack_from("<Q", src_scn, pfb_off + i * 8)[0]) for i in range(pfb_cnt)]
    src_gos = [
        (src_scn[64 + i * 32 : 64 + i * 32 + 16], *struct.unpack_from("<4i", src_scn, 64 + i * 32 + 16))
        for i in range(go_cnt)
    ]
    src_folds = [struct.unpack_from("<ii", src_scn, fold_off + i * 8) for i in range(fold_cnt)]

    rmag, ver, oc, ic, ruc, _ = struct.unpack_from("<4s5I", src_scn, rsz_off)
    assert rmag == b"RSZ\x00" and ver == 16
    ioff, doff, uoff = struct.unpack_from("<3Q", src_scn, rsz_off + 24)
    src_objs = struct.unpack_from(f"<{oc}I", src_scn, rsz_off + 48)
    src_rud = {struct.unpack_from("<IIQ", src_scn, rsz_off + uoff + i * 16)[0] for i in range(ruc)}
    src_data = src_scn[rsz_off + doff:]

    def read_scalar(pos: int, ft: str):
        if ft == "Bool":
            return src_data[pos] != 0, pos + 1
        if ft in ("U8", "S8"):
            return src_data[pos], pos + 1
        if ft == "U16":
            pos = _align_pos(pos, 2)
            return struct.unpack_from("<H", src_data, pos)[0], pos + 2
        if ft == "S16":
            pos = _align_pos(pos, 2)
            return struct.unpack_from("<h", src_data, pos)[0], pos + 2
        if ft in ("S32", "Object", "UserData"):
            pos = _align_pos(pos, 4)
            return struct.unpack_from("<i", src_data, pos)[0], pos + 4
        if ft in ("U32", "Color"):
            pos = _align_pos(pos, 4)
            return struct.unpack_from("<I", src_data, pos)[0], pos + 4
        if ft == "F32":
            pos = _align_pos(pos, 4)
            return struct.unpack_from("<f", src_data, pos)[0], pos + 4
        if ft == "S64":
            pos = _align_pos(pos, 8)
            return struct.unpack_from("<q", src_data, pos)[0], pos + 8
        if ft == "U64":
            pos = _align_pos(pos, 8)
            return struct.unpack_from("<Q", src_data, pos)[0], pos + 8
        if ft == "F64":
            pos = _align_pos(pos, 8)
            return struct.unpack_from("<d", src_data, pos)[0], pos + 8
        if ft in ("String", "Resource"):
            pos = _align_pos(pos, 4)
            n = struct.unpack_from("<I", src_data, pos)[0]
            pos += 4
            return src_data[pos : pos + n * 2].decode("utf-16-le").rstrip("\x00"), pos + n * 2
        if ft in ("Guid", "GameObjectRef"):
            pos = _align_pos(pos, 8)
            return src_data[pos : pos + 16], pos + 16
        if ft in ("Vec3", "Quaternion", "Vec4"):
            pos = _align_pos(pos, 16)
            return struct.unpack_from("<4f", src_data, pos), pos + 16
        if ft == "Position":
            pos = _align_pos(pos, 8)
            return struct.unpack_from("<3d", src_data, pos), pos + 24
        if ft == "Int2":
            pos = _align_pos(pos, 4)
            return struct.unpack_from("<2i", src_data, pos), pos + 8
        if ft == "AABB":
            pos = _align_pos(pos, 16)
            return src_data[pos : pos + 32], pos + 32
        if ft == "OBB":
            pos = _align_pos(pos, 16)
            return src_data[pos : pos + 80], pos + 80
        if ft == "Mat4":
            pos = _align_pos(pos, 16)
            return src_data[pos : pos + 64], pos + 64
        raise ValueError(f"Unsupported RSZ field type in chap1_10_main parse: {ft}")

    src_insts: dict[int, tuple[str, dict]] = {}
    pos = 0
    for i in range(1, ic):
        if i in src_rud:
            continue
        th, _ = struct.unpack_from("<II", src_scn, rsz_off + ioff + i * 8)
        info = SCHEMA[f"{th:x}"]
        vals = {}
        for f in info["fields"]:
            ft = f["type"]
            if f["array"]:
                pos = _align_pos(pos, 4)
                cnt = struct.unpack_from("<I", src_data, pos)[0]
                pos += 4
                arr = []
                for _ in range(cnt):
                    v, pos = read_scalar(pos, ft)
                    arr.append(v)
                vals[f["name"]] = arr
            else:
                v, pos = read_scalar(pos, ft)
                vals[f["name"]] = v
        src_insts[i] = (info["name"], vals)
    assert pos == len(src_data), f"Cursor mismatch parsing chap1_10_main.scn.21: {pos} != {len(src_data)}"

    # Collect target folders 400..700 in exact order
    keep_names = ("Chap1_10_Main_400", "Chap1_10_Main_500", "Chap1_10_Main_600", "Chap1_10_Main_700")
    keep_folds_by_name = {}
    for oid, pid in src_folds:
        inst_id = src_objs[oid]
        tname, vals = src_insts[inst_id]
        if tname == "via.Folder" and vals["Name"] in keep_names:
            keep_folds_by_name[vals["Name"]] = (oid, pid, inst_id)
    assert tuple(n for n in keep_names if n in keep_folds_by_name) == keep_names, (
        f"Missing one of {keep_names} in source chap1_10_main.scn.21: {sorted(keep_folds_by_name)}"
    )

    fsm_main = "LevelDesign/Chapter/Chap1_10/LevelFlow/FSM/Chap1_10_Main.fsmv2"
    fsm_wait = "GameAssets/LevelFlow/Template/FSM/Simple_Wait_Progress.fsmv2"
    fsm_jump = "GameAssets/LevelFlow/Template/FSM/Simple_GameJump.fsmv2"

    resources: list[str] = []
    prefabs: list[str] = []

    def add_res(path: str) -> None:
        if path and path not in resources:
            resources.append(path)

    def add_pfb(path: str) -> int:
        if path not in prefabs:
            prefabs.append(path)
        return prefabs.index(path)

    add_res(fsm_main)
    add_res(fsm_wait)
    add_res(fsm_jump)

    rsz = RSZBuilder()
    game_objects: list[tuple[bytes, int, int, int, int]] = []
    folders: list[tuple[int, int]] = []

    # GO[0]: Chap1_10_Main (exact vanilla GUID and header)
    m_guid, m_old_oid, m_old_pid, m_comp_cnt, m_old_pfb = src_gos[0]
    m_pfb = add_pfb(src_prefabs[m_old_pfb])
    m_go = rsz.add_instance("via.GameObject", {
        "Name": "Chap1_10_Main",
        "Tag": "",
        "UpdateSelf": True,
        "DrawSelf": True,
        "TimeScale": -1.0,
    })
    m_tr = rsz.add_instance("via.Transform", default_transform_vals())
    m_ctrl = rsz.add_instance("app.LevelFlowController", {
        "Enabled": True,
        "_IsOneSideLModeOnly": False,
    })
    m_core = rsz.add_instance("via.behaviortree.BehaviorTree.CoreHandle", {
        "Enabled": True,
        "Resource": fsm_main,
        "DynamicReference": False,
        "ReferenceTreeReleaseTime": 0,
        "DebugGuid": b"\x00" * 16,
        "AttachedTool": False,
        "OwnerExecLine": 0,
    })
    m_bt = rsz.add_instance("via.behaviortree.BehaviorTree", {
        "Enabled": True,
        "Trees": [m_core],
        "UserVariables": "",
        "ExecLine": 1,
        "ExecGroup": 0,
        "PuppetMode": False,
        "PuppetKeepActivation": False,
        "DevelopOwnerGameObject": 0,
    })
    m_go_oid = rsz.add_object_ref(m_go)
    rsz.add_object_ref(m_tr)
    rsz.add_object_ref(m_ctrl)
    rsz.add_object_ref(m_bt)
    game_objects.append((m_guid, m_go_oid, m_old_pid, m_comp_cnt, m_pfb))

    # FOLD[0]: Chap1_10_Main_0 -> Simple_Wait_Progress (Main Campaign only)
    f0_oid = add_folder(rsz, "Chap1_10_Main_0", "", startup=True)
    folders.append((f0_oid, -1))
    w_pfb = add_pfb("GameAssets/LevelFlow/Template/Prefab/Simple_Wait_Progress.pfb")
    w_go = rsz.add_instance("via.GameObject", {
        "Name": "Simple_Wait_Progress",
        "Tag": "Level",
        "UpdateSelf": False,
        "DrawSelf": True,
        "TimeScale": -1.0,
    })
    w_tr = rsz.add_instance("via.Transform", default_transform_vals())
    w_mo = rsz.add_instance("app.LevelFlowManagedObject", {
        "Enabled": True,
        "_LevelFlowEndType": 0,
        "_EndNo": 0,
    })
    w_core = rsz.add_instance("via.behaviortree.BehaviorTree.CoreHandle", {
        "Enabled": True,
        "Resource": fsm_wait,
        "DynamicReference": False,
        "ReferenceTreeReleaseTime": 0,
        "DebugGuid": b"\x00" * 16,
        "AttachedTool": False,
        "OwnerExecLine": 0,
    })
    w_bt = rsz.add_instance("via.behaviortree.BehaviorTree", {
        "Enabled": True,
        "Trees": [w_core],
        "UserVariables": "",
        "ExecLine": 1,
        "ExecGroup": 0,
        "PuppetMode": False,
        "PuppetKeepActivation": False,
        "DevelopOwnerGameObject": 0,
    })
    w_data = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_WaitAction.WaitData", {
        "_CountMode": 0,
        "_WaitTime": wait_seconds,
    })
    w_param = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_WaitAction.LevelFlowWaitActionParam", {
        "Enabled": True,
        "_ParamArray": [w_data],
    })
    w_nh = rsz.add_instance("app.NameHash", {"_Hash": 0x81F16F39})
    w_pdata = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_ProgressAction.ProgressData", {
        "_IsFlowSelf": True,
        "_FlowNameHash": w_nh,
    })
    w_pparam = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_ProgressAction.LevelFlowProgressActionParam", {
        "Enabled": True,
        "_ParamArray": [w_pdata],
    })
    w_go_oid = rsz.add_object_ref(w_go)
    rsz.add_object_ref(w_tr)
    rsz.add_object_ref(w_mo)
    rsz.add_object_ref(w_bt)
    rsz.add_object_ref(w_param)
    rsz.add_object_ref(w_pparam)
    game_objects.append((det_guid("leon_main.wait"), w_go_oid, f0_oid, 5, w_pfb))

    # FOLD[1]: Chap1_10_Main_20 -> Simple_GameJump lp110_000 (Main Campaign only)
    f1_oid = add_folder(rsz, "Chap1_10_Main_20", "", startup=True)
    folders.append((f1_oid, -1))
    j_pfb = add_pfb("GameAssets/LevelFlow/Template/Prefab/Simple_GameJump.pfb")
    j_go = rsz.add_instance("via.GameObject", {
        "Name": "Simple_GameJump",
        "Tag": "Level",
        "UpdateSelf": False,
        "DrawSelf": True,
        "TimeScale": -1.0,
    })
    j_tr = rsz.add_instance("via.Transform", default_transform_vals())
    j_mo = rsz.add_instance("app.LevelFlowManagedObject", {
        "Enabled": True,
        "_LevelFlowEndType": 0,
        "_EndNo": 0,
    })
    j_core = rsz.add_instance("via.behaviortree.BehaviorTree.CoreHandle", {
        "Enabled": True,
        "Resource": fsm_jump,
        "DynamicReference": False,
        "ReferenceTreeReleaseTime": 0,
        "DebugGuid": b"\x00" * 16,
        "AttachedTool": False,
        "OwnerExecLine": 0,
    })
    j_bt = rsz.add_instance("via.behaviortree.BehaviorTree", {
        "Enabled": True,
        "Trees": [j_core],
        "UserVariables": "",
        "ExecLine": 0,
        "ExecGroup": 0,
        "PuppetMode": False,
        "PuppetKeepActivation": False,
        "DevelopOwnerGameObject": 0,
    })
    j_data = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_GameJumpAction.GameJumpData", {
        "_LevelIDStr": "lp110_000",
        "_IsOverride": False,
        "_JumpName": "",
    })
    j_param = rsz.add_instance("app.LevelFlowBehaviorTreeAction_FSM_GameJumpAction.LevelFlowGameJumpActionParam", {
        "Enabled": True,
        "_ParamArray": [j_data],
    })
    j_go_oid = rsz.add_object_ref(j_go)
    rsz.add_object_ref(j_tr)
    rsz.add_object_ref(j_mo)
    rsz.add_object_ref(j_bt)
    rsz.add_object_ref(j_param)
    game_objects.append((det_guid("leon_main.jump"), j_go_oid, f1_oid, 4, j_pfb))

    # FOLD[2..5]: clone Chap1_10_Main_400..700 verbatim (used by Leon Must Die!)
    inst_remap: dict[int, int] = {}

    def clone_inst(old_iid: int) -> int:
        if old_iid == 0:
            return 0
        if old_iid in inst_remap:
            return inst_remap[old_iid]
        assert old_iid not in src_rud, f"Unexpected UserData ref in Chap1_10_Main_400..700: inst {old_iid}"
        tname, vals = src_insts[old_iid]
        _, _, info = TYPES_BY_NAME[tname]
        new_vals = {}
        for f in info["fields"]:
            fn, ft = f["name"], f["type"]
            v = vals[fn]
            if ft == "Object":
                new_vals[fn] = [clone_inst(x) for x in v] if f["array"] else clone_inst(v)
            elif ft == "Resource":
                if f["array"]:
                    for r in v:
                        add_res(r)
                else:
                    add_res(v)
                new_vals[fn] = v
            else:
                new_vals[fn] = v
        new_iid = rsz.add_instance(tname, new_vals)
        inst_remap[old_iid] = new_iid
        return new_iid

    for fname in keep_names:
        old_f_oid, old_f_pid, old_f_iid = keep_folds_by_name[fname]
        new_f_iid = clone_inst(old_f_iid)
        new_f_oid = rsz.add_object_ref(new_f_iid)
        folders.append((new_f_oid, old_f_pid))
        for g_guid, g_old_oid, g_old_pid, g_comp_cnt, g_old_pfb in src_gos:
            if g_old_pid != old_f_oid:
                continue
            new_pfb = add_pfb(src_prefabs[g_old_pfb])
            new_go_oid = -1
            for k in range(g_comp_cnt + 1):
                new_iid = clone_inst(src_objs[g_old_oid + k])
                new_oid = rsz.add_object_ref(new_iid)
                if k == 0:
                    new_go_oid = new_oid
            game_objects.append((g_guid, new_go_oid, new_f_oid, g_comp_cnt, new_pfb))

    return build_scn(
        game_objects=game_objects,
        folders=folders,
        resources=resources,
        prefabs=prefabs,
        userdata_refs=[],
        rsz=rsz,
    )


def write_file(path: Path, data: bytes | str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8", newline="\r\n")
    else:
        path.write_bytes(data)
    print(f"Wrote {path.relative_to(ROOT)} ({len(data)} bytes)")


def create_zip(zip_path: Path, folders: list[Path]) -> None:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    skip_names = {".DS_Store", "Thumbs.db"}
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for folder in folders:
            files = sorted(
                p for p in folder.rglob("*")
                if p.is_file() and "__pycache__" not in p.parts and p.name not in skip_names
            )
            for f in files:
                arcname = f"{folder.name}/{f.relative_to(folder).as_posix()}"
                zf.write(f, arcname)
    print(f"Zipped {zip_path.relative_to(ROOT)} ({zip_path.stat().st_size} bytes)")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build Better Skip Mod folders and Nexus Mods zip archive."
    )
    parser.add_argument(
        "--schema",
        default=os.environ.get("RE9_SCHEMA_PATH") or str(ROOT / "rszre9.json"),
        help="Path to rszre9.json (defaults to RE9_SCHEMA_PATH env var or ./rszre9.json).",
    )
    parser.add_argument(
        "--skip-orphanage",
        default=None,
        help="Optional path to SkipOrphanage natives/stm directory (defaults to SKIP_ORPHANAGE_SRC env var, workspace copy, or existing addon files).",
    )
    parser.add_argument(
        "--chap1-10-main",
        default=None,
        help="Optional path to vanilla/existing chap1_10_main.scn.21 (defaults to CHAP1_10_MAIN_SRC env var or existing addon file).",
    )
    args = parser.parse_args()

    init_schema(Path(args.schema))
    m2 = ROOT / "Better Skip Mod - Skip Leon Intro"
    m3 = ROOT / "Better Skip Mod - Skip Orphanage"
    chap1_10_main_src = load_chap1_10_main_source(args.chap1_10_main, m2)
    ff02_bytes, orph_bytes = load_orphanage_sources(args.skip_orphanage, m3)

    # -------------------------------------------------------------------------
    # 1. Main Mod: Better Skip Mod
    # -------------------------------------------------------------------------
    m1 = ROOT / "Better Skip Mod"
    if (m1 / "natives").exists():
        shutil.rmtree(m1 / "natives")
    write_file(
        m1 / "modinfo.ini",
        "\n".join([
            "name=Better Skip Mod",
            f"version={VERSION}",
            "description=Skips the opening cutscene and Grace's Wrenwood Hotel intro, starting straight at Leon's street section. The 2 Antique Coins and 1 Green Herb from the hotel are added to Grace's Item Box.",
            "screenshot=image.png",
            "author=Pentodo",
            f"homepage={HOMEPAGE}",
            f"category={CATEGORY}",
            "",
        ]),
    )
    grace_root_scn = build_chapter_root_scn(
        char_sys_folder="Chap3_06_CharacterSystem",
        char_sys_path="GameAssets/Character/Scene/Chap3_06/Chap3_06_CharacterSystem.scn",
        char_pool_folder="Chap3_06_CharacterPool",
        char_pool_path="GameAssets/Character/Scene/Chap3_06/Chap3_06_CharacterPool.scn",
        level_folder="GraceIntroSkip_Level",
        level_path="leveldesign/chapter/chap1_01/grace_intro_skip_level.scn",
        guid_tag="grace_root",
        template=ff02_bytes,
    )
    write_file(m1 / "natives/stm/gameassets/content/maingame/scene/chap1_00.scn.21", grace_root_scn)
    write_file(m1 / "natives/stm/gameassets/content/maingame/scene/chap1_01.scn.21", grace_root_scn)

    grace_items_rel = "LevelDesign/Item/UserData/InventorySetupUserData/grace_intro_skip_items.user"
    write_file(
        m1 / "natives/stm/leveldesign/item/userdata/inventorysetupuserdata/grace_intro_skip_items.user.3",
        build_grace_items_user(),
    )
    write_file(
        m1 / "natives/stm/leveldesign/chapter/chap1_01/grace_intro_skip_level.scn.21",
        build_level_scn(
            chara_id="cp_A100",
            start_item_user=grace_items_rel,
            lmode_item_user=grace_items_rel,
            chapter_count_user="LevelDesign/Chapter/Chap1_01/UserData/Chap1_01_LevelChapterCountUserData.user",
            levelflow_folder="GraceIntroSkip_LevelFlow",
            levelflow_path="leveldesign/chapter/chap1_01/grace_intro_skip_levelflow.scn",
            guid_tag="grace_level",
        ),
    )
    write_file(
        m1 / "natives/stm/leveldesign/chapter/chap1_01/grace_intro_skip_levelflow.scn.21",
        build_levelflow_scn(
            main_folder_name="Chap1_01_Main",
            main_scene_path="leveldesign/chapter/chap1_01/grace_intro_skip_main.scn",
        ),
    )
    write_file(
        m1 / "natives/stm/leveldesign/chapter/chap1_01/grace_intro_skip_main.scn.21",
        build_skip_main_scn(
            main_name="Chap1_01_Main",
            fsm_main="LevelDesign/Chapter/Chap1_01/LevelFlow/FSM/Chap1_01_Main.fsmv2",
            state0_folder="Chap1_01_Main_0",
            state1_folder="Chap1_01_Main_50",
            target_level_id="lp101_100",
            wait_seconds=0.25,
            guid_tag="grace_main",
        ),
    )
    write_file(
        m1 / "natives/stm/leveldesign/chapter/chap3_06/levelflow/scene/chap3_06_main.scn.21",
        build_chap3_06_compat_main_scn(),
    )

    # -------------------------------------------------------------------------
    # 2. Optional Fluffy Addon 1: Skip Leon Intro (Main Campaign only; keeps Leon Must Die intact)
    # -------------------------------------------------------------------------
    if m2.exists():
        shutil.rmtree(m2)
    write_file(
        m2 / "modinfo.ini",
        "\n".join([
            "name=Skip Leon Intro",
            f"version={VERSION}",
            "description=Skips Leon's street intro and starts straight at Grace waking up in the Care Center. Keeps Leon's starting gear and adds the items from the street (1 Green Herb, 10 Handgun Ammo, and 1 Hand Grenade) to his inventory. Works with or without the main mod enabled.",
            "author=Pentodo",
            f"homepage={HOMEPAGE}",
            f"category={CATEGORY}",
            "AddonFor=Better Skip Mod",
            "",
        ]),
    )
    write_file(
        m2 / "natives/stm/leveldesign/chapter/chap1_10/levelflow/scene/chap1_10_main.scn.21",
        build_leon_skip_main_scn(chap1_10_main_src, wait_seconds=0.25),
    )
    write_file(
        m2 / "natives/stm/leveldesign/item/userdata/inventorysetupuserdata/chap1_10_inventorysetupuserdata.user.3",
        build_leon_items_user(),
    )

    # -------------------------------------------------------------------------
    # 3. Optional Fluffy Addon 2: Skip Orphanage
    # -------------------------------------------------------------------------
    if m3.exists():
        shutil.rmtree(m3)
    write_file(
        m3 / "modinfo.ini",
        "\n".join([
            "name=Skip Orphanage",
            f"version={VERSION}",
            "description=Skips Chloe's Orphanage flashback section. Works with or without the main mod enabled.",
            "author=Pentodo / Kussy",
            f"homepage={HOMEPAGE}",
            f"category={CATEGORY}",
            "AddonFor=Better Skip Mod",
            "",
        ]),
    )
    write_file(m3 / "natives/stm/gameassets/content/maingame/scene/ff_02.scn.21", ff02_bytes)
    write_file(m3 / "natives/stm/leveldesign/chapter/ff_02/orphanage_skip.scn.21", orph_bytes)

    # -------------------------------------------------------------------------
    # 4. Nexus Mods / Fluffy Mod Manager zip package
    # -------------------------------------------------------------------------
    dist_dir = ROOT / "dist"
    if dist_dir.exists():
        shutil.rmtree(dist_dir)
    create_zip(dist_dir / f"Better Skip Mod-v{VERSION}.zip", [m1, m2, m3])

    print("\nBuild complete.")


if __name__ == "__main__":
    main()
