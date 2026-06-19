"""
save/moves.py — Pokémon-moving operations on a decoded save.

Extracted verbatim from app.py during the monolith breakup (phase 5). These are
the functions that physically relocate mons inside a save: a list of explicit
moves (drag/drop, transfers) and the two box-sort variants. Every operation here
CONSERVES the mon multiset — it relocates bytes, never creates, duplicates, or
destroys a Pokémon (Rule 1).

This is the first save-layer module to depend on ``core.state.session`` (the
sort functions read the loaded ``session['db']`` for growth rates / species
names). ``session`` is a shared dict mutated in place, so importing the single
instance is safe.
"""

import struct

from core.state import session
from save.binary import (
    MON_SIZE, STREAM_BOXES, STREAM_BOXES_WRITABLE, SLOTS_PER_BOX,
    FALLBACK_BOX_LAYOUTS, PRESET_SECTOR_ID,
    ru16, ru32, recalculate_checksum,
    find_active_sections, find_all_section_offsets,
    build_stream_buffer, write_stream_buffer, read_stream_slot, write_stream_slot,
    is_empty, get_fallback_section_offsets, read_fallback_slot, write_fallback_slot,
)
from save.parse import (
    party_to_pc, pc_to_party, find_data_dir, read_box_names, calc_level,
)


def apply_moves(data, moves):
    """
    moves: list of {from: {box, slot}, to: {box, slot}}
    box=0 or "party" = party, box=26 = preset
    Only stream boxes (1-19) supported for writing.
    Returns modified data bytes or raises ValueError.
    """
    def _norm_box(b):
        if b == "party": return 0
        return int(b)

    moves = [
        {"from": {"box": _norm_box(m["from"]["box"]), "slot": m["from"]["slot"]},
         "to":   {"box": _norm_box(m["to"]["box"]),   "slot": m["to"]["slot"]}}
        for m in moves
    ]
    sections = find_active_sections(data)
    stream   = bytearray(build_stream_buffer(data, sections))
    sec1_off = sections[1]['offset']
    sec0_off = sections[0]['offset']   # preset box lives in section 0
    PRESET_BOX = 26
    PRESET_MON_OFFSET = 0xB0

    def get_party_raw(slot):
        off = sec1_off + 0x38 + (slot-1)*100
        return bytearray(data[off:off+100])

    def get_pc_raw(box, slot):
        return read_stream_slot(stream, box, slot)

    def get_mon_as_pc(box, slot):
        """Get a mon in PC (58-byte) format regardless of source."""
        if box == 0:
            return party_to_pc(get_party_raw(slot))
        elif 1 <= box <= STREAM_BOXES:
            return get_pc_raw(box, slot) or bytes(MON_SIZE)
        elif box == PRESET_BOX:
            off = sec0_off + PRESET_MON_OFFSET + (slot-1)*MON_SIZE
            return bytearray(data[off:off+MON_SIZE])  # preset is already PC format
        elif box in FALLBACK_BOX_LAYOUTS:
            raw = read_fallback_slot(data, get_fallback_section_offsets(data), box, slot)
            return raw or bytes(MON_SIZE)
        return bytes(MON_SIZE)

    fb_secs = get_fallback_section_offsets(data)

    def set_mon_from_pc(box, slot, pc_raw, original_dst_pc=None):
        """Write a PC-format mon to any destination, converting if needed."""
        if box == 0:
            existing = get_party_raw(slot) if not is_empty(get_party_raw(slot)) else None
            party_bytes = pc_to_party(pc_raw, existing)
            off = sec1_off + 0x38 + (slot-1)*100
            data[off:off+100] = party_bytes
        elif 1 <= box <= STREAM_BOXES:
            # Split (sector-boundary) slots write transparently through the
            # contiguous stream buffer — verified lossless and mGBA-accepted.
            write_stream_slot(stream, box, slot, pc_raw[:MON_SIZE])
        elif box == PRESET_BOX:
            off = sec0_off + PRESET_MON_OFFSET + (slot-1)*MON_SIZE
            data[off:off+MON_SIZE] = pc_raw[:MON_SIZE]
            for abs_off in find_all_section_offsets(data, PRESET_SECTOR_ID):
                recalculate_checksum(data, abs_off)
        elif box in FALLBACK_BOX_LAYOUTS:
            dirty = write_fallback_slot(data, fb_secs, box, slot, pc_raw)
            # Recalculate checksums for modified sections
            for sec_id in dirty:
                for abs_off in find_all_section_offsets(data, sec_id):
                    recalculate_checksum(data, abs_off)
        else:
            raise ValueError(f"Box {box} is not writable")

    # Read all sources first (atomically), then write
    move_ops = []
    for move in moves:
        fb, fs = move['from']['box'], move['from']['slot']
        tb, ts = move['to']['box'], move['to']['slot']
        src_pc = get_mon_as_pc(fb, fs)
        dst_pc = get_mon_as_pc(tb, ts)
        move_ops.append((fb, fs, tb, ts, src_pc, dst_pc))

    for fb, fs, tb, ts, src_pc, dst_pc in move_ops:
        set_mon_from_pc(tb, ts, src_pc)
        set_mon_from_pc(fb, fs, dst_pc)

    # Write stream back
    write_stream_buffer(data, sections, stream)

    # Compact party — GBA reads party sequentially and stops at the first empty slot,
    # so any gap makes mons after it invisible. Shift filled slots to the front.
    party_slots = [bytearray(data[sec1_off + 0x38 + i*100 : sec1_off + 0x38 + i*100 + 100]) for i in range(6)]
    filled   = [s for s in party_slots if not is_empty(s[:6])]
    compacted = filled + [bytearray(100)] * (6 - len(filled))
    for i, slot_raw in enumerate(compacted):
        data[sec1_off + 0x38 + i*100 : sec1_off + 0x38 + i*100 + 100] = slot_raw

    party_count = len(filled)
    struct.pack_into("<I", data, sec1_off + 0x34, party_count)

    # Recalculate checksum for section 1 (party + SaveBlock1 data lives here)
    # Without this the game flags the save as corrupted and reverts to backup.
    for abs_off in find_all_section_offsets(data, 1):
        recalculate_checksum(data, abs_off)

    return data


