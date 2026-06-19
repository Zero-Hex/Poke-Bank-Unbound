"""
services/diff.py — Save time machine: load and snapshot the two sides of a diff.
Extracted verbatim from app.py (phase 6). The /api/backups/diff route that
compares the two universes stays with the Flask app.

Backups already capture (save + paired vault) snapshots; the time machine
compares two of them (or a backup vs the current working state) and reports
what changed in plain terms. Read-only; restore is the existing
/api/backups/load.
"""

import json

import vault_boxes as cb
from core.paths import BACKUPS_DIR
from core.state import session
from save.parse import parse_save
from services.backups import _vault_snapshot_path
from services.context import _get_data_dir, _get_trainer_key
from services.vault_sync import _overlay_vault_items


def _diff_side(spec, db):
    """Load one diff side. spec is 'current' or a backup filename. Returns
    {label, parsed, cloud, data} or raises ValueError."""
    if spec == "current":
        if session.get("data") is None:
            raise ValueError("No save loaded")
        data = bytearray(session["data"])
        parsed = parse_save(bytearray(data), db)
        try:
            cloud = _overlay_vault_items(cb.load_cloud(_get_data_dir(), *_get_trainer_key()))
        except Exception:
            cloud = []
        return {"label": "Current (working)", "parsed": parsed, "cloud": cloud, "data": data}
    p = BACKUPS_DIR / spec
    if not spec or p.name != spec or not p.is_file():
        raise ValueError("Backup not found")
    data = bytearray(p.read_bytes())
    parsed = parse_save(bytearray(data), db)
    cloud = []
    snap = _vault_snapshot_path(p)
    if snap.exists():
        try:
            cloud = json.loads(snap.read_text(encoding="utf-8"))
        except Exception:
            cloud = []
    return {"label": spec, "parsed": parsed, "cloud": cloud, "data": data}

def _mon_universe(parsed, cloud):
    """pid -> snapshot of every mon in a (save + vault) state, with a location."""
    out = {}
    def put(mon, loc, key):
        if mon and mon.get("pid") is not None:
            out[mon["pid"]] = {
                "pid": mon["pid"], "species": mon.get("species"),
                "name": mon.get("nick") or mon.get("name"),
                "level": mon.get("level"), "shiny": bool(mon.get("shiny")),
                "item": mon.get("item") or "", "item_id": mon.get("item_id") or 0,
                # loc is for display; loc_key is the STABLE comparison key (box
                # number + slot), so renaming a box doesn't read as 30 "moves".
                "loc": loc, "loc_key": key,
            }
    for i, m in enumerate(parsed.get("party") or []):
        put(m, f"Party · {i + 1}", f"party:{i + 1}")
    for b in parsed.get("boxes") or []:
        nm = "Preset" if b.get("box") == 26 else (b.get("name") or f"Box {b.get('box')}")
        for j, s in enumerate(b.get("slots") or []):
            put(s.get("mon"), f"{nm} · {j + 1}", f"box:{b.get('box')}:{j + 1}")
    for vb in cloud or []:
        nm = vb.get("name") or f"Vault {vb.get('box')}"
        for j, s in enumerate(vb.get("slots") or []):
            put(s.get("mon"), f"🏠 {nm} · {j + 1}", f"vault:{vb.get('box')}:{j + 1}")
    return out
