"""Crash-safe JSON writes (moved from app.py in phase 6). Used for every small
JSON store the app persists: preferences, recent saves, fingerprints, teams."""

import json
import os


def _atomic_write_json(path, obj):
    """Write JSON via a temp file + os.replace so a crash can't truncate it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
