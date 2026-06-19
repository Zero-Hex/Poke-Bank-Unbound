"""
save/binary.py — Pure byte-level primitives for the GBA/CFRU save format.

Everything here is Flask-free and state-free: u16/u32 helpers, the GBA additive
checksum, active-section resolution (highest save_idx per sec_id), the contiguous
PC stream buffer ([currentBox u32][box data] across sectors 5-13), split-slot
math, and the fallback box (20-24) layouts. Moved verbatim from app.py in phase 2
of the monolith breakup; app.py re-exports every name so callers and tests are
unchanged.
"""

import struct

# ---------------------------------------------------------------------------
# Constants (mirrors save_core.py)
# ---------------------------------------------------------------------------
SECTION_SIZE          = 0x1000
SECTION_PAYLOAD_MAX   = 0xFF0   # = SECTOR_PAYLOAD; checksum covers payload only, not footer
SECTION_13_VALID_LEN  = 0x450
PRESET_SECTOR_ID      = 0
PRESET_VALID_LEN      = 0xADC
SECTION_3_VALID_LEN   = 0xFEC   # Fallback box storage section 3
SECTION_4_VALID_LEN   = 0xD94   # SaveBlock1 tail — valid payload is shorter than max
OPAQUE_SECTION_IDS    = {4}
POKEMON_STREAM_SECTORS = [5,6,7,8,9,10,11,12,13]
SECTOR_PAYLOAD        = 0xFF0
PC_BLOCK_HEADER       = 4   # leading currentBox u32 before PC box data
MON_SIZE              = 58
SLOTS_PER_BOX         = 30
STREAM_BOXES          = 19   # Boxes stored in stream sectors 5-13
STREAM_BOXES_WRITABLE = 19   # Same — all stream boxes are writable
OFF_CHECKSUM          = 0xFF6
OFF_VALID_LEN         = 0xFF0
OFF_SECTION_ID        = 0xFF4
OFF_SAVE_IDX          = 0xFFC
BOX_NAMES_1_14_OFF    = 0x03C4
BOX_NAMES_15_25_OFF   = 0x0361
BOX_NAME_SIZE         = 9

# Fallback box layouts: (type, slot_start, slot_end, offset)
# type 'absolute' = offset from save file start
# type 'section'  = (section_id, slot_start, slot_end, rel_offset_within_section_payload)
# Box 20 has a 16-byte internal gap after slot 21 — handled by read/write_fallback_slot
FALLBACK_BOX_LAYOUTS = {
    20: [('absolute', 1,  21, 0x1EB0C),           # slots 1-21 sequential
         ('absolute', 22, 30, 0x1EB0C + 16 + 21*58)],  # slots 22-30 after 16-byte gap
    21: [('absolute', 1,  30, 0x1F1E8)],
    22: [('absolute', 1,  30, 0x1F8B4)],
    23: [('section',  2,  1,   4,  0x0F18),        # sec2 payload slots 1-4
         ('section',  3,  5,  30,  0x0010)],       # sec3 payload slots 5-30
    24: [('section',  3,  1,  30,  0x05F4)],
}

# ---------------------------------------------------------------------------
# Binary helpers
# ---------------------------------------------------------------------------
def ru16(b, o): return struct.unpack_from("<H", b, o)[0]
def ru32(b, o): return struct.unpack_from("<I", b, o)[0]
def wu16(b, o, v): struct.pack_into("<H", b, o, v & 0xFFFF)


# ---------------------------------------------------------------------------
# Checksum
# ---------------------------------------------------------------------------
def gba_checksum(data, offset, length):
    total = 0
    full = length - (length % 4)
    for i in range(0, full, 4):
        total = (total + ru32(data, offset + i)) & 0xFFFFFFFF
    if length % 4:
        tail = [0,0,0,0]
        for i in range(length % 4):
            tail[i] = data[offset + full + i]
        word = tail[0] | (tail[1]<<8) | (tail[2]<<16) | (tail[3]<<24)
        total = (total + word) & 0xFFFFFFFF
    return ((total >> 16) + (total & 0xFFFF)) & 0xFFFF

