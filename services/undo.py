"""
services/undo.py — The bounded multi-level undo stack (save + vault, paired).
Extracted verbatim from app.py (phase 6). The before-request hook that calls
save_undo_state stays with the Flask app; this is just the stack itself.
"""

import json

import vault_boxes as cb
from core.state import session
from services.context import _get_data_dir, _get_trainer_key

UNDO_LIMIT = 30   # bounded multi-level undo history (≈ this many save snapshots)

def clear_undo():
    session["undo_stack"] = []

def save_undo_state():
    """Push the current (save + vault) onto the undo stack before a mutation."""
    if session.get("data") is None:
        return
    stack = session.get("undo_stack")
    if stack is None:
        stack = session["undo_stack"] = []
    try:
        vault_json = json.dumps(cb.load_cloud(_get_data_dir(), *_get_trainer_key()))
    except Exception:
        vault_json = None
    stack.append({"data": bytearray(session["data"]), "vault": vault_json,
                  "pending_vault_items": dict(session.get("pending_vault_items") or {})})
    if len(stack) > UNDO_LIMIT:           # bound memory: keep the most recent N
        del stack[:-UNDO_LIMIT]
