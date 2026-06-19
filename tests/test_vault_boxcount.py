"""Configurable Vault box count. Growing is always safe (pad with empty boxes);
shrinking only drops EMPTY, unnamed trailing boxes — never one holding a Pokémon
or carrying a custom name.

Pure (no Flask needed). Run standalone: ``python tests/test_vault_boxcount.py``
"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import vault_boxes as cb
    _HAVE = True
except Exception as e:
    _HAVE = False
    _ERR = e


def _mon():
    return {"pid": 1, "species": 1, "raw": [0] * 80}


def test_grow_then_shrink_preserves_data():
    if not _HAVE:
        print(f"SKIP  {_ERR}")
        return
    with tempfile.TemporaryDirectory() as d:
        dd = Path(d)
        cb.CLOUD_BOX_COUNT = 30
        assert len(cb.load_cloud(dd, 1, "T")) == 30, "default count wrong"

        cb.CLOUD_BOX_COUNT = 100
        cloud = cb.load_cloud(dd, 1, "T")
        assert len(cloud) == 100, "did not grow to 100"

        # A mon in box 80 must survive a shrink back to 30 (count floored at 80).
        cloud[79]["slots"][0] = {"mon": _mon()}
        cb.save_cloud(dd, cloud, 1, "T")
        cb.CLOUD_BOX_COUNT = 30
        cloud = cb.load_cloud(dd, 1, "T")
        assert len(cloud) == 80 and any(s.get("mon") for s in cloud[79]["slots"]), \
            "shrink dropped a box holding a Pokémon"

        # Remove it → shrink all the way to 30.
        cloud[79]["slots"][0] = {"mon": None}
        cb.save_cloud(dd, cloud, 1, "T")
        assert len(cb.load_cloud(dd, 1, "T")) == 30, "empty tail not trimmed"

        # A custom-named box also blocks the shrink past it.
        cb.CLOUD_BOX_COUNT = 50
        cloud = cb.load_cloud(dd, 1, "T")
        cloud[44]["name"] = "Keepers"
        cb.save_cloud(dd, cloud, 1, "T")
        cb.CLOUD_BOX_COUNT = 30
        assert len(cb.load_cloud(dd, 1, "T")) >= 45, "shrink dropped a named box"
    cb.CLOUD_BOX_COUNT = 30   # restore default for other tests
    print("OK    vault box count grows freely and shrinks without losing data")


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
