"""
services/context.py — Which trainer's data are we working with, and where?

Extracted verbatim from app.py (phase 6). Every per-trainer store (vault files,
backups, fingerprints) is scoped by (tid, trainer_name) from the loaded save.
"""

import shutil
from pathlib import Path

from core.paths import BASE_DIR, DO_NOT_DELETE_DIR
from core.state import session
from save.binary import find_active_sections
from save.parse import read_trainer_info


def _get_trainer_key():
    """Return (tid, trainer_name) for the currently loaded save, used to scope cloud files."""
    data = session.get("data")
    if data is None:
        return 0, "default"
    try:
        sections = session.get("sections") or find_active_sections(bytearray(data))
        t = read_trainer_info(bytearray(data), sections)
        return t["tid"], t["name"]
    except Exception:
        return 0, "default"


_VAULT_MIGRATED = False


def _migrate_legacy_vault_files(dest: Path) -> None:
    """One-time rescue of vault files written by older builds.

    Earlier versions stored vault_*.json in the game-data folder (data/), which
    is replaced on every update — so an upgrade could wipe a user's vault. We now
    store them under DoNotDelete/data/ (like teams, builds, and fingerprints).
    Move any leftover vault files from the old location, without clobbering a file
    that already exists in the new one. Runs at most once per process.
    """
    global _VAULT_MIGRATED
    if _VAULT_MIGRATED:
        return
    _VAULT_MIGRATED = True
    for old_dir in (BASE_DIR / "data", BASE_DIR.parent / "data"):
        try:
            if not old_dir.is_dir() or old_dir.resolve() == dest.resolve():
                continue
        except OSError:
            continue
        for f in old_dir.glob("vault_*.json"):
            target = dest / f.name
            if target.exists():
                continue  # a copy already lives in the right place; leave it
            try:
                shutil.move(str(f), str(target))
            except OSError:
                pass  # best-effort; never block startup on a migration hiccup


def _get_data_dir() -> Path:
    """Persistent per-trainer data folder (vault files live here).

    Uses DoNotDelete/data so vault data survives updates, matching where teams,
    builds, and fingerprints are stored.
    """
    p = DO_NOT_DELETE_DIR / "data"
    p.mkdir(exist_ok=True)
    _migrate_legacy_vault_files(p)
    return p
