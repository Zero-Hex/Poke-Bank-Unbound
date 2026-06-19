"""
routes/builder_routes.py — Team builder API (Phase 3).

Ties services/teambuilder.py to the loaded save. Three endpoints, all read-only
(no save is ever written — the builder is an advisory planner, so Rule 1 holds):

  POST /api/builder/validate   paste -> strict legality + type coverage (no save
                               needed; pure analysis of the design)
  POST /api/builder/checklist  paste -> legality + the ownership checklist (what
                               you have vs. what you need) against the loaded save
  POST /api/builder/export     -> a Showdown paste of the current party (or a
                               given list of pids), to take in-game teams to
                               Showdown / Poképaste
"""

import vault_boxes as cb
from flask import Blueprint, jsonify, request

from core.state import session
from save.bag import read_bag_items
from save.parse import load_databases, parse_save
from services.context import _get_data_dir, _get_trainer_key
import services.teambuilder as tb

bp = Blueprint("builder_routes", __name__)


def _paste():
    return (request.get_json(silent=True) or {}).get("paste", "")


# ── in-app editor: pickers + per-species legal options (no save needed) ───────

@bp.route("/api/builder/catalog")
def api_builder_catalog():
    """Species (dex order + alt forms), item names, natures — for the editor."""
    return jsonify({"ok": True, **tb.editor_catalog()})


@bp.route("/api/builder/species_options")
def api_builder_species_options():
    """Legal abilities / move pool / typing for one species (?species=<id|name>)."""
    q = (request.args.get("species") or "").strip()
    sid = int(q) if q.isdigit() else tb._species_index().get(tb._norm(q))
    if not sid:
        return jsonify({"error": f"Unknown species: {q}"}), 404
    data = tb.species_editor_data(sid)
    if not (data["abilities"] or data["moves"] or data["types"]):
        return jsonify({"error": f"No data for species: {q}"}), 404
    return jsonify({"ok": True, "species_id": sid, **data})


# ── saved builds: named pokepaste designs, stored globally ─────────────────────

@bp.route("/api/builder/builds")
def api_builder_builds():
    return jsonify({"ok": True, "builds": tb.load_builds()})


@bp.route("/api/builder/builds/save", methods=["POST"])
def api_builder_builds_save():
    body = request.get_json(silent=True) or {}
    name = (body.get("name") or "").strip()
    paste = (body.get("paste") or "").strip()
    if not name:
        return jsonify({"error": "Build name required"}), 400
    if not paste or not tb.parse_showdown(paste):
        return jsonify({"error": "Nothing parseable to save"}), 400
    return jsonify({"ok": True, "builds": tb.save_build(name, paste)})


@bp.route("/api/builder/builds/delete", methods=["POST"])
def api_builder_builds_delete():
    name = ((request.get_json(silent=True) or {}).get("name") or "").strip()
    return jsonify({"ok": True, "builds": tb.delete_build(name)})


@bp.route("/api/builder/validate", methods=["POST"])
def api_builder_validate():
    """Strict legality + type coverage for a pasted team. No save required."""
    members = tb.parse_showdown(_paste())
    if not members:
        return jsonify({"error": "Could not parse any Pokémon from that paste."}), 400
    return jsonify({
        "ok": True,
        "validation": tb.validate_team(members),
        "offensive": tb.offensive_coverage(members),
        "defensive": tb.defensive_summary(members),
    })


def _owned_mons():
    """Every mon the trainer owns (party + boxes + vault), normalised to the shape
    the checklist wants. Read-only."""
    db = session.get("db") or load_databases()
    parsed = parse_save(bytearray(session["data"]), db)
    out = []

    def add(mon, location):
        if not mon or not mon.get("species"):
            return
        out.append({
            "species_id": mon.get("species"), "pid": mon.get("pid"),
            "nature": mon.get("nature"), "ability": mon.get("ability"),
            "item": mon.get("item"), "item_id": mon.get("item_id"),
            "moves": mon.get("moves") or [], "level": mon.get("level"),
            "shiny": bool(mon.get("shiny")), "location": location,
        })

    for i, m in enumerate(parsed["party"]):
        add(m, f"Party · {i + 1}")
    for b in parsed["boxes"]:
        nm = "Preset" if b.get("box") == 26 else (b.get("name") or f"Box {b.get('box')}")
        for j, s in enumerate(b["slots"]):
            add(s.get("mon"), f"{nm} · {j + 1}")
    try:
        for b in cb.load_cloud(_get_data_dir(), *_get_trainer_key()):
            nm = b.get("name") or f"Vault {b.get('box')}"
            for j, s in enumerate(b["slots"]):
                add(s.get("mon"), f"🏠 {nm} · {j + 1}")
    except Exception:
        pass
    return out


@bp.route("/api/builder/checklist", methods=["POST"])
def api_builder_checklist():
    """Legality + the ownership checklist for a pasted team vs. the loaded save."""
    members = tb.parse_showdown(_paste())
    if not members:
        return jsonify({"error": "Could not parse any Pokémon from that paste."}), 400
    bag_counts = {it["id"]: it["qty"] for it in read_bag_items(bytearray(session["data"]))}
    return jsonify({
        "ok": True,
        "validation": tb.validate_team(members),
        "checklist": tb.build_checklist(members, _owned_mons(), bag_counts),
        "offensive": tb.offensive_coverage(members),
        "defensive": tb.defensive_summary(members),
    })


@bp.route("/api/builder/export", methods=["POST"])
def api_builder_export():
    """Showdown paste of the current party, or of the given pids (any owned mon)."""
    db = session.get("db") or load_databases()
    parsed = parse_save(bytearray(session["data"]), db)
    pids = (request.get_json(silent=True) or {}).get("pids")

    if pids:
        wanted = set(pids)
        pool = [m for m in parsed["party"] if m]
        for b in parsed["boxes"]:
            pool += [s["mon"] for s in b["slots"] if s.get("mon")]
        try:
            for b in cb.load_cloud(_get_data_dir(), *_get_trainer_key()):
                pool += [s["mon"] for s in b["slots"] if s.get("mon")]
        except Exception:
            pass
        mons = [m for m in pool if m.get("pid") in wanted]
    else:
        mons = [m for m in parsed["party"] if m]

    if not mons:
        return jsonify({"error": "Nothing to export."}), 400
    paste = "\n\n".join(tb.format_showdown(m) for m in mons)
    return jsonify({"ok": True, "paste": paste})
