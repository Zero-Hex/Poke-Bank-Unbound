"""
routes/dex_routes.py — Dex flags, species lists, search, evo table, and the Excel exports.
Extracted verbatim from app.py (phase 7b); only @app.route became @bp.route.
"""

import vault_boxes as cb
from flask import Blueprint, jsonify, request
from core.state import session
from save.binary import find_active_sections
from save.parse import load_databases, parse_save
from services.context import _get_data_dir, _get_trainer_key
from services.exports import load_evo_table, run_evo_export, run_excel_export

bp = Blueprint("dex_routes", __name__)


@bp.route("/api/evo_table")
def api_evo_table():
    try:
        table = load_evo_table()
        # Return as {species_id: [{target_name, description}, ...]}
        result = {}
        for sid, evos in table.items():
            result[str(sid)] = [{"target": e["target"], "target_id": e["target_id"], "desc": e["desc"]} for e in evos]
        return jsonify({"ok": True, "evo_table": result})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@bp.route("/api/export_excel")
def api_export_excel():
    try:
        xlsx_bytes = run_excel_export(bytearray(session["data"]))
    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({"error": str(e)}), 500
    from flask import Response
    return Response(
        xlsx_bytes,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=pokemon_save.xlsx"}
    )


@bp.route("/api/export_evolutions")
def api_export_evolutions():
    try:
        xlsx_bytes = run_evo_export(bytearray(session["data"]))
    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({"error": str(e)}), 500
    from flask import Response
    return Response(
        xlsx_bytes,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=pending_evolutions.xlsx"}
    )


@bp.route("/api/dex_flags")
def api_dex_flags():
    """Return seen and caught dex flags decoded from the active save.
    Flags live directly in active section 1 at fixed offsets — no
    SaveBlock1 reconstruction needed.
    """

    data = session["data"]
    sections  = find_active_sections(data)
    sec1      = sections[1]['offset']

    DEX_SEEN_OFF   = 0x310
    DEX_CAUGHT_OFF = 0x38D
    DEX_FLAG_SIZE  = 0x7D   # 125 bytes = 1000 bits

    seen_bytes   = data[sec1 + DEX_SEEN_OFF   : sec1 + DEX_SEEN_OFF   + DEX_FLAG_SIZE]
    caught_bytes = data[sec1 + DEX_CAUGHT_OFF : sec1 + DEX_CAUGHT_OFF + DEX_FLAG_SIZE]

    def decode(b):
        result = []
        for bi, byte in enumerate(b):
            if byte == 0: continue
            for bit in range(8):
                if byte & (1 << bit):
                    result.append(bi * 8 + bit + 1)
        return result

    return jsonify({
        "ok":     True,
        "seen":   decode(seen_bytes),
        "caught": decode(caught_bytes),
    })


@bp.route("/api/species_list")
def api_species_list():
    """Return all species as {id: name} for the dex view."""
    db = session['db']
    species = db.get("species", {})
    return jsonify({str(k): v for k, v in species.items()})


@bp.route("/api/owned_species")
def api_owned_species():
    """species_id -> how many of that species the player physically owns, across the
    save (party + every box) and the vault. Powers the Living Dex tracker (do I have
    one of this Pokémon stored?), which is distinct from the game's caught flags."""
    from collections import Counter
    db = session.get("db") or load_databases()
    parsed = parse_save(bytearray(session["data"]), db)
    owned = Counter()
    for m in parsed["party"]:
        if m and m.get("species"):
            owned[m["species"]] += 1
    for b in parsed["boxes"]:
        for s in b["slots"]:
            mon = s.get("mon")
            if mon and mon.get("species"):
                owned[mon["species"]] += 1
    try:
        for b in cb.load_cloud(_get_data_dir(), *_get_trainer_key()):
            for s in b["slots"]:
                mon = s.get("mon")
                if mon and mon.get("species"):
                    owned[mon["species"]] += 1
    except Exception:
        pass
    return jsonify({"ok": True, "owned": dict(owned)})


@bp.route("/api/search")
def api_search():
    """Unified search across the loaded save (party + every box) and the vault.
    Matches species name or nickname (case-insensitive substring). Returns each
    match with its location so the UI can jump straight to it."""
    q = (request.args.get("q") or "").strip().lower()
    if not q:
        return jsonify({"ok": True, "results": []})
    db = session.get("db") or load_databases()
    parsed = parse_save(bytearray(session["data"]), db)

    def matches(mon):
        return mon and (q in (mon.get("name") or "").lower()
                        or q in (mon.get("nick") or "").lower())

    def entry(area, box, box_name, slot, mon):
        return {"area": area, "box": box, "boxName": box_name, "slot": slot,
                "mon": {k: mon.get(k) for k in
                        ("pid", "species", "name", "nick", "level", "shiny", "item")}}

    results = []
    for i, m in enumerate(parsed["party"]):
        if matches(m):
            results.append(entry("party", None, "Party", i + 1, m))
    for b in parsed["boxes"]:
        area = "preset" if b["box"] == 26 else "box"
        for j, s in enumerate(b["slots"]):
            if matches(s.get("mon")):
                results.append(entry(area, b["box"], b["name"], j + 1, s["mon"]))
    try:
        for b in cb.load_cloud(_get_data_dir(), *_get_trainer_key()):
            name = b.get("name") or f"Vault {b['box']}"
            for j, s in enumerate(b["slots"]):
                if matches(s.get("mon")):
                    results.append(entry("vault", b["box"], name, j + 1, s["mon"]))
    except Exception:
        pass
    return jsonify({"ok": True, "results": results[:200]})
