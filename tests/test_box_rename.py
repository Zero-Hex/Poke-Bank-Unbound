"""Rename PC boxes in the save. Box names live in section 13's checksummed region,
so a rename rewrites the name bytes and recalculates the section checksum; the save
stays valid (passes the integrity check) and the name survives a download round-trip.

Requires Flask + a fixture save. Run standalone: ``python tests/test_box_rename.py``
"""

import glob
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FIXTURE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
H = {"Sec-Fetch-Site": "same-origin"}

try:
    import app
    from unbound_codec import encode_name, decode_name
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


def _load(b=None):
    return _client.post("/api/load", headers=H,
                        data={"save": (io.BytesIO(b or _raw()), "s.sav")},
                        content_type="multipart/form-data").get_json()["save"]


def _box_name(save, box):
    return next(b["name"] for b in save["boxes"] if b["box"] == box)


def test_encode_decode_round_trip():
    if not _ready():
        return
    for s, expect in [("Team A", "Team A"), ("ABCDEFGH", "ABCDEFGH"),
                      ("toolongname", "toolongn"), ("", "")]:
        assert decode_name(encode_name(s, 9)) == expect, f"round-trip failed for {s!r}"
    print("OK    box-name encode/decode round-trips (and caps at 8 chars)")


def test_rename_both_offset_regions():
    if not _ready():
        return
    _load()
    # Box 5 lives in the 1-14 region, box 18 in the 15-24 region.
    r5 = _client.post("/api/box/rename", headers=H, json={"box": 5, "name": "Legends"}).get_json()
    assert _box_name(r5["save"], 5) == "Legends", "box 5 rename did not take"
    r18 = _client.post("/api/box/rename", headers=H, json={"box": 18, "name": "Trades"}).get_json()
    assert _box_name(r18["save"], 18) == "Trades", "box 18 rename did not take"
    print("OK    rename works in both name-storage regions (1-14 and 15-24)")


def test_rename_keeps_save_valid_and_survives_download():
    if not _ready():
        return
    _load()
    _client.post("/api/box/rename", headers=H, json={"box": 3, "name": "Shinies"})
    # Box names are checksummed — the save must still pass the integrity gate.
    assert app._integrity_check(bytearray(app.session["data"])).get("ok"), "rename broke section-13 checksum"
    produced = _client.get("/api/download")
    assert produced.status_code == 200, "renamed save failed to download"
    # Reload the produced save: the name persisted.
    again = _load(produced.data)
    assert _box_name(again, 3) == "Shinies", "box name did not survive a download round-trip"
    print("OK    a renamed box stays valid and survives download + reload")


def test_preset_and_out_of_range_rejected():
    if not _ready():
        return
    _load()
    assert _client.post("/api/box/rename", headers=H, json={"box": 26, "name": "X"}).status_code == 400
    assert _client.post("/api/box/rename", headers=H, json={"box": 0, "name": "X"}).status_code == 400
    print("OK    preset/out-of-range boxes are rejected")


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
