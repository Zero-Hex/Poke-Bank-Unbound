"""Trade between a primary and a secondary save: transfers and 1-for-1 swaps move
Pokémon without duplication or loss and keep both saves' checksums valid. The
secondary save's filename is reported correctly and it gets a pristine backup on
load (same safety net as the primary).

Requires Flask + at least two fixture saves. Run: ``python tests/test_trade.py``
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
    _HAVE = True
except Exception as e:
    _HAVE = False
    _ERR = e


def _fixtures():
    return sorted(glob.glob(os.path.join(FIXTURE_DIR, "*.sav")))


def _ready():
    if not _HAVE:
        print(f"SKIP  app unavailable: {_ERR}")
        return False
    if len(_fixtures()) < 2:
        print("SKIP  need two fixtures for trade")
        return False
    return True


def _active_checksums_ok(data):
    secs = app.find_active_sections(data)
    for sid in range(14):
        if sid not in secs:
            continue
        off = secs[sid]["offset"]
        stored = app.ru16(data, off + app.OFF_CHECKSUM)
        d2 = bytearray(data)
        app.recalculate_checksum(d2, off)
        if app.ru16(d2, off + app.OFF_CHECKSUM) != stored:
            return False
    return True


def _has(save, pid):
    if any(m and m["pid"] == pid for m in save["party"]):
        return True
    return any(s.get("mon") and s["mon"]["pid"] == pid for b in save["boxes"] for s in b["slots"])


def _all_pids(save):
    pids = {m["pid"] for m in save["party"] if m}
    for b in save["boxes"]:
        for s in b["slots"]:
            if s.get("mon"):
                pids.add(s["mon"]["pid"])
    return pids


def _box_mon(save, exclude_pids=frozenset()):
    """First stream-box mon whose PID isn't in exclude_pids (so a trade of it won't
    trip the duplicate-PID guard against an overlapping fixture)."""
    return next(((b["box"], i + 1, s["mon"]["pid"])
                 for b in save["boxes"] if isinstance(b["box"], int) and 1 <= b["box"] <= 19
                 for i, s in enumerate(b["slots"])
                 if s.get("mon") and s["mon"]["pid"] not in exclude_pids), None)


def _empty_box_slot(save):
    return next(((b["box"], i + 1)
                 for b in save["boxes"] if isinstance(b["box"], int) and 1 <= b["box"] <= 19
                 for i, s in enumerate(b["slots"]) if not s.get("mon")), None)


def _setup():
    pri, sec = _fixtures()[0], _fixtures()[1]
    p = _client.post("/api/load", headers=H, data={"save": (io.BytesIO(open(pri, "rb").read()), "pri.sav")},
                     content_type="multipart/form-data").get_json()["save"]
    _client.post("/api/trade/load_secondary", headers=H,
                 data={"save": (io.BytesIO(open(sec, "rb").read()), "MySecondary.sav")},
                 content_type="multipart/form-data")
    return p


def test_secondary_status_reports_filename_and_backup():
    if not _ready():
        return
    for f in app.BACKUPS_DIR.glob("*"):
        try: f.unlink()
        except OSError: pass
    _setup()
    st = _client.get("/api/trade/secondary_status").get_json()
    assert st["loaded"] and st["filename"] == "MySecondary.sav", f"bad filename: {st.get('filename')}"
    assert list(app.BACKUPS_DIR.glob("*.sav")), "loading a secondary did not write a backup"
    print("OK    secondary status reports the real filename and a backup is kept")


def test_transfer_conserves_and_keeps_checksums_valid():
    if not _ready():
        return
    save = _setup()
    sec_save = _client.get("/api/trade/secondary_status").get_json()["save"]
    loc = _box_mon(save, exclude_pids=_all_pids(sec_save))   # a mon NOT already in the secondary
    if loc is None:
        print("SKIP  no primary box mon absent from the secondary")
        return
    box, slot, pid = loc
    r = _client.post("/api/trade/transfer", headers=H, json={
        "direction": "primary_to_secondary", "from_box": box, "from_slot": slot,
        "to_box": 0, "to_slot": 0}).get_json()
    assert "error" not in r, r
    assert not _has(r["primary"], pid) and _has(r["secondary"], pid), "transfer didn't move the mon cleanly"
    assert _active_checksums_ok(bytearray(app.session["data"])), "primary checksums invalid after transfer"
    assert _active_checksums_ok(bytearray(app._secondary_save["data"])), "secondary checksums invalid after transfer"
    print("OK    transfer moves the mon (no dup/loss) and both saves stay valid")


def test_swap_conserves_both_sides():
    if not _ready():
        return
    save = _setup()
    sec_save = _client.get("/api/trade/secondary_status").get_json()["save"]
    # Each mon must be absent from the OTHER save, or the dup-PID guard refuses.
    p_loc = _box_mon(save, exclude_pids=_all_pids(sec_save))
    s_loc = _box_mon(sec_save, exclude_pids=_all_pids(save))
    if not (p_loc and s_loc):
        print("SKIP  fixtures lack a non-overlapping mon on each side")
        return
    r = _client.post("/api/trade/swap", headers=H, json={
        "pri_box": p_loc[0], "pri_slot": p_loc[1], "sec_box": s_loc[0], "sec_slot": s_loc[1]}).get_json()
    assert "error" not in r, r
    # The two mons traded places.
    assert _has(r["secondary"], p_loc[2]) and _has(r["primary"], s_loc[2]), "swap didn't exchange the mons"
    assert _active_checksums_ok(bytearray(app.session["data"]))
    assert _active_checksums_ok(bytearray(app._secondary_save["data"]))
    print("OK    1-for-1 swap exchanges both mons and keeps both saves valid")


def test_trade_downloads_are_integrity_gated():
    if not _ready():
        return
    _setup()
    # Clean: both trade saves download (binary, not a 422).
    assert _client.post("/api/trade/save_primary", headers=H).status_code == 200
    assert _client.post("/api/trade/save_secondary", headers=H).status_code == 200
    # Corrupt the primary's active section-1 checksum → primary save is refused.
    secs = app.find_active_sections(app.session["data"])
    app.session["data"][secs[1]["offset"] + app.OFF_CHECKSUM] ^= 0xFF
    r = _client.post("/api/trade/save_primary", headers=H)
    assert r.status_code == 422 and "report" in r.get_json(), "corrupt primary trade-save not gated"
    # ?force=1 still lets it through.
    assert _client.post("/api/trade/save_primary?force=1", headers=H).status_code == 200
    print("OK    trade downloads run the integrity gate (refuse + report; force bypasses)")


def test_duplicate_pid_guard_blocks_same_save_trade():
    if not _ready():
        return
    # Load the SAME fixture as primary AND secondary: every PID overlaps, so any
    # transfer would duplicate a mon and must be refused.
    raw = open(_fixtures()[0], "rb").read()
    save = _client.post("/api/load", headers=H, data={"save": (io.BytesIO(raw), "pri.sav")},
                        content_type="multipart/form-data").get_json()["save"]
    sec = _client.post("/api/trade/load_secondary", headers=H,
                       data={"save": (io.BytesIO(raw), "copy.sav")},
                       content_type="multipart/form-data").get_json()
    assert sec.get("shared_vault") is True, "same trainer should report a shared vault"
    loc = _box_mon(save)
    r = _client.post("/api/trade/transfer", headers=H, json={
        "direction": "primary_to_secondary", "from_box": loc[0], "from_slot": loc[1],
        "to_box": 0, "to_slot": 0})
    assert r.status_code == 400 and "duplicate" in r.get_json()["error"].lower(), \
        "trading a mon that already exists in the destination should be refused"
    print("OK    duplicate-PID guard blocks a same-save trade (and flags shared vault)")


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
