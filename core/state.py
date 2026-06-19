"""
core/state.py — Process-global state for the single local session.

This is a single-user local tool, so the loaded save and the trade secondary save
live in module-level dicts (mutated in place, never rebound — so any module that
imports them shares the one instance). A re-entrant lock serializes every mutating
request so two overlapping edits can't silently clobber one another.
"""

import threading

# The primary (currently-loaded) save and lookup databases.
session = {"data": None, "sections": None, "db": None}

# A second save loaded alongside the primary for trading.
_secondary_save = {"data": None, "path": None, "trainer": None, "sections": None}

# Serializes state-changing requests (acquired in a before_request hook).
_state_lock = threading.RLock()
