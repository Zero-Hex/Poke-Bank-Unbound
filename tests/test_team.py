"""Saved teams: load rearranges existing Pokémon into the party by PID, with no
cloning and no loss (the multiset of all PIDs in the save is invariant), and the
whole load is a single undo step.

Requires Flask + a fixture save. Run standalone: ``python tests/test_team.py``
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


def _party_pids(save):
    return [s["pid"] for s in save["party"] if s]


def _all_pids(save):
    pids = list(_party_pids(save))
    for b in save["boxes"]:
        for s in b["slots"]:
            if s.get("mon"):
                pids.append(s["mon"]["pid"])
    return Counter(pids)


def _empty_box_slot(save):
    for b in save["boxes"]:
        if 1 <= b["box"] <= 19:
            for i, s in enumerate(b["slots"]):
                if not s.get("mon"):
                    return b["box"], i + 1
    return None


def test_load_team_rearranges_without_cloning():
    if not _ready():
        return
    save0 = _load_save()
    team = _party_pids(save0)
    assert len(team) >= 2, "fixture party too small to test"
    before = _all_pids(save0)

    # Save the current party as a team.
    assert _client.post("/api/team/save", headers=H, json={"name": "t"}).status_code == 200

    # Scatter: move the first party member out to an empty box slot.
    bx, sl = _empty_box_slot(save0)
    moved = _client.post("/api/move", headers=H, json={
        "moves": [{"from": {"box": 0, "slot": 1}, "to": {"box": bx, "slot": sl}}]}).get_json()["save"]
    assert _party_pids(moved) != team, "scatter didn't change the party"

    # Load the team back.
    r = _client.post("/api/team/load", headers=H, json={"name": "t"}).get_json()
    assert r["missing"] == [], f"unexpected missing members: {r['missing']}"
    after_save = r["save"]
    assert _party_pids(after_save) == team, "party not restored to the saved team order"
    after = _all_pids(after_save)
    assert after == before, "PID multiset changed — a Pokémon was lost or duplicated"
    print(f"OK    team load restored party {team} with no loss/duplication")


def test_team_load_is_one_undo_step():
    if not _ready():
        return
    save0 = _load_save()
    team = _party_pids(save0)
    _client.post("/api/team/save", headers=H, json={"name": "t"})
    bx, sl = _empty_box_slot(save0)
    _client.post("/api/move", headers=H, json={
        "moves": [{"from": {"box": 0, "slot": 1}, "to": {"box": bx, "slot": sl}}]})
    scattered = _client.get("/api/current_save").get_json()["save"]
    _client.post("/api/team/load", headers=H, json={"name": "t"})
    undone = _client.post("/api/undo", headers=H, json={}).get_json()["save"]
    assert _party_pids(undone) == _party_pids(scattered), "undo didn't revert the team load in one step"
    print("OK    team load is a single undo step")


def test_loading_smaller_team_trims_party():
    if not _ready():
        return
    save0 = _load_save()
    before = _all_pids(save0)
    party = _party_pids(save0)
    assert len(party) >= 3, "need a multi-mon party"
    _client.post("/api/team/save", headers=H, json={"name": "full"})
    # Craft a 2-member team and load it; the party should become exactly those 2.
    teams = app.load_teams()
    teams["small"] = teams["full"][:2]
    app.save_teams(teams)
    r = _client.post("/api/team/load", headers=H, json={"name": "small"}).get_json()
    after = r["save"]
    assert _party_pids(after) == [m["pid"] for m in teams["small"]], "party not trimmed to the team"
    assert _all_pids(after) == before, "trim lost or duplicated a Pokémon"
    print("OK    loading a smaller team trims the party (extras moved to PC, no loss)")


def test_missing_member_reported_by_name():
    if not _ready():
        return
    save0 = _load_save()
    real = _party_pids(save0)[0]
    teams = app.load_teams()
    teams["ghost"] = [{"pid": real, "name": "Real"}, {"pid": 999999999, "name": "Ghostmon"}]
    app.save_teams(teams)
    r = _client.post("/api/team/load", headers=H, json={"name": "ghost"}).get_json()
    assert "Ghostmon" in r["missing"], f"missing should name the absent member, got {r['missing']}"
    print(f"OK    missing member reported by name: {r['missing']}")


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
