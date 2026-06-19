"""
Unbound Save Manager - Flask backend
Run with: python app.py
Then open http://localhost:5000
"""

import struct, json, base64, math, re, sys, os, urllib.request, threading, bisect
from pathlib import Path
from flask import Flask, request, jsonify, send_from_directory, g
import vault_boxes as cb
import trade_session as ts
# Shared process state + filesystem paths live in the `core` package now; app.py
# imports (and re-exports) them so existing references and tests keep working.
from core.paths import (BASE_DIR, DO_NOT_DELETE_DIR, BACKUPS_DIR, MAX_BACKUPS,
                        FINGERPRINTS_FILE, MAX_FINGERPRINTS)
from core.state import session, _secondary_save, _state_lock
from core.version import VERSION, GITHUB_RELEASES_API
from core.jsonio import _atomic_write_json

app = Flask(__name__, static_folder=str(BASE_DIR / "static"), static_url_path="/static")

# ---------------------------------------------------------------------------
# Byte-level save-format primitives (moved verbatim to save/binary.py in phase 2
# of the breakup). Imported AND re-exported here so every existing reference —
# including the test suite's app.<name> lookups — keeps working unchanged.
# ---------------------------------------------------------------------------
from save.binary import (
    SECTION_SIZE, SECTION_PAYLOAD_MAX, SECTION_13_VALID_LEN, PRESET_SECTOR_ID,
    PRESET_VALID_LEN, SECTION_3_VALID_LEN, SECTION_4_VALID_LEN, OPAQUE_SECTION_IDS,
    POKEMON_STREAM_SECTORS, SECTOR_PAYLOAD, PC_BLOCK_HEADER, MON_SIZE,
    SLOTS_PER_BOX, STREAM_BOXES, STREAM_BOXES_WRITABLE,
    OFF_CHECKSUM, OFF_VALID_LEN, OFF_SECTION_ID, OFF_SAVE_IDX,
    BOX_NAMES_1_14_OFF, BOX_NAMES_15_25_OFF, BOX_NAME_SIZE, FALLBACK_BOX_LAYOUTS,
    ru16, ru32, wu16, gba_checksum, recalculate_checksum,
    find_active_sections, find_all_section_offsets,
    find_split_slots, SPLIT_SLOT_INDICES, slot_index, is_split_slot,
    build_stream_buffer, write_stream_buffer, read_stream_slot, write_stream_slot,
    is_empty, get_fallback_section_offsets, read_fallback_slot, write_fallback_slot,
)

# Canonical text charmap + decoder live in unbound_codec (single source of
# truth, so the full Unbound/CFRU set — accents, ♂/♀, the apostrophe in
# Farfetch'd — stays consistent across every parser).
from unbound_codec import CHARMAP, decode_name, encode_name, verify_checksums

# ---------------------------------------------------------------------------
# Parsing layer (moved verbatim to save/parse.py in phase 3). Imported AND
# re-exported so existing references and the test suite keep working. The
# _db_*_cache globals are NOT re-exported: parse_save rebinds them inside
# save.parse, so a by-value re-export here would go stale.
# ---------------------------------------------------------------------------
from save.parse import (
    NATURES, read_box_names, _box_name_offset, write_box_name,
    find_data_dir, load_databases, calc_level, is_shiny, gender_from_pid,
    parse_pc_mon, parse_party_mon, read_trainer_info, has_porta_pc,
    validate_save, parse_save, party_to_pc, pc_to_party,
)

# ---------------------------------------------------------------------------
# Mon-moving operations (moved verbatim to save/moves.py in phase 5). Imported
# AND re-exported so existing references and the test suite keep working. These
# are the first save-layer functions to read the shared session['db'].
# ---------------------------------------------------------------------------
from save.moves import apply_moves, run_sort, run_sort_single_box

# ---------------------------------------------------------------------------
# Service layer (moved verbatim to services/ in phase 6): trainer/vault context,
# the undo stack, the pre-download integrity gate, paired backups, fingerprints,
# and the time-machine diff. Imported AND re-exported so existing references and
# the test suite keep working unchanged.
# ---------------------------------------------------------------------------
from services.context import _get_trainer_key, _get_data_dir
from services.vault_sync import (reconcile_vault_with_save, _pending_vault_items,
                                 _vault_item_id_from_raw, _overlay_vault_items,
                                 _flush_pending_vault_items)
