"""
routes/vault_routes.py — The vault: deposit/withdraw/move/sort/rename + held-item edits + loss recovery.
Extracted verbatim from app.py (phase 7b); only @app.route became @bp.route.
"""

import vault_boxes as cb
from flask import Blueprint, jsonify, request
from core.state import session
from save.bag import OFF_PC_ITEM, bag_add, bag_count, bag_remove, read_bag_items
from save.binary import (MON_SIZE,
    PRESET_SECTOR_ID,
    STREAM_BOXES,
    build_stream_buffer,
    find_active_sections,
    find_all_section_offsets,
    get_fallback_section_offsets,
    is_empty,
    read_fallback_slot,
    read_stream_slot,
    recalculate_checksum,
    write_fallback_slot,
    write_stream_buffer,
    write_stream_slot)
from save.parse import (load_databases,
    parse_party_mon,
    parse_pc_mon,
    parse_save,
    read_trainer_info)
from services.context import _get_data_dir, _get_trainer_key
from services.fingerprints import _detect_vault_loss
from services.settings import load_preferences
from services.vault_sync import _overlay_vault_items, _pending_vault_items

bp = Blueprint("vault_routes", __name__)


@bp.route("/api/vault/boxes")
def api_vault_boxes():
    """Return all cloud boxes."""
    cloud = _overlay_vault_items(cb.load_cloud(_get_data_dir(), *_get_trainer_key()))
    return jsonify({"ok": True, "cloud": cloud})


@bp.route("/api/vault/item", methods=["POST"])
def api_vault_item():
    """Equip/remove a held item on a VAULT Pokémon, conserving items (Rule 1) and
    staging the vault side so it commits with the bag at download. Body:
    {pid, action: 'equip'|'remove', item_id?}."""
    if session.get("data") is None:
        return jsonify({"error": "No save loaded"}), 400
    body = request.get_json() or {}
    pid = body.get("pid")
    action = body.get("action")
    item_id = int(body.get("item_id") or 0)
    if pid is None or action not in ("equip", "remove"):
        return jsonify({"error": "pid and a valid action are required"}), 400

    db = session.get("db") or load_databases()
    cloud = _overlay_vault_items(cb.load_cloud(_get_data_dir(), *_get_trainer_key()))
    target = None
    for box in cloud:
        for s in box["slots"]:
            mon = s.get("mon")
            if mon and mon.get("pid") == pid:
                target = mon
    if target is None:
        return jsonify({"error": "Pokémon not found in the vault"}), 404

    cur_id = target.get("item_id") or 0   # already reflects any staged edit
    data = bytearray(session["data"])

    if action == "remove":
        if cur_id == 0:
            return jsonify({"error": "That Pokémon isn't holding anything"}), 400
        bag_add(data, cur_id, 1)
        new_id = 0
    else:  # equip
        if item_id <= 0:
            return jsonify({"error": "No item specified"}), 400
        if item_id == cur_id:
            return jsonify({"error": "Already holding that item"}), 400
        if bag_count(data, item_id) <= 0:
            return jsonify({"error": "That item isn't in your bag"}), 400
        bag_remove(data, item_id, 1)
        if cur_id != 0:               # conserve the displaced item
            bag_add(data, cur_id, 1)
        new_id = item_id

    _pending_vault_items()[pid] = {"item_id": new_id,
                                   "item": db["items"].get(new_id, "") if new_id else ""}
    session["data"] = data
    session["sections"] = find_active_sections(data)
    result = parse_save(data, db)
    cloud2 = _overlay_vault_items(cb.load_cloud(_get_data_dir(), *_get_trainer_key()))
    return jsonify({"ok": True, "save": result, "cloud": cloud2,
                    "items": read_bag_items(data)})


