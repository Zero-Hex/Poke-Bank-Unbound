"""
routes/team_routes.py — Saved teams (party presets; loading rearranges, never copies).
Extracted verbatim from app.py (phase 7b); only @app.route became @bp.route.
"""

from flask import Blueprint, jsonify, request
from core.state import session
from save.bag import _set_party_held_item, _write_mon_item, bag_add, bag_count, bag_remove
from save.binary import find_active_sections, find_all_section_offsets, recalculate_checksum
from save.moves import apply_moves
from save.parse import load_databases, parse_save
from services.settings import load_preferences
from services.teams import (_first_empty_pc_slot,
    _locate_pid,
    _member_pid_name,
    load_teams,
    save_teams)

bp = Blueprint("team_routes", __name__)


@bp.route("/api/team/list", methods=["GET"])
def api_team_list():
    return jsonify({"ok": True, "teams": load_teams()})


@bp.route("/api/team/save", methods=["POST"])
def api_team_save():
    name = ((request.get_json() or {}).get("name") or "").strip()
    if not name:
        return jsonify({"error": "Team name required"}), 400
    db = session.get("db") or load_databases()
    parsed = parse_save(bytearray(session["data"]), db)
    # Store name + held item alongside pid: name lets a later "not found" say
    # which Pokémon; item lets team-load restore the saved loadout (item-conserving).
    members = [{"pid": m["pid"], "name": m.get("nick") or m["name"],
                "item_id": m.get("item_id") or 0, "item": m.get("item") or ""}
               for m in parsed["party"] if m]
    if not members:
        return jsonify({"error": "Party is empty"}), 400
    teams = load_teams()
    teams[name] = members
    save_teams(teams)
    return jsonify({"ok": True, "teams": teams})


@bp.route("/api/team/delete", methods=["POST"])
def api_team_delete():
    name = ((request.get_json() or {}).get("name") or "").strip()
    teams = load_teams()
    teams.pop(name, None)
    save_teams(teams)
    return jsonify({"ok": True, "teams": teams})


