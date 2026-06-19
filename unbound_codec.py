"""unbound_codec — pure, dependency-free core of the Pokémon Unbound save format.

This module contains ONLY standard-library code: section/checksum logic that can
be imported and unit-tested without Flask, openpyxl, or any web/runtime concern.
It is the canonical home for the save-format constants that are currently
copy-pasted across app.py, save_reader.py, organizer.py and unbound_evo_checker.py.

The checksum convention here is verified against real mGBA-saved files — see
tests/test_checksum_oracle.py, which asserts that verify_checksums() reproduces
the footer checksum the game itself stored in every section.
"""

import struct

# ── Section layout ──────────────────────────────────────────────────────────
SECTION_SIZE     = 0x1000   # 4 KiB per section
SECTIONS_PER_SLOT = 14      # sections 0..13 per save slot
SLOT_COUNT        = 2       # the save holds two slots (A/B); newest wins
# Only the first 28 sectors are section-formatted (two 14-section slots).
# Sectors 28..31 hold raw absolute-offset fallback box storage and have no
# section checksum — they must be excluded from checksum verification/recalc.
SECTION_SECTORS   = SECTIONS_PER_SLOT * SLOT_COUNT
SECTOR_PAYLOAD = 0xFF0    # payload bytes the checksum covers for full sectors
OFF_VALID_LEN  = 0xFF0    # u32: game-reported valid byte count (footer metadata)
OFF_SECTION_ID = 0xFF4    # u16: which logical section this slot holds
OFF_CHECKSUM   = 0xFF6    # u16: stored checksum
OFF_SAVE_IDX   = 0xFFC    # u32: save counter; highest wins between the two slots

# Per-section checksum length. Most sections checksum their 0xFF0-byte payload
# (NOT the 0xFF0..0xFFF footer). A few sections are shorter and the game
# checksums only their valid prefix — these constants are confirmed against
# real saves (the only length whose checksum reproduces the stored value).
PRESET_SECTOR_ID     = 0
PRESET_VALID_LEN     = 0xADC   # section 0 (preset/Hall of Fame-style block)
SECTION_3_VALID_LEN  = 0xFEC   # fallback box storage tail
SECTION_4_VALID_LEN  = 0xD94   # SaveBlock1 tail
SECTION_13_VALID_LEN = 0x450   # last PC stream sector — short valid region
OPAQUE_SECTION_IDS   = {4}     # written verbatim by some tools; checksum still defined


def ru16(b, o): return struct.unpack_from("<H", b, o)[0]
def ru32(b, o): return struct.unpack_from("<I", b, o)[0]
def wu16(b, o, v): struct.pack_into("<H", b, o, v & 0xFFFF)


def gba_checksum(data, offset, length):
    """GBA-family additive checksum: sum 32-bit words, fold the high half in."""
    total = 0
    full = length - (length % 4)
    for i in range(0, full, 4):
        total = (total + ru32(data, offset + i)) & 0xFFFFFFFF
    if length % 4:
        tail = [0, 0, 0, 0]
        for i in range(length % 4):
            tail[i] = data[offset + full + i]
        word = tail[0] | (tail[1] << 8) | (tail[2] << 16) | (tail[3] << 24)
        total = (total + word) & 0xFFFFFFFF
    return ((total >> 16) + (total & 0xFFFF)) & 0xFFFF


def checksum_length(sec_id, valid_raw):
    """Number of bytes the game checksums for a given section id.

    valid_raw is the u32 at OFF_VALID_LEN; for full PC sectors it is 0, so the
    length collapses to SECTOR_PAYLOAD. (This is why writing 0xFF0 vs 0xFF4 over
    those sectors yields an identical checksum — the differing word is zero.)
    """
    if sec_id == PRESET_SECTOR_ID:
        return PRESET_VALID_LEN
    if sec_id == 3:
        return SECTION_3_VALID_LEN
    if sec_id == 4:
        return SECTION_4_VALID_LEN
    if sec_id == 13:
        return SECTION_13_VALID_LEN
    return min(valid_raw, SECTOR_PAYLOAD) if valid_raw else SECTOR_PAYLOAD


def expected_checksum(data, section_offset):
    """The checksum the game would store for the section at section_offset."""
    sec_id = ru16(data, section_offset + OFF_SECTION_ID)
    valid_raw = ru32(data, section_offset + OFF_VALID_LEN)
    return gba_checksum(data, section_offset, checksum_length(sec_id, valid_raw))


def recalculate_checksum(data, section_offset):
    """Rewrite the stored footer checksum for the section at section_offset."""
    sec_id = ru16(data, section_offset + OFF_SECTION_ID)
    if sec_id in OPAQUE_SECTION_IDS:
        return
    wu16(data, section_offset + OFF_CHECKSUM, expected_checksum(data, section_offset))


def iter_sections(data):
    """Yield (offset, sec_id) for each section-formatted sector (the two slots).

    Stops at SECTION_SECTORS; the trailing sectors are raw box storage, not
    checksummed sections, so callers must not treat them as such.
    """
    limit = min(len(data) - SECTION_SIZE + 1, SECTION_SECTORS * SECTION_SIZE)
    for off in range(0, limit, SECTION_SIZE):
        yield off, ru16(data, off + OFF_SECTION_ID)


def verify_checksums(data):
    """Check every real section's stored checksum against the expected value.

    Returns a list of (offset, sec_id, stored, expected, ok). Sections whose id
    is outside 0..13 are skipped (unused/empty footer slots).
    """
    results = []
    for off, sec_id in iter_sections(data):
        if sec_id > 13:
            continue
        stored = ru16(data, off + OFF_CHECKSUM)
        exp = expected_checksum(data, off)
        results.append((off, sec_id, stored, exp, stored == exp))
    return results