from services.undo import UNDO_LIMIT, clear_undo, save_undo_state
from services.integrity import _sha256, _integrity_check, _integrity_report, _integrity_gate
from services.backups import _vault_snapshot_path, _write_backup, _adopt_loaded_save
from services.fingerprints import (_load_fingerprints, _record_save_fingerprint,
                                   _save_pid_set, _detect_vault_loss, _vault_loss_names)
from services.diff import _diff_side, _mon_universe
from services.exports import load_evo_table, run_excel_export, run_evo_export
from services.settings import (RECENT_SAVES_FILE, PREFERENCES_FILE, DEFAULT_PREFS,
                               MAX_RECENT, load_preferences, save_preferences,
                               load_recent_saves, save_recent_saves, record_recent_save)
from services.teams import (_teams_file, load_teams, save_teams, _locate_pid,
                            _member_pid_name, _first_empty_pc_slot)

# ---------------------------------------------------------------------------
# Bag pockets + held-item writes (moved verbatim to save/bag.py in phase 4).
# Imported AND re-exported so existing references and tests keep working. The
# _ITEM_*_CACHE globals are rebound inside save.bag and are not re-exported.
# ---------------------------------------------------------------------------
from save.bag import (
    _item_pockets, _main_item_ids, _item_pocket, _item_icon,
    MAIN_POCKET_OFFSET, MAIN_POCKET_END, BERRY_POUCH_START, BERRY_POUCH_END,
    _pocket_bounds, _main_pocket_bounds, _iter_pocket, _iter_bag, ITEM_QTY_MAX,
    _pocket_count, _pocket_add, _pocket_remove, bag_count, bag_add, bag_remove,
    OFF_PTY_ITEM, OFF_PC_ITEM, _set_party_held_item, _party_slot_raw,
    _write_mon_item, read_main_items, read_bag_items,
)

# ── Before-request hooks ───────────────────────────────────────────────────────

# Paths under /api/ that work without a save being loaded (load the save,
# work on vault/trade alone, or handle the missing-save case themselves).
_SKIP_SAVE_CHECK = {
    '/api/load', '/api/load_recent',
    '/api/undo',             # owns its own "no save" logic
    '/api/status',           # reports whether a save is loaded
    '/api/has_porta_pc',     # returns False gracefully when no save
    '/api/recent_saves',
    '/api/check_update',
    '/api/preferences',
    '/api/vault/boxes',      # vault-only; works with default trainer key
    '/api/vault/move',
    '/api/vault/batch_move',
    '/api/vault/sort',
    '/api/vault/rename',
    '/api/vault/release',
    '/api/trade/vault',
    '/api/trade/load_secondary',
    '/api/trade/unload_secondary',
    '/api/trade/secondary_status',
    '/api/trade/transfer',   # checks primary/secondary internally
    '/api/trade/swap',
    '/api/trade/save_primary',
    '/api/trade/save_secondary',
    '/api/backups',              # backups — usable before any save loads
    '/api/backups/diff',         # backup-vs-backup diff needs no loaded save
    '/api/backups/load',
    '/api/builder/validate',     # team builder: pure legality/coverage, no save
    '/api/builder/catalog',          # editor pickers — static game data
    '/api/builder/species_options',
    '/api/builder/builds',           # saved designs live in their own JSON store
    '/api/builder/builds/save',
    '/api/builder/builds/delete',
}

def _is_same_origin_request():
    """True if the request originates from the app's own UI (or a non-browser
    client). A malicious page in the user's browser can POST to localhost but
    cannot forge Sec-Fetch-Site or spoof the Origin host."""
    site = request.headers.get("Sec-Fetch-Site")
    if site is not None:
        return site in ("same-origin", "none")
    origin = request.headers.get("Origin") or request.headers.get("Referer")
    if not origin:
        return True  # non-browser client (e.g. the desktop wrapper) — no CSRF risk
    try:
        from urllib.parse import urlparse
        return urlparse(origin).hostname in ("localhost", "127.0.0.1")
    except Exception:
        return False

