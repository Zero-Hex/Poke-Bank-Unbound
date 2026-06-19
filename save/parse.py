"""
save/parse.py — Save-format parsing and mon-struct conversion.

Flask-free and request-free: the species/level/exp tables and database loaders,
mon parsers (PC 58-byte and party 100-byte layouts), trainer/box-name readers,
the box-rename writer, save validation, the full parse_save, and the
party<->PC struct converters. Moved verbatim from app.py in phase 3 of the
monolith breakup; app.py re-exports every name so callers and tests are
unchanged.

Note: _db_growth_cache/_db_base_stats_cache are module globals REBOUND by
parse_save and read by pc_to_party — they live here together on purpose and are
deliberately NOT re-exported by value anywhere.
"""

import struct, json, math, bisect

from core.paths import BASE_DIR
from save.binary import (
    SECTION_SIZE, SECTION_PAYLOAD_MAX, PRESET_SECTOR_ID, OPAQUE_SECTION_IDS,
    POKEMON_STREAM_SECTORS, SECTOR_PAYLOAD, PC_BLOCK_HEADER, MON_SIZE,
    SLOTS_PER_BOX, STREAM_BOXES, OFF_CHECKSUM, OFF_SECTION_ID, OFF_SAVE_IDX,
    BOX_NAMES_1_14_OFF, BOX_NAMES_15_25_OFF, BOX_NAME_SIZE, FALLBACK_BOX_LAYOUTS,
    ru16, ru32, wu16, recalculate_checksum, find_active_sections,
    find_all_section_offsets, is_split_slot, build_stream_buffer,
    read_stream_slot, read_fallback_slot, get_fallback_section_offsets, is_empty,
)
from unbound_codec import CHARMAP, decode_name, encode_name, verify_checksums

NATURES = ["Hardy","Lonely","Brave","Adamant","Naughty","Bold","Docile",
           "Relaxed","Impish","Lax","Timid","Hasty","Serious","Jolly",
           "Naive","Modest","Mild","Quiet","Bashful","Rash","Calm",
           "Gentle","Sassy","Careful","Quirky"]

# In-memory session state (`session`) is imported from core.state.

# ---------------------------------------------------------------------------
# Box names
# ---------------------------------------------------------------------------
def read_box_names(data, sections):
    sec13_off = sections[13]['offset']
    names = {}
    for i in range(14):
        raw = data[sec13_off + BOX_NAMES_1_14_OFF + i*BOX_NAME_SIZE :
                   sec13_off + BOX_NAMES_1_14_OFF + i*BOX_NAME_SIZE + BOX_NAME_SIZE]
        names[i+1] = decode_name(raw)
    for slot in range(11):
        raw = data[sec13_off + BOX_NAMES_15_25_OFF + slot*BOX_NAME_SIZE :
                   sec13_off + BOX_NAMES_15_25_OFF + slot*BOX_NAME_SIZE + BOX_NAME_SIZE]
        name = decode_name(raw)
        if slot == 0:
            names[0] = name
        else:
            names[25 - slot] = name
    return names

def _box_name_offset(sections, box):
    """Absolute byte offset of a PC box's name in the active section 13, or None.
    Boxes 1-14 live at +0x3C4; boxes 15-24 at +0x361 (reverse-ordered, matching
    read_box_names). Box names sit inside section 13's checksummed 0x450 region."""
    sec13 = sections[13]['offset']
    if 1 <= box <= 14:
        return sec13 + BOX_NAMES_1_14_OFF + (box - 1) * BOX_NAME_SIZE
    if 15 <= box <= 24:
        return sec13 + BOX_NAMES_15_25_OFF + (25 - box) * BOX_NAME_SIZE
    return None

def write_box_name(data, box, name):
    """Rename a PC box (1-24) in place. The name lives in section 13's checksummed
    region, so section 13 is recalculated. Returns True on success."""
    sections = find_active_sections(data)
    off = _box_name_offset(sections, box)
    if off is None:
        return False
    data[off:off + BOX_NAME_SIZE] = encode_name(name, BOX_NAME_SIZE)
    for abs_off in find_all_section_offsets(data, 13):
        recalculate_checksum(data, abs_off)
    return True