@bp.route("/api/team/load", methods=["POST"])
def api_team_load():
    name = ((request.get_json() or {}).get("name") or "").strip()
    teams = load_teams()
    if name not in teams:
        return jsonify({"error": f"No saved team '{name}'"}), 404
    db = session.get("db") or load_databases()
    data = bytearray(session["data"])
    # Who is in the party right now — anyone in this set that ends up in a box
    # was benched by this load (used by the item-return pass below).
    original_party_pids = {m["pid"] for m in parse_save(bytearray(data), db)["party"] if m}
    missing = []
    found = 0
    for member in teams[name][:6]:
        pid, mname = _member_pid_name(member)
        # Re-locate each PID after every swap so chains/overlap resolve correctly.
        loc = _locate_pid(parse_save(bytearray(data), db), pid)
        if loc is None:
            missing.append(mname or f"#{pid}")
            continue
        target = found + 1            # pack found members contiguously from slot 1
        if not (loc["box"] == "party" and loc["slot"] == target):
            data = apply_moves(data, [{"from": loc, "to": {"box": "party", "slot": target}}])
        found += 1

    # The party should end up as EXACTLY the team — move any extra members
    # (beyond the loaded team's size) out to the first free PC slots.
    while True:
        parsed = parse_save(bytearray(data), db)
        if sum(1 for m in parsed["party"] if m) <= found:
            break
        dst = _first_empty_pc_slot(parsed)
        if dst is None:
            break  # PC is full — leave the extras in the party rather than lose them
        data = apply_moves(data, [{"from": {"box": "party", "slot": found + 1}, "to": dst}])

    # ── Restore each member's saved held item (item-conserving — Rule 1) ──────
    # Only teams saved WITH item data carry a snapshot; older teams (no "item_id"
    # key) keep their prior positional-only behaviour and are left untouched.
    desired = {}   # pid -> (item_id, item_name)
    for member in teams[name][:6]:
        if isinstance(member, dict) and "item_id" in member:
            desired[member.get("pid")] = (member.get("item_id") or 0, member.get("item") or "")

    item_warnings = []
    return_to_bag = load_preferences().get("return_items_to_bag", True)

    def _label(mon):
        return mon.get("nick") or mon.get("name") or f"#{mon['pid']}"

    if return_to_bag:
        # Pass 0 — every Pokémon benched by this load (in the party before, in a
        # box now) returns its held item to the bag FIRST. This is what frees the
        # shared item pool so the incoming loadout below can equip it; without it
        # the items ride along into the box and strand there. Runs even for teams
        # saved without item data — the toggle, not the snapshot, governs it.
        # bag_add is checked: a full pocket keeps the item on the mon (warned),
        # never destroys it (Rule 1).
        parsed = parse_save(bytearray(data), db)
        for b in parsed["boxes"]:
            for j, s in enumerate(b["slots"]):
                mon = s.get("mon")
                if not mon or mon.get("pid") not in original_party_pids:
                    continue
                cur_id = mon.get("item_id") or 0
                if cur_id == 0:
                    continue
                if bag_add(data, cur_id, 1):
                    _write_mon_item(data, b["box"], j + 1, 0)
                else:
                    item_warnings.append(
                        f"{_label(mon)}: bag full — kept {mon.get('item') or '#' + str(cur_id)}")

    if desired:
        parsed = parse_save(bytearray(data), db)
        changed = False

        if return_to_bag:
            # Pass 1 — strip every member whose held item differs from its target,
            # returning the displaced item to the bag. Doing all returns before any
            # equip lets intra-team swaps (A wants B's item and vice-versa) resolve.
            pending = []   # (slot, want_id, want_name, label)
            for i, mon in enumerate(parsed["party"]):
                if not mon or mon["pid"] not in desired:
                    continue
                want_id, want_name = desired[mon["pid"]]
                cur_id = mon.get("item_id") or 0
                if cur_id == want_id:
                    continue
                if cur_id != 0 and not bag_add(data, cur_id, 1):
                    # Bag full: keep the current item rather than destroy it, and
                    # don't equip the target on a still-occupied hand.
                    item_warnings.append(
                        f"{_label(mon)}: bag full — kept {mon.get('item') or '#' + str(cur_id)}")
                    continue
                _set_party_held_item(data, i + 1, 0)
                changed = True
                pending.append((i + 1, want_id, want_name, _label(mon)))
            # Pass 2 — equip each target from the bag (now including just-returned items).
            for slot, want_id, want_name, label in pending:
                if want_id == 0:
                    continue
                if bag_count(data, want_id) <= 0:
                    item_warnings.append(f"{label}: no {want_name or '#'+str(want_id)} in bag")
                    continue
                bag_remove(data, want_id, 1)
                _set_party_held_item(data, slot, want_id)
        else:
            # Toggle off: never pull a held item off a Pokémon. Only equip the
            # saved item onto members that are currently empty-handed.
            for i, mon in enumerate(parsed["party"]):
                if not mon or mon["pid"] not in desired:
                    continue
                want_id, want_name = desired[mon["pid"]]
                cur_id = mon.get("item_id") or 0
                if cur_id != 0 or want_id == 0 or cur_id == want_id:
                    continue
                if bag_count(data, want_id) <= 0:
                    item_warnings.append(f"{_label(mon)}: no {want_name or '#'+str(want_id)} in bag")
                    continue
                bag_remove(data, want_id, 1)
                _set_party_held_item(data, i + 1, want_id)
                changed = True

        if changed:
            for abs_off in find_all_section_offsets(data, 1):
                recalculate_checksum(data, abs_off)

    session["data"] = data
    session["sections"] = find_active_sections(data)
    result = parse_save(data, db)
    return jsonify({"ok": True, "save": result, "missing": missing,
                    "item_warnings": item_warnings})