@app.before_request
def block_cross_site_writes():
    """CSRF guard: reject state-changing requests from other origins so no web
    page the user happens to visit can drive this local server."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return  # safe methods; the same-origin policy stops cross-site reads
    if not _is_same_origin_request():
        return jsonify({"error": "Cross-site request blocked"}), 403

# The mutation lock `_state_lock` (imported from core.state) serializes every
# state-changing request — including its undo snapshot — so two overlapping edits
# (a double-click, two tabs) can't clobber one another. Reads stay lock-free:
# assigning session["data"] is atomic, so a reader sees a complete save, never torn.

@app.before_request
def acquire_state_lock():
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        _state_lock.acquire()
        g._holds_state_lock = True

@app.teardown_request
def release_state_lock(exc=None):
    if getattr(g, "_holds_state_lock", False):
        g._holds_state_lock = False
        _state_lock.release()

@app.errorhandler(Exception)
def handle_unexpected_error(e):
    """Return clean JSON for any unhandled error instead of an HTML traceback,
    so the UI shows a message and a malformed save never leaks a stack trace."""
    from werkzeug.exceptions import HTTPException
    if isinstance(e, HTTPException):
        return e  # preserve 404/405/etc.
    app.logger.exception("Unhandled error on %s", request.path)
    return jsonify({"error": "Something went wrong handling that request."}), 500

@app.before_request
def require_save_loaded():
    """Return 400 for any /api/ route that needs a save when none is loaded."""
    if request.path.startswith('/api/') and request.path not in _SKIP_SAVE_CHECK:
        if session.get('data') is None:
            return jsonify({'error': 'No save loaded'}), 400

@app.before_request
def ensure_db():
    """Keep the lookup-table dict in session whenever a save is present."""
    if session.get('data') is not None and not session.get('db'):
        session['db'] = load_databases() or {}

@app.before_request
def apply_vault_box_count():
    """Honour the user's Vault box-count preference (clamped 30-120) for any request
    that may touch the vault, so load_cloud provides the right number of boxes."""
    try:
        n = int(load_preferences().get('vault_box_count', 30))
        cb.CLOUD_BOX_COUNT = max(30, min(n, 120))
    except Exception:
        pass

# ── Undo Management ────────────────────────────────────────────────────────────

# POST paths that must NOT trigger an undo snapshot (non-mutating or
# administrative operations where restoring old state would be wrong).
_SKIP_UNDO_PATHS = {
    '/api/load',
    '/api/load_recent',
    '/api/undo',
    '/api/current_save',
    '/api/download',
    '/api/preferences',
    '/api/has_porta_pc',
    '/api/trade/load_secondary',
    '/api/trade/unload_secondary',
    '/api/trade/save_primary',
    '/api/trade/save_secondary',
    '/api/trade/transfer',
    '/api/trade/swap',
    '/api/check_update',
    '/api/export_excel',
    '/api/export_evolutions',
    '/api/team/save',     # writes the teams JSON, not the save
    '/api/team/delete',
    '/api/backups/load',      # fresh load — owns its own state reset
    '/api/builder/validate',  # team builder: read-only analysis
    '/api/builder/checklist',
    '/api/builder/export',
    '/api/builder/builds/save',    # write the designs JSON, never the save
    '/api/builder/builds/delete',
}

@app.before_request
def auto_save_undo():
    """Automatically snapshot state before any mutating POST request."""
    if request.method == 'POST' and request.path not in _SKIP_UNDO_PATHS:
        save_undo_state()

# Non-mutating / administrative POSTs we don't want cluttering the action log that
# goes into a bug report (the log should read as "what edits led to this save").
_SKIP_ACTION_LOG = {
    '/api/load', '/api/load_recent', '/api/undo', '/api/current_save',
    '/api/download', '/api/preferences', '/api/has_porta_pc',
    '/api/recovery/discard', '/api/session/close', '/api/backups/load',
    '/api/check_update', '/api/team/list',
    '/api/builder/validate', '/api/builder/checklist', '/api/builder/export',
    '/api/builder/builds/save', '/api/builder/builds/delete',
}

@app.before_request
def record_action():
    """Keep a short, body-summarised log of the edits made to the loaded save, so
    an integrity failure can ship a reproducible action history in its report."""
    if request.method in ('GET', 'HEAD', 'OPTIONS'):
        return
    if not request.path.startswith('/api/') or request.path in _SKIP_ACTION_LOG:
        return
    if session.get('data') is None:
        return
    log = session.get('action_log')
    if log is None:
        log = session['action_log'] = []
    from datetime import datetime
    body = ''
    try:
        if request.is_json:
            body = json.dumps(request.get_json(silent=True) or {})[:240]
        elif request.files:
            body = '(file upload)'
    except Exception:
        body = ''
    log.append({'at': datetime.now().strftime('%H:%M:%S'), 'path': request.path, 'body': body})
    del log[:-50]   # keep the most recent 50

# ── Route blueprints (phase 7b) — registered after the hook chain above ──────
from routes import register_routes
register_routes(app)


if __name__ == "__main__":
    try:
        from waitress import serve
        serve(app, host="127.0.0.1", port=5000, threads=8)
    except ImportError:
        print("Starting Flask dev server (install waitress for production)")
        app.run(debug=False, port=5000, threaded=True)