# ---------------------------------------------------------------------------
# Database loading
# ---------------------------------------------------------------------------
def find_data_dir():
    for p in [BASE_DIR / "data",
              BASE_DIR.parent / "data"]:
        if (p / "pokemon.txt").exists():
            return p
    return None

def load_databases():
    data_dir = find_data_dir()
    if not data_dir:
        return None

    db = {}

    # Species
    db['species'] = {}
    for line in (data_dir / "pokemon.txt").read_text(encoding="utf-8", errors="ignore").splitlines():
        if ":" in line:
            l, r = line.split(":", 1)
            if l.strip().isdigit():
                db['species'][int(l.strip())] = r.strip()

    # Growth rates
    raw_gr = json.loads((data_dir / "species_growth_rates.json").read_text())
    db['growth'] = {}
    for sid, meta in raw_gr.items():
        if str(sid).isdigit() and isinstance(meta, dict):
            r = meta.get("growth_rate")
            if r is not None:
                db['growth'][int(sid)] = int(r)

    # Abilities
    db['abilities'] = {}
    if (data_dir / "abilities.txt").exists():
        for line in (data_dir / "abilities.txt").read_text(encoding="utf-8", errors="ignore").splitlines():
            if ":" in line:
                l, r = line.split(":", 1)
                if l.strip().isdigit():
                    db['abilities'][int(l.strip())] = r.strip()

    # Species ability meta
    db['ability_meta'] = {}
    if (data_dir / "species_abilities_meta.json").exists():
        raw = json.loads((data_dir / "species_abilities_meta.json").read_text())
        for sid, meta in raw.items():
            if str(sid).isdigit():
                db['ability_meta'][int(sid)] = meta

    # Items
    db['items'] = {}
    if (data_dir / "items.txt").exists():
        for line in (data_dir / "items.txt").read_text(encoding="utf-8", errors="ignore").splitlines():
            if ":" in line:
                l, r = line.split(":", 1)
                if l.strip().isdigit():
                    db['items'][int(l.strip())] = r.strip()

    # Moves
    db['moves'] = {}
    if (data_dir / "moves.txt").exists():
        for line in (data_dir / "moves.txt").read_text(encoding="utf-8", errors="ignore").splitlines():
            if ":" in line:
                l, r = line.split(":", 1)
                if l.strip().isdigit():
                    db['moves'][int(l.strip())] = r.strip()

    # Gender thresholds
    db['gender'] = {}
    if (data_dir / "species_identity_meta.json").exists():
        raw = json.loads((data_dir / "species_identity_meta.json").read_text())
        for sid, meta in raw.items():
            if str(sid).isdigit() and isinstance(meta, dict):
                t = meta.get("gender_threshold")
                if t is not None:
                    db['gender'][int(sid)] = int(t) & 0xFF

    # Base stats (hp, atk, def, spe, spa, spd)
    db['base_stats'] = {}
    if (data_dir / "species_base_stats.json").exists():
        raw = json.loads((data_dir / "species_base_stats.json").read_text())
        for sid, stats in raw.items():
            if str(sid).isdigit() and isinstance(stats, dict):
                db['base_stats'][int(sid)] = stats

    return db

# ---------------------------------------------------------------------------
# Level calculation
# ---------------------------------------------------------------------------
def _exp_at(rate, n):
    if n <= 1: return 0
    if n > 100: n = 100
    if rate == 0: return n**3
    if rate == 1:
        if n<=50: return int(n**3*(100-n)/50)
        if n<=68: return int(n**3*(150-n)/100)
        if n<=98: return int(n**3*((1911-10*n)/3)/500)
        return int(n**3*(160-n)/100)
    if rate == 2:
        if n<=15: return int(n**3*((math.floor((n+1)/3)+24)/50))
        if n<=36: return int(n**3*((n+14)/50))
        return int(n**3*((math.floor(n/2)+32)/50))
    if rate == 3: return int(1.2*n**3-15*n**2+100*n-140)
    if rate == 4: return int(4*n**3/5)
    if rate == 5: return int(5*n**3/4)
    return n**3

# Per growth-rate experience thresholds, computed once. calc_level runs for every
# mon on every parse, so precompute exp_at(2..101) per rate and binary-search it
# instead of re-deriving the cubic up to 100 times per call.
_LEVEL_THRESHOLDS = {}

