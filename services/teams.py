"""
services/teams.py — Saved teams storage + lookup helpers.
Extracted verbatim from app.py (phase 7a).

Teams are party presets stored as PID lists. Loading a team REARRANGES the
existing Pokémon (swaps them into the party); nothing is ever copied, so there
is no cloning (Rule 1). The /api/team/* routes stay with the Flask app.
"""

import json

import vault_boxes as cb
from core.jsonio import _atomic_write_json
from core.paths import DO_NOT_DELETE_DIR
from services.context import _get_trainer_key


def _teams_file():
    tid, name = _get_trainer_key()
    return DO_NOT_DELETE_DIR / "data" / f"teams_{tid}_{cb._safe(name)}.json"

def load_teams():
    p = _teams_file()
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}

def save_teams(teams):
    _atomic_write_json(_teams_file(), teams)

def _locate_pid(parsed, pid):
    """Current location of a PID: {'box': 'party'|<n>, 'slot': n}, or None."""
    for i, m in enumerate(parsed["party"]):
        if m and m["pid"] == pid:
            return {"box": "party", "slot": i + 1}
    for b in parsed["boxes"]:
        for j, s in enumerate(b["slots"]):
            mon = s.get("mon")
            if mon and mon["pid"] == pid:
                return {"box": b["box"], "slot": j + 1}
    return None

def _member_pid_name(member):
    if isinstance(member, dict):
        return member.get("pid"), member.get("name")
    return member, None   # legacy: bare pid

def _first_empty_pc_slot(parsed):
    for b in parsed["boxes"]:
        if isinstance(b["box"], int) and 1 <= b["box"] <= 19:
            for j, s in enumerate(b["slots"]):
                if not s.get("mon"):
                    return {"box": b["box"], "slot": j + 1}
    return None
