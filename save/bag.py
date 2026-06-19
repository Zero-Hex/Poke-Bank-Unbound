"""
save/bag.py — Bag pockets and held-item writes.

Flask-free: the item pocket tables (main vs Berry pouch routing), item icon
resolution, the two pocket layouts (main: ACTIVE section 13 +0xB6C; berry: fixed
0x1E5E4), the conserving bag primitives (count/add/remove with compaction), the
held-item writers for every mon location (party / stream / preset / fallback),
and the bag readers. Moved verbatim from app.py in phase 4 of the monolith
breakup; app.py re-exports every name so callers and tests are unchanged.

The module-level caches (_ITEM_POCKETS_CACHE, _ITEM_ICON_MAP) are rebound by
their accessors here, so they live in this module and are not re-exported.
"""

import json, os, re

from core.paths import BASE_DIR
from save.binary import (
    SECTOR_PAYLOAD, MON_SIZE, STREAM_BOXES, FALLBACK_BOX_LAYOUTS,
    PRESET_SECTOR_ID, ru16, wu16, recalculate_checksum, find_active_sections,
    find_all_section_offsets, build_stream_buffer, write_stream_buffer,
    read_stream_slot, write_stream_slot, read_fallback_slot, write_fallback_slot,
    get_fallback_section_offsets, is_empty,
)
from save.parse import find_data_dir

# ---------------------------------------------------------------------------
# Items viewer — read-only listing of the regular ("main") item pocket. The
# pocket isn't at a fixed offset in CFRU/Unbound, so locate it by content: the
# longest contiguous run of (itemId u16, quantity u16) entries whose ids belong
# to the main pocket (everything not in ball/berry/tm/hm/key). Quantities are
# stored in plaintext here, so no decryption is needed.
# ---------------------------------------------------------------------------
_ITEM_POCKETS_CACHE = None

def _item_pockets():
    """(main_ids, berry_ids, names), cached from item_pocket_map + items.txt. main =
    everything not in ball/berry/tm/hm/key. These are the two pockets a Pokémon can
    be given to hold (held items + berries)."""
    global _ITEM_POCKETS_CACHE
    if _ITEM_POCKETS_CACHE is None:
        dd = find_data_dir()
        km = json.loads((dd / "item_pocket_map.json").read_text(encoding="utf-8"))["pockets"]
        berry_ids = set(km.get("berry", {}).get("ids", []))
        other = set(berry_ids)
        for k in ("ball", "tm", "hm", "key"):
            other |= set(km.get(k, {}).get("ids", []))
        names = {}
        for line in (dd / "items.txt").read_text(encoding="utf-8", errors="ignore").splitlines():
            if ":" in line:
                a, b = line.split(":", 1)
                if a.strip().isdigit():
                    names[int(a.strip())] = b.strip()
        _ITEM_POCKETS_CACHE = (set(names) - other - {0}, berry_ids, names)
    return _ITEM_POCKETS_CACHE

def _main_item_ids():
    m, _b, names = _item_pockets()
    return m, names

def _item_pocket(item_id):
    """Which bag pocket an item lives in for held-item accounting: 'berry' for the
    Berry pouch, else 'main' (the regular Items pocket)."""
    return "berry" if item_id in _item_pockets()[1] else "main"

# Item-name → sprite filename. Sprites (PokéAPI, slug-named) live in
# static/items/, served at /items/<path>. A few Unbound spellings need an alias;
# anything without a sprite (Z-crystals, some custom items) gets no icon.
_ITEM_ICON_ALIASES = {
    "safety googles": "safety-goggles", "electirizier": "electirizer",
    "adrenal orb": "adrenaline-orb", "terrain ext.": "terrain-extender",
    "fightin gem": "fighting-gem", "weak policy": "weakness-policy",
    "heavy boots": "heavy-duty-boots", "protect pads": "protective-pads",
}
_ITEM_ICON_MAP = None

def _item_icon_map():
    global _ITEM_ICON_MAP
    if _ITEM_ICON_MAP is None:
        base = BASE_DIR / "static" / "items"
        m = {}
        if base.is_dir():
            for root, _dirs, files in os.walk(base):
                for f in files:
                    if f.endswith(".png"):
                        slug = f[:-4]
                        rel = os.path.relpath(os.path.join(root, f), base).replace(os.sep, "/")
                        # Prefer the top-level sprite when a slug exists in several dirs.
                        if slug not in m or root == str(base):
                            m[slug] = rel
        _ITEM_ICON_MAP = m
    return _ITEM_ICON_MAP

