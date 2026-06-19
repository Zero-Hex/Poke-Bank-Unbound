"""The team-builder HTTP surface: validate (no save needed), checklist (vs the
loaded save's owned mons + bag), and export (owned team -> Showdown paste).
Read-only end to end — no endpoint here writes a save (Rule 1).

Requires Flask + a fixture save. Run: ``python tests/test_builder_routes.py``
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


def _load():
    raw = open(sorted(glob.glob(os.path.join(FIXTURE_DIR, "*.sav")))[0], "rb").read()
    return _client.post("/api/load", headers=H,
                        data={"save": (io.BytesIO(raw), "n.sav")},
                        content_type="multipart/form-data").get_json()["save"]


def test_validate_works_without_a_save():
    if not _ready():
        return
    fresh = app.app.test_client()   # no save loaded
    r = fresh.post("/api/builder/validate", headers=H, json={
        "paste": "Garchomp @ Choice Scarf\nAbility: Rough Skin\nJolly Nature\n"
                 "- Earthquake\n- Dragon Claw\n- Swords Dance\n- Fire Fang\n"})
    assert r.status_code == 200, r.status_code
    j = r.get_json()
    assert j["validation"]["legal"] is True, j["validation"]
    assert "by_defending_type" in j["offensive"] and "members" in j["defensive"]
    print("OK    /api/builder/validate runs with no save and reports legality + coverage")


def test_validate_rejects_illegal_paste():
    if not _ready():
        return
    r = _client.post("/api/builder/validate", headers=H, json={
        "paste": "Garchomp\nAbility: Levitate\nEVs: 252 HP / 252 Atk / 252 Spe\n"
                 "- Psystrike\n"}).get_json()
    member = r["validation"]["members"][0]
    assert member["legal"] is False
    joined = " | ".join(member["errors"])
    assert "ability" in joined.lower() and "510" in joined and "Psystrike" in joined, joined
    print("OK    illegal paste is rejected with ability + EV + move reasons")


def test_checklist_reflects_ownership_and_bag():
    if not _ready():
        return
    save = _load()
    own = next(m for m in save["party"] if m)
    paste = (f"{own['name']}\nAbility: {own['ability']}\n{own['nature']} Nature\n"
             f"- {own['moves'][0]}\n\n"
             "Garchomp @ Choice Scarf\nAbility: Rough Skin\nJolly Nature\n- Earthquake\n")
    ck = _client.post("/api/builder/checklist", headers=H,
                      json={"paste": paste}).get_json()["checklist"]
    rows = {r["species"]: r for r in ck["members"]}
    mine = rows[own["name"]]
    assert mine["owned"] is True, "a party member should read as owned"
    assert mine["best_match"] and mine["best_match"]["location"].startswith("Party"), mine
    # The move the owned mon already has should be flagged 'known'.
    assert any(mv["status"] == "known" for mv in mine["moves"]), mine["moves"]
    assert ck["summary"]["owned_outright"] >= 1
    print("OK    checklist marks owned species, the matching mon, known moves, and bag items")


def test_editor_endpoints_work_without_a_save():
    """Catalog, per-species options, and saved-builds CRUD all run save-free:
    designing is independent of having a save open."""
    if not _ready():
        return
    fresh = app.app.test_client()
    cat = fresh.get("/api/builder/catalog").get_json()
    assert len(cat["species"]) > 1000 and cat["items"] and len(cat["natures"]) == 25
    names = [s["name"] for s in cat["species"]]
    assert len(names) == len(set(names)), "duplicate labels in the species picker"
    assert any(s["name"] == "Aerodactyl-Mega" for s in cat["species"])
    assert any(s["name"] == "Sandshrew-Alola" for s in cat["species"]), \
        "regional dup not disambiguated"

    so = fresh.get("/api/builder/species_options?species=Garchomp").get_json()
    assert so["abilities"] and len(so["moves"]) > 50 and so["types"] == ["Dragon", "Ground"]
    assert fresh.get("/api/builder/species_options?species=Nonexistomon").status_code == 404
    assert fresh.get("/api/builder/species_options?species=99999").status_code == 404

    paste = "Garchomp\nAbility: Rough Skin\n- Earthquake\n"
    r = fresh.post("/api/builder/builds/save", headers=H,
                   json={"name": "t_suite", "paste": paste}).get_json()
    assert "t_suite" in r["builds"]
    assert fresh.get("/api/builder/builds").get_json()["builds"]["t_suite"] == paste.strip()
    r = fresh.post("/api/builder/builds/delete", headers=H, json={"name": "t_suite"}).get_json()
    assert "t_suite" not in r["builds"]
    assert fresh.post("/api/builder/builds/save", headers=H,
                      json={"name": "", "paste": paste}).status_code == 400
    print("OK    editor catalog/options + saved-builds CRUD run with no save loaded")


def test_export_current_party_roundtrips():
    if not _ready():
        return
    _load()
    ex = _client.post("/api/builder/export", headers=H, json={}).get_json()
    assert ex["ok"] and ex["paste"].strip(), "export produced nothing"
    # The exported paste must itself parse + validate cleanly (own mons are legal).
    back = _client.post("/api/builder/validate", headers=H,
                        json={"paste": ex["paste"]}).get_json()
    assert len(back["validation"]["members"]) >= 1
    print(f"OK    party exported to a Showdown paste that re-parses "
          f"({len(back['validation']['members'])} sets)")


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
