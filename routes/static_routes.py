"""
routes/static_routes.py — Static assets + bundled JSON data files.
Extracted verbatim from app.py (phase 7b); only @app.route became @bp.route.
"""

from flask import Blueprint, send_from_directory
from core.paths import BASE_DIR

bp = Blueprint("static_routes", __name__)


@bp.route("/")
def index():
    index_path = BASE_DIR / "static" / "dist" / "index.html"
    print(f"[UnboundBank] Serving index from: {index_path} (exists={index_path.exists()})")
    from flask import Response
    return Response(index_path.read_bytes(), mimetype="text/html")


@bp.route("/icons/<path:filename>")
def serve_icons(filename):
    return send_from_directory(str(BASE_DIR / "static" / "icons"), filename)


@bp.route("/sprites/<path:filename>")
def serve_sprites(filename):
    return send_from_directory(str(BASE_DIR / "static" / "sprites"), filename)


@bp.route("/items/<path:filename>")
def serve_item_icons(filename):
    return send_from_directory(str(BASE_DIR / "static" / "items"), filename)


@bp.route("/species_types.json")
def species_types():
    return send_from_directory(str(BASE_DIR / "static"), "species_types.json")


@bp.route("/pokemon-icon-manifest.json")
def pokemon_icon_manifest():
    return send_from_directory(str(BASE_DIR / "static"), "pokemon-icon-manifest.json")


@bp.route("/assets/<path:filename>")
def assets(filename):
    return send_from_directory(str(BASE_DIR / "static" / "dist" / "assets"), filename)


@bp.route("/borrius_locations.json")
def borrius_locations_route():
    return send_from_directory(str(BASE_DIR / "static"), "borrius_locations.json")


@bp.route("/dex_species.json")
def dex_species_route():
    return send_from_directory(str(BASE_DIR / "static"), "dex_species.json")


@bp.route("/species_to_national.json")
def species_to_national_route():
    return send_from_directory(str(BASE_DIR / "static"), "species_to_national.json")


@bp.route("/species_base_stats.json")
def species_base_stats_route():
    return send_from_directory(str(BASE_DIR / "static"), "species_base_stats.json")
