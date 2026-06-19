"""
routes/trade_routes.py — Trading between a primary and a secondary save.
Extracted verbatim from app.py (phase 7b); only @app.route became @bp.route.
"""

from pathlib import Path
import vault_boxes as cb
from flask import Blueprint, jsonify, request
from core.state import _secondary_save, session
from save.binary import (MON_SIZE,
    STREAM_BOXES,
    build_stream_buffer,
    find_active_sections,
    get_fallback_section_offsets,
    is_empty,
    read_fallback_slot,
    read_stream_slot,
    ru32,
    write_fallback_slot,
    write_stream_buffer,
    write_stream_slot)
from save.parse import parse_pc_mon, parse_save, read_trainer_info
from services.backups import _write_backup
from services.context import _get_data_dir, _get_trainer_key
from services.fingerprints import _save_pid_set
from services.integrity import _integrity_gate

bp = Blueprint("trade_routes", __name__)


def _trainer_universe_pids(data, db, tid, name):
    """Every PID present in a trainer's world: their save (party + boxes) plus their
    vault. Used to refuse a trade that would duplicate a Pokémon already in the
    destination (the precise dup signal — e.g. the same save loaded as both sides).
    NG+-safe: a genuinely different playthrough has different PIDs."""
    pids = _save_pid_set(parse_save(bytearray(data), db))
    try:
        for b in cb.load_cloud(_get_data_dir(), tid, name):
            for s in b["slots"]:
                mon = s.get("mon")
                if mon and mon.get("pid") is not None:
                    pids.add(mon["pid"])
    except Exception:
        pass
    return pids


@bp.route("/api/trade/vault")
def api_trade_vault():
    """Return vault boxes for both primary and secondary trainers."""
    data_dir = _get_data_dir()
    pri_cloud = cb.load_cloud(data_dir, *_get_trainer_key())
    sec_cloud = None
    if _secondary_save["data"] is not None:
        t = _secondary_save.get("trainer") or {}
        sec_tid  = t.get("tid", 0)
        sec_name = t.get("name", "default")
        sec_cloud = cb.load_cloud(data_dir, sec_tid, sec_name)
    return jsonify({"ok": True, "primary": pri_cloud, "secondary": sec_cloud})


@bp.route("/api/trade/load_secondary", methods=["POST"])
def api_trade_load_secondary():
    """Load a second save file for trading."""
    if 'save' not in request.files:
        return jsonify({"error": "No file uploaded"}), 400
    f   = request.files['save']
    raw = f.read()
    if len(raw) not in (131072, 131088):
        return jsonify({"error": f"Unexpected size {len(raw)}"}), 400

    db = session['db']
    if not db:
        return jsonify({"error": "data/ not found"}), 500

    data     = bytearray(raw)
    sections = find_active_sections(data)
    trainer  = read_trainer_info(data, sections)
    result   = parse_save(data, db)

    _secondary_save["data"]     = data
    _secondary_save["path"]     = f.filename
    _secondary_save["trainer"]  = trainer
    _secondary_save["sections"] = sections

    # Give the secondary save the same safety net as the primary: a pristine,
    # paired backup before any trade touches it.
    _write_backup(raw, trainer.get("name", ""), trainer.get("tid", 0))

    # Soft notice: same (TID, name) as the primary means they SHARE one vault file
    # (keyed by trainer identity). Not blocked — NG+ legitimately shares a TID — but
    # worth surfacing so vault trades aren't a surprise.
    shared_vault = False
    if session.get("data") is not None:
        try:
            pri_tid, pri_name = _get_trainer_key()
            shared_vault = (int(trainer.get("tid", 0)) == int(pri_tid)
                            and cb._safe(trainer.get("name", "")) == cb._safe(pri_name))
        except Exception:
            pass

    return jsonify({"ok": True, "save": result, "trainer": trainer,
                    "filename": f.filename, "shared_vault": shared_vault})


