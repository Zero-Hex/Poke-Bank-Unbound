"""Tests for vault/save reconciliation (duplication rollback).

Run with pytest, or standalone: ``python tests/test_vault_reconcile.py``.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import vault_boxes as vb


def _mon(pid, species, name="Mon"):
    return {"pid": pid, "species": species, "name": name, "nick": ""}


def _cloud_from(mons):
    """Build a minimal one-box vault containing the given mons (then empties)."""
    box = vb._empty_box(1)
    for i, m in enumerate(mons):
        box["slots"][i] = {"mon": m}
    return [box]


def test_removes_mon_present_in_save():
    """A vault mon whose (pid, species) is still in the save is rolled back."""
    cloud = _cloud_from([_mon(0xAAAA, 25, "Pikachu")])
    save_keys = {(0xAAAA, 25)}
    cloud, removed = vb.reconcile_with_save(cloud, save_keys)
    assert len(removed) == 1
    assert removed[0]["name"] == "Pikachu"
    assert cloud[0]["slots"][0]["mon"] is None


def test_keeps_mon_absent_from_save():
    """A vault mon not in the save is kept (the normal, committed case)."""
    cloud = _cloud_from([_mon(0xBBBB, 6, "Charizard")])
    save_keys = {(0xAAAA, 25)}  # different mon in the save
    cloud, removed = vb.reconcile_with_save(cloud, save_keys)
    assert removed == []
    assert cloud[0]["slots"][0]["mon"]["name"] == "Charizard"


def test_pid_match_requires_species_match():
    """A coincidental PID collision with a different species must NOT remove."""
    cloud = _cloud_from([_mon(0xCCCC, 6, "Charizard")])
    save_keys = {(0xCCCC, 25)}  # same pid, different species
    cloud, removed = vb.reconcile_with_save(cloud, save_keys)
    assert removed == []
    assert cloud[0]["slots"][0]["mon"] is not None


def test_mixed_box_only_removes_duplicates():
    """Only the duplicated mon is removed; others and empties are untouched."""
    cloud = _cloud_from([
        _mon(0x1111, 1, "Bulbasaur"),   # in save -> remove
        _mon(0x2222, 4, "Charmander"),  # not in save -> keep
        None,
        _mon(0x3333, 7, "Squirtle"),    # in save -> remove
    ])
    save_keys = {(0x1111, 1), (0x3333, 7)}
    cloud, removed = vb.reconcile_with_save(cloud, save_keys)
    removed_names = sorted(m["name"] for m in removed)
    assert removed_names == ["Bulbasaur", "Squirtle"]
    assert cloud[0]["slots"][0]["mon"] is None
    assert cloud[0]["slots"][1]["mon"]["name"] == "Charmander"
    assert cloud[0]["slots"][2]["mon"] is None
    assert cloud[0]["slots"][3]["mon"] is None


def test_mon_without_pid_is_ignored():
    """Malformed entries lacking a pid are left alone, never crash."""
    cloud = _cloud_from([{"species": 25, "name": "NoPid"}])
    cloud, removed = vb.reconcile_with_save(cloud, {(None, 25)})
    assert removed == []
    assert cloud[0]["slots"][0]["mon"]["name"] == "NoPid"


def test_empty_vault_is_noop():
    cloud = _cloud_from([])
    cloud, removed = vb.reconcile_with_save(cloud, {(0xAAAA, 25)})
    assert removed == []


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failures = 0
    for t in tests:
        try:
            t()
            print(f"PASS  {t.__name__}")
        except AssertionError as e:
            failures += 1
            print(f"FAIL  {t.__name__}: {e}")
    print(f"\n{len(tests) - failures}/{len(tests)} passed")
    sys.exit(1 if failures else 0)