# ── Text decoding ───────────────────────────────────────────────────────────
# Canonical Unbound/CFRU character map (the full set from PUSE's pc.py). Keeping
# it here as the single source of truth stops the four parsers from drifting —
# e.g. a map missing 0xB4 (the apostrophe) renders "Farfetch'd" as "Farfetch?d".
CHARMAP = {
    0x00: " ", 0x01: "À", 0x02: "Á", 0x03: "Â", 0x04: "Ç", 0x05: "È",
    0x06: "É", 0x07: "Ê", 0x08: "Ë", 0x09: "Ì", 0x0B: "Î", 0x0C: "Ï",
    0x0D: "Ò", 0x0E: "Ó", 0x0F: "Ô", 0x10: "Œ", 0x11: "Ù", 0x12: "Ú",
    0x13: "Û", 0x14: "Ñ", 0x15: "ß", 0x16: "à", 0x17: "á", 0x19: "ç",
    0x1A: "è", 0x1B: "é", 0x1C: "ê", 0x1D: "ë", 0x1E: "ì", 0x20: "î",
    0x21: "ï", 0x22: "ò", 0x23: "ó", 0x24: "ô", 0x25: "œ", 0x26: "ù",
    0x27: "ú", 0x28: "û", 0x29: "ñ", 0x2A: "º", 0x2B: "ª", 0x2D: "&",
    0x2E: "+", 0x34: "Lv", 0x35: "=", 0x36: ";", 0x51: "¿", 0x52: "¡",
    0x53: "PK", 0x54: "MN", 0x55: "PO", 0x56: "Ké", 0x57: "Bl",
    0x58: "oc", 0x59: "k", 0x5A: "Í", 0x5B: "%", 0x5C: "(", 0x5D: ")",
    0x68: "â", 0x6F: "í", 0x79: "↑", 0x7A: "↓", 0x7B: "←", 0x7C: "→",
    0x85: "<", 0x86: ">", 0xA1: "0", 0xA2: "1", 0xA3: "2", 0xA4: "3",
    0xA5: "4", 0xA6: "5", 0xA7: "6", 0xA8: "7", 0xA9: "8", 0xAA: "9",
    0xAB: "!", 0xAC: "?", 0xAD: ".", 0xAE: "-", 0xAF: "·", 0xB0: "...",
    0xB1: "“", 0xB2: "”", 0xB3: "‘", 0xB4: "’",
    0xB5: "♂", 0xB6: "♀", 0xB7: "$", 0xB8: ",", 0xB9: "×", 0xBA: "/",
    0xBB: "A", 0xBC: "B", 0xBD: "C", 0xBE: "D", 0xBF: "E", 0xC0: "F",
    0xC1: "G", 0xC2: "H", 0xC3: "I", 0xC4: "J", 0xC5: "K", 0xC6: "L",
    0xC7: "M", 0xC8: "N", 0xC9: "O", 0xCA: "P", 0xCB: "Q", 0xCC: "R",
    0xCD: "S", 0xCE: "T", 0xCF: "U", 0xD0: "V", 0xD1: "W", 0xD2: "X",
    0xD3: "Y", 0xD4: "Z", 0xD5: "a", 0xD6: "b", 0xD7: "c", 0xD8: "d",
    0xD9: "e", 0xDA: "f", 0xDB: "g", 0xDC: "h", 0xDD: "i", 0xDE: "j",
    0xDF: "k", 0xE0: "l", 0xE1: "m", 0xE2: "n", 0xE3: "o", 0xE4: "p",
    0xE5: "q", 0xE6: "r", 0xE7: "s", 0xE8: "t", 0xE9: "u", 0xEA: "v",
    0xEB: "w", 0xEC: "x", 0xED: "y", 0xEE: "z", 0xEF: "▶", 0xF0: ":",
    0xF1: "Ä", 0xF2: "Ö", 0xF3: "Ü", 0xF4: "ä", 0xF5: "ö", 0xF6: "ü",
    0xFF: "",
}

TERMINATOR = 0xFF


_REVERSE_CHARMAP = None

def _reverse_charmap():
    global _REVERSE_CHARMAP
    if _REVERSE_CHARMAP is None:
        # Single-character glyphs only; later (letter-range) bytes win collisions
        # like 'k' (0x59 inside "Block" vs 0xDF the lowercase letter).
        _REVERSE_CHARMAP = {ch: b for b, ch in CHARMAP.items() if len(ch) == 1}
    return _REVERSE_CHARMAP


def encode_name(s, length, charmap=None):
    """Encode a display string into exactly `length` bytes: mapped glyphs, then a
    0xFF terminator and 0xFF padding. Unmappable characters are dropped and the
    text is truncated to leave room for the terminator. Inverse of decode_name."""
    rev = ({ch: b for b, ch in charmap.items() if len(ch) == 1}
           if charmap is not None else _reverse_charmap())
    out = bytearray()
    for ch in s:
        if len(out) >= length - 1:
            break
        b = rev.get(ch)
        if b is not None:
            out.append(b)
    out.append(TERMINATOR)
    out.extend([TERMINATOR] * (length - len(out)))
    return bytes(out[:length])


def decode_name(raw, charmap=None):
    """Decode a Pokémon name/nickname byte string. Stops at the 0xFF terminator;
    unmapped bytes become '?'. Trailing space padding is stripped."""
    cm = charmap if charmap is not None else CHARMAP
    s = ""
    for b in raw:
        if b == TERMINATOR:
            break
        s += cm.get(b, "?")
    return s.strip()

