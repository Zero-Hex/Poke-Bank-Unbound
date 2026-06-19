"""Sort respects renamed boxes unless the 'Sort Named Boxes' setting is on.

Vault: cb.sort_vault(include_named=False) leaves renamed boxes untouched and only
repacks unnamed ones; include_named=True sorts everything.
PC: a box the user renamed keeps its contents through a sort when the setting is
off, and the global mon multiset is always conserved.

Requires Flask + a fixture save. Run standalone: ``python tests/test_sort_named.py``
"""

import glob
import io
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FIXTURE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
H = {"Sec-Fetch-Site": "same-origin"}

try:
    import app
    import vault_boxes as cb
    _client = app.app.test_client()
    _HAVE = True
except Exception as e:
    _HAVE = False
    _ERR = e


def _ready():
    if not _HAVE:
        print(f"SKIP  app unavailable: {_ERR}")
        return False
    if not glob.glob(os.path.join(FIXTURE_DIR, "*.sav")):
        print("SKIP  no fixtures")
        return False
    return True


def _raw():
    return open(sorted(glob.glob(os.path.join(FIXTURE_DIR, "*.sav")))[0], "rb").read()


def _mon(pid, species=1, level=5, dex=1):
    return {"pid": pid, "species": species, "level": level, "national_dex": dex,
            "name": f"M{pid}", "nick": "", "raw": [0] * 80}


def test_vault_sort_skips_named_by_default():
    if not _ready():
        return
    with tempfile.TemporaryDirectory() as d:
        dd = Path(d)
        cloud = cb.load_cloud(dd, 1, "T")
        # Box 1: renamed ("Keepers") with a high-dex mon that sorting would move.
        cloud[0]["name"] = "Keepers"
        cloud[0]["slots"][0] = {"mon": _mon(101, species=400, dex=400)}
        # Box 2: default name, two out-of-order mons.
        cloud[1]["slots"][0] = {"mon": _mon(202, species=50, dex=50)}
        cloud[1]["slots"][1] = {"mon": _mon(203, species=10, dex=10)}
        cb.save_cloud(dd, cloud, 1, "T")

        # Default (skip named): box 1 untouched; box 2 sorted ascending by dex.
        out = cb.sort_vault(dd, "national", "all", None, 1, "T", include_named=False)
        assert out[0]["slots"][0]["mon"]["pid"] == 101, "named box was reordered"
        assert out[1]["slots"][0]["mon"]["pid"] == 203, "unnamed box not sorted"

        # include_named=True: everything participates, so the lowest dex (10) leads box 1.
        out2 = cb.sort_vault(dd, "national", "all", None, 1, "T", include_named=True)
        first = out2[0]["slots"][0]["mon"]["pid"]
        assert first == 203, f"include_named should sort the named box too, got pid {first}"
    print("OK    vault sort skips renamed boxes by default, sorts them when asked")


def _pc_mons(save):
    c = Counter()
    for b in save["boxes"]:
        for s in b["slots"]:
            if s.get("mon"):
                c[s["mon"]["pid"]] += 1
    return c


def test_pc_sort_preserves_named_box_and_conserves():
    if not _ready():
        return
    save = _client.post("/api/load", headers=H, data={"save": (io.BytesIO(_raw()), "s.sav")},
                        content_type="multipart/form-data").get_json()["save"]
    # Find a stream box (1-19) that has a mon to rename + protect.
    target = next((b for b in save["boxes"] if isinstance(b["box"], int) and 1 <= b["box"] <= 19
                   and any(s.get("mon") for s in b["slots"])), None)
    if target is None:
        print("SKIP  no populated PC box")
        return
    box = target["box"]
    before_pids = [s["mon"]["pid"] if s.get("mon") else None for s in target["slots"]]
    before_all = _pc_mons(save)

    _client.post("/api/box/rename", headers=H, json={"box": box, "name": "Keepers"})
    _client.post("/api/preferences", headers=H, json={"sort_named_boxes": False})
    after = _client.post("/api/sort", headers=H,
                         json={"sort_mode": "species", "scope": "all", "reserve_boxes": 0}).get_json()["save"]

    nb = next(b for b in after["boxes"] if b["box"] == box)
    after_pids = [s["mon"]["pid"] if s.get("mon") else None for s in nb["slots"]]
    assert after_pids == before_pids, "a renamed box was reordered with the setting off"
    assert _pc_mons(after) == before_all, "sort lost or duplicated a Pokémon"
    print("OK    PC sort leaves a renamed box untouched (setting off) and conserves mons")


if __name__ == "__main__":
    # Reset the preference we touch, so a later run/suite isn't affected.
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failures = 0
    for t in tests:
        try:
            t()
        except AssertionError as e:
            failures += 1
            print(f"FAIL  {t.__name__}: {e}")
    try:
        _client.post("/api/preferences", headers=H, json={"sort_named_boxes": False})
    except Exception:
        pass
    print(f"\n{len(tests) - failures}/{len(tests)} test functions passed")
    sys.exit(1 if failures else 0)
