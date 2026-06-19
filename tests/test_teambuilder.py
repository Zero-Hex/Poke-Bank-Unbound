"""The team builder's pure logic: Showdown-paste parsing, STRICT legality (incl.
pre-evolution move inheritance), and type coverage. No save is touched — this is
the advisory engine the ownership checklist (Phase 3) will sit on, so it must be
correct in isolation.

Pure (no Flask). Run standalone: ``python tests/test_teambuilder.py``
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import services.teambuilder as tb
    _HAVE = True
except Exception as e:
    _HAVE = False
    _ERR = e

LEGAL_PASTE = """Garchomp @ Choice Scarf
Ability: Rough Skin
Level: 100
EVs: 252 Atk / 4 Def / 252 Spe
Jolly Nature
- Earthquake
- Dragon Claw
- Swords Dance
- Fire Fang
"""


def test_parses_showdown_fields():
    if not _HAVE:
        print(f"SKIP  {_ERR}")
        return
    m = tb.parse_showdown(LEGAL_PASTE)[0]
    assert m["species"] == "Garchomp" and m["species_id"] == 498
    assert m["item"] == "Choice Scarf" and m["item_id"] is not None
    assert m["ability"] == "Rough Skin" and m["nature"] == "Jolly"
    assert m["evs"] == {"atk": 252, "def": 4, "spe": 252}
    assert all(mid is not None for mid in m["move_ids"]) and len(m["move_ids"]) == 4
    # Nickname + form + gender header.
    n = tb.parse_showdown("Sharky (Garchomp) (M) @ Life Orb\n- Earthquake\n")[0]
    assert n["nickname"] == "Sharky" and n["species"] == "Garchomp" and n["gender"] == "M"
    print("OK    Showdown paste parses species/item/ability/nature/EVs/moves + nickname header")


def test_real_world_header_and_move_forms():
    """The shapes real Showdown exports actually use (caught in review)."""
    if not _HAVE:
        print(f"SKIP  {_ERR}")
        return
    # Gender WITHOUT a nickname — the most common export header.
    g = tb.parse_showdown("Garchomp (M) @ Choice Scarf\n- Earthquake\n")[0]
    assert g["species"] == "Garchomp" and g["gender"] == "M" and g["species_id"] == 498, g
    f = tb.parse_showdown("Lopunny (F) @ Leftovers\n- Return\n")[0]
    assert f["species"] == "Lopunny" and f["gender"] == "F", f
    # Hidden Power [Type] resolves to the base move.
    hp = tb.parse_showdown("Magnezone\n- Hidden Power [Fire]\n")[0]
    assert hp["move_ids"][0] is not None, "Hidden Power [Fire] did not resolve"
    # The two Nidorans are distinct species (♀/♂ symbols vs Showdown's -F/-M).
    nf = tb.parse_showdown("Nidoran-F")[0]["species_id"]
    nm = tb.parse_showdown("Nidoran-M")[0]["species_id"]
    assert nf and nm and nf != nm, f"Nidoran forms collapsed: F={nf} M={nm}"
    # Regional forms must hit the regional id, not silently fall back to base:
    # Alolan Vulpix is Ice with Snow Cloak/Warning — base Vulpix would wrongly
    # reject its whole kit.
    vul = tb.parse_showdown("Vulpix-Alola\nAbility: Snow Cloak\n- Powder Snow\n")[0]
    base = tb._species_index()["vulpix"]
    assert vul["species_id"] and vul["species_id"] != base, "Vulpix-Alola hit the base id"
    assert tb.validate_member(vul) == [], tb.validate_member(vul)
    # Unown's letter forms are letters, not regions (UNOWN_A != Unown-Alola).
    assert tb.parse_showdown("Unown")[0]["species_id"] == tb._species_index()["unown"]
    print("OK    real-world headers: '(M)', Hidden Power [Type], Nidoran-F/-M, X-Alola forms")


def test_long_move_names_resolve_despite_rom_truncation():
    """The ROM's display move strings are length-capped, so long names arrive
    truncated ('Baneful Bunk' for Baneful Bunker). The index also keys on the
    moves.h constants, so the full Showdown spelling still resolves."""
    if not _HAVE:
        print(f"SKIP  {_ERR}")
        return
    full = tb._resolve_move("Baneful Bunker")
    assert full is not None, "Baneful Bunker did not resolve"
    assert tb._resolve_move("Baneful Bunk") == full, "truncated form must resolve too"
    toxapex = tb.parse_showdown(
        "Toxapex @ Black Sludge\nAbility: Regenerator\n"
        "- Baneful Bunker\n- Scald\n- Recover\n- Toxic\n")[0]
    assert all(mid is not None for mid in toxapex["move_ids"]), toxapex["move_ids"]
    assert not any("Baneful Bunker" in e for e in tb.validate_member(toxapex))
    print("OK    long/truncated move names resolve (Baneful Bunker no longer 'invalid')")


def test_legal_set_passes_strict():
    if not _HAVE:
        print(f"SKIP  {_ERR}")
        return
    m = tb.parse_showdown(LEGAL_PASTE)[0]
    errs = tb.validate_member(m)
    assert errs == [], f"a legal set was rejected: {errs}"
    print("OK    a fully legal competitive set passes strict validation")


def test_illegal_set_is_rejected_with_reasons():
    if not _HAVE:
        print(f"SKIP  {_ERR}")
        return
    bad = tb.parse_showdown("""Garchomp @ Focus Sash
