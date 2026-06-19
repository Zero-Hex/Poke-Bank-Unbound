"""
routes/save_routes.py — The loaded save: load/undo/download, moving and releasing mons, PC sort + box rename.
Extracted verbatim from app.py (phase 7b); only @app.route became @bp.route.
"""

import json
import vault_boxes as cb
from flask import Blueprint, jsonify, request
from core.state import session
from save.binary import (FALLBACK_BOX_LAYOUTS,
    MON_SIZE,
    PRESET_SECTOR_ID,
    STREAM_BOXES,
    build_stream_buffer,
    find_active_sections,
    find_all_section_offsets,
    get_fallback_section_offsets,
    recalculate_checksum,
    write_fallback_slot,
    write_stream_buffer,
    write_stream_slot)
from save.moves import apply_moves, run_sort, run_sort_single_box
from save.parse import (has_porta_pc,
    load_databases,
    parse_save,
    read_trainer_info,
    validate_save,
    write_box_name)
from services.backups import _write_backup
from services.context import _get_data_dir, _get_trainer_key
from services.fingerprints import _record_save_fingerprint, _vault_loss_names
from services.integrity import _integrity_gate
from services.settings import load_preferences
from services.undo import clear_undo
from services.vault_sync import _flush_pending_vault_items, reconcile_vault_with_save

bp = Blueprint("save_routes", __name__)


