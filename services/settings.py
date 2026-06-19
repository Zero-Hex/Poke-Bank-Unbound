"""
services/settings.py — Small per-user JSON stores: preferences + recent saves.
Extracted verbatim from app.py (phase 7a). Both live under DO_NOT_DELETE_DIR so
they persist across app updates.
"""

import json

from core.jsonio import _atomic_write_json
from core.paths import DO_NOT_DELETE_DIR

RECENT_SAVES_FILE = DO_NOT_DELETE_DIR / "data" / "recent_saves.json"
PREFERENCES_FILE = DO_NOT_DELETE_DIR / "preferences.json"

# Default preferences
DEFAULT_PREFS = {
    "list_view": False,
    "spoilers_on": True,
    "shiny_toggle": False,
    "show_preset_box": False,
    "confirm_move": False,
    "confirm_release": True,
    "show_all_evos": False,   # evo indicators: False = only missing evolutions
    "return_items_to_bag": True,  # team load: True = the items follow the active team —
                                  # members benched by the swap return their held items
                                  # to the bag, and the incoming team's saved loadout is
                                  # equipped from it (replaced items also return; fully
                                  # conserving). False = only equip onto empty-handed
                                  # members; never pull a held item off a Pokémon.
    "sort_named_boxes": False,    # sort also reorders boxes you've renamed (PC + vault);
                                  # default off preserves deliberately-organized boxes.
    "vault_box_count": 30,        # how many Vault boxes to provide (30/50/100). Growing
                                  # is always safe; shrinking only drops empty, unnamed
                                  # trailing boxes (never one holding Pokémon).
}
MAX_RECENT = 5


def load_preferences():
    prefs = DEFAULT_PREFS.copy()
    if PREFERENCES_FILE.exists():
        try:
            loaded = json.loads(PREFERENCES_FILE.read_text(encoding="utf-8"))
            prefs.update({k: v for k, v in loaded.items() if k in prefs})
        except Exception:
            pass
    return prefs

def save_preferences(prefs):
    _atomic_write_json(PREFERENCES_FILE, prefs)


def load_recent_saves():
    try:
        if RECENT_SAVES_FILE.exists():
            return json.loads(RECENT_SAVES_FILE.read_text(encoding="utf-8"))
    except Exception:
        pass
    return []

def save_recent_saves(entries):
    try:
        _atomic_write_json(RECENT_SAVES_FILE, entries)
    except Exception:
        pass

def record_recent_save(filepath, filename, trainer_name, trainer_tid):
    entries = load_recent_saves()
    # Remove duplicate path
    entries = [e for e in entries if e.get("path") != filepath]
    entries.insert(0, {
        "path":    filepath,
        "name":    filename,
        "trainer": trainer_name,
        "tid":     trainer_tid,
    })
    save_recent_saves(entries[:MAX_RECENT])
