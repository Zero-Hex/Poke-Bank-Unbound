"""
routes/meta_routes.py — App metadata: recent saves, preferences, update check, backups + time-machine diff.
Extracted verbatim from app.py (phase 7b); only @app.route became @bp.route.
"""

import json
from pathlib import Path
import urllib.request
from flask import Blueprint, jsonify, request
from core.paths import BACKUPS_DIR
from core.state import session
from core.version import GITHUB_RELEASES_API, VERSION
from save.bag import read_bag_items
from save.parse import load_databases, parse_save, validate_save
from services.backups import _adopt_loaded_save, _vault_snapshot_path, _write_backup
from services.diff import _diff_side, _mon_universe
from services.fingerprints import _vault_loss_names
from services.settings import (load_preferences,
    load_recent_saves,
    record_recent_save,
    save_preferences,
    save_recent_saves)
from services.undo import clear_undo
from services.vault_sync import reconcile_vault_with_save

bp = Blueprint("meta_routes", __name__)


@bp.route("/api/backups")
def api_backups():
    items = []
    for p in sorted(BACKUPS_DIR.glob("*.sav"), key=lambda p: p.stat().st_mtime, reverse=True):
        st = p.stat()
        items.append({"file": p.name, "size": st.st_size, "mtime": st.st_mtime})
    return jsonify({"ok": True, "backups": items})


@bp.route("/api/backups/load", methods=["POST"])
def api_backups_load():
    name = (request.get_json() or {}).get("file", "")
    p = BACKUPS_DIR / name
    # Path-traversal guard: only plain filenames directly inside backups/.
    if not name or p.name != name or not p.is_file():
        return jsonify({"error": "Backup not found"}), 404
    try:
        resp = _adopt_loaded_save(p.read_bytes(), name, _vault_snapshot_path(p))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify(resp)


@bp.route("/api/backups/diff")
def api_backups_diff():
    """Compare two save states: ?a=<backup file>&b=<backup file|current>.
    a is the older/base state, b the newer/target."""
    db = session.get("db") or load_databases()
    try:
        A = _diff_side(request.args.get("a") or "", db)
        B = _diff_side(request.args.get("b") or "current", db)
    except ValueError as e:
        return jsonify({"error": str(e)}), 404

    ua, ub = _mon_universe(A["parsed"], A["cloud"]), _mon_universe(B["parsed"], B["cloud"])
    added   = [ub[p] for p in ub.keys() - ua.keys()]
    removed = [ua[p] for p in ua.keys() - ub.keys()]
    moved, item_changes, level_changes = [], [], []
    for p in ua.keys() & ub.keys():
        ma, mb = ua[p], ub[p]
        if ma["loc_key"] != mb["loc_key"]:
            moved.append({"name": mb["name"], "from": ma["loc"], "to": mb["loc"]})
        if ma["item_id"] != mb["item_id"]:
            item_changes.append({"name": mb["name"], "from": ma["item"] or "(nothing)",
                                 "to": mb["item"] or "(nothing)"})
        if (ma["level"] or 0) != (mb["level"] or 0):
            level_changes.append({"name": mb["name"], "from": ma["level"], "to": mb["level"]})

    def bag_map(data):
        return {it["id"]: it for it in read_bag_items(bytearray(data))}
    ba, bb = bag_map(A["data"]), bag_map(B["data"])
    bag = []
    for iid in sorted(ba.keys() | bb.keys()):
        qa = ba.get(iid, {}).get("qty", 0)
        qb = bb.get(iid, {}).get("qty", 0)
        if qa != qb:
            nm = (bb.get(iid) or ba.get(iid))["name"]
            bag.append({"name": nm, "from": qa, "to": qb})

    def names_of(parsed):
        return {b["box"]: b.get("name") for b in parsed.get("boxes") or []
                if isinstance(b.get("box"), int) and 1 <= b["box"] <= 24}
    na, nb = names_of(A["parsed"]), names_of(B["parsed"])
    box_renames = [{"box": k, "from": na.get(k), "to": nb.get(k)}
                   for k in sorted(na.keys() & nb.keys()) if na.get(k) != nb.get(k)]

    ta, tb = A["parsed"].get("trainer") or {}, B["parsed"].get("trainer") or {}
    trainer = [{"field": f, "from": ta.get(f), "to": tb.get(f)}
               for f in ("name", "tid", "money", "badges", "playtime")
               if ta.get(f) != tb.get(f)]

    def sort_named(lst):  # stable, readable ordering for the UI
        return sorted(lst, key=lambda x: (x.get("name") or ""))

    return jsonify({"ok": True,
                    "a": {"label": A["label"], "trainer": ta, "mons": len(ua)},
                    "b": {"label": B["label"], "trainer": tb, "mons": len(ub)},
                    "diff": {"added": sort_named(added)[:500],
                             "removed": sort_named(removed)[:500],
                             "moved": sort_named(moved)[:500],
                             "item_changes": sort_named(item_changes)[:500],
                             "level_changes": sort_named(level_changes)[:500],
                             "bag": bag[:500],
                             "box_renames": box_renames,
                             "trainer": trainer}})


