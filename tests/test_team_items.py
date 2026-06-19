"""Items on team swap: loading a team restores each member's saved held item by
moving items between the bag and the Pokémon's hand — never creating or destroying
any item (Rule 1). The invariant under test is the GLOBAL item multiset: every held
item on every Pokémon (party + boxes) plus every item in the bag. A team load may
move items between hands and the bag, but that total must always be identical.

Requires Flask + a fixture save. Run standalone: ``python tests/test_team_items.py``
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


def _global_items(save, bag):
    """Every held item on every mon + every bag item — the conserved total."""
    c = Counter()
    for m in save["party"]:
        if m and m.get("item_id"):
            c[m["item_id"]] += 1
    for b in save["boxes"]:
        for s in b["slots"]:
            mon = s.get("mon")
            if mon and mon.get("item_id"):
                c[mon["item_id"]] += 1
    for it in bag:
        c[it["id"]] += it["qty"]
    return c


def _party_held(save):
    return {m["pid"]: (m.get("item_id") or 0) for m in save["party"] if m}


def _set_pref(return_to_bag):
    _client.post("/api/preferences", headers=H, json={"return_items_to_bag": return_to_bag})


# ── Low-level bag primitives (pure, no session) ──────────────────────────────

def test_bag_primitives_conserve():
    if not _ready():
        return
    data = bytearray(_raw())
    before = Counter({i: q for _o, i, q in app._iter_bag(data)})

    # Decrement-and-restore on a multi-stack is byte-exact; remove-to-zero compacts.
    multi = next((i for _o, i, q in app._iter_bag(data) if q > 1), None)
    assert multi is not None
    assert app.bag_remove(data, multi, 1) and app.bag_add(data, multi, 1)
    assert Counter({i: q for _o, i, q in app._iter_bag(data)}) == before, "remove+add changed the bag"

    # Adding a brand-new item then removing it leaves the multiset unchanged.
    newid = 998
    while app.bag_count(data, newid) > 0:
        newid -= 1
    assert app.bag_add(data, newid, 3) and app.bag_count(data, newid) == 3
    assert app.bag_remove(data, newid, 3)
    assert Counter({i: q for _o, i, q in app._iter_bag(data)}) == before, "add-new+remove changed the bag"
    print("OK    bag add/remove/compaction conserve the item multiset")


# ── End-to-end through the team-load orchestration ───────────────────────────

def test_team_load_restores_item_conserving():
    if not _ready():
        return
    _set_pref(True)
    save0 = _load_save()
    g0 = _global_items(save0, _bag())
    party = [m for m in save0["party"] if m]
    assert party, "fixture party empty"

    _client.post("/api/team/save", headers=H, json={"name": "t"})

    # Craft a team that asks member 0 to hold an item currently in the bag (and that
    # it isn't already holding) — the load must equip it from the bag, returning the
    # old held item (if any) to the bag. Net global item count is unchanged.
    teams = app.load_teams()
    want = next((it["id"] for it in _bag() if it["qty"] >= 1
                 and it["id"] != teams["t"][0].get("item_id")), None)
    assert want is not None, "no bag item available to equip"
    teams["t"][0]["item_id"] = want
    teams["t"][0]["item"] = "Test Item"
    app.save_teams(teams)

    r = _client.post("/api/team/load", headers=H, json={"name": "t"}).get_json()
    after = r["save"]
    g1 = _global_items(after, _bag())
    assert g1 == g0, "global item multiset changed — Rule 1 violated (item created/destroyed)"
    # The targeted member now holds the requested item.
    pid0 = party[0]["pid"]
    assert _party_held(after).get(pid0) == want, "member 0 not holding the team's saved item"
    print("OK    team load equipped the saved item from the bag, conserving all items")


def test_team_swap_returns_benched_items():
    """Loading a different team benches the old members; with the toggle ON their
    held items must come back to the bag (not strand on the boxed mons), so the
    next team load can equip the shared item pool. Round trip restores it all."""
    if not _ready():
        return
    _set_pref(True)
    save0 = _load_save()
    g0 = _global_items(save0, _bag())
    party = [m for m in save0["party"] if m]
    holders = [(m["pid"], m["item_id"]) for m in party if m.get("item_id")]
    if not holders:
        print("SKIP  no party member holds an item in this fixture")
        return

    _client.post("/api/team/save", headers=H, json={"name": "Main"})
    party_pids = {m["pid"] for m in party}
    box_mons = [s["mon"] for b in save0["boxes"]
                if isinstance(b["box"], int) and 1 <= b["box"] <= 19
                for s in b["slots"] if s.get("mon") and s["mon"]["pid"] not in party_pids]
    assert len(box_mons) >= 1, "fixture has no box mons to build a second team from"
    teams = app.load_teams()
    # Saved WITHOUT item data on purpose: the benched-item return is governed by
    # the toggle, not by whether the incoming team carries an item snapshot.
    teams["swap_b"] = [{"pid": m["pid"], "name": m.get("nick") or m["name"]}
                       for m in box_mons[:3]]
    app.save_teams(teams)

    r = _client.post("/api/team/load", headers=H, json={"name": "swap_b"}).get_json()
    after, bag = r["save"], _bag()
    for pid, iid in holders:
        boxed = next((s["mon"] for b in after["boxes"] for s in b["slots"]
                      if s.get("mon") and s["mon"]["pid"] == pid), None)
        assert boxed is not None and not boxed.get("item_id"), \
            f"benched mon {pid} still holds its item in the box"
        assert any(it["id"] == iid and it["qty"] >= 1 for it in bag), \
            f"item {iid} from the benched team is not in the bag"
    assert _global_items(after, bag) == g0, "team swap changed the global item multiset"

    # Round trip: loading Main back re-equips the loadout from the bag.
    r2 = _client.post("/api/team/load", headers=H, json={"name": "Main"}).get_json()
    held = _party_held(r2["save"])
    for pid, iid in holders:
        assert held.get(pid) == iid, \
            f"round trip did not re-equip item {iid} (warnings={r2.get('item_warnings')})"
    assert _global_items(r2["save"], _bag()) == g0, "round trip changed the multiset"
    print("OK    benched items return to the bag and the round trip restores the loadout")


def test_team_load_toggle_off_keeps_held_items():
    if not _ready():
        return
    _set_pref(False)
    save0 = _load_save()
    g0 = _global_items(save0, _bag())
    party = [m for m in save0["party"] if m]
    # Find a member already holding an item, and a team that wants a DIFFERENT item.
    holder = next((m for m in party if m.get("item_id")), None)
    if holder is None:
        print("SKIP  no party member holds an item in this fixture")
        return
    _client.post("/api/team/save", headers=H, json={"name": "t2"})
    teams = app.load_teams()
    idx = next(i for i, m in enumerate(teams["t2"]) if m["pid"] == holder["pid"])
    other = next((it["id"] for it in _bag() if it["id"] != holder["item_id"]), None)
    teams["t2"][idx]["item_id"] = other or 0
    teams["t2"][idx]["item"] = "Other"
    app.save_teams(teams)

    r = _client.post("/api/team/load", headers=H, json={"name": "t2"}).get_json()
    after = r["save"]
    g1 = _global_items(after, _bag())
    assert g1 == g0, "toggle-off load changed the global item multiset"
    # Toggle off must NOT strip the held item off a Pokémon.
    assert _party_held(after).get(holder["pid"]) == holder["item_id"], \
        "toggle off stripped a held item (should never pull items off Pokémon)"
    print("OK    toggle off leaves held items on Pokémon and conserves all items")


def test_missing_bag_item_warns_and_conserves():
    if not _ready():
        return
    _set_pref(True)
    save0 = _load_save()
    g0 = _global_items(save0, _bag())
    party = [m for m in save0["party"] if m]
    _client.post("/api/team/save", headers=H, json={"name": "t3"})
    teams = app.load_teams()
    # Ask for an item that does not exist in the bag — must warn, change nothing it
    # cannot fund, and conserve the global multiset.
    bag_ids = {it["id"] for it in _bag()}
    ghost = next(i for i in range(900, 1000) if i not in bag_ids)
    teams["t3"][0]["item_id"] = ghost
    teams["t3"][0]["item"] = "Phantom"
    app.save_teams(teams)
    r = _client.post("/api/team/load", headers=H, json={"name": "t3"}).get_json()
    assert r.get("item_warnings"), "expected a warning for an unfundable equip"
    g1 = _global_items(r["save"], _bag())
    assert g1 == g0, "unfundable equip still changed the global multiset"
    print(f"OK    unfundable equip warned and conserved items: {r['item_warnings']}")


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