def _item_icon(name):
    slug = _ITEM_ICON_ALIASES.get(name.lower())
    if slug is None:
        s = name.lower().replace("é", "e").replace("’", "").replace("'", "").replace(".", "")
        slug = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    rel = _item_icon_map().get(slug)
    return f"/items/{rel}" if rel else None

# Regular ("Items") pocket layout inside section 13. The pocket is a contiguous
# run of (itemId u16, qty u16) slots, terminated by id==0, beginning at +0xB6C and
# extending to the section payload end (0xFF0). Because 0xB6C is PAST section 13's
# checksummed region (SECTION_13_VALID_LEN = 0x450), bag writes do NOT change the
# section checksum — but they MUST target the ACTIVE section-13 copy (highest
# save_idx), since the game reads that one. The earlier whole-file scan could land
# on the stale inactive copy; bounding to the active section fixes that.
# Two equippable bag pockets, both contiguous (itemId u16, qty u16) runs terminated
# by id==0. The main Items pocket lives in section 13 at +0xB6C (past the 0x450
# checksummed region, so writes don't change the section checksum, but must target
# the ACTIVE section-13 copy). The Berry pouch lives at a FIXED file offset in the
# non-slot region (alongside the fallback boxes), so it neither rotates nor is
# checksummed — located by content earlier (0x1E5E4, 75 slots before the next
# structure at 0x1E710).
MAIN_POCKET_OFFSET = 0xB6C        # start of the Items pocket within section 13
MAIN_POCKET_END    = SECTOR_PAYLOAD  # 0xFF0 — pocket runs up to the footer
BERRY_POUCH_START  = 0x1E5E4
BERRY_POUCH_END    = 0x1E710      # 75 slots; next fixed structure begins here

def _pocket_bounds(data, pocket):
    """(start_abs, end_abs) byte offsets of a bag pocket ('main' or 'berry')."""
    if pocket == "berry":
        return BERRY_POUCH_START, BERRY_POUCH_END
    base = find_active_sections(data)[13]['offset']
    return base + MAIN_POCKET_OFFSET, base + MAIN_POCKET_END

def _main_pocket_bounds(data):
    return _pocket_bounds(data, "main")

def _iter_pocket(data, pocket):
    """Yield (offset, item_id, qty) for each filled slot in the given pocket."""
    start, end = _pocket_bounds(data, pocket)
    o = start
    while o + 4 <= end:
        iid = ru16(data, o)
        if iid == 0:
            break
        yield o, iid, ru16(data, o + 2)
        o += 4

def _iter_bag(data):
    """Filled slots of the main Items pocket (kept for callers/tests by that name)."""
    return _iter_pocket(data, "main")

ITEM_QTY_MAX = 999   # in-game stack cap; never write more than the game allows

def _pocket_count(data, pocket, item_id):
    for _o, iid, qty in _iter_pocket(data, pocket):
        if iid == item_id:
            return qty
    return 0

def _pocket_add(data, pocket, item_id, n):
    """Increment an existing stack or append a new slot in `pocket`. Returns True."""
    if item_id <= 0 or n <= 0:
        return False
    for o, iid, qty in _iter_pocket(data, pocket):
        if iid == item_id:
            wu16(data, o + 2, min(qty + n, ITEM_QTY_MAX))
            return True
    start, end = _pocket_bounds(data, pocket)
    o = start
    while o + 4 <= end:
        if ru16(data, o) == 0:
            wu16(data, o, item_id)
            wu16(data, o + 2, min(n, ITEM_QTY_MAX))
            return True
        o += 4
    return False   # pocket full — should never happen in practice

def _pocket_remove(data, pocket, item_id, n):
    """Remove n of item_id from `pocket`; compact (stay contiguous, 0-terminated) if
    the stack hits zero. Returns True if removed, else False (nothing changed)."""
    if item_id <= 0 or n <= 0:
        return False
    target = next(((o, qty) for o, iid, qty in _iter_pocket(data, pocket) if iid == item_id), None)
    if target is None or target[1] < n:
        return False
    o, qty = target
    if qty - n > 0:
        wu16(data, o + 2, qty - n)
        return True
    _start, end = _pocket_bounds(data, pocket)
    nxt = o + 4
    while nxt + 4 <= end:
        data[nxt - 4:nxt] = data[nxt:nxt + 4]
        if ru16(data, nxt) == 0:
            nxt += 4
            break
        nxt += 4
    wu16(data, nxt - 4, 0)
    wu16(data, nxt - 2, 0)
    return True

