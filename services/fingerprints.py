"""
services/fingerprints.py — Save fingerprints → proactive vault-loss detection.
Extracted verbatim from app.py (phase 6); ``app.logger`` became
``current_app.logger`` (the same logger at runtime).

When the tool produces a save (download), we hash its bytes and record the
vault that was current at that moment. Re-opening a save whose hash MATCHES a
recording means it is byte-identical to that output — so the game has not
saved over it, and any vault mon that the recording held but is now absent
from BOTH the live vault and this save went missing through an un-downloaded
tool action (e.g. a withdraw that was never saved out). We surface those and
offer a one-click restore.

Detection is additive-only: it never removes a mon from the live vault (so a
newer, legitimately-deposited mon can't be clobbered by opening an older
output), and it only re-adds mons absent from the save too (so it can't
duplicate). It's a prompt, not an auto-restore, because "gone from the vault"
can't distinguish an accidental withdraw from a deliberate release.
"""

import json

from flask import current_app

import vault_boxes as cb
from core.jsonio import _atomic_write_json
from core.paths import FINGERPRINTS_FILE, MAX_FINGERPRINTS
from services.context import _get_data_dir, _get_trainer_key
from services.integrity import _sha256


def _load_fingerprints():
    try:
        if FINGERPRINTS_FILE.exists():
            return json.loads(FINGERPRINTS_FILE.read_text(encoding="utf-8"))
    except Exception:
        pass
    return []

def _record_save_fingerprint(data):
    """On download, map this save's hash → the trainer's current vault contents."""
    try:
        from datetime import datetime
        tid, name = _get_trainer_key()
        cloud = cb.load_cloud(_get_data_dir(), tid, name)
        mons = [{"box": b["box"], "slot": i + 1, "mon": s["mon"]}
                for b in cloud for i, s in enumerate(b["slots"]) if s.get("mon")]
        entry = {"hash": _sha256(data), "at": datetime.now().isoformat(timespec="seconds"),
                 "tid": tid, "trainer": name, "mons": mons}
        reg = [e for e in _load_fingerprints() if e.get("hash") != entry["hash"]]
        reg.append(entry)
        _atomic_write_json(FINGERPRINTS_FILE, reg[-MAX_FINGERPRINTS:])
    except Exception:
        current_app.logger.exception("fingerprint record failed")

def _save_pid_set(parsed):
    pids = {m["pid"] for m in parsed["party"] if m}
    for b in parsed["boxes"]:
        for s in b["slots"]:
            if s.get("mon"):
                pids.add(s["mon"]["pid"])
    return pids

def _detect_vault_loss(raw, parsed):
    """Return [{box, slot, mon}] the matching fingerprint held that are now absent
    from both the live vault and the loaded save. Empty if no exact-match recording."""
    entry = next((e for e in _load_fingerprints() if e.get("hash") == _sha256(raw)), None)
    if not entry:
        return []
    live = cb.load_cloud(_get_data_dir(), *_get_trainer_key())
    live_pids = {s["mon"]["pid"] for b in live for s in b["slots"]
                 if s.get("mon") and s["mon"].get("pid")}
    save_pids = _save_pid_set(parsed)
    return [m for m in entry.get("mons", [])
            if m["mon"].get("pid") is not None
            and m["mon"]["pid"] not in live_pids
            and m["mon"]["pid"] not in save_pids]

def _vault_loss_names(raw, parsed):
    return [m["mon"].get("nick") or m["mon"].get("name") or f"#{m['mon'].get('pid')}"
            for m in _detect_vault_loss(raw, parsed)]
