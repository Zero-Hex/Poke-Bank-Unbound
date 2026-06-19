"""Pre-download integrity check.

Before producing a save, every active section (0-13) must carry a valid checksum
and the save must re-parse. A clean edited save downloads normally; a structurally
broken one is refused (HTTP 422) with a copy-pasteable diagnostic report (section
table + the session's edit history), and ?force=1 bypasses. The check is
false-positive-free on known-good saves.

Requires Flask + a fixture save. Run standalone: ``python tests/test_integrity.py``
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


def _load():
    return _client.post("/api/load", headers=H,
                        data={"save": (io.BytesIO(_raw()), "mysave.sav")},
                        content_type="multipart/form-data").get_json()["save"]


def test_clean_save_passes_on_every_fixture():
    if not _ready():
        return
    # No false positives: a freshly-loaded (unedited) save from each fixture passes.
    for f in sorted(glob.glob(os.path.join(FIXTURE_DIR, "*.sav"))):
        raw = open(f, "rb").read()
        _client.post("/api/load", headers=H, data={"save": (io.BytesIO(raw), "f.sav")},
                     content_type="multipart/form-data")
        check = app._integrity_check(bytearray(app.session["data"]))
        assert check["ok"], f"clean fixture {os.path.basename(f)} flagged: {check['problems']}"
    print("OK    every known-good fixture passes the integrity check (no false positives)")


def test_edited_save_downloads():
    if not _ready():
        return
    save = _load()
    mon = next((m for b in save["boxes"] if 1 <= b["box"] <= 19
                for x in b["slots"] if x.get("mon") and (m := x["mon"])), None)
    if mon:
        _client.post("/api/vault/deposit", headers=H, json={
            "from_box": mon["box"], "from_slot": mon["slot"], "to_vault_box": 1, "to_vault_slot": 0})
    r = _client.get("/api/download")
    assert r.status_code == 200 and len(r.data) == 131088, "a clean edited save should download"
    print("OK    a normally-edited save passes and downloads")


def test_corrupt_save_is_refused_with_report():
    if not _ready():
        return
    _load()
    # Flip a checksum byte in active section 1 to simulate a write bug.
    secs = app.find_active_sections(app.session["data"])
    app.session["data"][secs[1]["offset"] + app.OFF_CHECKSUM] ^= 0xFF
    r = _client.get("/api/download")
    assert r.status_code == 422, "a corrupt save must be refused"
    body = r.get_json()
    assert "report" in body and "integrity report" in body["report"].lower()
    assert "Section 1" in body["report"], "report should name the failing section"
    # And ?force=1 still lets it through (escape hatch).
    assert _client.get("/api/download?force=1").status_code == 200, "force should bypass"
    print("OK    corrupt save refused (422) with a report; force=1 bypasses")


def test_report_includes_session_edit_history():
    if not _ready():
        return
    save = _load()
    # Perform a recognizable edit, then corrupt and request a report.
    mon = next((m for b in save["boxes"] if 1 <= b["box"] <= 19
                for x in b["slots"] if x.get("mon") and (m := x["mon"])), None)
    if mon:
        _client.post("/api/vault/deposit", headers=H, json={
            "from_box": mon["box"], "from_slot": mon["slot"], "to_vault_box": 1, "to_vault_slot": 0})
    secs = app.find_active_sections(app.session["data"])
    app.session["data"][secs[1]["offset"] + app.OFF_CHECKSUM] ^= 0xFF
    report = _client.get("/api/download").get_json()["report"]
    assert "/api/vault/deposit" in report, "report should list the session's edits"
    assert "Version:" in report and "Session edits" in report, "report missing expected sections"
    print("OK    the report carries the session's edit history for reproduction")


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
