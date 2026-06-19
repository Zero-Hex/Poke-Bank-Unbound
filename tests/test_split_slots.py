"""Regression tests for sector-boundary ("split") slots.

Split slots straddle a save-sector boundary. The game stores real Pokémon in
them; the tool reads and writes them transparently through the contiguous PC
stream buffer. These tests pin that behaviour:

  1. Occupied split slots are SURFACED by parse_save (they used to be reported
     as empty, hiding real Pokémon).
  2. Writing a mon into a split slot round-trips losslessly with valid checksums.
  3. A single-box sort that lands mons on a split slot keeps every checksum valid
     and loses no Pokémon.

Requires Flask + openpyxl (in requirements-dev.txt) and fixtures in
tests/fixtures/ (gitignored). Skips cleanly when either is unavailable.

Run standalone: ``python tests/test_split_slots.py``
"""

import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FIXTURE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")

try:
    import app
    import unbound_codec as uc
    _HAVE_APP = True
except Exception as e:  # missing flask/openpyxl etc.
    _HAVE_APP = False
    _IMPORT_ERR = e


def _fixtures():
    return sorted(glob.glob(os.path.join(FIXTURE_DIR, "*.sav")))


def _ready():
    if not _HAVE_APP:
        print(f"SKIP  app import unavailable: {_IMPORT_ERR}")
        return False
    if not _fixtures():
        print("SKIP  no fixtures in tests/fixtures/")
        return False
    return True


def test_occupied_split_slots_are_surfaced():
    """Every occupied split slot shows a Pokémon in parse_save output."""
    if not _ready():
        return
    db = app.load_databases()
    for path in _fixtures():
        data = bytearray(open(path, "rb").read())
        parsed = app.parse_save(data, db)
        sections = app.find_active_sections(data)
        stream = bytearray(app.build_stream_buffer(data, sections))
        for idx in sorted(app.SPLIT_SLOT_INDICES):
            box, slot = idx // 30 + 1, idx % 30 + 1
            if box > app.STREAM_BOXES:
                continue
            raw = app.read_stream_slot(stream, box, slot)
            occupied = raw is not None and not app.is_empty(raw)
            cell = parsed["boxes"][box - 1]["slots"][slot - 1]
            assert cell.get("split") is True, f"{os.path.basename(path)}: box {box} slot {slot} not flagged split"
            if occupied:
                assert cell.get("mon") is not None, (
                    f"{os.path.basename(path)}: occupied split slot box {box} slot {slot} reported empty")
        print(f"OK    {os.path.basename(path)}: split slots surfaced")


def test_stream_matches_game_box_layout():
    """The tool's PC stream must match how the game lays out box data.

    The game reconstructs PC storage by concatenating each stream sector's full
    0xFF0-byte payload; box data begins PC_BLOCK_HEADER bytes in (after the
    currentBox u32). If build_stream_buffer disagrees with this — e.g. the old
    +4-per-sector window — boundary-straddling mons get mangled (the off-by-4
    that produced names like 'Nidokingff'). This asserts they agree byte-for-byte.
    """
    if not _ready():
        return
    for path in _fixtures():
        data = bytearray(open(path, "rb").read())
        sections = app.find_active_sections(data)
        tool = bytes(app.build_stream_buffer(data, sections))
        game = bytearray()
        for sid in sorted(app.POKEMON_STREAM_SECTORS):
            off = sections[sid]["offset"]
            game += data[off:off + app.SECTOR_PAYLOAD]
        game = bytes(game[app.PC_BLOCK_HEADER:])
        n = min(len(tool), len(game))
        assert tool[:n] == game[:n], f"{os.path.basename(path)}: stream layout disagrees with game"
        print(f"OK    {os.path.basename(path)}: stream matches game box layout")


def test_write_into_split_slot_round_trips():
    """Moving a mon into an empty split slot is lossless with valid checksums."""
    if not _ready():
        return
    db = app.load_databases()
    for path in _fixtures():
        orig = bytearray(open(path, "rb").read())
        sections = app.find_active_sections(orig)
        stream = bytearray(app.build_stream_buffer(orig, sections))
        # find an empty split slot and an occupied normal source
        empty_split = None
        for idx in sorted(app.SPLIT_SLOT_INDICES):
            b, s = idx // 30 + 1, idx % 30 + 1
            if b <= app.STREAM_BOXES and app.is_empty(app.read_stream_slot(stream, b, s)):
                empty_split = (b, s)
                break
        if empty_split is None:
            print(f"SKIP  {os.path.basename(path)}: no empty split slot")
            continue
        src = app.read_stream_slot(stream, 1, 1)
        if app.is_empty(src):
            continue
        tb, ts = empty_split
        data = app.apply_moves(bytearray(orig),
                               [{"from": {"box": 1, "slot": 1}, "to": {"box": tb, "slot": ts}}])
        s2 = app.find_active_sections(data)
        back = app.read_stream_slot(bytearray(app.build_stream_buffer(data, s2)), tb, ts)
        assert bytes(back) == bytes(src), f"{os.path.basename(path)}: split-slot write not lossless"
        assert all(ok for *_, ok in uc.verify_checksums(data)), f"{os.path.basename(path)}: bad checksum"
        print(f"OK    {os.path.basename(path)}: write into split slot box {tb} slot {ts} lossless")


def test_single_box_sort_preserves_count_and_checksums():
    """Sorting a box with an occupied split slot keeps all mons and valid checksums."""
    if not _ready():
        return
    db = app.load_databases()
    app.session["db"] = db  # run_sort_single_box reads the session db, as a request would
    for path in _fixtures():
        orig = bytearray(open(path, "rb").read())
        parsed = app.parse_save(bytearray(orig), db)
        # pick a stream box that contains an occupied split slot
        target = None
        for idx in sorted(app.SPLIT_SLOT_INDICES):
            box = idx // 30 + 1
            if box > app.STREAM_BOXES:
                continue
            if parsed["boxes"][box - 1]["slots"][idx % 30]["mon"] is not None:
                target = box
                break
        if target is None:
            print(f"SKIP  {os.path.basename(path)}: no occupied split slot to sort")
            continue
        before = sum(1 for s in parsed["boxes"][target - 1]["slots"] if s["mon"])
        data = app.run_sort_single_box(bytearray(orig), target, "species")
        after_parsed = app.parse_save(bytearray(data), db)
        after = sum(1 for s in after_parsed["boxes"][target - 1]["slots"] if s["mon"])
        assert after == before, f"{os.path.basename(path)}: box {target} count {before}->{after} after sort"
        assert all(ok for *_, ok in uc.verify_checksums(data)), f"{os.path.basename(path)}: bad checksum after sort"
        print(f"OK    {os.path.basename(path)}: sorted box {target} kept {after} mons, checksums valid")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failures = 0
    for t in tests:
        try:
            t()
        except AssertionError as e:
            failures += 1
            print(f"FAIL  {t.__name__}: {e}")
    print(f"\n{len(tests) - failures}/{len(tests)} test functions passed")
    sys.exit(1 if failures else 0)