def recalculate_checksum(data, section_offset):
    sec_id    = ru16(data, section_offset + OFF_SECTION_ID)
    valid_raw = ru32(data, section_offset + OFF_VALID_LEN)
    if sec_id in OPAQUE_SECTION_IDS:
        return
    if sec_id == PRESET_SECTOR_ID:
        valid_len = PRESET_VALID_LEN
    elif sec_id == 3:
        valid_len = SECTION_3_VALID_LEN
    elif sec_id == 4:
        valid_len = SECTION_4_VALID_LEN
    elif sec_id == 13:
        valid_len = SECTION_13_VALID_LEN
    else:
        valid_len = min(valid_raw, SECTION_PAYLOAD_MAX) if valid_raw else SECTION_PAYLOAD_MAX
    chk = gba_checksum(data, section_offset, valid_len)
    wu16(data, section_offset + OFF_CHECKSUM, chk)

# ---------------------------------------------------------------------------
# Section management
# ---------------------------------------------------------------------------
def find_active_sections(data):
    sections = {}
    for i in range(0, len(data), SECTION_SIZE):
        if i + SECTION_SIZE > len(data): break
        sec_id   = ru16(data, i + OFF_SECTION_ID)
        save_idx = ru32(data, i + OFF_SAVE_IDX)
        if sec_id not in sections or save_idx > sections[sec_id]['idx']:
            sections[sec_id] = {'offset': i, 'idx': save_idx}
    return sections

def find_all_section_offsets(data, target_id):
    result = []
    for i in range(0, len(data), SECTION_SIZE):
        if i + SECTION_SIZE > len(data): break
        if ru16(data, i + OFF_SECTION_ID) == target_id:
            result.append(i)
    return result

