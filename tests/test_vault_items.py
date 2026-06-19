"""Held-item management for Pokémon in the Vault, transactional with the bag.

Editing a vault mon's item moves an item between the vault and the save's bag.
The vault side is STAGED in the session and only written to the vault file at
download, so the bag (.sav) and the vault commit together — no dup/loss if the
save is never downloaded. The conserved quantity is the GLOBAL item multiset:
held items on every save mon + held items on every vault mon + every bag item.

Requires Flask + a fixture save. Run standalone: ``python tests/test_vault_items.py``
"""

import glob
import io
import os
import sys
from collections import Counter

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


def _load_save():
    return _client.post("/api/load", headers=H,
                        data={"save": (io.BytesIO(_raw()), "n.sav")},
                        content_type="multipart/form-data").get_json()["save"]


def _bag():
    return _client.get("/api/items").get_json()["items"]


def _vault():
    return _client.get("/api/vault/boxes").get_json()["cloud"]


def _global(save, vault, bag):
    c = Counter()
    mons = [m for m in save["party"] if m]
    for b in save["boxes"]:
        mons += [s["mon"] for s in b["slots"] if s.get("mon")]
    for m in mons:
        if m.get("item_id"):
            c[m["item_id"]] += 1
    for vb in vault:
        for s in vb["slots"]:
            mon = s.get("mon")
            if mon and (mon.get("item_id") or 0):
                c[mon["item_id"]] += 1
    for it in bag:
        c[it["id"]] += it["qty"]
    return c


def _empty_handed_box_mon(save):
    for b in save["boxes"]:
        if not (1 <= b["box"] <= 19):
            continue
        for s in b["slots"]:
            mon = s.get("mon")
            if mon and not (mon.get("item_id") or 0):
                return mon
    return None


def _vault_mon_item(vault, pid):
    for vb in vault:
        for s in vb["slots"]:
            mon = s.get("mon")
            if mon and mon.get("pid") == pid:
                return mon.get("item_id") or 0
    return None


def _deposit_a_mon(save):
    """Deposit an empty-handed PC-box mon into the vault; return its pid."""
    mon = _empty_handed_box_mon(save)
    if mon is None:
        return None
    r = _client.post("/api/vault/deposit", headers=H, json={
        "from_box": mon["box"], "from_slot": mon["slot"],
        "to_vault_box": 1, "to_vault_slot": 0}).get_json()
    if "error" in r:
        return None
    return mon["pid"]


def test_vault_equip_is_conserving_and_staged():
    if not _ready():
        return
    save0 = _load_save()
    pid = _deposit_a_mon(save0)
    if pid is None:
        print("SKIP  could not deposit a test mon")
        return
    g0 = _global(_client.get("/api/current_save").get_json()["save"], _vault(), _bag())

    want = next((it["id"] for it in _bag() if it["qty"] >= 1), None)
    assert want is not None
    r = _client.post("/api/vault/item", headers=H,
                     json={"pid": pid, "action": "equip", "item_id": want}).get_json()
    assert "error" not in r, r
    # Vault mon now shows the item (overlay), and the global multiset is unchanged.
    assert _vault_mon_item(r["cloud"], pid) == want, "vault mon not showing equipped item"
    g1 = _global(r["save"], _vault(), _bag())
    assert g1 == g0, "vault equip changed the global item multiset (Rule 1)"

    # It's STAGED, not yet on disk: reading the vault file directly (bypassing the
    # session overlay) must still show the mon empty-handed.
    on_disk = app.cb.load_cloud(app._get_data_dir(), *app._get_trainer_key())
    assert _vault_mon_item(on_disk, pid) in (0, None), "edit was written to the vault file before download"
    print("OK    vault equip conserves items and is staged (not yet on disk)")


def test_download_commits_vault_and_bag_together():
    if not _ready():
        return
    save0 = _load_save()
    pid = _deposit_a_mon(save0)
    if pid is None:
        print("SKIP  could not deposit a test mon")
        return
    want = next(it["id"] for it in _bag() if it["qty"] >= 1)
    _client.post("/api/vault/item", headers=H,
                 json={"pid": pid, "action": "equip", "item_id": want})
    # Download flushes the stage to the vault file.
    assert _client.get("/api/download").status_code == 200
    on_disk = app.cb.load_cloud(app._get_data_dir(), *app._get_trainer_key())
    assert _vault_mon_item(on_disk, pid) == want, "download did not commit the staged vault item"
    print("OK    download commits the staged vault item to disk (with the bag in the .sav)")


