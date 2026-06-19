"""Robustness tests: malformed/corrupt/wrong saves fail cleanly (H2).

A bad upload must yield a clear 4xx JSON error, never a 500 + traceback.
Requires Flask. Skips if app can't be imported.
Run standalone: ``python tests/test_robustness.py``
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
    return True


def _load(raw, name="x.sav"):
    return _client.post("/api/load", headers=H,
                        data={"save": (io.BytesIO(raw), name)},
                        content_type="multipart/form-data")


def test_truncated_file_rejected():
    if not _ready():
        return
    r = _load(b"\x00" * 1000)
    assert r.status_code == 400, r.status_code
    assert "size" in r.get_json()["error"].lower()
    print("OK    truncated file -> 400")


def test_all_zero_file_rejected():
    """Right size but no real sections — clean 400, not a crash."""
    if not _ready():
        return
    r = _load(b"\x00" * 131072)
    assert r.status_code == 400, r.status_code
    assert "error" in r.get_json()
    print("OK    zeroed 128KB file -> 400:", r.get_json()["error"])


def test_random_garbage_rejected():
    """Right size, random bytes — checksums won't validate, clean 400."""
    if not _ready():
        return
    r = _load(os.urandom(131072))
    assert r.status_code == 400, r.status_code
    print("OK    random 128KB garbage -> 400:", r.get_json()["error"])


def test_heavily_corrupted_save_rejected():
    """Corrupting BOTH save slots (not just one — the game tolerates a single
    bad slot) makes the save unrecoverable, so it fails validation cleanly."""
    if not _ready():
        return
    saves = sorted(glob.glob(os.path.join(FIXTURE_DIR, "*.sav")))
    if not saves:
        print("SKIP  no fixtures")
        return
    raw = bytearray(open(saves[0], "rb").read())
    for i in range(0x1000, 0x1B000):  # both slots' data sections
        raw[i] ^= 0xFF
    r = _load(bytes(raw))
    assert r.status_code == 400, r.status_code
    print("OK    both-slot corruption -> 400:", r.get_json()["error"])


def test_single_slot_corruption_still_loads():
    """A save with only one slot damaged still loads from the good slot —
    matching how the game itself recovers."""
    if not _ready():
        return
    saves = sorted(glob.glob(os.path.join(FIXTURE_DIR, "*.sav")))
    if not saves:
        print("SKIP  no fixtures")
        return
    raw = bytearray(open(saves[0], "rb").read())
    for i in range(0x2000, 0x3000):  # damage one section in one slot only
        raw[i] ^= 0xFF
    r = _load(bytes(raw))
    assert r.status_code == 200, r.status_code
    print("OK    single-slot damage still loads (200)")


def test_valid_save_still_loads():
    if not _ready():
        return
    saves = sorted(glob.glob(os.path.join(FIXTURE_DIR, "*.sav")))
    if not saves:
        print("SKIP  no fixtures")
        return
    r = _load(open(saves[0], "rb").read())
    assert r.status_code == 200, r.status_code
    assert r.get_json()["save"]["trainer"]["name"]
    print("OK    valid save still loads (200)")


def test_no_traceback_leaked():
    """Error responses are JSON with a message, never an HTML stack trace."""
    if not _ready():
        return
    r = _load(os.urandom(131072))
    assert r.content_type.startswith("application/json"), r.content_type
    assert "Traceback" not in r.get_data(as_text=True)
    print("OK    no traceback leaked in error body")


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
