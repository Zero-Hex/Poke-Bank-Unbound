"""
routes/items_routes.py — Bag items and held-item moves on save mons.
Extracted verbatim from app.py (phase 7b); only @app.route became @bp.route.
"""

from flask import Blueprint, jsonify, request
from core.state import session
from save.bag import _write_mon_item, bag_add, bag_count, bag_remove, read_bag_items
from save.binary import find_active_sections
from save.parse import load_databases, parse_save
from services.teams import _locate_pid

bp = Blueprint("items_routes", __name__)


@bp.route("/api/items", methods=["GET"])
def api_items():
    return jsonify({"ok": True, "items": read_bag_items(bytearray(session["data"]))})


@bp.route("/api/mon/item", methods=["POST"])
def api_mon_item():
    """Equip or remove a Pokémon's held item, conserving items (Rule 1): equipping
    pulls one from the bag (and returns any item it replaces); removing returns the
    held item to the bag. Nothing is ever created or destroyed — this is moving an
    item between the bag and a Pokémon's hand, not generating one.
    Body: {pid, action: 'equip'|'remove', item_id?}."""
    if session.get("data") is None:
        return jsonify({"error": "No save loaded"}), 400
    body = request.get_json() or {}
    pid = body.get("pid")
    action = body.get("action")
    item_id = int(body.get("item_id") or 0)
    if pid is None or action not in ("equip", "remove"):
        return jsonify({"error": "pid and a valid action are required"}), 400

    db = session.get("db") or load_databases()
    data = bytearray(session["data"])
    parsed = parse_save(bytearray(data), db)
    loc = _locate_pid(parsed, pid)
    if loc is None:
        return jsonify({"error": "Pokémon not found in this save"}), 404
    box, slot = loc["box"], loc["slot"]

    # Current held item (search the parsed save for this PID).
    cur_id = 0
    for m in parsed["party"]:
        if m and m["pid"] == pid:
            cur_id = m.get("item_id") or 0
    for b in parsed["boxes"]:
        for s in b["slots"]:
            mon = s.get("mon")
            if mon and mon["pid"] == pid:
                cur_id = mon.get("item_id") or 0

    if action == "remove":
        if cur_id == 0:
            return jsonify({"error": "That Pokémon isn't holding anything"}), 400
        if not _write_mon_item(data, box, slot, 0):
            return jsonify({"error": "Could not update that Pokémon"}), 500
        bag_add(data, cur_id, 1)
    else:  # equip
        if item_id <= 0:
            return jsonify({"error": "No item specified"}), 400
        if item_id == cur_id:
            return jsonify({"error": "Already holding that item"}), 400
        # Verify availability BEFORE mutating anything (no partial state).
        if bag_count(data, item_id) <= 0:
            return jsonify({"error": "That item isn't in your bag"}), 400
        if not _write_mon_item(data, box, slot, item_id):
            return jsonify({"error": "Could not update that Pokémon"}), 500
        bag_remove(data, item_id, 1)
        if cur_id != 0:           # conserve the item we just displaced
            bag_add(data, cur_id, 1)

    session["data"] = data
    session["sections"] = find_active_sections(data)
    result = parse_save(data, db)
    return jsonify({"ok": True, "save": result, "items": read_bag_items(data)})