def _level_thresholds(rate):
    t = _LEVEL_THRESHOLDS.get(rate)
    if t is None:
        t = [_exp_at(rate, n) for n in range(2, 102)]
        _LEVEL_THRESHOLDS[rate] = t
    return t

def calc_level(rate, exp):
    # Smallest level whose next-level threshold exceeds exp (matches the old
    # linear scan exactly), clamped to 100.
    return min(bisect.bisect_right(_level_thresholds(rate), exp) + 1, 100)

# ---------------------------------------------------------------------------
# Mon parsing
# ---------------------------------------------------------------------------
def is_shiny(otid, pid):
    return ((otid & 0xFFFF) ^ (otid >> 16) ^ (pid & 0xFFFF) ^ (pid >> 16)) < 16

def gender_from_pid(pid, threshold):
    if threshold is None: return "?"
    if threshold == 0:    return "♂"
    if threshold == 254:  return "♀"
    if threshold == 255:  return "—"
    return "♀" if (pid & 0xFF) < threshold else "♂"

def parse_pc_mon(raw, box, slot, db):
    if is_empty(raw): return None
    pid  = ru32(raw, 0x00)
    otid = ru32(raw, 0x04)
    sp   = ru16(raw, 0x1C)
    exp  = ru32(raw, 0x20)
    if sp == 0 or sp > 2500: return None

    nick_raw = raw[0x08:0x12]
    nick = decode_name(nick_raw)
    species_name = db['species'].get(sp, f"#{sp}")
    if not nick or nick == species_name[:len(nick)]:
        nick = species_name

    rate  = db['growth'].get(sp, 0)
    level = calc_level(rate, exp)

    # IVs (bitpacked at 0x36, 5 bits each)
    iv_raw = ru32(raw, 0x36) if len(raw) >= 0x3A else 0
    ivs = {
        'hp':  iv_raw & 0x1F,
        'atk': (iv_raw >> 5) & 0x1F,
        'def': (iv_raw >> 10) & 0x1F,
        'spe': (iv_raw >> 15) & 0x1F,
        'spa': (iv_raw >> 20) & 0x1F,
        'spd': (iv_raw >> 25) & 0x1F,
    }

    # EVs at 0x2C, 1 byte each
    evs = {
        'hp':  raw[0x2C] if len(raw) > 0x2C else 0,
        'atk': raw[0x2D] if len(raw) > 0x2D else 0,
        'def': raw[0x2E] if len(raw) > 0x2E else 0,
        'spe': raw[0x2F] if len(raw) > 0x2F else 0,
        'spa': raw[0x30] if len(raw) > 0x30 else 0,
        'spd': raw[0x31] if len(raw) > 0x31 else 0,
    }

    # Moves: 4 x 10-bit values bitpacked at 0x27 (5 bytes = 40 bits)
    if len(raw) >= 0x2C:
        bits40 = int.from_bytes(raw[0x27:0x2C], 'little')
        moves_raw = [(bits40 >> (10*i)) & 0x3FF for i in range(4)]
    else:
        moves_raw = [0, 0, 0, 0]
    moves = [db['moves'].get(m, f"Move#{m}") if m else "" for m in moves_raw]

    # Nature
    nature = NATURES[pid % 25] if pid > 0 else "—"

    # Ability — CFRU: bit 31 of IV word is the hidden-ability flag; regular
    # ability slot (1 or 2) is determined by pid & 1, same as vanilla Gen III.
    hidden = (iv_raw >> 31) & 1
    ability_slot = 2 if hidden else (pid & 1)
    ability_name = "—"
    meta = db['ability_meta'].get(sp)
    if meta:
        if ability_slot == 2:
            ab_id = meta.get("hidden_ability_id") or meta.get("ability_1_id")
        elif ability_slot == 1:
            ab_id = meta.get("ability_2_id") or meta.get("ability_1_id")
        else:
            ab_id = meta.get("ability_1_id")
        if ab_id:
            ability_name = db['abilities'].get(ab_id, "—")

    # Item
    item_id = ru16(raw, 0x1E) if len(raw) >= 0x20 else 0
    item_name = db['items'].get(item_id, "") if item_id else ""

    # Shiny
    shiny = is_shiny(otid, pid)

    # Gender
    gender = gender_from_pid(pid, db['gender'].get(sp))

    return {
        "pid":     pid,
        "species": sp,
        "name":    species_name,
        "nick":    nick,
        "level":   level,
        "nature":  nature,
        "gender":  gender,
        "shiny":   shiny,
        "ability": ability_name,
        "item":    item_name,
        "item_id": item_id,
        "moves":   moves,
        "ivs":     ivs,
        "evs":     evs,
        "box":     box,
        "slot":    slot,
    }