# Public bag primitives route by the item's pocket, so equip/remove of a berry
# debits/credits the Berry pouch while everything else uses the main Items pocket.
def bag_count(data, item_id):
    return _pocket_count(data, _item_pocket(item_id), item_id)

def bag_add(data, item_id, n=1):
    return _pocket_add(data, _item_pocket(item_id), item_id, n)

def bag_remove(data, item_id, n=1):
    return _pocket_remove(data, _item_pocket(item_id), item_id, n)

OFF_PTY_ITEM = 0x22   # held-item offset within a 100-byte party mon

def _set_party_held_item(data, slot, item_id):
    """Write the held-item bytes on party slot (1-6). The party lives in section 1,
    so the caller must recalculate section 1's checksum after a batch of writes."""
    sec1 = find_active_sections(data)[1]['offset']
    off = sec1 + 0x38 + (slot - 1) * 100 + OFF_PTY_ITEM
    wu16(data, off, item_id & 0xFFFF)

OFF_PC_ITEM = 0x1E   # held-item offset within a 58-byte PC/box mon (decrypted CFRU box)

def _party_slot_raw(data, slot):
    sec1 = find_active_sections(data)[1]['offset']
    off = sec1 + 0x38 + (slot - 1) * 100
    return bytearray(data[off:off + 100])

def _write_mon_item(data, box, slot, item_id):
    """Set the held-item bytes on the mon at (box, slot), recalculating any affected
    checksums. Supports every writable location: party, PC stream boxes (1-19), the
    preset box (26) and the fallback boxes (20-24). Returns True on success, False if
    the target slot is empty / not writable. The held item is a plaintext u16 in
    CFRU's decrypted box/party structs (the same bytes parse_*_mon reads)."""
    if box in ("party", 0):
        if is_empty(_party_slot_raw(data, slot)[:6]):
            return False
        _set_party_held_item(data, slot, item_id)
        for abs_off in find_all_section_offsets(data, 1):
            recalculate_checksum(data, abs_off)
        return True
    box = int(box)
    if 1 <= box <= STREAM_BOXES:
        sections = find_active_sections(data)
        stream = bytearray(build_stream_buffer(data, sections))
        mon = read_stream_slot(stream, box, slot)
        if mon is None or is_empty(mon[:6]):
            return False
        wu16(mon, OFF_PC_ITEM, item_id & 0xFFFF)
        write_stream_slot(stream, box, slot, mon)
        write_stream_buffer(data, sections, stream)   # recalcs sections 5-13
        return True
    if box == 26:   # preset box (section 0, mons at +0xB0)
        sec0 = find_active_sections(data)[0]['offset']
        off = sec0 + 0xB0 + (slot - 1) * MON_SIZE
        if off + MON_SIZE > len(data) or is_empty(data[off:off + 6]):
            return False
        wu16(data, off + OFF_PC_ITEM, item_id & 0xFFFF)
        for abs_off in find_all_section_offsets(data, PRESET_SECTOR_ID):
            recalculate_checksum(data, abs_off)
        return True
    if box in FALLBACK_BOX_LAYOUTS:
        fb = get_fallback_section_offsets(data)
        mon = read_fallback_slot(data, fb, box, slot)
        if mon is None or is_empty(mon[:6]):
            return False
        wu16(mon, OFF_PC_ITEM, item_id & 0xFFFF)
        dirty = write_fallback_slot(data, fb, box, slot, mon)
        for sec_id in dirty:
            for abs_off in find_all_section_offsets(data, sec_id):
                recalculate_checksum(data, abs_off)
        return True
    return False

def read_main_items(data):
    """Return [{id, name, qty, icon}] for the regular items pocket, or []."""
    main_ids, names = _main_item_ids()
    entries = []
    for _o, iid, qty in _iter_bag(data):
        if iid not in main_ids:
            continue   # other pockets shouldn't live here, but stay defensive
        nm = names.get(iid, f"#{iid}")
        entries.append({"id": iid, "name": nm, "qty": qty, "icon": _item_icon(nm)})
    return entries

def read_bag_items(data):
    """[{id, name, qty, icon, pocket}] for the equippable bag — the regular Items
    pocket plus the Berry pouch. This is what the held-item editor searches."""
    main_ids, berry_ids, names = _item_pockets()
    out = []
    for pocket, ids in (("main", main_ids), ("berry", berry_ids)):
        for _o, iid, qty in _iter_pocket(data, pocket):
            if iid not in ids:
                continue
            nm = names.get(iid, f"#{iid}")
            out.append({"id": iid, "name": nm, "qty": qty, "icon": _item_icon(nm), "pocket": pocket})
    return out
