"""Preset box (box 26, section 0): moving to/from it and releasing from it.

The preset box is read/written like any other now; section 0's checksum must
stay valid after writes. Requires Flask + a fixture save; skips otherwise.
Run standalone: ``python tests/test_preset.py``
"""

import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FIXTURE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")

try:
    import app
    import unbound_codec as uc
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


def _orig():
    return bytearray(open(sorted(glob.glob(os.path.join(FIXTURE_DIR, "*.sav")))[0], "rb").read())


def _db():
    return app.load_databases()


def _name(parsed, box_idx, slot_idx):
    m = parsed["boxes"][box_idx]["slots"][slot_idx]["mon"]
    return m["name"] if m else None


def _occupied_preset_slot(parsed):
    for i, s in enumerate(parsed["boxes"][24]["slots"]):  # box 26 == index 24
        if s.get("mon"):
            return i + 1
    return None


def test_swap_to_from_preset_round_trips():
    if not _ready():
        return
    db = _db()
    orig = _orig()
    p0 = app.parse_save(bytearray(orig), db)
    slot = _occupied_preset_slot(p0)
    assert slot, "fixture preset box is empty"
    pre = _name(p0, 24, slot - 1)
    b1 = _name(p0, 0, 0)

    d = app.apply_moves(bytearray(orig), [{"from": {"box": 26, "slot": slot}, "to": {"box": 1, "slot": 1}}])
    p1 = app.parse_save(bytearray(d), db)
    assert _name(p1, 0, 0) == pre and _name(p1, 24, slot - 1) == b1, "swap didn't exchange mons"
    assert all(ok for *_, ok in uc.verify_checksums(d)), "checksums invalid after preset write"

    d2 = app.apply_moves(bytearray(d), [{"from": {"box": 1, "slot": 1}, "to": {"box": 26, "slot": slot}}])
    p2 = app.parse_save(bytearray(d2), db)
    assert _name(p2, 0, 0) == b1 and _name(p2, 24, slot - 1) == pre, "swap-back didn't restore"
    assert all(ok for *_, ok in uc.verify_checksums(d2))
    print(f"OK    preset swap round-trips ({pre} <-> {b1}), checksums valid")


def test_move_into_empty_preset_slot():
    if not _ready():
        return
    db = _db()
    orig = _orig()
    p0 = app.parse_save(bytearray(orig), db)
    empty = next((i + 1 for i, s in enumerate(p0["boxes"][24]["slots"]) if not s.get("mon")), None)
    assert empty, "no empty preset slot"
    src = _name(p0, 0, 0)
    d = app.apply_moves(bytearray(orig), [{"from": {"box": 1, "slot": 1}, "to": {"box": 26, "slot": empty}}])
    p1 = app.parse_save(bytearray(d), db)
    assert _name(p1, 24, empty - 1) == src and _name(p1, 0, 0) is None
    assert all(ok for *_, ok in uc.verify_checksums(d))
    print(f"OK    moved {src} into empty preset slot {empty}, checksums valid")


def test_release_from_preset():
    if not _ready():
        return
    db = _db()
    orig = _orig()
    p0 = app.parse_save(bytearray(orig), db)
    slot = _occupied_preset_slot(p0)
    assert slot
    import io
    c = app.app.test_client()
    H = {"Sec-Fetch-Site": "same-origin"}
    c.post("/api/load", headers=H, data={"save": (io.BytesIO(bytes(orig)), "n.sav")},
           content_type="multipart/form-data")
    r = c.post("/api/release", headers=H, json={"items": [{"box": 26, "slot": slot}]})
    assert r.status_code == 200, r.status_code
    save = r.get_json()["save"]
    assert _name(save, 24, slot - 1) is None, "preset mon not released"
    blob = c.get("/api/download").get_data()
    assert all(ok for *_, ok in uc.verify_checksums(bytearray(blob))), "checksums invalid after release"
    print(f"OK    released preset slot {slot}, checksums valid")


def test_preset_vault_round_trip():
    if not _ready():
        return
    import io
    db = _db()
    orig = _orig()
    p0 = app.parse_save(bytearray(orig), db)
    slot = _occupied_preset_slot(p0)
    assert slot
    name = _name(p0, 24, slot - 1)
    c = app.app.test_client()
    H = {"Sec-Fetch-Site": "same-origin"}
    c.post("/api/load", headers=H, data={"save": (io.BytesIO(bytes(orig)), "n.sav")},
           content_type="multipart/form-data")
    d = c.post("/api/vault/deposit", headers=H,
               json={"from_box": 26, "from_slot": slot, "to_vault_box": 1, "to_vault_slot": 0}).get_json()
    assert d.get("ok") and _name(d["save"], 24, slot - 1) is None, "deposit didn't clear preset slot"
    loc = next(((b["box"], i + 1) for b in d["cloud"] for i, s in enumerate(b["slots"])
                if s.get("mon") and s["mon"]["name"] == name), None)
    assert loc, "deposited mon not found in vault"
    assert all(ok for *_, ok in uc.verify_checksums(bytearray(c.get("/api/download").get_data())))
    w = c.post("/api/vault/withdraw", headers=H,
               json={"from_vault_box": loc[0], "from_vault_slot": loc[1], "to_box": 26, "to_slot": slot}).get_json()
    assert w.get("ok") and _name(w["save"], 24, slot - 1) == name, "withdraw didn't restore preset slot"
    assert all(ok for *_, ok in uc.verify_checksums(bytearray(c.get("/api/download").get_data())))
    print(f"OK    preset <-> vault round-trip ({name}), checksums valid")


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
