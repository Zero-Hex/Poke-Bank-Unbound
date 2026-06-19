"""Multi-level undo: each /api/undo goes back one mutation; loading a save
clears the history so undo can't restore a previous file.

Requires Flask + a fixture save. Skips otherwise.
Run standalone: ``python tests/test_undo.py``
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
    _client = app.app.test_client()
    _HAVE_APP = True
except Exception as e:
    _HAVE_APP = False
    _IMPORT_ERR = e


def _ready():
    if not _HAVE_APP:
        print(f"SKIP  app import unavailable: {_IMPORT_ERR}")
        return False
    if not glob.glob(os.path.join(FIXTURE_DIR, "*.sav")):
        print("SKIP  no fixtures")
        return False
    return True


def _raw():
    return open(sorted(glob.glob(os.path.join(FIXTURE_DIR, "*.sav")))[0], "rb").read()


def _load():
    r = _client.post("/api/load", headers=H,
                     data={"save": (io.BytesIO(_raw()), "n.sav")},
                     content_type="multipart/form-data")
    return r.get_json()["save"]


def _slot1(save):
    return save["boxes"][0]["slots"][0]["mon"]["name"]


def _move(a, b):
    return _client.post("/api/move", headers=H,
                        json={"moves": [{"from": {"box": 1, "slot": a}, "to": {"box": 1, "slot": b}}]}).get_json()


def _undo():
    return _client.post("/api/undo", headers=H, json={})


def test_undo_goes_back_multiple_steps():
    if not _ready():
        return
    s0 = _load(); n0 = _slot1(s0)
    n1 = _slot1(_move(1, 2)["save"])
    n2 = _slot1(_move(1, 3)["save"])
    assert n0 != n1 and n1 != n2, f"moves didn't change slot 1: {n0},{n1},{n2}"

    u1 = _undo().get_json()
    assert _slot1(u1["save"]) == n1, "first undo should revert the second move"
    u2 = _undo().get_json()
    assert _slot1(u2["save"]) == n0, "second undo should revert the first move"
    assert u2["undo_depth"] == 0
    print(f"OK    multi-level undo: {n0} -> {n1} -> {n2}, undone back to {n0}")


def test_undo_empty_is_clean_error():
    if not _ready():
        return
    _load()
    r = _undo()
    assert r.status_code == 400 and "undo" in r.get_json()["error"].lower()
    print("OK    undo with empty history -> clean 400")


def test_load_clears_undo_history():
    if not _ready():
        return
    _load()
    _move(1, 2)            # create an undo entry
    _load()                # fresh load must clear it
    r = _undo()
    assert r.status_code == 400, "undo after a fresh load must not restore the old save"
    print("OK    loading a save clears undo history")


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
