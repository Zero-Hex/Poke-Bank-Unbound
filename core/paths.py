"""
core/paths.py — Filesystem locations, resolved once at import.

BASE_DIR is read-only bundled resources (the PyInstaller bundle when frozen —
inside _internal/ on PyInstaller 6+ — else the repo root). USER_DIR is where
writable user data lives: next to the exe when frozen, else the repo root.
They differ when frozen because the bundle (_internal/) is replaced on every
update, so user data under DoNotDelete/ must sit outside it to survive updates.
Importing this module creates the data directories as a side effect.
"""

import shutil
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys._MEIPASS)                     # bundled, read-only (inside _internal/ on PyInstaller 6+)
    USER_DIR = Path(sys.executable).resolve().parent  # writable, next to UnboundBank.exe
    print(f"[UnboundBank] Running as exe, BASE_DIR={BASE_DIR}, USER_DIR={USER_DIR}")
    print(f"[UnboundBank] static/dist/index.html exists: {(BASE_DIR / 'static' / 'dist' / 'index.html').exists()}")
    print("[UnboundBank] _MEIPASS contents:", [p.name for p in BASE_DIR.iterdir()])
    static_dir = BASE_DIR / "static"
    if static_dir.exists():
        print("[UnboundBank] static/ contents:", [p.name for p in static_dir.iterdir()])
else:
    # core/paths.py -> core/ -> repo root
    BASE_DIR = Path(__file__).resolve().parent.parent
    USER_DIR = BASE_DIR

# User data folder (persists across updates) — anchored to USER_DIR, never the
# bundle.
DO_NOT_DELETE_DIR = USER_DIR / "DoNotDelete"

# One-time migration: rescue user data from the old buried location
# (_internal/DoNotDelete) left by builds that anchored DoNotDelete to _MEIPASS.
_legacy_dnd = BASE_DIR / "DoNotDelete"
if _legacy_dnd != DO_NOT_DELETE_DIR and _legacy_dnd.exists() and not DO_NOT_DELETE_DIR.exists():
    try:
        shutil.move(str(_legacy_dnd), str(DO_NOT_DELETE_DIR))
    except OSError:
        pass  # best-effort; fall through to creating a fresh folder

DO_NOT_DELETE_DIR.mkdir(exist_ok=True)
(DO_NOT_DELETE_DIR / "data").mkdir(exist_ok=True)

# Automatic backups.
BACKUPS_DIR = DO_NOT_DELETE_DIR / "backups"
BACKUPS_DIR.mkdir(exist_ok=True)
MAX_BACKUPS = 10

# Save fingerprints registry.
FINGERPRINTS_FILE = DO_NOT_DELETE_DIR / "data" / "save_fingerprints.json"
MAX_FINGERPRINTS = 10