@bp.route("/api/vault/deposit", methods=["POST"])
def api_vault_deposit():
    """
    Move a mon FROM the primary save INTO a cloud box slot.
    Body: {from_box, from_slot, to_vault_box, to_vault_slot}
    from_box 0 = party
    """
    body = request.get_json()
    from_box   = body["from_box"]
    from_slot  = body["from_slot"]
    to_cb      = body["to_vault_box"]
    to_cs      = body["to_vault_slot"]

    data     = bytearray(session["data"])
    sections = find_active_sections(data)
    db = session['db']

    # Read the mon raw bytes from the save
    if from_box == 0:
        # Party slot
        sec1_off = sections[1]["offset"]
        raw = bytearray(data[sec1_off + 0x38 + (from_slot-1)*100 :
                             sec1_off + 0x38 + (from_slot-1)*100 + 100])
        mon = parse_party_mon(raw, from_slot, db)
    elif from_box <= STREAM_BOXES:
        stream = bytearray(build_stream_buffer(data, sections))
        raw = read_stream_slot(stream, from_box, from_slot)
        mon = parse_pc_mon(raw, from_box, from_slot, db)
    elif from_box == 26:
        off = sections[0]["offset"] + 0xB0 + (from_slot-1)*MON_SIZE
        raw = bytearray(data[off:off+MON_SIZE])
        mon = parse_pc_mon(raw, from_box, from_slot, db)
    else:
        fb_secs = get_fallback_section_offsets(data)
        raw = read_fallback_slot(data, fb_secs, from_box, from_slot)
        mon = parse_pc_mon(raw, from_box, from_slot, db)

    if raw is None or is_empty(raw) or mon is None:
        return jsonify({"error": "No Pokémon in that slot"}), 400

    # Duplicate check: reject if this mon's PID already exists in the cloud
    mon_pid = mon.get("pid")
    if mon_pid:
        vault_check = cb.load_cloud(_get_data_dir(), *_get_trainer_key())
        all_vault_pids = [s["mon"]["pid"] for box in vault_check for s in box["slots"] if s.get("mon") and s["mon"].get("pid")]
        if mon_pid in all_vault_pids:
            return jsonify({"error": "This Pokémon is already in the cloud. Reload your save to sync."}), 400

    # Add provenance from current trainer
    trainer = read_trainer_info(data, sections)
    mon["vault_from_trainer"] = trainer["name"]
    mon["vault_from_tid"]     = trainer["tid"]

    # If to_vault_slot == 0, find first empty slot starting from to_vault_box
    # and falling through to subsequent boxes if needed
    if to_cs == 0:
        vault_current = cb.load_cloud(_get_data_dir(), *_get_trainer_key())
        found = False
        for bx in vault_current:
            if bx["box"] < to_cb:
                continue
            empty_slot = next((i+1 for i,s in enumerate(bx["slots"]) if s["mon"] is None), None)
            if empty_slot is not None:
                to_cb = bx["box"]
                to_cs = empty_slot
                found = True
                break
        if not found:
            return jsonify({"error": "Vault is full — no empty slots available"}), 400

    # Write to cloud FIRST (atomic: cloud before clearing save)
    cloud = cb.deposit(_get_data_dir(), to_cb, to_cs, mon, list(raw[:MON_SIZE]), *_get_trainer_key())

    # Now clear the slot in the save
    empty = bytearray(MON_SIZE)
    if from_box == 0:
        sec1_off = sections[1]["offset"]
        data[sec1_off + 0x38 + (from_slot-1)*100 :
             sec1_off + 0x38 + (from_slot-1)*100 + MON_SIZE] = empty
    elif from_box <= STREAM_BOXES:
        stream = bytearray(build_stream_buffer(data, sections))
        write_stream_slot(stream, from_box, from_slot, empty)
        write_stream_buffer(data, sections, stream)
    elif from_box == 26:
        off = sections[0]["offset"] + 0xB0 + (from_slot-1)*MON_SIZE
        data[off:off+MON_SIZE] = empty
        for abs_off in find_all_section_offsets(data, PRESET_SECTOR_ID):
            recalculate_checksum(data, abs_off)
    else:
        fb_secs = get_fallback_section_offsets(data)
        write_fallback_slot(data, fb_secs, from_box, from_slot, empty)

    session["data"] = data
    session["sections"] = find_active_sections(data)

    # Re-parse save to return updated state
    result = parse_save(data, db)
    return jsonify({"ok": True, "save": result, "cloud": _overlay_vault_items(cloud)})


