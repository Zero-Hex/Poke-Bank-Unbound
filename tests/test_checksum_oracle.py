"""Checksum oracle tests — validate the codec against real mGBA-saved files.

Any save the emulator loads cleanly is ground truth for the checksum convention:
the codec must reproduce the footer checksum the game itself stored in every
section. This pins the format (and would catch a regression in the checksum
length, e.g. the 0xFF0-vs-0xFF4 question) against reality, not inspection.

Fixtures live in tests/fixtures/ and are gitignored (they are real saves). When
absent — e.g. in CI — these tests skip instead of failing. Drop any
mGBA-valid .sav into tests/fixtures/ to activate them locally.

Run standalone: ``python tests/test_checksum_oracle.py``
"""

import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unbound_codec as uc

FIXTURE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def _fixtures():
    return sorted(glob.glob(os.path.join(FIXTURE_DIR, "*.sav")))


def test_every_section_checksum_matches_the_game():
    """For each fixture, every section's stored checksum equals the computed one."""
    saves = _fixtures()
    if not saves:
        print("SKIP  no fixtures in tests/fixtures/ (add an mGBA-valid .sav)")
        return
    for path in saves:
        data = open(path, "rb").read()
        results = uc.verify_checksums(data)
        bad = [(hex(off), sid, stored, exp) for off, sid, stored, exp, ok in results if not ok]
        assert results, f"{os.path.basename(path)}: no sections found"
        assert not bad, f"{os.path.basename(path)}: checksum mismatches {bad}"
        print(f"OK    {os.path.basename(path)}: {len(results)} sections verified")


def test_recalculate_is_idempotent_on_valid_saves():
    """Recomputing checksums on an already-valid save must not change any byte."""
    saves = _fixtures()
    if not saves:
        print("SKIP  no fixtures in tests/fixtures/")
        return
    for path in saves:
        data = bytearray(open(path, "rb").read())
        before = bytes(data)
        for off, _sid in uc.iter_sections(data):
            uc.recalculate_checksum(data, off)
        assert bytes(data) == before, f"{os.path.basename(path)}: recalc altered a valid save"
        print(f"OK    {os.path.basename(path)}: recalc idempotent")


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
