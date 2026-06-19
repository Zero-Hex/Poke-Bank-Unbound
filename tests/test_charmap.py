"""Unit tests for the canonical text charmap (pure, no fixtures needed)."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unbound_codec as uc


def test_apostrophe_decodes():
    """0xB4 is the apostrophe — 'Farfetch'd', not 'Farfetch?d'."""
    # F a r f e t c h ' d  (bytes from a real save)
    raw = bytes([0xC0, 0xD5, 0xE6, 0xDA, 0xD9, 0xE8, 0xD7, 0xDC, 0xB4, 0xD8, 0xFF])
    assert uc.decode_name(raw) == "Farfetch’d"


def test_gender_symbols_decode():
    assert uc.CHARMAP[0xB5] == "♂"
    assert uc.CHARMAP[0xB6] == "♀"


def test_terminator_and_padding():
    # Stops at 0xFF; trailing spaces (0x00) stripped.
    raw = bytes([0xBB, 0xBC, 0xFF, 0xD9, 0xD9])  # "AB" then terminator + junk
    assert uc.decode_name(raw) == "AB"


def test_unmapped_byte_is_question_mark():
    assert uc.decode_name(bytes([0x90, 0xFF])) == "?"


def test_letters_and_digits():
    # "Pikachu" + "9"
    raw = bytes([0xCA, 0xDD, 0xDF, 0xD5, 0xD7, 0xDC, 0xE9, 0xFF])
    assert uc.decode_name(raw) == "Pikachu"
    assert uc.CHARMAP[0xAA] == "9"


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failures = 0
    for t in tests:
        try:
            t()
            print(f"PASS  {t.__name__}")
        except AssertionError as e:
            failures += 1
            print(f"FAIL  {t.__name__}: {e}")
    print(f"\n{len(tests) - failures}/{len(tests)} passed")
    sys.exit(1 if failures else 0)
