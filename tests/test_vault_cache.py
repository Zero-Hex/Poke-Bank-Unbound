"""The vault content cache must speed up reads without changing behavior:
each load returns an independent object, saves are reflected immediately, and an
external change to the file (different mtime/size) is detected.

Pure (only needs vault_boxes). Run standalone: ``python tests/test_vault_cache.py``
"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import vault_boxes as vb


def _dir():
    return Path(tempfile.mkdtemp())


def test_loads_return_independent_objects():
    d = _dir()
    vb.save_cloud(d, vb._default_cloud(), 1, "T")
    a = vb.load_cloud(d, 1, "T")
    b = vb.load_cloud(d, 1, "T")
    assert a is not b, "loads must not share the same list object"
    a[0]["slots"][0] = {"mon": {"pid": 123, "species": 25, "name": "Pikachu"}}
    # Mutating one load must not affect another, nor the on-disk file.
    assert b[0]["slots"][0]["mon"] is None, "mutation leaked into another load (shared cache object)"
    assert vb.load_cloud(d, 1, "T")[0]["slots"][0]["mon"] is None, "unsaved mutation leaked to disk/cache"
    print("OK    loads return independent objects")


def test_save_is_reflected():
    d = _dir()
    cloud = vb._default_cloud()
    cloud[2]["slots"][5] = {"mon": {"pid": 7, "species": 6, "name": "Charizard"}}
    vb.save_cloud(d, cloud, 1, "T")
    got = vb.load_cloud(d, 1, "T")
    assert got[2]["slots"][5]["mon"]["name"] == "Charizard", "save not reflected by load"
    print("OK    save_cloud reflected by next load_cloud")


def test_deposit_refuses_occupied_slot():
    d = _dir()
    vb.save_cloud(d, vb._default_cloud(), 1, "T")
    vb.deposit(d, 1, 1, {"pid": 1, "species": 1, "name": "A"}, [0] * 58, 1, "T")
    # Depositing onto the now-occupied slot must raise, not silently overwrite (which
    # would delete the Pokémon already there).
    try:
        vb.deposit(d, 1, 1, {"pid": 2, "species": 2, "name": "B"}, [0] * 58, 1, "T")
        assert False, "deposit silently overwrote an occupied slot"
    except ValueError:
        pass
    assert vb.load_cloud(d, 1, "T")[0]["slots"][0]["mon"]["pid"] == 1, "occupant was lost"
    print("OK    deposit refuses to overwrite an occupied slot")


def test_external_change_detected():
    d = _dir()
    vb.save_cloud(d, vb._default_cloud(), 1, "T")
    p = vb._vault_path(d, 1, "T")
    # Rewrite the file directly (different size) — the cache must not serve stale text.
    box = vb._empty_box(1)
    box["slots"][0] = {"mon": {"pid": 9, "species": 1, "name": "Bulbasaur"}}
    p.write_text(__import__("json").dumps([box] + [vb._empty_box(i + 2) for i in range(29)]), encoding="utf-8")
    got = vb.load_cloud(d, 1, "T")
    assert got[0]["slots"][0]["mon"]["name"] == "Bulbasaur", "cache served stale content after external change"
    print("OK    external file change is detected")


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
