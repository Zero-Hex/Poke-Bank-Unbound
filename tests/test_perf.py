"""Perf-refactor safety tests: calc_level stays exactly equivalent to the old
linear scan, and parse output no longer ships the unused raw byte arrays.

Requires Flask/openpyxl (app import). Skips otherwise.
Run standalone: ``python tests/test_perf.py``
"""

import glob
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FIXTURE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")

try:
    import app
    _HAVE_APP = True
except Exception as e:
    _HAVE_APP = False
    _IMPORT_ERR = e


def _ready():
    if not _HAVE_APP:
        print(f"SKIP  app import unavailable: {_IMPORT_ERR}")
        return False
    return True


def _old_calc_level(rate, exp):
    """Reference: the original O(100) linear scan."""
    def exp_at(n):
        if n <= 1: return 0
        if n > 100: n = 100
        if rate == 0: return n**3
        if rate == 1:
            if n <= 50: return int(n**3*(100-n)/50)
            if n <= 68: return int(n**3*(150-n)/100)
            if n <= 98: return int(n**3*((1911-10*n)/3)/500)
            return int(n**3*(160-n)/100)
        if rate == 2:
            if n <= 15: return int(n**3*((math.floor((n+1)/3)+24)/50))
            if n <= 36: return int(n**3*((n+14)/50))
            return int(n**3*((math.floor(n/2)+32)/50))
        if rate == 3: return int(1.2*n**3-15*n**2+100*n-140)
        if rate == 4: return int(4*n**3/5)
        if rate == 5: return int(5*n**3/4)
        return n**3
    for lvl in range(1, 101):
        if exp < exp_at(lvl+1): return lvl
    return 100


def test_calc_level_matches_reference():
    if not _ready():
        return
    mism = 0
    checked = 0
    for rate in range(6):
        for exp in list(range(0, 2_000_000, 991)) + [0, 1, 1_640_000, 1_250_000]:
            checked += 1
            if app.calc_level(rate, exp) != _old_calc_level(rate, exp):
                mism += 1
    assert mism == 0, f"{mism}/{checked} calc_level mismatches"
    print(f"OK    calc_level matches reference on {checked} samples")


def test_parse_output_has_no_raw():
    if not _ready():
        return
    saves = sorted(glob.glob(os.path.join(FIXTURE_DIR, "*.sav")))
    if not saves:
        print("SKIP  no fixtures")
        return
    db = app.load_databases()
    parsed = app.parse_save(bytearray(open(saves[0], "rb").read()), db)
    mons = [s["mon"] for bx in parsed["boxes"] for s in bx["slots"] if s.get("mon")]
    mons += [m for m in parsed["party"] if m]
    assert mons, "no mons parsed"
    assert not any("raw" in m for m in mons), "parse output still ships raw byte arrays"
    print(f"OK    parse output carries no raw ({len(mons)} mons checked)")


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