@bp.route("/api/vault/batch_deposit", methods=["POST"])
def api_vault_batch_deposit():
    """
    Move multiple mons FROM the primary save INTO cloud slots in one atomic operation.
    Saves undo state once before any mutation.
    Body: {items: [{from_box, from_slot, to_vault_box, to_vault_slot}]}
    """

    try:
        body = request.get_json()
        items = body.get("items", [])
        if not items:
            return jsonify({"error": "No items provided"}), 400


        data     = bytearray(session["data"])
        sections = find_active_sections(data)
        db = session['db']
        trainer  = read_trainer_info(data, sections)

        # Load vault once and track occupied slots
        vault_current = cb.load_cloud(_get_data_dir(), *_get_trainer_key())
        vault_boxes = [bx["box"] for bx in vault_current]
        max_vault_box = max(vault_boxes) if vault_boxes else 0
        occupied = set()
        all_vault_pids = set()
        for bx in vault_current:
            for i, s in enumerate(bx["slots"]):
                if s.get("mon"):
                    occupied.add((bx["box"], i + 1))
                    if s["mon"].get("pid"):
                        all_vault_pids.add(s["mon"]["pid"])

        cloud = None
        for idx, item in enumerate(items):
            from_box = item["from_box"]
            from_slot = item["from_slot"]
            to_cb = item["to_vault_box"]
            to_cs = item["to_vault_slot"]

            if from_box == 0:
                sec1_off = sections[1]["offset"]
                raw = bytearray(data[sec1_off + 0x38 + (from_slot-1)*100 :
                                     sec1_off + 0x38 + (from_slot-1)*100 + 100])
                mon = parse_party_mon(raw, from_slot, db)
            elif from_box <= STREAM_BOXES:
                stream = bytearray(build_stream_buffer(data, sections))
                raw = read_stream_slot(stream, from_box, from_slot)
                mon = parse_pc_mon(raw, from_box, from_slot, db)
            else:
                fb_secs = get_fallback_section_offsets(data)
                raw = read_fallback_slot(data, fb_secs, from_box, from_slot)
                mon = parse_pc_mon(raw, from_box, from_slot, db)

            if raw is None or is_empty(raw) or mon is None:
                return jsonify({"error": f"No Pokémon in item {idx+1}: box={from_box} slot={from_slot}"}), 400

            mon_pid = mon.get("pid")
            if mon_pid and mon_pid in all_vault_pids:
                return jsonify({"error": f"Item {idx+1}: Pokémon already in vault. Reload to sync."}), 400

            mon["vault_from_trainer"] = trainer["name"]
            mon["vault_from_tid"]     = trainer["tid"]

            # Find empty vault slot if not specified
            if to_cs == 0:
                found = False
                for bx in vault_current:
                    if bx["box"] < to_cb:
                        continue
                    for i, s in enumerate(bx["slots"]):
                        slot_key = (bx["box"], i + 1)
                        if s["mon"] is None and slot_key not in occupied:
                            to_cb = bx["box"]
                            to_cs = i + 1
                            found = True
                            break
                    if found:
                        break
                if not found:
                    return jsonify({"error": "Vault is full — no empty slots available"}), 400

            # Safeguard: if target slot somehow occupied, find next available
            # (This shouldn't happen with proper frontend logic, but protects against edge cases)
            attempts = 0
            while (to_cb, to_cs) in occupied and attempts < 600:
                to_cs += 1
                if to_cs > 30:
                    to_cs = 1
                    to_cb += 1
                attempts += 1

            if attempts >= 600:
                return jsonify({"error": "Item {}: could not find available vault slot (vault possibly full)".format(idx+1)}), 400

            if to_cb > max_vault_box:
                return jsonify({"error": "Item {}: target vault box {} out of range".format(idx+1, to_cb)}), 400

            occupied.add((to_cb, to_cs))
            if mon_pid:
                all_vault_pids.add(mon_pid)

            cloud = cb.deposit(_get_data_dir(), to_cb, to_cs, mon, list(raw[:MON_SIZE]), *_get_trainer_key())

            # Clear the slot in the save
            empty = bytearray(MON_SIZE)
            if from_box == 0:
                sec1_off = sections[1]["offset"]
                data[sec1_off + 0x38 + (from_slot-1)*100 :
                     sec1_off + 0x38 + (from_slot-1)*100 + MON_SIZE] = empty
            elif from_box <= STREAM_BOXES:
                stream = bytearray(build_stream_buffer(data, sections))
                write_stream_slot(stream, from_box, from_slot, empty)
                write_stream_buffer(data, sections, stream)
            else:
                fb_secs = get_fallback_section_offsets(data)
                write_fallback_slot(data, fb_secs, from_box, from_slot, empty)

            sections = find_active_sections(data)

        session["data"] = data
        session["sections"] = find_active_sections(data)

        result = parse_save(data, db)
        final_cloud = cloud if cloud is not None else cb.load_cloud(_get_data_dir(), *_get_trainer_key())
        return jsonify({"ok": True, "save": result, "cloud": _overlay_vault_items(final_cloud)})

    except Exception as e:
        return jsonify({"error": f"Batch deposit failed: {str(e)}"}), 500


