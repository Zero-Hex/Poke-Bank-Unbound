"""Save time machine: diff a backup (save + paired vault snapshot) against the
current working state. Reports added/removed/moved Pokémon (by PID, with stable
box-number location keys so a box RENAME doesn't read as moves), held-item and
bag changes, box renames, and trainer deltas. A self-diff is empty.

Requires Flask + a fixture save. Run standalone: ``python tests/test_timemachine.py``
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


def _fresh():
    """Clean backups + a known vault, load the fixture, return (save, backup_file)."""
    for f in app.BACKUPS_DIR.glob("*"):
        try:
            f.unlink()
        except OSError:
            pass
    save = _client.post("/api/load", headers=H,
                        data={"save": (io.BytesIO(_raw()), "tm.sav")},
                        content_type="multipart/form-data").get_json()["save"]
    backup = _client.get("/api/backups").get_json()["backups"][0]["file"]
    return save, backup


def _diff(a, b="current"):
    return _client.get(f"/api/backups/diff?a={a}&b={b}").get_json()["diff"]


def test_self_diff_is_empty():
    if not _ready():
        return
    _save, backup = _fresh()
    d = _diff(backup, backup)
    assert all(not d[k] for k in d), f"self-diff not empty: { {k: v for k, v in d.items() if v} }"
    print("OK    a backup diffed against itself reports no changes")


def test_diff_reports_move_item_and_rename():
    if not _ready():
        return
    save, backup = _fresh()
    # A move…
    mon = next(m for b in save["boxes"] if 1 <= b["box"] <= 19
               for x in b["slots"] if (m := x.get("mon")))
    empty = next((b["box"], i + 1) for b in save["boxes"] if 1 <= b["box"] <= 19
                 for i, x in enumerate(b["slots"]) if not x.get("mon"))
    _client.post("/api/move", headers=H, json={"moves": [
        {"from": {"box": mon["box"], "slot": mon["slot"]},
         "to": {"box": empty[0], "slot": empty[1]}}]})
    # …an equip…
    bag = _client.get("/api/items").get_json()["items"]
    eh = next(m for b in save["boxes"] if 1 <= b["box"] <= 19
              for x in b["slots"] if (m := x.get("mon"))
              and not (m.get("item_id") or 0) and m["pid"] != mon["pid"])
    _client.post("/api/mon/item", headers=H,
                 json={"pid": eh["pid"], "action": "equip", "item_id": bag[0]["id"]})
    # …and a box rename (must show as a rename, NOT as 30 moves).
    _client.post("/api/box/rename", headers=H, json={"box": 7, "name": "TMHist"})

    d = _diff(backup)
    moved_names = {m["name"] for m in d["moved"]}
    assert (mon.get("nick") or mon["name"]) in moved_names, "the moved mon isn't reported"
    assert any(c["name"] == (eh.get("nick") or eh["name"]) for c in d["item_changes"]), \
        "the equip isn't reported as an item change"
    assert any(c["name"] == bag[0]["name"] for c in d["bag"]), "the bag decrement isn't reported"
    assert any(r["box"] == 7 and r["to"] == "TMHist" for r in d["box_renames"]), "rename not reported"
    # Stable location keys: residents of the renamed box must not appear as moves.
    box7 = {(s["mon"].get("nick") or s["mon"]["name"])
            for b in save["boxes"] if b["box"] == 7
            for s in b["slots"] if s.get("mon")} - {mon.get("nick") or mon["name"], eh.get("nick") or eh["name"]}
    assert not (moved_names & box7), "box rename leaked into the moved list"
    print("OK    diff reports move + equip + bag + rename, without rename-noise")


def test_vault_deposit_reads_as_a_move():
    if not _ready():
        return
    save, backup = _fresh()
    dep = next(m for b in save["boxes"] if 1 <= b["box"] <= 19
               for x in b["slots"] if (m := x.get("mon")))
    _client.post("/api/vault/deposit", headers=H, json={
        "from_box": dep["box"], "from_slot": dep["slot"], "to_vault_box": 1, "to_vault_slot": 0})
    d = _diff(backup)
    hit = next((m for m in d["moved"] if m["name"] == (dep.get("nick") or dep["name"])), None)
    assert hit and "🏠" in hit["to"], f"deposit should read as a move into the vault, got {hit}"
    assert not d["added"] and not d["removed"], "a deposit must not read as gain/loss"
    print("OK    a vault deposit reads as a move (conservation visible), not a gain/loss")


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
