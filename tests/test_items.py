"""Items pocket viewer: the main (regular) item pocket is located by content
scan, with plaintext quantities. Requires Flask + a fixture save.

Run standalone: ``python tests/test_items.py``
"""

import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FIXTURE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")

try:
    import app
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


def _data():
    return bytearray(open(sorted(glob.glob(os.path.join(FIXTURE_DIR, "*.sav")))[0], "rb").read())


def test_main_items_extracted_with_sane_quantities():
    if not _ready():
        return
    items = app.read_main_items(_data())
    assert len(items) >= 4, "no items pocket found"
    # Quantities are plaintext (no encryption) — sane small counts.
    assert all(1 <= it["qty"] <= 9999 for it in items), "implausible quantities (encrypted?)"
    # Every entry resolves to a name and a positive id.
    assert all(it["name"] and it["id"] > 0 for it in items)
    # No key items / balls leak in (those pockets are excluded).
    main_ids, _ = app._main_item_ids()
    assert all(it["id"] in main_ids for it in items), "non-main-pocket item leaked in"
    print(f"OK    extracted {len(items)} items, quantities sane, pockets respected")


def test_items_endpoint():
    if not _ready():
        return
    import io
    c = app.app.test_client()
    H = {"Sec-Fetch-Site": "same-origin"}
    c.post("/api/load", headers=H, data={"save": (io.BytesIO(bytes(_data())), "n.sav")},
           content_type="multipart/form-data")
    r = c.get("/api/items").get_json()
    assert r["ok"] and len(r["items"]) >= 4
    # The equippable bag now spans the Items pocket and the Berry pouch, each tagged.
    pockets = {it.get("pocket") for it in r["items"]}
    assert pockets <= {"main", "berry"}, f"unexpected pockets: {pockets}"
    print(f"OK    /api/items returned {len(r['items'])} items across pockets {pockets}")


def test_berry_pocket_routes_and_conserves():
    if not _ready():
        return
    data = _data()
    main_ids, berry_ids, _names = app._item_pockets()
    berries = [iid for _o, iid, _q in app._iter_pocket(data, "berry")]
    if not berries:
        print("SKIP  fixture has no berries")
        return
    b = berries[0]
    assert b in berry_ids and app._item_pocket(b) == "berry", "berry not routed to the berry pouch"
    main = next(iid for _o, iid, _q in app._iter_pocket(data, "main"))
    assert app._item_pocket(main) == "main", "main item misrouted"

    def snap(pkt):
        return {i: q for _o, i, q in app._iter_pocket(data, pkt)}
    p0, m0 = snap("berry"), snap("main")
    # Equip-then-remove a berry: pouch round-trips, the Items pocket is untouched.
    assert app.bag_remove(data, b, 1) and app.bag_add(data, b, 1)
    assert snap("berry") == p0 and snap("main") == m0, "berry op desynced a pocket"
    print("OK    berries route to the Berry pouch; equip/remove conserves both pockets")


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