def parse_party_mon(raw, slot, db):
    """Party mons use a different offset layout."""
    if is_empty(raw): return None
    pid  = ru32(raw, 0x00)
    otid = ru32(raw, 0x04)
    sp   = ru16(raw, 0x20)
    exp  = ru32(raw, 0x24)
    if sp == 0 or sp > 2500: return None

    nick_raw = raw[0x08:0x12]
    nick = decode_name(nick_raw)
    species_name = db['species'].get(sp, f"#{sp}")
    if not nick: nick = species_name

    rate  = db['growth'].get(sp, 0)
    level = calc_level(rate, exp)

    # Party moves at 0x2C (plain u16s)
    moves = []
    for i in range(4):
        mid = ru16(raw, 0x2C + i*2)
        moves.append(db['moves'].get(mid, f"Move#{mid}") if mid else "")

    # EVs at 0x38 (confirmed from CFRU party mon format: hp,atk,def,spe,spa,spd)
    evs = {
        'hp':  raw[0x38] if len(raw) > 0x38 else 0,
        'atk': raw[0x39] if len(raw) > 0x39 else 0,
        'def': raw[0x3A] if len(raw) > 0x3A else 0,
        'spe': raw[0x3B] if len(raw) > 0x3B else 0,
        'spa': raw[0x3C] if len(raw) > 0x3C else 0,
        'spd': raw[0x3D] if len(raw) > 0x3D else 0,
    }

    # IVs at 0x48 (confirmed from CFRU party mon format)
    iv_raw = ru32(raw, 0x48) if len(raw) >= 0x4C else 0
    ivs = {
        'hp':  iv_raw & 0x1F,
        'atk': (iv_raw >> 5) & 0x1F,
        'def': (iv_raw >> 10) & 0x1F,
        'spe': (iv_raw >> 15) & 0x1F,
        'spa': (iv_raw >> 20) & 0x1F,
        'spd': (iv_raw >> 25) & 0x1F,
    }

    nature = NATURES[pid % 25]
    shiny  = is_shiny(otid, pid)
    gender = gender_from_pid(pid, db['gender'].get(sp))

    hidden = (iv_raw >> 31) & 1
    ability_slot = 2 if hidden else (pid & 1)
    ability_name = "—"
    meta = db['ability_meta'].get(sp)
    if meta:
        if ability_slot == 2:
            ab_id = meta.get("hidden_ability_id") or meta.get("ability_1_id")
        elif ability_slot == 1:
            ab_id = meta.get("ability_2_id") or meta.get("ability_1_id")
        else:
            ab_id = meta.get("ability_1_id")
        if ab_id:
            ability_name = db['abilities'].get(ab_id, "—")

    item_id   = ru16(raw, 0x22)
    item_name = db['items'].get(item_id, "") if item_id else ""

    return {
        "pid":     pid,
        "species": sp,
        "name":    db['species'].get(sp, f"#{sp}"),
        "nick":    nick,
        "level":   level,
        "nature":  nature,
        "gender":  gender,
        "shiny":   shiny,
        "ability": ability_name,
        "item":    item_name,
        "item_id": item_id,
        "moves":   moves,
        "ivs":     ivs,
        "evs":     evs,
        "box":     "party",
        "slot":    slot,
    }

