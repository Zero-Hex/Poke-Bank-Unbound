"""
services/backups.py — Automatic backups (save + vault, paired).
Extracted verbatim from app.py (phase 6); ``app.logger`` became
``current_app.logger`` (the same logger at runtime — these run inside requests).

On every load the pristine uploaded save is copied to backups/ (rotated to
the most recent MAX_BACKUPS) BEFORE any edit, alongside a snapshot of that
trainer's vault at the same moment ({stem}.sav + {stem}.vault.json). Restoring
a backup rewinds BOTH the save and the vault to that point.

Why the paired vault snapshot: a vault WITHDRAW removes a Pokémon from the
vault file durably, but only adds it to the in-memory save. If you withdraw
then never download (a crash, or just closing the tab), the mon is gone from
the vault and never reached a saved .sav — lost from both. Pairing the vault
with the save backup makes that recoverable: restore the backup and the mon
comes back in the vault snapshot (reconcile keeps it, since it isn't in the
restored save). The inverse of Rule 2's deposit rollback.

(We deliberately do NOT mirror the in-progress working save for crash
recovery: it could capture a half-committed transactional state — e.g. the
bag side of a staged vault held-item edit without the vault side — silently
breaking conservation on recovery.)
"""

import json

from flask import current_app

import vault_boxes as cb
from core.paths import BACKUPS_DIR, MAX_BACKUPS
from core.state import session
from save.binary import find_active_sections
from save.parse import load_databases, parse_save, validate_save
from services.context import _get_data_dir
from services.undo import clear_undo
from services.vault_sync import reconcile_vault_with_save


def _vault_snapshot_path(sav_path):
    """The paired vault-snapshot path for a backup .sav path."""
    return sav_path.with_name(sav_path.stem + ".vault.json")

def _write_backup(raw, trainer_name, tid):
    """Copy a pristine save + a snapshot of the trainer's vault to backups/,
    rotating to the most recent MAX_BACKUPS (paired files deleted together)."""
    try:
        from datetime import datetime
        # Microsecond precision so two loads in the same second don't collide and
        # overwrite each other's snapshots.
        ts = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        nm = cb._safe(trainer_name or "save")
        sav = BACKUPS_DIR / f"{nm}_{tid}_{ts}.sav"
        sav.write_bytes(bytes(raw))
        # Pair the current (on-disk, pre-reconcile) vault so a restore rewinds both.
        try:
            cloud = cb.load_cloud(_get_data_dir(), tid, trainer_name)
            _vault_snapshot_path(sav).write_text(json.dumps(cloud, ensure_ascii=False),
                                                 encoding="utf-8")
        except Exception:
            current_app.logger.exception("vault snapshot failed")
        existing = sorted(BACKUPS_DIR.glob("*.sav"), key=lambda p: p.stat().st_mtime)
        for old in existing[:-MAX_BACKUPS]:
            old.unlink(missing_ok=True)
            _vault_snapshot_path(old).unlink(missing_ok=True)
    except Exception:
        current_app.logger.exception("backup write failed")

def _adopt_loaded_save(raw, filename, vault_snapshot=None):
    """Shared loader for backup restore: validate, parse, install into session,
    optionally restore a paired vault snapshot, reconcile. Returns the JSON-able
    response dict or raises ValueError."""
    err = validate_save(raw)
    if err:
        raise ValueError(err)
    db = session.get("db") or load_databases()
    if not db:
        raise ValueError("data/ directory not found.")
    session["db"] = db
    data = bytearray(raw)
    result = parse_save(data, db)
    session["data"] = data
    session["sections"] = find_active_sections(data)
    clear_undo()
    session["pending_vault_items"] = {}
    session["action_log"] = []
    session["filename"] = filename
    # Restore the paired vault snapshot first, so the vault rewinds to match this
    # save before reconcile runs (recovers e.g. an un-downloaded withdraw).
    if vault_snapshot is not None and vault_snapshot.exists():
        try:
            cloud = json.loads(vault_snapshot.read_text(encoding="utf-8"))
            cb.save_cloud(_get_data_dir(), cloud,
                          result["trainer"]["tid"], result["trainer"]["name"])
        except Exception:
            current_app.logger.exception("vault snapshot restore failed")
    rolled = reconcile_vault_with_save(result)
    return {"ok": True, "save": result, "filename": filename,
            "vault_rolled_back": [m.get("nick") or m.get("name") for m in rolled]}
