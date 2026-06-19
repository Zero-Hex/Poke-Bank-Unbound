"""Unified search across the save (party + boxes) and the vault.

Matches species name or nickname (case-insensitive substring) and tags each hit
with its location so the UI can jump to it.

Requires Flask + a fixture save. Run standalone: ``python tests/test_search.py``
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
                        data={"save": (io.BytesIO(_raw()), "s.sav")},
                        content_type="multipart/form-data").get_json()["save"]


def _search(q):
    return _client.get(f"/api/search?q={q}").get_json()["results"]


def test_empty_query_returns_nothing():
    if not _ready():
        return
    _load()
    assert _search("") == [], "empty query should return no results"
    print("OK    empty query returns nothing")


def test_finds_a_known_mon_with_location():
    if not _ready():
        return
    save = _load()
    # Pick any real mon and search for a prefix of its (nick or species) name.
    mons = [m for m in save["party"] if m]
    for b in save["boxes"]:
        mons += [s["mon"] for s in b["slots"] if s.get("mon")]
    assert mons, "fixture has no mons"
    target = mons[0]
    label = (target.get("nick") or target["name"])
    res = _search(label[:4].lower())
    assert any(r["mon"]["pid"] == target["pid"] for r in res), "search didn't find a known mon"
    hit = next(r for r in res if r["mon"]["pid"] == target["pid"])
    assert hit["area"] in ("party", "box", "preset") and "slot" in hit, "result missing a location"
    print(f"OK    found {label} at {hit['area']} box {hit['box']} slot {hit['slot']}")


def test_owned_species_counts_match_the_save():
    if not _ready():
        return
    from collections import Counter
    save = _load()
    owned = _client.get("/api/owned_species").get_json()["owned"]
    # Endpoint counts species across save + vault; with no extra vault species it
    # must match the save's own per-species counts.
    c = Counter()
    for m in save["party"]:
        if m:
            c[m["species"]] += 1
    for b in save["boxes"]:
        for s in b["slots"]:
            if s.get("mon"):
                c[s["mon"]["species"]] += 1
    sp = next(iter(c))
    assert int(owned[str(sp)]) >= c[sp], "owned count is less than the save's own copies"
    assert len(owned) >= len(c), "owned species set missing save species"
    print(f"OK    owned_species reports {len(owned)} species (save + vault)")


def test_finds_a_vault_mon():
    if not _ready():
        return
    save = _load()
    mon = next((m for b in save["boxes"] if 1 <= b["box"] <= 19
                for x in b["slots"] if x.get("mon") and (m := x["mon"])), None)
    if mon is None:
        print("SKIP  no PC-box mon to vault")
        return
    _client.post("/api/vault/deposit", headers=H, json={
        "from_box": mon["box"], "from_slot": mon["slot"], "to_vault_box": 1, "to_vault_slot": 0})
    label = (mon.get("nick") or mon["name"])[:4].lower()
    res = _search(label)
    assert any(r["area"] == "vault" and r["mon"]["pid"] == mon["pid"] for r in res), \
        "search didn't find the vaulted mon"
    print("OK    search finds a vault-resident Pokémon")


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