# ---------------------------------------------------------------------------
# Trainer info
# ---------------------------------------------------------------------------
def read_trainer_info(data, sections):
    # Section 0 = vanilla SaveBlock2 (trainer identity, untouched by CFRU)
    # Section 1 = CFRU SaveBlock1 (money, badges, dex flags)
    sec0 = sections[0]['offset']
    sec1 = sections[1]['offset']

    name      = decode_name(data[sec0 + 0x00 : sec0 + 0x07]) or "???"
    gender    = "♀" if data[sec0 + 0x08] else "♂"
    tid       = ru16(data, sec0 + 0x0A)
    sid       = ru16(data, sec0 + 0x0C)

    # In-game playtime from section 0 (only advances during normal-speed play)
    playtime_h = ru16(data, sec0 + 0x0E)
    playtime_m = data[sec0 + 0x10]

    # Money at sec1+0x290 (plain u32, no encryption in CFRU)
    money = ru32(data, sec1 + 0x290)

    # Badge mask at sec1+0xFE4 — bit N = badge N+1
    badge_mask = data[sec1 + 0xFE4]
    badges     = bin(badge_mask).count('1')

    # National dex unlocked if sec0+0x1A == 0xDA
    national_dex = data[sec0 + 0x1A] == 0xDA

    sid = ru16(data, sec0 + 0x0C)

    return {
        "name":         name,
        "tid":          tid,
        "sid":          sid,
        "sid":          sid,
        "gender":       gender,
        "playtime":     f"{playtime_h}h {playtime_m}m",
        "money":        f"${money:,}",
        "badges":       badges,
        "national_dex": national_dex,
    }

# ---------------------------------------------------------------------------
# Full save parse
# ---------------------------------------------------------------------------
# Cache for growth rates and base stats so pc_to_party can use them without db access
_db_growth_cache = {}
_db_base_stats_cache = {}

PORTA_PC_ITEM_ID = 368

def has_porta_pc(data: bytearray) -> bool:
    """
    Return True if the Porta-PC (item 368) is in the save's key items pocket.
    Uses dynamic scanning to find the key items pocket — CFRU stores it in the
    extra save data area rather than at a fixed section/offset like vanilla FireRed.
    """
    # Load key item IDs to identify the pocket by its contents
    try:
        import json
        from pathlib import Path
        dd = find_data_dir()
        km = json.loads((dd / "item_pocket_map.json").read_text())
        key_ids = set(km["pockets"]["key"]["ids"])
    except Exception:
        # Fallback: just scan the whole save for item 368 with qty>0
        i = 0
        while i < len(data) - 3:
            if ru16(data, i) == PORTA_PC_ITEM_ID and ru16(data, i+2) > 0:
                return True
            i += 4
        return False

    # Scan save for a contiguous run of key item IDs (pocket) that contains item 368
    i = 0
    while i < len(data) - 3:
        iid = ru16(data, i)
        if iid in key_ids:
            # Possible pocket start — walk forward while items are all key items
            start = i; count = 0; found = False
            j = i
            while j < len(data) - 3:
                iid2 = ru16(data, j)
                if iid2 == 0: break
                if iid2 not in key_ids: break
                if iid2 == PORTA_PC_ITEM_ID and ru16(data, j+2) > 0:
                    found = True
                count += 1; j += 4
            if count >= 5 and found:
                return True
            i = j + 4
        else:
            i += 4
    return False


def validate_save(data):
    """Return a user-facing error string if `data` isn't a readable Unbound
    save, else None. Guards against truncated/garbage/wrong-game files so the
    loader fails with a clear message instead of a traceback."""
    if len(data) not in (131072, 131088):
        return f"Unexpected file size {len(data)} bytes — expected a 128 KB .sav."
    try:
        sections = find_active_sections(data)
    except Exception:
        return "Could not read this save — the file looks corrupt."
    required = {0, 1} | set(POKEMON_STREAM_SECTORS)
    if not required.issubset(sections):
        return "This doesn't look like a Pokémon Unbound save (missing data sections)."
    try:
        results = verify_checksums(data)
    except Exception:
        return "Could not validate this save — the file looks corrupt."
    valid = sum(1 for *_, ok in results if ok)
    if not results or valid < len(results) * 0.5:
        return "Save checksums don't validate — the file is corrupt or from a different game."
    return None