@bp.route("/api/trade/secondary_status")
def api_trade_secondary_status():
    loaded = _secondary_save["data"] is not None
    if not loaded:
        return jsonify({"loaded": False, "trainer": None, "save": None})
    db = session['db']
    parsed = parse_save(_secondary_save["data"], db)
    return jsonify({"loaded": True,
                    "trainer": _secondary_save.get("trainer"),
                    "filename": Path(_secondary_save.get("path") or "secondary.sav").name,
                    "save": parsed})


@bp.route("/api/trade/unload_secondary", methods=["POST"])
def api_trade_unload_secondary():
    _secondary_save["data"]     = None
    _secondary_save["path"]     = None
    _secondary_save["trainer"]  = None
    _secondary_save["sections"] = None
    return jsonify({"ok": True})


@bp.route("/api/trade/transfer", methods=["POST"])
def api_trade_transfer():
    """
    Transfer a mon between primary <-> secondary save.
    Body: {
      direction: "primary_to_secondary" | "secondary_to_primary",
      from_box, from_slot,   -- source location (1-indexed, box 0 = party)
      to_box,   to_slot      -- destination (must be empty)
    }
    The mon keeps its original OT / TID (authentic traded-mon behaviour).
    Both saves are backed up before any write.
    """
    if session.get("data") is None:
        return jsonify({"error": "No primary save loaded"}), 400
    if _secondary_save["data"] is None:
        return jsonify({"error": "No secondary save loaded"}), 400

    body      = request.get_json()
    direction = body["direction"]
    from_box  = body["from_box"]
    from_slot = body["from_slot"]
    to_box    = body["to_box"]
    to_slot   = body["to_slot"]

    db = session['db']

    # direction variants: 
    #   primary_to_secondary / primary_to_secondary_vault  
    #   secondary_to_primary / secondary_to_primary_vault
    to_vault = direction.endswith("_vault")
    base_dir = direction.replace("_vault", "")

    # Work on copies of BOTH saves so a mid-transfer error can't leave the live
    # in-memory save half-written (the commit at the end swaps the copies in).
    if base_dir == "primary_to_secondary":
        src_data  = bytearray(session["data"])
        dst_data  = bytearray(_secondary_save["data"])
    else:
        src_data  = bytearray(_secondary_save["data"])
        dst_data  = bytearray(session["data"])

    src_secs = find_active_sections(src_data)
    dst_secs = find_active_sections(dst_data)

    from_vault = body.get("from_vault", False)

    # ── Read mon from source ─────────────────────────────────────────────────
    vault_raw = None
    if from_vault:
        if direction == "primary_to_secondary":
            src_tid, src_name = _get_trainer_key()
        else:
            t = _secondary_save.get("trainer") or {}
            src_tid, src_name = t.get("tid", 0), t.get("name", "default")
        src_vault = cb.load_cloud(_get_data_dir(), src_tid, src_name)
        src_vbox  = next((b for b in src_vault if b["box"] == from_box), None)
        if src_vbox is None:
            return jsonify({"error": f"Vault box {from_box} not found"}), 400
        entry = src_vbox["slots"][from_slot - 1]
        mon_dict = entry.get("mon")
        if not mon_dict:
            return jsonify({"error": "Source vault slot is empty"}), 400
        raw_list = mon_dict.get("raw")
        if not raw_list:
            return jsonify({"error": "Vault entry has no raw data"}), 400
        raw = bytes(raw_list[:MON_SIZE])
        vault_raw = (src_vault, src_vbox, from_slot, src_tid, src_name)
    elif from_box <= STREAM_BOXES:
        src_stream = bytearray(build_stream_buffer(src_data, src_secs))
        raw = read_stream_slot(src_stream, from_box, from_slot)
    else:
        fb_secs = get_fallback_section_offsets(src_data)
        raw = read_fallback_slot(src_data, fb_secs, from_box, from_slot)

    if raw is None or is_empty(raw):
        return jsonify({"error": "Source slot is empty"}), 400

    # ── Resolve destination trainer key ─────────────────────────────────────
    if base_dir == "primary_to_secondary":
        dst_t    = _secondary_save.get("trainer") or {}
        dst_tid, dst_name = dst_t.get("tid", 0), dst_t.get("name", "default")
    else:
        dst_tid, dst_name = _get_trainer_key()

    # ── Duplicate-PID guard ──────────────────────────────────────────────────
    # Refuse to bring a Pokémon into a save (or its vault) that already holds it —
    # that would duplicate it (e.g. the same save loaded as both sides). NG+-safe.
    if ru32(raw, 0) in _trainer_universe_pids(dst_data, db, dst_tid, dst_name):
        return jsonify({"error": "That Pokémon already exists in the destination save — "
                        "trading it would create a duplicate. These two saves may be "
                        "copies of each other."}), 400

    # ── Write to destination ─────────────────────────────────────────────────
    if to_vault:
        dst_vault = cb.load_cloud(_get_data_dir(), dst_tid, dst_name)
        # Find first empty slot across vault boxes
        found = False
        for bx in dst_vault:
            for i, sl in enumerate(bx["slots"]):
                if not sl.get("mon"):
                    mon_dict = parse_pc_mon(raw, bx["box"], i+1, db) or {}
                    bx["slots"][i] = {"mon": {**mon_dict, "raw": list(raw)}}
                    found = True
                    break
            if found: break
        if not found:
            return jsonify({"error": "Destination vault is full"}), 400
        cb.save_cloud(_get_data_dir(), dst_vault, dst_tid, dst_name)
    else:
        # ── Auto-find first empty PC slot if to_slot==0 ──────────────────────
        if to_slot == 0:
            found = False
            for try_box in range(1, 19):
                if try_box <= STREAM_BOXES:
                    try_stream = bytearray(build_stream_buffer(dst_data, dst_secs))
                    for try_slot in range(1, 31):
                        ex = read_stream_slot(try_stream, try_box, try_slot)
                        if not ex or is_empty(ex):
                            to_box, to_slot = try_box, try_slot
                            found = True; break
                else:
                    fb_secs_dst = get_fallback_section_offsets(dst_data)
                    for try_slot in range(1, 31):
                        ex = read_fallback_slot(dst_data, fb_secs_dst, try_box, try_slot)
                        if not ex or is_empty(ex):
                            to_box, to_slot = try_box, try_slot
                            found = True; break
                if found: break
            if not found:
                return jsonify({"error": "No empty slots in destination save"}), 400

        if to_box <= STREAM_BOXES:
            dst_stream = bytearray(build_stream_buffer(dst_data, dst_secs))
            existing   = read_stream_slot(dst_stream, to_box, to_slot)
        else:
            fb_secs_dst = get_fallback_section_offsets(dst_data)
            existing    = read_fallback_slot(dst_data, fb_secs_dst, to_box, to_slot)

        if existing and not is_empty(existing):
            return jsonify({"error": "Destination slot is occupied"}), 400

        if to_box <= STREAM_BOXES:
            write_stream_slot(dst_stream, to_box, to_slot, raw)
            write_stream_buffer(dst_data, dst_secs, dst_stream)
        else:
            write_fallback_slot(dst_data, fb_secs_dst, to_box, to_slot, raw)

    # ── Clear source ─────────────────────────────────────────────────────────
    if vault_raw:
        src_vault_obj, _, vs, v_tid, v_name = vault_raw
        src_vbox2 = next((b for b in src_vault_obj if b["box"] == from_box), None)
        if src_vbox2:
            src_vbox2["slots"][vs - 1] = {"mon": None}
        cb.save_cloud(_get_data_dir(), src_vault_obj, v_tid, v_name)
    else:
        empty = bytearray(MON_SIZE)
        if from_box <= STREAM_BOXES:
            write_stream_slot(src_stream, from_box, from_slot, empty)
            write_stream_buffer(src_data, src_secs, src_stream)
        else:
            write_fallback_slot(src_data, fb_secs, from_box, from_slot, empty)

    # ── Commit ───────────────────────────────────────────────────────────────
    if base_dir == "primary_to_secondary":
        session["data"]              = src_data
        session["sections"]          = find_active_sections(src_data)
        _secondary_save["data"]      = dst_data
        _secondary_save["sections"]  = find_active_sections(dst_data)
    else:
        _secondary_save["data"]      = src_data
        _secondary_save["sections"]  = find_active_sections(src_data)
        session["data"]              = dst_data
        session["sections"]          = find_active_sections(dst_data)

    primary_result   = parse_save(bytearray(session["data"]), db)
    secondary_result = parse_save(_secondary_save["data"], db)

    return jsonify({"ok": True,
                    "primary":   primary_result,
                    "secondary": secondary_result})