# ---------------------------------------------------------------------------
# Split slot detection
# ---------------------------------------------------------------------------
def find_split_slots():
    # Slots whose mon straddles a sector boundary. With the contiguous PC block
    # (box data offset by PC_BLOCK_HEADER) these are written/read correctly like
    # any other slot; the set is kept only as an informational marker.
    split = set()
    for i in range(len(POKEMON_STREAM_SECTORS)):
        boundary = (i + 1) * SECTOR_PAYLOAD - PC_BLOCK_HEADER
        if boundary % MON_SIZE != 0:
            split.add(boundary // MON_SIZE)
    return split

SPLIT_SLOT_INDICES = find_split_slots()

def slot_index(box, slot):
    return (box - 1) * SLOTS_PER_BOX + (slot - 1)

def is_split_slot(box, slot):
    return slot_index(box, slot) in SPLIT_SLOT_INDICES

# ---------------------------------------------------------------------------
# PC stream
# ---------------------------------------------------------------------------
# The PC storage is one contiguous SaveBlock spread across the stream sectors:
# [currentBox: u32][box data ...]. It is reconstructed by concatenating each
# sector's full 0xFF0-byte payload (NOT a +4 window). Box data therefore begins
# PC_BLOCK_HEADER bytes into the reconstructed block — the buffer returned here
# is box-data only, so slot index 0 == box 1 slot 1. Getting this right is what
# lets a Pokémon straddle a sector boundary and still match what the game reads.
def build_stream_buffer(data, sections):
    block = bytearray()
    for sec_id in sorted(POKEMON_STREAM_SECTORS):
        off = sections[sec_id]['offset']
        block += data[off : off + SECTOR_PAYLOAD]
    return block[PC_BLOCK_HEADER:]

def write_stream_buffer(data, sections, stream):
    # Rebuild the full PC block: preserve the currentBox header, append box data.
    first_off = sections[sorted(POKEMON_STREAM_SECTORS)[0]]['offset']
    block = bytearray(data[first_off : first_off + PC_BLOCK_HEADER]) + bytearray(stream)
    total = len(POKEMON_STREAM_SECTORS) * SECTOR_PAYLOAD
    if len(block) < total:
        block += bytes(total - len(block))
    pos = 0
    for sec_id in sorted(POKEMON_STREAM_SECTORS):
        payload = block[pos : pos + SECTOR_PAYLOAD]
        pos += SECTOR_PAYLOAD
        # Section 13 has a shorter valid payload (bag data only)
        chk_len = SECTION_13_VALID_LEN if sec_id == 13 else SECTOR_PAYLOAD
        for abs_off in find_all_section_offsets(data, sec_id):
            data[abs_off : abs_off + SECTOR_PAYLOAD] = payload
            chk = gba_checksum(data, abs_off, chk_len)
            wu16(data, abs_off + OFF_CHECKSUM, chk)

def read_stream_slot(stream, box, slot):
    off = ((box-1)*SLOTS_PER_BOX + (slot-1)) * MON_SIZE
    if off + MON_SIZE > len(stream): return None
    return bytearray(stream[off : off + MON_SIZE])

def write_stream_slot(stream, box, slot, mon):
    off = ((box-1)*SLOTS_PER_BOX + (slot-1)) * MON_SIZE
    stream[off : off + MON_SIZE] = mon

def is_empty(mon): return all(b == 0 for b in mon)

# ---------------------------------------------------------------------------
# Fallback boxes (20-24) — read only for now
# ---------------------------------------------------------------------------
def get_fallback_section_offsets(data):
    """
    Find the best copies of sections 2 and 3 (fallback box storage).
    Prefer: (1) valid checksum + highest save_idx, (2) any valid checksum, (3) highest save_idx.
    """
    candidates = {2: [], 3: []}
    for i in range(0, len(data), SECTION_SIZE):
        if i + SECTION_SIZE > len(data): break
        sid  = ru16(data, i + OFF_SECTION_ID)
        sidx = ru32(data, i + OFF_SAVE_IDX)
        if sid in (2, 3):
            stored = ru16(data, i + OFF_CHECKSUM)
            vl_chk = SECTION_3_VALID_LEN if sid == 3 else SECTION_PAYLOAD_MAX
            calc   = gba_checksum(data, i, vl_chk)
            valid  = stored == calc
            candidates[sid].append((sidx, valid, i))

    result = {}
    for sid, copies in candidates.items():
        if not copies: continue
        # Prefer valid checksum with highest save_idx
        valid_copies = [c for c in copies if c[1]]
        if valid_copies:
            best = max(valid_copies, key=lambda x: x[0])
        else:
            best = max(copies, key=lambda x: x[0])
        result[sid] = best[2]
    return result

def read_fallback_slot(data, fb_secs, box, slot):
    for seg in FALLBACK_BOX_LAYOUTS.get(box, []):
        if seg[0] == 'absolute':
            _, s, e, base = seg
            if s <= slot <= e:
                off = base + (slot - s) * MON_SIZE
                return bytearray(data[off:off+MON_SIZE]) if off+MON_SIZE <= len(data) else None
        elif seg[0] == 'section':
            _, sec_id, s, e, rel = seg
            if s <= slot <= e:
                sec_off = fb_secs.get(sec_id)
                if sec_off is None: return None
                off = sec_off + rel + (slot - s) * MON_SIZE
                return bytearray(data[off:off+MON_SIZE]) if off+MON_SIZE <= len(data) else None
    return None


def write_fallback_slot(data, fb_secs, box, slot, mon_bytes):
    """
    Write a mon to a fallback box slot.
    Boxes 20-22: raw absolute file offsets — no checksums needed.
    Boxes 23-24: section-relative offsets — checksums recalculated after.
    Returns set of section IDs that were modified (need checksum update).
    """
    dirty_sections = set()
    mon = mon_bytes[:MON_SIZE] if mon_bytes else bytes(MON_SIZE)
    if len(mon) < MON_SIZE:
        mon = bytes(mon) + bytes(MON_SIZE - len(mon))

    for seg in FALLBACK_BOX_LAYOUTS.get(box, []):
        if seg[0] == 'absolute':
            _, s, e, base = seg
            if s <= slot <= e:
                off = base + (slot - s) * MON_SIZE
                if off + MON_SIZE <= len(data):
                    data[off:off+MON_SIZE] = mon
                return dirty_sections  # no checksums for absolute area

        elif seg[0] == 'section':
            _, sec_id, s, e, rel = seg
            if s <= slot <= e:
                sec_off = fb_secs.get(sec_id)
                if sec_off is None:
                    raise ValueError(f"Section {sec_id} not found in save")
                off = sec_off + rel + (slot - s) * MON_SIZE
                if off + MON_SIZE <= len(data):
                    # Preserve footer bytes if the write overlaps the section footer
                    footer_start = sec_off + 0xFF4
                    write_end    = off + MON_SIZE
                    if write_end > footer_start:
                        # Save the section footer (12 bytes: valid_len + sec_id + chk + save_idx + pad)
                        footer = bytearray(data[footer_start:sec_off + 0x1000])
                        data[off:off+MON_SIZE] = mon
                        # Restore footer
                        data[footer_start:sec_off + 0x1000] = footer
                    else:
                        data[off:off+MON_SIZE] = mon
                    dirty_sections.add(sec_id)
                return dirty_sections

    raise ValueError(f"Box {box} Slot {slot} not found in fallback layout")