# ---------------------------------------------------------------------------
# Sort logic (reuses organizer.py)
# ---------------------------------------------------------------------------
def run_sort(data, sort_mode, reserve_boxes, include_named=False):
    """Sort all PC boxes (stream 1-18 + fallback 19-24). Returns modified data.
    By default boxes the user has renamed are left untouched (they're treated as
    deliberately organized); include_named=True sorts them too."""
    import organizer as org

    sections  = find_active_sections(data)
    fb_secs   = get_fallback_section_offsets(data)
    db = session['db']
    db_growth = db.get('growth', {})

    data_dir = find_data_dir()
    species_to_root = org.build_evo_chains(data_dir) if data_dir else {}

    db_species_simple = {}
    for k, v in (db.get('species') or {}).items():
        db_species_simple[k] = v

    box_names   = read_box_names(data, sections)
    named_boxes = set() if include_named else {
        bn for bn, nm in box_names.items()
        if bn > 0 and nm.strip() and nm.strip() not in (f'Box{bn}', f'Box {bn}')}

    stream_buf = bytearray(build_stream_buffer(data, sections))

    def slot_idx(box, slot): return (box-1)*SLOTS_PER_BOX + (slot-1)

    # ── Collect mons from ALL boxes (stream 1-18 + fallback 19-24) ──────────
    # Split (sector-boundary) slots are ordinary writable slots, so sort reads,
    # clears, and repacks through them like any other slot.
    mons = []

    for box in range(1, STREAM_BOXES_WRITABLE+1):
        if box in named_boxes: continue
        for slot in range(1, SLOTS_PER_BOX+1):
            idx = slot_idx(box, slot)
            raw = stream_buf[idx*MON_SIZE:(idx+1)*MON_SIZE]
            if all(b==0 for b in raw): continue
            sp = ru16(raw, 0x1C)
            if not (1 <= sp <= 2500): continue
            exp  = ru32(raw, 0x20)
            rate = db_growth.get(sp, 0)
            level = calc_level(rate, exp)
            root  = (species_to_root.get(sp, sp) if species_to_root else sp)
            mons.append({'raw': bytearray(raw), 'species': sp, 'level': level,
                         'root': root, 'name': db_species_simple.get(sp, f'#{sp}')})

    for box in sorted(FALLBACK_BOX_LAYOUTS.keys()):
        if box in named_boxes: continue
        for slot in range(1, SLOTS_PER_BOX+1):
            raw = read_fallback_slot(data, fb_secs, box, slot)
            if not raw or is_empty(raw): continue
            sp = ru16(raw, 0x1C)
            if not (1 <= sp <= 2500): continue
            exp  = ru32(raw, 0x20)
            rate = db_growth.get(sp, 0)
            level = calc_level(rate, exp)
            root  = (species_to_root.get(sp, sp) if species_to_root else sp)
            mons.append({'raw': bytearray(raw), 'species': sp, 'level': level,
                         'root': root, 'name': db_species_simple.get(sp, f'#{sp}')})

    # ── Sort ────────────────────────────────────────────────────────────────
    if sort_mode == 'level_asc':
        mons.sort(key=lambda m: (m['level'], m['root'], m['species']))
    elif sort_mode == 'level_desc':
        mons.sort(key=lambda m: (-m['level'], m['root'], m['species']))
    elif sort_mode == 'species':
        mons.sort(key=lambda m: (m['species'], m['level']))
    else:
        mons.sort(key=lambda m: (m['root'], m['species'], m['level']))

    # ── Clear all unnamed non-split slots in stream + fallback ──────────────
    for box in range(1, STREAM_BOXES_WRITABLE+1):
        if box in named_boxes: continue
        for slot in range(1, SLOTS_PER_BOX+1):
            idx = slot_idx(box, slot)
            stream_buf[idx*MON_SIZE:(idx+1)*MON_SIZE] = bytes(MON_SIZE)

    dirty_clear = set()
    for box in sorted(FALLBACK_BOX_LAYOUTS.keys()):
        if box in named_boxes: continue
        for slot in range(1, SLOTS_PER_BOX+1):
            dirty_clear |= write_fallback_slot(data, fb_secs, box, slot, bytes(MON_SIZE))

    # ── Build dest slots: stream 1-18 first, then fallback 19-24 ────────────
    dest_stream = []   # list of stream buffer indices
    dest_fallback = [] # list of (box, slot) for fallback boxes
    unnamed_count = 0

    for box in range(1, STREAM_BOXES_WRITABLE+1):
        if box in named_boxes: continue
        unnamed_count += 1
        if unnamed_count <= reserve_boxes: continue
        for slot in range(1, SLOTS_PER_BOX+1):
            idx = slot_idx(box, slot)
            dest_stream.append(idx)

    for box in sorted(FALLBACK_BOX_LAYOUTS.keys()):
        if box in named_boxes: continue
        for slot in range(1, SLOTS_PER_BOX+1):
            dest_fallback.append((box, slot))

    # ── Write sorted mons ────────────────────────────────────────────────────
    mon_idx = 0
    for idx in dest_stream:
        if mon_idx >= len(mons): break
        stream_buf[idx*MON_SIZE:(idx+1)*MON_SIZE] = mons[mon_idx]['raw']
        mon_idx += 1

    dirty = set(dirty_clear)  # include sections dirtied during clear
    for box, slot in dest_fallback:
        if mon_idx >= len(mons): break
        dirty |= write_fallback_slot(data, fb_secs, box, slot, mons[mon_idx]['raw'])
        mon_idx += 1

    # ── Write stream back ────────────────────────────────────────────────────
    write_stream_buffer(data, sections, stream_buf)

    # Recalculate checksums for any modified fallback sections (2, 3)
    for sec_id in dirty:
        for abs_off in find_all_section_offsets(data, sec_id):
            recalculate_checksum(data, abs_off)

    return data