def parse_save(data, db):
    global _db_growth_cache, _db_base_stats_cache
    _db_growth_cache    = db.get('growth', {})
    _db_base_stats_cache = db.get('base_stats', {})
    sections  = find_active_sections(data)
    stream    = bytearray(build_stream_buffer(data, sections))
    fb_secs   = get_fallback_section_offsets(data)
    box_names = read_box_names(data, sections)
    trainer   = read_trainer_info(data, sections)

    # Party
    sec1_off = sections[1]['offset']
    party_count = min(ru32(data, sec1_off + 0x34), 6)
    party = []
    for i in range(6):
        raw = bytearray(data[sec1_off + 0x38 + i*100 : sec1_off + 0x38 + i*100 + 100])
        if i < party_count and not is_empty(raw):
            mon = parse_party_mon(raw, i+1, db)
            if mon: party.append(mon)
        else:
            party.append(None)

    # PC boxes
    boxes = []
    for box in range(1, 25):
        box_slots = 21 if box == 20 else 30
        slots = []
        for slot in range(1, box_slots + 1):
            # Split slots straddle a save-sector boundary. They are read and
            # written transparently via the contiguous stream buffer (verified
            # lossless against mGBA), so they hold real Pokémon like any other
            # slot. `split` is kept purely as an informational flag for the UI.
            split = is_split_slot(box, slot) if box <= STREAM_BOXES else False
            if box <= STREAM_BOXES:
                raw = read_stream_slot(stream, box, slot)
            else:
                raw = read_fallback_slot(data, fb_secs, box, slot)
            if raw is None or is_empty(raw):
                slots.append({"split": split, "mon": None})
            else:
                mon = parse_pc_mon(raw, box, slot, db)
                slots.append({"split": split, "mon": mon})
        name = box_names.get(box, f"Box{box}")
        if not name or name == f"Box{box}":
            name = f"Box {box}"
        boxes.append({"box": box, "name": name, "slots": slots})

    # Preset box (box 26)
    sec0_off = sections[0]['offset']
    preset_slots = []
    for slot in range(1, 31):
        off = sec0_off + 0xB0 + (slot-1)*MON_SIZE
        raw = bytearray(data[off:off+MON_SIZE]) if off+MON_SIZE <= len(data) else None
        if raw is None or is_empty(raw):
            preset_slots.append({"split": False, "mon": None})
        else:
            mon = parse_pc_mon(raw, 26, slot, db)
            preset_slots.append({"split": False, "mon": mon})
    preset_name = box_names.get(0, "Preset")
    if not preset_name: preset_name = "Preset"
    boxes.append({"box": 26, "name": preset_name, "slots": preset_slots})

    return {
        "trainer": trainer,
        "party":   party,
        "boxes":   boxes,
    }

# ---------------------------------------------------------------------------
# Apply moves and write save
# ---------------------------------------------------------------------------
def party_to_pc(party_raw):
    """Convert 100-byte party mon to 58-byte PC format.
    Offsets verified from CFRU empirical format map.
    Party: 0x20=Species, 0x22=Item, 0x24=EXP, 0x28=PP_ups(3)
           0x2C=Moves 4xu16, 0x38=EVs(6), 0x44=IVs/misc(8)
    PC:    0x1C=Species, 0x1E=Item, 0x20=EXP, 0x24=PP_ups(3)
           0x27=Moves bitpacked(5), 0x2C=EVs(6), 0x32=IVs(4)
    """
    if is_empty(party_raw[:6]):
        return bytes(MON_SIZE)
    pc = bytearray(MON_SIZE)
    pc[0x00:0x04] = party_raw[0x00:0x04]  # PID
    pc[0x04:0x08] = party_raw[0x04:0x08]  # OTID
    pc[0x08:0x12] = party_raw[0x08:0x12]  # Nickname
    pc[0x12:0x1B] = party_raw[0x12:0x1B]  # Language/misc/OT/mark
    struct.pack_into("<H", pc, 0x1C, ru16(party_raw, 0x20))  # Species
    struct.pack_into("<H", pc, 0x1E, ru16(party_raw, 0x22))  # Item
    struct.pack_into("<I", pc, 0x20, ru32(party_raw, 0x24))  # EXP
    pc[0x24:0x27] = party_raw[0x28:0x2B]                    # PP_ups
    # Moves: party plain u16s at 0x2C → PC bitpacked 4x10-bit at 0x27
    moves = [ru16(party_raw, 0x2C + i*2) for i in range(4)]
    bits  = ((moves[0] & 0x3FF) | ((moves[1] & 0x3FF) << 10) |
             ((moves[2] & 0x3FF) << 20) | ((moves[3] & 0x3) << 30)) & 0xFFFFFFFF
    struct.pack_into("<I", pc, 0x27, bits)
    pc[0x2B] = (moves[3] >> 2) & 0xFF
    pc[0x2C:0x32] = party_raw[0x38:0x3E]  # EVs  party@0x38 → pc@0x2C
    pc[0x36:0x3A] = party_raw[0x48:0x4C]  # IVs  party@0x48 → pc@0x36  (confirmed working offsets)
    return bytes(pc)


