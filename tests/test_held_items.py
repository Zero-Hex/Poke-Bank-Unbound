"""Manage held items on inspection: equip an item from the bag onto a Pokémon, or
remove its held item back to the bag. Every operation conserves items (Rule 1) —
the global item multiset (every held item on every mon + every bag item) is
invariant. Equipping an item that isn't in the bag is refused (no creation).

Requires Flask + a fixture save. Run standalone: ``python tests/test_held_items.py``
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


def _all_mons(save):
    out = [m for m in save["party"] if m]
    for b in save["boxes"]:
        out += [s["mon"] for s in b["slots"] if s.get("mon")]
    return out


def _global_items(save, bag):
    c = Counter()
    for m in _all_mons(save):
        if m.get("item_id"):
            c[m["item_id"]] += 1
    for it in bag:
        c[it["id"]] += it["qty"]
    return c


def _held(save, pid):
    for m in _all_mons(save):
        if m["pid"] == pid:
            return m.get("item_id") or 0
    return None


def _empty_handed(save, want_box=None):
    """A mon holding nothing; optionally restricted to party or a box range."""
    for m in save["party"]:
        if m and not (m.get("item_id") or 0) and want_box in (None, "party"):
            return m
    for b in save["boxes"]:
        for s in b["slots"]:
            mon = s.get("mon")
            if mon and not (mon.get("item_id") or 0):
                if want_box is None or (want_box == "box" and 1 <= b["box"] <= 19):
                    return mon
    return None


def test_equip_then_remove_conserves():
    if not _ready():
        return
    save0 = _load_save()
    g0 = _global_items(save0, _bag())
    mon = _empty_handed(save0)
    assert mon is not None, "no empty-handed Pokémon in fixture"
    want = next((it["id"] for it in _bag() if it["qty"] >= 1), None)
    assert want is not None

    # Equip from the bag.
    r = _client.post("/api/mon/item", headers=H,
                     json={"pid": mon["pid"], "action": "equip", "item_id": want}).get_json()
    assert "error" not in r, r
    assert _held(r["save"], mon["pid"]) == want, "item not equipped"
    assert _global_items(r["save"], r["items"]) == g0, "equip changed the global multiset"

    # Remove it back to the bag.
    r2 = _client.post("/api/mon/item", headers=H,
                      json={"pid": mon["pid"], "action": "remove"}).get_json()
    assert "error" not in r2, r2
    assert _held(r2["save"], mon["pid"]) == 0, "item not removed"
    assert _global_items(r2["save"], r2["items"]) == g0, "remove changed the global multiset"
    print("OK    equip-from-bag then remove-to-bag conserves all items")


def test_equip_on_box_mon():
    if not _ready():
        return
    save0 = _load_save()
    g0 = _global_items(save0, _bag())
    mon = _empty_handed(save0, want_box="box")
    if mon is None:
        print("SKIP  no empty-handed PC-box Pokémon in fixture")
        return
    want = next((it["id"] for it in _bag() if it["qty"] >= 1), None)
    r = _client.post("/api/mon/item", headers=H,
                     json={"pid": mon["pid"], "action": "equip", "item_id": want}).get_json()
    assert "error" not in r, r
    assert _held(r["save"], mon["pid"]) == want, "box mon not holding the equipped item"
    assert _global_items(r["save"], r["items"]) == g0, "box equip changed the global multiset"
    print("OK    equip works on a PC-box Pokémon and conserves items")


def test_cannot_equip_item_not_in_bag():
    if not _ready():
        return
    save0 = _load_save()
    g0 = _global_items(save0, _bag())
    mon = _empty_handed(save0)
    bag_ids = {it["id"] for it in _bag()}
    ghost = next(i for i in range(900, 1000) if i not in bag_ids)
    resp = _client.post("/api/mon/item", headers=H,
                        json={"pid": mon["pid"], "action": "equip", "item_id": ghost})
    assert resp.status_code == 400, "equipping a non-bag item should be refused"
    # Nothing changed.
    after = _client.get("/api/current_save").get_json()["save"]
    assert _global_items(after, _bag()) == g0, "refused equip still mutated state"
    assert _held(after, mon["pid"]) == 0, "refused equip still changed the held item"
    print("OK    equipping an item that isn't in the bag is refused, no item created")


def test_held_item_change_is_one_undo_step():
    if not _ready():
        return
    save0 = _load_save()
    mon = _empty_handed(save0)
    want = next(it["id"] for it in _bag() if it["qty"] >= 1)
    _client.post("/api/mon/item", headers=H,
                 json={"pid": mon["pid"], "action": "equip", "item_id": want})
    undone = _client.post("/api/undo", headers=H, json={}).get_json()["save"]
    assert _held(undone, mon["pid"]) == 0, "undo didn't revert the equip"
    print("OK    a held-item change is a single undo step")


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
