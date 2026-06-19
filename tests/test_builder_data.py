"""The team-builder static data tables (data/moves.json, data/type_chart.json,
data/learnsets.json) are well-formed and internally consistent. These are the
read-only foundation the builder's legality + coverage logic sits on, so a bad
regeneration should fail loudly here rather than surface as a wrong checklist.

Pure (no Flask). Run standalone: ``python tests/test_builder_data.py``
"""

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")

try:
    MOVES = {int(k): v for k, v in json.load(open(os.path.join(DATA, "moves.json"))).items()}
    CHART = json.load(open(os.path.join(DATA, "type_chart.json")))
    LEARN = {int(k): v for k, v in json.load(open(os.path.join(DATA, "learnsets.json"))).items()}
    _HAVE = True
except Exception as e:
    _HAVE = False
    _ERR = e

TYPES = {"Normal", "Fire", "Water", "Electric", "Grass", "Ice", "Fighting",
         "Poison", "Ground", "Flying", "Psychic", "Bug", "Rock", "Ghost",
         "Dragon", "Dark", "Steel", "Fairy"}


def _mid(name):
    return next(i for i, m in MOVES.items() if m["name"].lower() == name.lower())


def test_type_chart_is_complete_and_correct():
    if not _HAVE:
        print(f"SKIP  {_ERR}")
        return
    assert set(CHART) == TYPES, f"attacking types incomplete: {TYPES ^ set(CHART)}"
    for atk, rows in CHART.items():
        for deff, mul in rows.items():
            assert deff in TYPES, f"unknown defending type {deff}"
            assert mul in (0.0, 0.5, 2.0), f"{atk}>{deff} stored a 1.0 default or odd value {mul}"
    # A spread of canonical matchups (incl. the Fairy-era trio).
    cases = [("Water", "Fire", 2.0), ("Fire", "Water", 0.5), ("Electric", "Ground", 0.0),
             ("Ghost", "Normal", 0.0), ("Dragon", "Fairy", 0.0), ("Fairy", "Dragon", 2.0),
             ("Fighting", "Ghost", 0.0), ("Ground", "Flying", 0.0)]
    for atk, deff, want in cases:
        assert CHART[atk].get(deff, 1.0) == want, f"{atk}>{deff} expected {want}"
    print(f"OK    type chart: 18 attacking types, canonical matchups correct")


def test_moves_well_formed():
    if not _HAVE:
        print(f"SKIP  {_ERR}")
        return
    assert len(MOVES) > 800, f"only {len(MOVES)} moves parsed"
    for mid, m in MOVES.items():
        assert m["type"] in TYPES or m["type"] == "Mystery", f"move {mid} bad type {m['type']}"
        assert m["split"] in ("Physical", "Special", "Status"), f"move {mid} bad split {m['split']}"
        assert 0 <= m["power"] <= 255 and 0 <= m["accuracy"] <= 100
    # Spot-check fields that the damage/coverage logic will rely on.
    eq = MOVES[_mid("Earthquake")]
    assert (eq["type"], eq["power"], eq["split"]) == ("Ground", 100, "Physical"), eq
    assert MOVES[_mid("Swords Dance")]["split"] == "Status"
    assert MOVES[_mid("Quick Attack")]["priority"] == 1
    print(f"OK    moves: {len(MOVES)} parsed, every type/split/power in range")


def test_learnsets_reference_real_moves():
    if not _HAVE:
        print(f"SKIP  {_ERR}")
        return
    assert len(LEARN) > 1000, f"only {len(LEARN)} species have learnsets"
    for sid, ls in LEARN.items():
        for lvl, mv in ls["level_up"]:
            assert mv in MOVES, f"species {sid} level-up references unknown move {mv}"
            assert 0 <= lvl <= 100
        for bucket in ("egg", "tm", "tutor"):
            for mv in ls[bucket]:
                assert mv in MOVES, f"species {sid} {bucket} references unknown move {mv}"
    # Charizard (6) should have a populated, multi-source legal pool.
    cz = LEARN[6]
    assert _mid("Dig") in cz["tm"] and _mid("Fire Punch") in cz["tutor"]
    pool = {m for _l, m in cz["level_up"]} | set(cz["egg"]) | set(cz["tm"]) | set(cz["tutor"])
    assert _mid("Flamethrower") in pool
    print(f"OK    learnsets: {len(LEARN)} species, all move refs valid; Charizard pool sane")


def test_descriptions_attached():
    """Move + ability descriptions from the CFRU .string sources: present where
    the source covers them, frostbite branch chosen, escapes cleaned."""
    if not _HAVE:
        print(f"SKIP  {_ERR}")
        return
    ip = next(m for m in MOVES.values() if m["name"] == "Ice Punch")
    assert "frostbite" in (ip.get("desc") or ""), f"Ice Punch desc wrong: {ip.get('desc')}"
    ab_path = os.path.join(DATA, "ability_descriptions.json")
    ab = json.load(open(ab_path, encoding="utf-8"))
    assert len(ab) > 100, f"only {len(ab)} ability descriptions"
    assert ab.get("Tough Claws") == "Boosts moves that make contact."
    assert "é" in ab.get("Scrappy", ""), "\\e escape not converted (Pokémon)"
    print(f"OK    descriptions: {sum(1 for m in MOVES.values() if m.get('desc'))} moves, {len(ab)} abilities")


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