def test_vault_remove_returns_to_bag():
    if not _ready():
        return
    save0 = _load_save()
    pid = _deposit_a_mon(save0)
    if pid is None:
        print("SKIP  could not deposit a test mon")
        return
    want = next(it["id"] for it in _bag() if it["qty"] >= 1)
    g0 = _global(_client.get("/api/current_save").get_json()["save"], _vault(), _bag())
    # Equip then remove — should round-trip to the same global multiset.
    _client.post("/api/vault/item", headers=H,
                 json={"pid": pid, "action": "equip", "item_id": want})
    r = _client.post("/api/vault/item", headers=H,
                     json={"pid": pid, "action": "remove"}).get_json()
    assert "error" not in r, r
    assert _vault_mon_item(r["cloud"], pid) == 0, "item not removed from vault mon"
    g1 = _global(r["save"], _vault(), _bag())
    assert g1 == g0, "equip+remove changed the global multiset"
    print("OK    vault remove returns the item to the bag, conserving all items")


def test_cannot_equip_item_not_in_bag_on_vault_mon():
    if not _ready():
        return
    save0 = _load_save()
    pid = _deposit_a_mon(save0)
    if pid is None:
        print("SKIP  could not deposit a test mon")
        return
    bag_ids = {it["id"] for it in _bag()}
    ghost = next(i for i in range(900, 1000) if i not in bag_ids)
    g0 = _global(_client.get("/api/current_save").get_json()["save"], _vault(), _bag())
    resp = _client.post("/api/vault/item", headers=H,
                        json={"pid": pid, "action": "equip", "item_id": ghost})
    assert resp.status_code == 400, "equipping a non-bag item on a vault mon should be refused"
    g1 = _global(_client.get("/api/current_save").get_json()["save"], _vault(), _bag())
    assert g1 == g0, "refused vault equip still changed state"
    print("OK    equipping an item not in the bag onto a vault mon is refused")


def _save_mons(save):
    ms = [m for m in save["party"] if m]
    for b in save["boxes"]:
        ms += [s["mon"] for s in b["slots"] if s.get("mon")]
    return ms


def test_vaulting_held_item_mon_then_reload_old_save_keeps_item():
    """Deposit a mon that HOLDS an item, then reload the old save without
    downloading. Reconcile rolls back the whole vault entry (item rides with the
    mon), leaving exactly one copy in the save still holding its item."""
    if not _ready():
        return
    s0 = _load_save()
    held = next((m for m in _save_mons(s0)
                 if (m.get("item_id") or 0) and isinstance(m["box"], int) and 1 <= m["box"] <= 19), None)
    if held is None:
        print("SKIP  no held-item PC-box mon in fixture")
        return
    pid, item_id = held["pid"], held["item_id"]
    _client.post("/api/vault/deposit", headers=H, json={
        "from_box": held["box"], "from_slot": held["slot"],
        "to_vault_box": 1, "to_vault_slot": 0})
    # Reload the same (old) save — the deposit was never downloaded.
    s1 = _load_save()
    back = next((m for m in _save_mons(s1) if m["pid"] == pid), None)
    in_vault = _vault_mon_item(_vault(), pid)
    assert back is not None and back.get("item_id") == item_id, "mon/item not restored to the save"
    assert in_vault is None, "un-downloaded vault copy was not rolled back"
    print("OK    vaulting a held-item mon + reloading old save: item rides with the rolled-back mon")


def test_staged_vault_edit_reverts_on_reload_without_download():
    """A staged in-vault item edit and its bag change both evaporate when the old
    save is reloaded without downloading (the deposit rolls back too)."""
    if not _ready():
        return
    s0 = _load_save()
    mon = _empty_handed_box_mon(s0)
    if mon is None:
        print("SKIP  no empty-handed PC-box mon")
        return
    pid = mon["pid"]
    equip_id = next(it["id"] for it in _bag() if it["qty"] >= 1)
    before = next(it["qty"] for it in _bag() if it["id"] == equip_id)
    _client.post("/api/vault/deposit", headers=H, json={
        "from_box": mon["box"], "from_slot": mon["slot"], "to_vault_box": 1, "to_vault_slot": 0})
    _client.post("/api/vault/item", headers=H,
                 json={"pid": pid, "action": "equip", "item_id": equip_id})
    # Reload old save without downloading.
    s1 = _load_save()
    back = next((m for m in _save_mons(s1) if m["pid"] == pid), None)
    after = next((it["qty"] for it in _bag() if it["id"] == equip_id), 0)
    assert back is not None and (back.get("item_id") or 0) == 0, "mon not restored empty-handed"
    assert _vault_mon_item(_vault(), pid) is None, "vault copy not rolled back"
    assert after == before, f"bag desynced after rollback ({after} != {before})"
    print("OK    staged vault edit + bag change revert cleanly on reload (no dup/loss)")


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