@bp.route("/api/undo", methods=["POST"])
def api_undo():
    """Restore the previous save state (multi-level: each call goes back one step)."""
    stack = session.get("undo_stack") or []
    if not stack:
        return jsonify({"error": "Nothing to undo"}), 400
    if session.get("data") is None:
        return jsonify({"error": "No save loaded"}), 400

    try:
        prev = stack.pop()
        session["data"] = prev["data"]
        session["sections"] = find_active_sections(session["data"])

        # Restore the vault snapshot taken alongside this state
        if prev.get("vault"):
            try:
                cb.save_cloud(_get_data_dir(), json.loads(prev["vault"]), *_get_trainer_key())
            except Exception:
                pass  # Best-effort; save-data restore still completes

        # Restore the staged (uncommitted) vault item edits for this state.
        session["pending_vault_items"] = dict(prev.get("pending_vault_items") or {})

        db = session.get("db", {})
        result = parse_save(bytearray(session["data"]), db)
        return jsonify({"ok": True, "save": result, "undo_depth": len(stack)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@bp.route("/api/load", methods=["POST"])
def api_load():
    if 'save' not in request.files:
        return jsonify({"error": "No file uploaded"}), 400
    f = request.files['save']
    raw = f.read()
    err = validate_save(raw)
    if err:
        return jsonify({"error": err}), 400

    db = session.get('db') or load_databases()
    if not db:
        return jsonify({"error": "data/ directory not found. Place PUSE's backend/data/ folder next to app.py"}), 500
    session["db"] = db

    data = bytearray(raw)
    try:
        result = parse_save(data, db)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

    session["data"] = data
    session["sections"] = find_active_sections(data)
    session["filename"] = f.filename
    clear_undo()   # fresh save: discard any undo history from a previous file
    session["pending_vault_items"] = {}   # abandon any staged (un-downloaded) vault item edits
    session["action_log"] = []            # the edit history starts fresh with this save

    # Durability: stash a pristine backup of the original before any edit.
    _write_backup(raw, result["trainer"]["name"], result["trainer"]["tid"])

    # Roll back any vault deposit still present in this save (prevents duplication
    # when a deposit was made but the modified save was never downloaded).
    rolled_back = reconcile_vault_with_save(result)

    return jsonify({"ok": True, "save": result, "filename": f.filename,
                    "vault_rolled_back": [m.get("nick") or m.get("name") for m in rolled_back],
                    "vault_lost": _vault_loss_names(raw, result)})


@bp.route("/api/move", methods=["POST"])
def api_move():
    body = request.get_json()
    moves = body.get("moves", [])
    if not moves:
        return jsonify({"error": "No moves provided"}), 400

    data = bytearray(session["data"])
    try:
        data = apply_moves(data, moves)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    session["data"] = data
    db = session["db"]
    result = parse_save(data, db)
    return jsonify({"ok": True, "save": result})


@bp.route("/api/has_porta_pc")
def api_has_porta_pc():
    data=session.get("data")
    if data is None:return jsonify({"ok":False,"has_porta_pc":False})
    return jsonify({"ok":True,"has_porta_pc":has_porta_pc(bytearray(data))})


@bp.route("/api/move_to_box", methods=["POST"])
def api_move_to_box():
    """Move multiple selected mons into the first available empty slots of a target box."""
    body = request.get_json()
    items = body.get("items", [])   # [{box, slot}, ...]
    target_box = body.get("target_box")
    if not items or target_box is None:
        return jsonify({"error": "Missing items or target_box"}), 400

    data = bytearray(session["data"])
    db   = session["db"]

    # Parse current save to find empty slots in target box
    current = parse_save(data, db)
    target_box_data = next((b for b in current["boxes"] if b["box"] == target_box), None)
    if target_box_data is None:
        return jsonify({"error": f"Box {target_box} not found"}), 400

    # Collect empty slots in order (split slots are ordinary writable slots)
    empty_slots = [
        i + 1
        for i, sl in enumerate(target_box_data["slots"])
        if not sl.get("mon")
    ]

    if not empty_slots:
        return jsonify({"error": f"Box {target_box} is full"}), 400

    # Build move list: each selected mon → next empty slot in target box
    moves = []
    for item, dest_slot in zip(items, empty_slots):
        # Skip if source is already in target box (would be a no-op)
        if item["box"] == target_box and item["slot"] == dest_slot:
            continue
        moves.append({
            "from": {"box": item["box"], "slot": item["slot"]},
            "to":   {"box": target_box,  "slot": dest_slot}
        })

    if not moves:
        return jsonify({"error": "Nothing to move"}), 400

    try:
        data = apply_moves(data, moves)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400

    session["data"] = data
    result = parse_save(data, db)
    return jsonify({"ok": True, "save": result, "moved": len(moves)})


@bp.route("/api/release", methods=["POST"])
def api_release():
    body=request.get_json();items=body.get("items",[])
    if not items:return jsonify({"error":"Nothing to release"}),400
    data=bytearray(session["data"]);db=session["db"]
    tid,tname=_get_trainer_key();data_dir=_get_data_dir()
    pc_items=[i for i in items if not i.get("vault")]
    vault_items=[i for i in items if i.get("vault")]
    if pc_items:
        try:
            empty=bytes(MON_SIZE);sections=find_active_sections(data)
            stream=bytearray(build_stream_buffer(data,sections))
            fb_secs=get_fallback_section_offsets(data)
            preset_touched=False
            for item in pc_items:
                b=item["box"];s=item["slot"]
                if str(b)=="party":continue
                b=int(b)
                if 1<=b<=STREAM_BOXES:write_stream_slot(stream,b,s,empty)
                elif b==26:  # preset box (section 0)
                    off=sections[0]['offset']+0xB0+(s-1)*MON_SIZE
                    data[off:off+MON_SIZE]=empty;preset_touched=True
                elif b in FALLBACK_BOX_LAYOUTS:write_fallback_slot(data,fb_secs,b,s,empty)
            write_stream_buffer(data,sections,stream)
            for abs_off in find_all_section_offsets(data,5):recalculate_checksum(data,abs_off)
            if preset_touched:
                for abs_off in find_all_section_offsets(data,PRESET_SECTOR_ID):recalculate_checksum(data,abs_off)
        except Exception as e:return jsonify({"error":str(e)}),400
    if vault_items:
        cloud=cb.load_cloud(data_dir,tid,tname)
        for item in vault_items:
            bx=next((b for b in cloud if b["box"]==item["box"]),None)
            if bx:bx["slots"][item["slot"]-1]={"mon":None}
        cb.save_cloud(data_dir,cloud,tid,tname)
    session["data"]=data;result=parse_save(data,db)
    return jsonify({"ok":True,"save":result})


@bp.route("/api/download")
def api_download():
    from flask import Response
    data = bytes(session["data"])
    # Refuse to hand back a structurally-broken save (unless explicitly forced).
    gate = _integrity_gate(data)
    if gate:
        return gate
    # Commit any staged vault held-item edits now, so the vault file and the bag
    # in this .sav persist together (transactional — Rule 1).
    _flush_pending_vault_items()
    data = bytes(session["data"])
    # Fingerprint this output → its vault, so re-opening it can detect vault loss.
    _record_save_fingerprint(data)
    return Response(
        data,
        mimetype="application/octet-stream",
        headers={"Content-Disposition": "attachment; filename=save_modified.sav"}
    )


@bp.route("/api/status")
def api_status():
    return jsonify({"loaded": session.get("data") is not None})


@bp.route("/api/sort", methods=["POST"])
def api_sort():
    body         = request.get_json()
    sort_mode    = body.get("sort_mode", "evo_family")   # evo_family|level_asc|level_desc|species
    scope        = body.get("scope", "all")              # all|current
    current_box  = body.get("current_box", 1)
    reserve      = int(body.get("reserve_boxes", 0))

    include_named = load_preferences().get("sort_named_boxes", False)
    data = bytearray(session["data"])
    try:
        if scope == "current":
            # Sort only the current box (simple in-place sort, ignore named/split rules)
            data = run_sort_single_box(data, current_box, sort_mode)
        else:
            data = run_sort(data, sort_mode, reserve, include_named)
    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({"error": str(e)}), 500

    session["data"] = data
    db = session["db"]
    result = parse_save(data, db)
    return jsonify({"ok": True, "save": result})


@bp.route("/api/box/rename", methods=["POST"])
def api_box_rename():
    """Rename a PC box (1-24) in the save. Names are capped at 8 characters by the
    save format; unsupported glyphs are dropped."""
    body = request.get_json() or {}
    try:
        box = int(body.get("box"))
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid box"}), 400
    name = (body.get("name") or "").strip()
    if not (1 <= box <= 24):
        return jsonify({"error": "Only PC boxes 1-24 can be renamed here"}), 400
    data = bytearray(session["data"])
    if not write_box_name(data, box, name):
        return jsonify({"error": "Could not rename that box"}), 400
    session["data"] = data
    session["sections"] = find_active_sections(data)
    return jsonify({"ok": True, "save": parse_save(data, session["db"])})


@bp.route("/api/current_save")
def api_current_save():
    """Return the current parsed save state (for Trade view to display primary boxes)."""
    db = session['db']
    data = bytearray(session["data"])
    result = parse_save(data, db)
    sections = find_active_sections(data)
    trainer = read_trainer_info(data, sections)
    return jsonify({"ok": True, "save": result, "trainer": trainer})