def run_sort_single_box(data, box_num, sort_mode):
    """Sort a single box in-place."""
    sections = find_active_sections(data)
    db = session['db']
    db_growth = db.get('growth', {})
    db_species_simple = db.get('species', {})

    data_dir = find_data_dir()
    import organizer as org
    species_to_root = org.build_evo_chains(data_dir) if data_dir else {}

    stream_buf = bytearray(build_stream_buffer(data, sections))

    def slot_idx(box, slot): return (box-1)*SLOTS_PER_BOX + (slot-1)

    # Only works on stream boxes
    if box_num > STREAM_BOXES:
        return data  # fallback boxes not sortable in-place for now

    # Split (sector-boundary) slots are ordinary writable slots here too.
    mons = []
    for slot in range(1, SLOTS_PER_BOX+1):
        idx = slot_idx(box_num, slot)
        raw = stream_buf[idx*MON_SIZE:(idx+1)*MON_SIZE]
        if all(b==0 for b in raw): continue
        sp = ru16(raw, 0x1C)
        if not (1 <= sp <= 2500): continue
        exp   = ru32(raw, 0x20)
        rate  = db_growth.get(sp, 0)
        level = calc_level(rate, exp)
        root  = species_to_root.get(sp, sp) if species_to_root else sp
        mons.append({'raw': bytearray(raw), 'species': sp, 'level': level, 'root': root})

    if sort_mode == 'level_asc':
        mons.sort(key=lambda m: (m['level'], m['root'], m['species']))
    elif sort_mode == 'level_desc':
        mons.sort(key=lambda m: (-m['level'], m['root'], m['species']))
    elif sort_mode == 'species':
        mons.sort(key=lambda m: (m['species'], m['level']))
    else:
        mons.sort(key=lambda m: (m['root'], m['species'], m['level']))

    # Clear every slot in this box
    for slot in range(1, SLOTS_PER_BOX+1):
        idx = slot_idx(box_num, slot)
        stream_buf[idx*MON_SIZE:(idx+1)*MON_SIZE] = bytes(MON_SIZE)

    # Write sorted mons back
    dest = [slot_idx(box_num, s) for s in range(1, SLOTS_PER_BOX+1)]
    for i, m in enumerate(mons):
        if i >= len(dest): break
        idx = dest[i]
        stream_buf[idx*MON_SIZE:(idx+1)*MON_SIZE] = m['raw']

    write_stream_buffer(data, sections, stream_buf)
    return data