@bp.route("/api/vault/withdraw", methods=["POST"])
def api_vault_withdraw():
    """
    Move a mon FROM cloud INTO the primary save (game box slot).
    Body: {from_vault_box, from_vault_slot, to_box, to_slot}
    """
    try:
        body     = request.get_json()
        from_cb  = body["from_vault_box"]
        from_cs  = body["from_vault_slot"]
        to_box   = body["to_box"]
        to_slot  = body["to_slot"]

        mon, raw, cloud = cb.withdraw(_get_data_dir(), from_cb, from_cs, *_get_trainer_key())
        if mon is None:
            return jsonify({"error": "Cloud slot is empty"}), 400

        data     = bytearray(session["data"])
        sections = find_active_sections(data)

        raw_bytes = bytearray(raw[:MON_SIZE])
        if len(raw_bytes) < MON_SIZE:
            raw_bytes += bytes(MON_SIZE - len(raw_bytes))

        # A staged held-item edit rides out with the mon: the bag change is already
        # in the working save, so the mon must enter the save holding the staged
        # item (both now live in the .sav, consistent). Then drop the stage entry.
        ed = (session.get("pending_vault_items") or {}).pop(mon.get("pid"), None)
        if ed is not None and len(raw_bytes) > OFF_PC_ITEM + 1:
            raw_bytes[OFF_PC_ITEM] = ed["item_id"] & 0xFF
            raw_bytes[OFF_PC_ITEM + 1] = (ed["item_id"] >> 8) & 0xFF

        # Auto-find first empty slot if to_slot == 0
        if to_slot == 0:
            found = False
            for try_box in range(1, 19):
                if try_box <= STREAM_BOXES:
                    stream = bytearray(build_stream_buffer(data, sections))
                    for try_slot in range(1, 31):
                        existing = read_stream_slot(stream, try_box, try_slot)
                        if not existing or is_empty(existing):
                            to_box, to_slot = try_box, try_slot
                            found = True
                            break
                else:
                    fb_secs = get_fallback_section_offsets(data)
                    for try_slot in range(1, 31):
                        existing = read_fallback_slot(data, fb_secs, try_box, try_slot)
                        if not existing or is_empty(existing):
                            to_box, to_slot = try_box, try_slot
                            found = True
                            break
                if found:
                    break
            if not found:
                cb.deposit(_get_data_dir(), from_cb, from_cs, mon, raw, *_get_trainer_key())
                return jsonify({"error": "No empty slots in PC"}), 400

        if to_box <= STREAM_BOXES:
            stream = bytearray(build_stream_buffer(data, sections))
            existing = read_stream_slot(stream, to_box, to_slot)
            if existing and not is_empty(existing):
                cb.deposit(_get_data_dir(), from_cb, from_cs, mon, raw, *_get_trainer_key())
                return jsonify({"error": "Destination slot is occupied"}), 400
            write_stream_slot(stream, to_box, to_slot, raw_bytes)
            write_stream_buffer(data, sections, stream)
        elif to_box == 26:
            off = sections[0]["offset"] + 0xB0 + (to_slot-1)*MON_SIZE
            existing = bytearray(data[off:off+MON_SIZE])
            if not is_empty(existing):
                cb.deposit(_get_data_dir(), from_cb, from_cs, mon, raw, *_get_trainer_key())
                return jsonify({"error": "Destination slot is occupied"}), 400
            data[off:off+MON_SIZE] = raw_bytes
            for abs_off in find_all_section_offsets(data, PRESET_SECTOR_ID):
                recalculate_checksum(data, abs_off)
        else:
            fb_secs  = get_fallback_section_offsets(data)
            existing = read_fallback_slot(data, fb_secs, to_box, to_slot)
            if existing and not is_empty(existing):
                cb.deposit(_get_data_dir(), from_cb, from_cs, mon, raw, *_get_trainer_key())
                return jsonify({"error": "Destination slot is occupied"}), 400
            write_fallback_slot(data, fb_secs, to_box, to_slot, raw_bytes)

        session["data"] = data
        session["sections"] = find_active_sections(data)

        db = session['db']
        result = parse_save(data, db)
        return jsonify({"ok": True, "save": result, "cloud": _overlay_vault_items(cloud)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@bp.route("/api/vault/rename", methods=["POST"])
def api_vault_rename():
    body  = request.get_json()
    cloud = cb.rename_box(_get_data_dir(), body["box"], body["name"], *_get_trainer_key())
    return jsonify({"ok": True, "cloud": _overlay_vault_items(cloud)})


@bp.route("/api/vault/move", methods=["POST"])
def api_vault_move():
    """Move a mon from one vault slot to another (within the vault)."""
    body = request.get_json()
    from_box  = body["from_box"]
    from_slot = body["from_slot"]
    to_box    = body["to_box"]
    to_slot   = body["to_slot"]

    tid, tname = _get_trainer_key()
    data_dir = _get_data_dir()
    cloud = cb.load_cloud(data_dir, tid, tname)

    def get_slot(bx, sl):
        b = next((x for x in cloud if x["box"] == bx), None)
        return b["slots"][sl-1] if b else None

    def set_slot(bx, sl, val):
        b = next((x for x in cloud if x["box"] == bx), None)
        if b: b["slots"][sl-1] = val

    src = get_slot(from_box, from_slot)
    dst = get_slot(to_box, to_slot)

    if src is None or src.get("mon") is None:
        return jsonify({"error": "Source slot is empty"}), 400

    # Swap src and dst (dst may be empty)
    set_slot(to_box, to_slot, src)
    set_slot(from_box, from_slot, dst if dst else {"mon": None})

    cb.save_cloud(data_dir, cloud, tid, tname)
    return jsonify({"ok": True, "cloud": _overlay_vault_items(cloud)})


@bp.route("/api/vault/batch_move", methods=["POST"])
def api_vault_batch_move():
    """Batch move multiple Pokémon within the vault in a single operation."""
    body = request.get_json()
    moves = body.get("moves", [])  # List of {from_box, from_slot, to_box, to_slot}

    if not moves:
        return jsonify({"error": "No moves specified"}), 400

    tid, tname = _get_trainer_key()
    data_dir = _get_data_dir()
    cloud = cb.load_cloud(data_dir, tid, tname)

    def get_slot(bx, sl):
        b = next((x for x in cloud if x["box"] == bx), None)
        return b["slots"][sl-1] if b else None

    def set_slot(bx, sl, val):
        b = next((x for x in cloud if x["box"] == bx), None)
        if b: b["slots"][sl-1] = val

    # Apply all moves in order
    for move in moves:
        from_box  = move["from_box"]
        from_slot = move["from_slot"]
        to_box    = move["to_box"]
        to_slot   = move["to_slot"]

        src = get_slot(from_box, from_slot)
        dst = get_slot(to_box, to_slot)

        if src is None or src.get("mon") is None:
            continue

        # Swap src and dst (dst may be empty)
        set_slot(to_box, to_slot, src)
        set_slot(from_box, from_slot, dst if dst else {"mon": None})

    cb.save_cloud(data_dir, cloud, tid, tname)
    return jsonify({"ok": True, "cloud": _overlay_vault_items(cloud)})


@bp.route("/api/vault/sort", methods=["POST"])
def api_vault_sort():
    """Sort vault boxes by national dex, name, or level."""
    body = request.get_json() or {}
    mode  = body.get("mode", "national")   # national | name | level
    scope = body.get("scope", "all")       # all | box
    box   = body.get("box")               # required when scope=box
    if mode not in ("national", "name", "level"):
        return jsonify({"error": "Invalid sort mode"}), 400
    try:
        cloud = cb.sort_vault(_get_data_dir(), mode, scope, box, *_get_trainer_key(),
                              include_named=load_preferences().get("sort_named_boxes", False))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    return jsonify({"ok": True, "cloud": _overlay_vault_items(cloud)})


@bp.route("/api/vault/recover_lost", methods=["POST"])
def api_vault_recover_lost():
    """Restore vault mons flagged by fingerprint loss-detection for the loaded save.
    Additive and conserving: only re-adds mons absent from both vault and save."""
    db = session.get("db") or load_databases()
    parsed = parse_save(bytearray(session["data"]), db)
    missing = _detect_vault_loss(session["data"], parsed)
    cloud = cb.load_cloud(_get_data_dir(), *_get_trainer_key())
    restored = []
    for m in missing:
        b = next((x for x in cloud if x["box"] == m["box"]), None)
        slot = m["slot"]
        # Prefer the original slot; else the first empty slot anywhere.
        if not (b and 1 <= slot <= len(b["slots"]) and b["slots"][slot - 1].get("mon") is None):
            b, slot = None, None
            for x in cloud:
                idx = next((i for i, s in enumerate(x["slots"]) if s.get("mon") is None), None)
                if idx is not None:
                    b, slot = x, idx + 1
                    break
        if b is None:
            break  # vault full — stop, report what we managed
        b["slots"][slot - 1] = {"mon": m["mon"]}
        restored.append(m["mon"].get("nick") or m["mon"].get("name"))
    if restored:
        cb.save_cloud(_get_data_dir(), cloud, *_get_trainer_key())
    return jsonify({"ok": True, "restored": restored,
                    "cloud": _overlay_vault_items(cb.load_cloud(_get_data_dir(), *_get_trainer_key()))})
