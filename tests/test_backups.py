"""Automatic backups (save + paired vault snapshot).

On every load the pristine save is copied to backups/ (rotated) alongside a
snapshot of the trainer's vault at that moment. Restoring a backup rewinds BOTH
the save and the vault — which makes the vault-withdraw loss recoverable: a mon
withdrawn but never downloaded (gone from the vault file, only in the in-memory
save) comes back when you restore the backup taken before the withdraw.

Requires Flask + a fixture save. Run standalone: ``python tests/test_backups.py``
"""

import glob
import io
import json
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


def _clean_backups():
    for f in app.BACKUPS_DIR.glob("*"):
        try:
            f.unlink()
        except OSError:
            pass


def _load_bytes(b, name="mysave.sav"):
    return _client.post("/api/load", headers=H,
                        data={"save": (io.BytesIO(b), name)},
                        content_type="multipart/form-data").get_json()


def _vault():
    return _client.get("/api/vault/boxes").get_json()["cloud"]


def _in_vault(cloud, pid):
    return any(s.get("mon") and s["mon"]["pid"] == pid for b in cloud for s in b["slots"])


def _save_mons(save):
    ms = [m for m in save["party"] if m]
    for b in save["boxes"]:
        ms += [s["mon"] for s in b["slots"] if s.get("mon")]
    return ms


def _latest_backup():
    return sorted(app.BACKUPS_DIR.glob("*.sav"), key=lambda p: p.stat().st_mtime)[-1].name


def test_load_writes_pristine_backup_and_vault_snapshot():
    if not _ready():
        return
    _clean_backups()
    assert _load_bytes(_raw(), "trainerA.sav").get("ok")
    savs = list(app.BACKUPS_DIR.glob("*.sav"))
    assert len(savs) == 1 and savs[0].read_bytes() == _raw(), "no pristine .sav backup"
    snap = app._vault_snapshot_path(savs[0])
    assert snap.exists(), "no paired vault snapshot"
    json.loads(snap.read_text())  # parses as a cloud
    print("OK    load writes a pristine save backup paired with a vault snapshot")


def test_backup_rotation_caps_and_keeps_pairs_aligned():
    if not _ready():
        return
    _clean_backups()
    # One fixed dummy trainer (microsecond timestamps keep the filenames distinct),
    # so we don't scatter throwaway vault files across many trainer ids.
    for _ in range(app.MAX_BACKUPS + 8):
        app._write_backup(_raw(), "RotationDummy", 999999)
    savs = list(app.BACKUPS_DIR.glob("*.sav"))
    snaps = list(app.BACKUPS_DIR.glob("*.vault.json"))
    assert len(savs) == app.MAX_BACKUPS, f"kept {len(savs)} saves, expected {app.MAX_BACKUPS}"
    assert len(snaps) == app.MAX_BACKUPS, "vault snapshots not rotated in lockstep with saves"
    for s in savs:
        assert app._vault_snapshot_path(s).exists(), "a backup is missing its vault snapshot"
    print(f"OK    backups rotate to {app.MAX_BACKUPS}, save+vault pairs stay aligned")


def test_backups_list_and_restore_with_traversal_guard():
    if not _ready():
        return
    _clean_backups()
    _load_bytes(_raw(), "restore_me.sav")
    listing = _client.get("/api/backups").get_json()["backups"]
    assert listing and listing[0]["file"].endswith(".sav"), "backup not listed"
    r = _client.post("/api/backups/load", headers=H, json={"file": listing[0]["file"]}).get_json()
    assert r.get("ok") and r["save"]["trainer"]["name"], "backup restore failed"
    bad = _client.post("/api/backups/load", headers=H, json={"file": "../preferences.json"})
    assert bad.status_code == 404, "path traversal was not blocked"
    print("OK    backups list, restore, and traversal guard all hold")


def test_withdraw_loss_is_recoverable_via_backup():
    """A vault mon withdrawn but never downloaded is lost from both the vault and
    the save — but restoring the backup taken before the withdraw brings it back."""
    if not _ready():
        return
    _clean_backups()
    # Commit a mon into the vault: deposit then download (the committed save no
    # longer has it; the vault durably does).
    s = _load_bytes(_raw())["save"]
    mon = next((m for b in s["boxes"] if 1 <= b["box"] <= 19
                for x in b["slots"] if x.get("mon") and (m := x["mon"])), None)
    if mon is None:
        print("SKIP  no PC-box mon to deposit")
        return
    pid = mon["pid"]
    _client.post("/api/vault/deposit", headers=H, json={
        "from_box": mon["box"], "from_slot": mon["slot"], "to_vault_box": 1, "to_vault_slot": 0})
    committed = _client.get("/api/download").data

    # Fresh session on the committed save — THIS load's backup captures the vault
    # while it still holds the mon.
    _load_bytes(committed, "committed.sav")
    good_backup = _latest_backup()
    assert _in_vault(json.loads(app._vault_snapshot_path(app.BACKUPS_DIR / good_backup).read_text()), pid), \
        "pre-withdraw backup snapshot should contain the mon"

    # Withdraw (durably empties the vault), don't download, reload → lost from both.
    _client.post("/api/vault/withdraw", headers=H,
                 json={"from_vault_box": 1, "from_vault_slot": 1, "to_box": 0, "to_slot": 0})
    s_lost = _load_bytes(committed, "committed.sav")["save"]
    assert not _in_vault(_vault(), pid) and not any(m["pid"] == pid for m in _save_mons(s_lost)), \
        "expected the withdraw-loss precondition (mon gone from both)"

    # Restore the pre-withdraw backup → the mon returns in the vault snapshot.
    assert _client.post("/api/backups/load", headers=H, json={"file": good_backup}).get_json().get("ok")
    assert _in_vault(_vault(), pid), "restoring the backup did not recover the withdrawn mon"
    print("OK    withdraw-loss is recoverable by restoring the paired save+vault backup")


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