def _calc_stat(base, ev, iv, level, nature_mult):
    """Standard Gen III stat formula."""
    val = int((2 * base + iv + ev // 4) * level / 100) + 5
    return max(1, int(val * nature_mult))

def _calc_hp(base, ev, iv, level):
    """Standard Gen III HP formula."""
    return int((2 * base + iv + ev // 4) * level / 100) + level + 10

# Nature stat multipliers: [atk, def, spe, spa, spd] index by nature
_NATURE_MODS = [
    (1.0,1.0,1.0,1.0,1.0),  # Hardy
    (1.1,0.9,1.0,1.0,1.0),  # Lonely
    (1.1,1.0,0.9,1.0,1.0),  # Brave
    (1.1,1.0,1.0,0.9,1.0),  # Adamant
    (1.1,1.0,1.0,1.0,0.9),  # Naughty
    (0.9,1.1,1.0,1.0,1.0),  # Bold
    (1.0,1.0,1.0,1.0,1.0),  # Docile
    (1.0,1.1,0.9,1.0,1.0),  # Relaxed
    (1.0,1.1,1.0,0.9,1.0),  # Impish
    (1.0,1.1,1.0,1.0,0.9),  # Lax
    (0.9,1.0,1.1,1.0,1.0),  # Timid
    (1.0,0.9,1.1,1.0,1.0),  # Hasty
    (1.0,1.0,1.0,1.0,1.0),  # Serious
    (1.0,1.0,1.1,0.9,1.0),  # Jolly
    (1.0,1.0,1.1,1.0,0.9),  # Naive
    (0.9,1.0,1.0,1.1,1.0),  # Modest
    (1.0,0.9,1.0,1.1,1.0),  # Mild
    (1.0,1.0,0.9,1.1,1.0),  # Quiet
    (1.0,1.0,1.0,1.0,1.0),  # Bashful
    (1.0,1.0,1.0,1.1,0.9),  # Rash
    (0.9,1.0,1.0,1.0,1.1),  # Calm
    (1.0,0.9,1.0,1.0,1.1),  # Gentle
    (1.0,1.0,0.9,1.0,1.1),  # Sassy
    (1.0,1.0,1.0,0.9,1.1),  # Careful
    (1.0,1.0,1.0,1.0,1.0),  # Quirky
]

def pc_to_party(pc_raw, existing_party_raw=None):
    """Convert 58-byte PC mon to 100-byte party format with full stat calculation."""
    if is_empty(pc_raw):
        return bytes(100)
    party = bytearray(100)
    # If there's an existing party mon there, start from it to preserve
    # any fields we don't explicitly set (status, etc.)
    if existing_party_raw and not is_empty(existing_party_raw[:6]):
        party[:] = existing_party_raw[:100]
    # Core identity fields
    party[0x00:0x04] = pc_raw[0x00:0x04]  # PID
    party[0x04:0x08] = pc_raw[0x04:0x08]  # OTID
    party[0x08:0x12] = pc_raw[0x08:0x12]  # Nickname
    party[0x12:0x1B] = pc_raw[0x12:0x1B]  # Language/misc/OT/mark
    sp  = ru16(pc_raw, 0x1C)
    exp = ru32(pc_raw, 0x20)
    struct.pack_into("<H", party, 0x20, sp)   # Species
    struct.pack_into("<I", party, 0x24, exp)  # EXP
    struct.pack_into("<H", party, 0x22, ru16(pc_raw, 0x1E))  # Held item
    # Moves: PC bitpacked at 0x27 → party plain u16s at 0x2C
    m0    = ru32(pc_raw, 0x27)
    m3_hi = pc_raw[0x2B]
    moves = [m0 & 0x3FF, (m0>>10) & 0x3FF, (m0>>20) & 0x3FF, ((m0>>30) | (m3_hi<<2)) & 0x3FF]
    for i, mv in enumerate(moves):
        struct.pack_into("<H", party, 0x2C + i*2, mv)
    # PP_ups: PC 0x24 (3 bytes) → party 0x28 (3 bytes)
    party[0x28:0x2B] = pc_raw[0x24:0x27]
    # EVs: PC 0x2C → party 0x38 (hp,atk,def,spe,spa,spd)
    party[0x38:0x3E] = pc_raw[0x2C:0x32]
    # IVs: PC 0x36 (4 bytes) → party 0x48 (matching parse_party_mon confirmed offset)
    party[0x48:0x4C] = pc_raw[0x36:0x3A]
    # PP values at party 0x34 (4 bytes) — set to max PP (base PP, ignoring PP_ups for safety)
    # We just zero them here; the game will restore on next use
    # (leaving existing if swapping same slot)

    # --- Level and stats ---
    rate  = _db_growth_cache.get(sp, 0) if _db_growth_cache else 0
    level = calc_level(rate, exp)
    party[0x54] = level & 0xFF

    # IVs unpacked for stat calc (PC IVs at 0x36, matching parse_pc_mon)
    iv_raw = ru32(pc_raw, 0x36)
    iv = {
        'hp':  iv_raw & 0x1F,
        'atk': (iv_raw >> 5)  & 0x1F,
        'def': (iv_raw >> 10) & 0x1F,
        'spe': (iv_raw >> 15) & 0x1F,
        'spa': (iv_raw >> 20) & 0x1F,
        'spd': (iv_raw >> 25) & 0x1F,
    }
    # EVs
    ev = {
        'hp':  pc_raw[0x2C] if len(pc_raw) > 0x2C else 0,
        'atk': pc_raw[0x2D] if len(pc_raw) > 0x2D else 0,
        'def': pc_raw[0x2E] if len(pc_raw) > 0x2E else 0,
        'spe': pc_raw[0x2F] if len(pc_raw) > 0x2F else 0,
        'spa': pc_raw[0x30] if len(pc_raw) > 0x30 else 0,
        'spd': pc_raw[0x31] if len(pc_raw) > 0x31 else 0,
    }
    # Nature multipliers
    pid    = ru32(pc_raw, 0x00)
    nature = pid % 25
    nm     = _NATURE_MODS[nature]  # (atk, def, spe, spa, spd)

    bs = (_db_base_stats_cache.get(sp) or {}) if _db_base_stats_cache else {}
    if bs:
        max_hp  = _calc_hp(bs.get('hp',45),  ev['hp'],  iv['hp'],  level)
        max_atk = _calc_stat(bs.get('atk',45), ev['atk'], iv['atk'], level, nm[0])
        max_def = _calc_stat(bs.get('def',45), ev['def'], iv['def'], level, nm[1])
        max_spe = _calc_stat(bs.get('spe',45), ev['spe'], iv['spe'], level, nm[2])
        max_spa = _calc_stat(bs.get('spa',45), ev['spa'], iv['spa'], level, nm[3])
        max_spd = _calc_stat(bs.get('spd',45), ev['spd'], iv['spd'], level, nm[4])
    else:
        # Fallback if base stats not available
        max_hp  = max(1, level * 2)
        max_atk = max_def = max_spe = max_spa = max_spd = max(1, level)

    # Write stats to party offsets
    # Current HP = max HP (full health on withdraw)
    struct.pack_into("<H", party, 0x56, max_hp)   # current HP
    struct.pack_into("<H", party, 0x58, max_hp)   # max HP
    struct.pack_into("<H", party, 0x5A, max_atk)
    struct.pack_into("<H", party, 0x5C, max_def)
    struct.pack_into("<H", party, 0x5E, max_spe)
    struct.pack_into("<H", party, 0x60, max_spa)
    struct.pack_into("<H", party, 0x62, max_spd)

    return bytes(party)