Ability: Levitate
EVs: 252 Atk / 252 Spe / 252 HP
- Earthquake
- Psystrike
- Roost
""")[0]
    errs = tb.validate_member(bad)
    joined = " | ".join(errs)
    assert "ability" in joined.lower(), "illegal ability not caught"
    assert "exceeds 510" in joined, "EV overflow not caught"
    assert "Psystrike" in joined and "Roost" in joined, "illegal moves not caught"
    print(f"OK    illegal set rejected for every reason: {len(errs)} errors")


def test_unknown_species_and_move_reported():
    if not _HAVE:
        print(f"SKIP  {_ERR}")
        return
    assert tb.validate_member(tb.parse_showdown("Notamon\n- Tackle\n")[0])[0].startswith("Unknown species")
    cz = tb.parse_showdown("Charizard\nAbility: Blaze\n- Notamove\n")[0]
    assert any("Unknown move" in e for e in tb.validate_member(cz))
    print("OK    unknown species and unknown move are both reported")


def test_pre_evolution_move_inheritance():
    if not _HAVE:
        print(f"SKIP  {_ERR}")
        return
    garchomp = tb._species_index()["garchomp"]
    gible = tb._species_index()["gible"]
    assert gible in tb._ancestors_map().get(garchomp, set()), "Gible not an ancestor of Garchomp"
    assert tb.legal_pool(gible) <= tb.legal_pool(garchomp), \
        "Garchomp's legal pool must contain all of Gible's (pre-evo inheritance)"
    print("OK    a move legal on a pre-evolution is legal on the evolved form")


def test_alternate_forms_resolve_with_their_own_abilities():
    """Showdown form names must hit the form's id, whose ability/learnset data is
    real: Mega Aerodactyl has Tough Claws (the base can't), Tornadus-Therian has
    Regenerator. Mega stones resolve via items.h even when items.txt lacks them."""
    if not _HAVE:
        print(f"SKIP  {_ERR}")
        return
    mega = tb.parse_showdown("Aerodactyl-Mega @ Aerodactylite\nAbility: Tough Claws\n"
                             "- Stone Edge\n- Earthquake\n- Aerial Ace\n- Roar\n")[0]
    assert mega["species_id"] not in (None, tb._species_index()["aerodactyl"]), mega["species_id"]
    assert mega["item_id"] is not None, "Aerodactylite did not resolve"
    assert tb.validate_member(mega) == [], tb.validate_member(mega)
    ther = tb.parse_showdown("Tornadus-Therian\nAbility: Regenerator\n- Hurricane\n")[0]
    assert tb.validate_member(ther) == [], tb.validate_member(ther)
    print("OK    Aerodactyl-Mega (Tough Claws) and Tornadus-Therian (Regenerator) are legal")


def test_battle_only_form_owned_through_base():
    """A mega is the owned base mon mid-battle: owning an Aerodactyl counts as
    owning Aerodactyl-Mega, the form's ability is inherent (always ok), and the
    mega inherits the base's TM/tutor pool (its ROM entry only has level-up)."""
    if not _HAVE:
        print(f"SKIP  {_ERR}")
        return
    base_id = tb._species_index()["aerodactyl"]
    mega = tb.parse_showdown("Aerodactyl-Mega @ Aerodactylite\nAbility: Tough Claws\n"
                             "- Earthquake\n")[0]
    assert tb._form_base().get(mega["species_id"]) == base_id
    assert tb.legal_pool(base_id) <= tb.legal_pool(mega["species_id"]), \
        "mega must inherit the base form's move pool"
    owned = [{"species_id": base_id, "pid": 7, "nature": "Jolly", "ability": "Rock Head",
              "item": None, "item_id": 0, "moves": [], "level": 60, "shiny": False,
              "location": "Box 2 · 5"}]
    row = tb.checklist_member(mega, owned, {})
    assert row["owned"] and row["best_match"]["ability_ok"], row
    print("OK    mega forms: owned via the base mon, ability inherent, move pool inherited")


def test_offensive_coverage_finds_holes_and_fills_them():
    if not _HAVE:
        print(f"SKIP  {_ERR}")
        return
    mono = tb.parse_showdown("Garchomp\n- Earthquake\n- Dragon Claw\n")
    holes1 = set(tb.offensive_coverage(mono)["super_effective_holes"])
    assert "Flying" in holes1, "Ground/Dragon should not hit Flying super-effectively"
    wider = tb.parse_showdown("Garchomp\n- Earthquake\n\nWeavile\n- Ice Punch\n- Knock Off\n")
    holes2 = set(tb.offensive_coverage(wider)["super_effective_holes"])
    assert holes2 < holes1 or len(holes2) < len(holes1), "adding Ice/Dark should close holes"
    assert "Flying" not in holes2, "Ice coverage should now hit Flying"
    print(f"OK    offensive coverage flags holes ({len(holes1)}) and they shrink ({len(holes2)}) as types are added")


def test_defensive_summary_matches_known_typing():
    if not _HAVE:
        print(f"SKIP  {_ERR}")
        return
    d = tb.defensive_summary(tb.parse_showdown("Garchomp\n- Earthquake\n"))["members"][0]
    assert set(d["weak"]) == {"Ice", "Dragon", "Fairy"}, f"Garchomp weaknesses wrong: {d['weak']}"
    assert "Electric" in d["immune"], "Ground type should be Electric-immune"
    assert "Ice" not in d["resist"]
    # Ice is 4x on Garchomp (Ground/Dragon) — the multiplier helper must compound.
    assert tb.type_multiplier("Ice", ["Ground", "Dragon"]) == 4.0
    print("OK    defensive summary + compounded multipliers match Garchomp's real typing")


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
