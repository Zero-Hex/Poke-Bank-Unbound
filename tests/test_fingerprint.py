"""Save fingerprints → proactive vault-loss detection.

When the tool produces a save (download) it records that output's content hash →
the vault at that moment. Re-opening a byte-identical save lets it proactively
flag a vault mon that has since gone missing (e.g. a withdraw that was never
downloaded) and offer a one-click, additive, conserving restore.

Requires Flask + a fixture save. Run standalone: ``python tests/test_fingerprint.py``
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


def _clean():
    try:
        app.FINGERPRINTS_FILE.unlink()
    except OSError:
        pass


def _load(b, name="s.sav"):
    return _client.post("/api/load", headers=H,
                        data={"save": (io.BytesIO(b), name)},
                        content_type="multipart/form-data").get_json()


def _vault():
    return _client.get("/api/vault/boxes").get_json()["cloud"]


def _in_vault(cloud, pid):
    return any(s.get("mon") and s["mon"]["pid"] == pid for b in cloud for s in b["slots"])


def _save_has(save, pid):
    mons = [m for m in save["party"] if m]
    for b in save["boxes"]:
        mons += [s["mon"] for s in b["slots"] if s.get("mon")]
    return any(m["pid"] == pid for m in mons)


def _deposit_and_download():
    """Deposit a PC-box mon and download; return (committed_bytes, pid, name)."""
    s = _load(_raw())["save"]
    mon = next((m for b in s["boxes"] if 1 <= b["box"] <= 19
                for x in b["slots"] if x.get("mon") and (m := x["mon"])), None)
    if mon is None:
        return None, None, None
    _client.post("/api/vault/deposit", headers=H, json={
        "from_box": mon["box"], "from_slot": mon["slot"], "to_vault_box": 1, "to_vault_slot": 0})
    committed = _client.get("/api/download").data
    return committed, mon["pid"], (mon.get("nick") or mon["name"])


def test_download_records_a_fingerprint():
    if not _ready():
        return
    _clean()
    committed, pid, _ = _deposit_and_download()
    if committed is None:
        print("SKIP  no PC-box mon")
        return
    reg = app._load_fingerprints()
    assert reg and app._sha256(committed) == reg[-1]["hash"], "download did not record a matching fingerprint"
    assert any(m["mon"]["pid"] == pid for m in reg[-1]["mons"]), "fingerprint vault missing the deposited mon"
    print("OK    download records the produced save's hash → vault snapshot")


def test_withdraw_loss_detected_and_recovered():
    if not _ready():
        return
    _clean()
    committed, pid, name = _deposit_and_download()
    if committed is None:
        print("SKIP  no PC-box mon")
        return
    # Re-opening with the mon still in the vault: no false alarm.
    assert _load(committed, "c.sav")["vault_lost"] == [], "false loss while the mon is still present"
    # Withdraw (durably empties the vault), don't download, reopen the same save.
    _client.post("/api/vault/withdraw", headers=H,
                 json={"from_vault_box": 1, "from_vault_slot": 1, "to_box": 0, "to_slot": 0})
    r = _load(committed, "c.sav")
    assert name in r["vault_lost"], f"loss not detected, got {r['vault_lost']}"
    assert not _in_vault(_vault(), pid), "precondition: mon should be gone from the vault"
    # Recover — additive and conserving.
    rec = _client.post("/api/vault/recover_lost", headers=H, json={}).get_json()
    assert name in rec["restored"], "recover did not restore the mon"
    after = _vault()
    assert _in_vault(after, pid), "mon not back in the vault after recover"
    cur = _client.get("/api/current_save").get_json()["save"]
    assert not _save_has(cur, pid), "recover duplicated the mon into the save"
    print("OK    withdraw-loss is detected on reload and recovered (additive, no dup)")


def test_recover_is_idempotent():
    if not _ready():
        return
    _clean()
    committed, pid, name = _deposit_and_download()
    if committed is None:
        print("SKIP  no PC-box mon")
        return
    _client.post("/api/vault/withdraw", headers=H,
                 json={"from_vault_box": 1, "from_vault_slot": 1, "to_box": 0, "to_slot": 0})
    _load(committed, "c.sav")
    first = _client.post("/api/vault/recover_lost", headers=H, json={}).get_json()["restored"]
    second = _client.post("/api/vault/recover_lost", headers=H, json={}).get_json()["restored"]
    assert name in first and second == [], "recover should be a no-op the second time"
    # Exactly one copy in the vault.
    n = sum(1 for b in _vault() for s in b["slots"] if s.get("mon") and s["mon"]["pid"] == pid)
    assert n == 1, f"recover created {n} copies, expected 1"
    print("OK    recovering twice is idempotent (no double-add)")


def test_nonmatching_save_is_not_flagged():
    if not _ready():
        return
    _clean()
    committed, pid, _ = _deposit_and_download()
    if committed is None:
        print("SKIP  no PC-box mon")
        return
    _client.post("/api/vault/withdraw", headers=H,
                 json={"from_vault_box": 1, "from_vault_slot": 1, "to_box": 0, "to_slot": 0})
    # A save whose bytes differ (as if played in-game) must NOT match a fingerprint.
    played = bytearray(committed)
    played[0x100] ^= 0xFF
    r = _load(bytes(played), "played.sav")
    assert r["vault_lost"] == [], "a non-identical save was wrongly matched to a fingerprint"
    print("OK    a save that isn't byte-identical to an output is never flagged")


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