@bp.route("/api/trade/save_secondary", methods=["POST"])
def api_trade_save_secondary():
    """Write secondary save to a new file (user chooses name via download)."""
    if _secondary_save["data"] is None:
        return jsonify({"error": "No secondary save loaded"}), 400
    from flask import Response
    data = bytes(_secondary_save["data"])
    fname = Path(_secondary_save.get("path") or "secondary.sav").name
    t = _secondary_save.get("trainer") or {}
    gate = _integrity_gate(data, filename=fname, trainer=(t.get("tid", 0), t.get("name", "")))
    if gate:
        return gate
    return Response(
        data,
        mimetype="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'}
    )


@bp.route("/api/trade/save_primary", methods=["POST"])
def api_trade_save_primary():
    """Download current primary save after trade operations."""
    if session.get("data") is None:
        return jsonify({"error": "No primary save loaded"}), 400
    from flask import Response
    data = bytes(session["data"])
    gate = _integrity_gate(data, filename="primary.sav")
    if gate:
        return gate
    return Response(
        data,
        mimetype="application/octet-stream",
        headers={"Content-Disposition": 'attachment; filename="primary.sav"'}
    )


@bp.route("/api/trade/swap", methods=["POST"])
def api_trade_swap():
    """
    Atomic 1-for-1 swap between primary and secondary save.
    Body: {pri_box, pri_slot, sec_box, sec_slot}
    """
    if session.get("data") is None:
        return jsonify({"error": "No primary save loaded"}), 400
    if _secondary_save["data"] is None:
        return jsonify({"error": "No secondary save loaded"}), 400

    body      = request.get_json()
    pri_box   = body["pri_box"]
    pri_slot  = body["pri_slot"]
    sec_box   = body["sec_box"]
    sec_slot  = body["sec_slot"]
    pri_vault = body.get("pri_vault", False)
    sec_vault = body.get("sec_vault", False)

    db = session['db']
    data_dir  = _get_data_dir()

    pri_data = bytearray(session["data"])
    sec_data = bytearray(_secondary_save["data"])
    pri_secs = find_active_sections(pri_data)
    sec_secs = find_active_sections(sec_data)

    pri_tid, pri_name = _get_trainer_key()
    sec_t    = _secondary_save.get("trainer") or {}
    sec_tid, sec_name = sec_t.get("tid", 0), sec_t.get("name", "default")

    # Read primary mon
    if pri_vault:
        pv_cloud = cb.load_cloud(data_dir, pri_tid, pri_name)
        pv_box   = next((b for b in pv_cloud if b["box"] == pri_box), None)
        if not pv_box:
            return jsonify({"error": f"Primary vault box {pri_box} not found"}), 400
        pv_entry = pv_box["slots"][pri_slot - 1].get("mon")
        if not pv_entry:
            return jsonify({"error": "Primary vault slot is empty"}), 400
        pri_raw = bytes(pv_entry["raw"][:MON_SIZE])
    elif pri_box <= STREAM_BOXES:
        pri_stream = bytearray(build_stream_buffer(pri_data, pri_secs))
        pri_raw = read_stream_slot(pri_stream, pri_box, pri_slot)
    else:
        pri_fb  = get_fallback_section_offsets(pri_data)
        pri_raw = read_fallback_slot(pri_data, pri_fb, pri_box, pri_slot)

    # Read secondary mon
    if sec_vault:
        sv_cloud = cb.load_cloud(data_dir, sec_tid, sec_name)
        sv_box   = next((b for b in sv_cloud if b["box"] == sec_box), None)
        if not sv_box:
            return jsonify({"error": f"Secondary vault box {sec_box} not found"}), 400
        sv_entry = sv_box["slots"][sec_slot - 1].get("mon")
        if not sv_entry:
            return jsonify({"error": "Secondary vault slot is empty"}), 400
        sec_raw = bytes(sv_entry["raw"][:MON_SIZE])
    elif sec_box <= STREAM_BOXES:
        sec_stream = bytearray(build_stream_buffer(sec_data, sec_secs))
        sec_raw = read_stream_slot(sec_stream, sec_box, sec_slot)
    else:
        sec_fb  = get_fallback_section_offsets(sec_data)
        sec_raw = read_fallback_slot(sec_data, sec_fb, sec_box, sec_slot)

    if pri_raw is None or is_empty(pri_raw):
        return jsonify({"error": "Primary source slot is empty"}), 400
    if sec_raw is None or is_empty(sec_raw):
        return jsonify({"error": "Secondary source slot is empty"}), 400

    # ── Duplicate-PID guard ──────────────────────────────────────────────────
    # Each mon goes into the OTHER save; refuse if it already exists there (e.g. the
    # same save loaded as both sides, where the swap would duplicate both mons).
    if ru32(pri_raw, 0) in _trainer_universe_pids(sec_data, db, sec_tid, sec_name):
        return jsonify({"error": "The primary Pokémon already exists in the secondary "
                        "save — the swap would duplicate it. These saves may be copies."}), 400
    if ru32(sec_raw, 0) in _trainer_universe_pids(pri_data, db, pri_tid, pri_name):
        return jsonify({"error": "The secondary Pokémon already exists in the primary "
                        "save — the swap would duplicate it. These saves may be copies."}), 400

    # Write pri_raw -> secondary destination
    if sec_vault:
        sv_box["slots"][sec_slot - 1] = {"mon": {**parse_pc_mon(pri_raw, sec_box, sec_slot, db), "raw": list(pri_raw)}}
        cb.save_cloud(data_dir, sv_cloud, sec_tid, sec_name)
    elif sec_box <= STREAM_BOXES:
        write_stream_slot(sec_stream, sec_box, sec_slot, pri_raw)
        write_stream_buffer(sec_data, sec_secs, sec_stream)
    else:
        write_fallback_slot(sec_data, sec_fb, sec_box, sec_slot, pri_raw)

    # Write sec_raw -> primary destination
    if pri_vault:
        pv_box["slots"][pri_slot - 1] = {"mon": {**parse_pc_mon(sec_raw, pri_box, pri_slot, db), "raw": list(sec_raw)}}
        cb.save_cloud(data_dir, pv_cloud, pri_tid, pri_name)
    elif pri_box <= STREAM_BOXES:
        write_stream_slot(pri_stream, pri_box, pri_slot, sec_raw)
        write_stream_buffer(pri_data, pri_secs, pri_stream)
    else:
        write_fallback_slot(pri_data, pri_fb, pri_box, pri_slot, sec_raw)

    session["data"]             = pri_data
    session["sections"]         = find_active_sections(pri_data)
    _secondary_save["data"]     = sec_data
    _secondary_save["sections"] = find_active_sections(sec_data)

    primary_result   = parse_save(pri_data, db)
    secondary_result = parse_save(sec_data, db)
    return jsonify({"ok": True, "primary": primary_result, "secondary": secondary_result})