@bp.route("/api/recent_saves", methods=["GET"])
def api_recent_saves():
    entries = load_recent_saves()
    # Filter to only entries where the file still exists
    valid = [e for e in entries if Path(e.get("path","")).exists()]
    if len(valid) != len(entries):
        save_recent_saves(valid)
    return jsonify({"ok": True, "saves": valid})


@bp.route("/api/check_update", methods=["GET"])
def api_check_update():
    def parse_ver(v):
        try:
            return tuple(int(x) for x in v.lstrip("v").split("."))
        except Exception:
            return (0, 0, 0)
    try:
        req = urllib.request.Request(
            GITHUB_RELEASES_API,
            headers={"User-Agent": "UnboundBank", "Accept": "application/vnd.github+json"}
        )
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read())
        if data.get("prerelease"):
            return jsonify({"current": VERSION, "up_to_date": True, "latest": VERSION})
        latest_tag  = data.get("tag_name", "").lstrip("v")
        release_url = data.get("html_url", "")
        up_to_date  = parse_ver(VERSION) >= parse_ver(latest_tag)
        return jsonify({
            "current":     VERSION,
            "latest":      latest_tag,
            "up_to_date":  up_to_date,
            "release_url": release_url,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 503


@bp.route("/api/preferences", methods=["GET"])
def api_get_preferences():
    return jsonify(load_preferences())


@bp.route("/api/preferences", methods=["POST"])
def api_set_preferences():
    prefs = load_preferences()
    updates = request.get_json() or {}
    prefs.update({k: v for k, v in updates.items() if k in prefs})
    save_preferences(prefs)
    return jsonify(prefs)


_SAVE_EXTS = {".sav", ".sa1", ".sa2", ".sa3", ".sa4", ".srm", ".saveram"}


@bp.route("/api/load_recent", methods=["POST"])
def api_load_recent():
    body = request.get_json()
    filepath = body.get("path", "").strip()
    p = Path(filepath)
    # Defense in depth (the CSRF guard already blocks cross-site callers): only
    # read regular files that look like emulator saves, so this can't be turned
    # into a reader for arbitrary local files.
    if p.suffix.lower() not in _SAVE_EXTS:
        return jsonify({"error": "Not a save file"}), 400
    if not p.is_file():
        return jsonify({"error": f"File not found: {filepath}"}), 404
    raw = p.read_bytes()
    err = validate_save(raw)
    if err:
        return jsonify({"error": err}), 400
    db = session.get('db') or load_databases()
    session["db"] = db
    session["data"] = list(raw)
    clear_undo()   # fresh save: discard any undo history from a previous file
    session["pending_vault_items"] = {}   # abandon any staged (un-downloaded) vault item edits
    session["action_log"] = []            # the edit history starts fresh with this save
    parsed = parse_save(bytearray(raw), db)
    session["sections"] = None
    session["filename"] = p.name
    trainer = parsed.get("trainer", {})
    record_recent_save(str(p.resolve()), p.name, trainer.get("name",""), trainer.get("tid", 0))
    _write_backup(raw, trainer.get("name", ""), trainer.get("tid", 0))
    rolled_back = reconcile_vault_with_save(parsed)
    return jsonify({"ok": True, "save": parsed, "filename": p.name,
                    "vault_rolled_back": [m.get("nick") or m.get("name") for m in rolled_back],
                    "vault_lost": _vault_loss_names(raw, parsed)})
