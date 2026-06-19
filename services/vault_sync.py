"""
services/vault_sync.py — Keeping the vault file and the working save honest
with each other. Extracted verbatim from app.py (phase 6).

Two mechanisms, both serving Rule 1 (conservation):
  - reconcile_vault_with_save: Rule 2's anti-duplication rollback on load.
  - The held-item STAGING layer: a vault mon's item edit is held in the session
    and only flushed to the vault file at download, so the bag (.sav) side and
    the vault side always persist together.
"""

import vault_boxes as cb
from core.state import session
from save.bag import OFF_PC_ITEM
from services.context import _get_data_dir, _get_trainer_key


def reconcile_vault_with_save(parsed: dict) -> list:
    """Roll back any vault deposit whose mon is still present in the loaded save.

    Runs after a save is loaded. Prevents the duplication that happens when a
    user deposits a Pokémon (committed to the vault file immediately) but never
    downloads the modified save (so the original save still contains it). Only
    the vault is touched — the save is never modified, so nothing can be lost.

    Requires session["data"] to be set first (used to scope the trainer's vault).
    Returns the list of removed mon dicts (empty on any failure — best effort).
    """
    try:
        save_keys = set()
        for mon in parsed.get("party", []) or []:
            if mon:
                save_keys.add((mon.get("pid"), mon.get("species")))
        for box in parsed.get("boxes", []) or []:
            for slot in box.get("slots", []) or []:
                mon = slot.get("mon")
                if mon:
                    save_keys.add((mon.get("pid"), mon.get("species")))

        data_dir = _get_data_dir()
        key = _get_trainer_key()
        cloud = cb.load_cloud(data_dir, *key)
        cloud, removed = cb.reconcile_with_save(cloud, save_keys)
        if removed:
            cb.save_cloud(data_dir, cloud, *key)
        return removed
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Vault held-item staging (transactional with the bag).
#
# Editing a vault Pokémon's held item moves an item between the vault and the
# save's bag. The bag lives in the working save (session, persisted only on
# Download Save), while the vault file is written instantly — so to keep Rule 1
# airtight we must NOT write the vault change to disk until download, or the two
# could desync (dup/loss) if the save is never downloaded.
#
# So a vault item edit is STAGED in the session (pid -> {item_id, item}) and the
# bag change is applied to the working save immediately. Reads overlay the staged
# item onto the cloud (so the UI and withdraw see it); the stage is flushed to the
# vault file only at download, committing both sides together. A fresh save load
# clears the stage (the bag change reverts with it, so nothing desyncs).
# ---------------------------------------------------------------------------
def _pending_vault_items():
    pv = session.get("pending_vault_items")
    if pv is None:
        pv = session["pending_vault_items"] = {}
    return pv

def _vault_item_id_from_raw(raw):
    if raw and len(raw) > OFF_PC_ITEM + 1:
        return raw[OFF_PC_ITEM] | (raw[OFF_PC_ITEM + 1] << 8)
    return 0

def _overlay_vault_items(cloud):
    """Reflect each mon's authoritative held item (from its raw bytes) plus any
    staged edit onto the cloud, so the UI shows the pending state. Mutates the raw
    of this (ephemeral) cloud copy too, so withdraw/download carry the staged item.
    Display-only unless the caller saves the cloud (only download does)."""
    pv = session.get("pending_vault_items") or {}
    for box in cloud:
        for s in box["slots"]:
            mon = s.get("mon")
            if not mon:
                continue
            raw = mon.get("raw")
            mon["item_id"] = _vault_item_id_from_raw(raw)
            ed = pv.get(mon.get("pid"))
            if ed is not None:
                mon["item_id"] = ed["item_id"]
                mon["item"] = ed["item"]
                if raw and len(raw) > OFF_PC_ITEM + 1:
                    raw[OFF_PC_ITEM] = ed["item_id"] & 0xFF
                    raw[OFF_PC_ITEM + 1] = (ed["item_id"] >> 8) & 0xFF
    return cloud

def _flush_pending_vault_items():
    """Commit staged vault item edits to the vault file. Called at download so the
    vault and the bag (.sav) persist together. Clears the stage."""
    pv = session.get("pending_vault_items")
    if not pv:
        return
    cloud = cb.load_cloud(_get_data_dir(), *_get_trainer_key())
    _overlay_vault_items(cloud)          # writes staged items into raw + dict
    cb.save_cloud(_get_data_dir(), cloud, *_get_trainer_key())
    session["pending_vault_items"] = {}
