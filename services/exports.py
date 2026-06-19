"""
services/exports.py — Evolution-table loading + the two Excel exports.
Extracted verbatim from app.py (phase 7a). The evo-table cache is rebound here
(so it is intentionally NOT re-exported by value from app.py).
"""

import json
import re

from core.paths import BASE_DIR
from core.state import session
from save.binary import find_active_sections

# ---------------------------------------------------------------------------
# Evolution table loader
# ---------------------------------------------------------------------------
_evo_table_cache = None

def load_evo_table():
    global _evo_table_cache
    if _evo_table_cache is not None:
        return _evo_table_cache

    base = BASE_DIR
    evo_c     = base / "Evolution Table.c"
    species_h = base / "species.h"

    if not evo_c.exists() or not species_h.exists():
        _evo_table_cache = {}
        return _evo_table_cache

    # Parse species defines
    species_defs = {}
    for line in species_h.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = re.match(r'#define\s+(\w+)\s+(0x[0-9a-fA-F]+|\d+)', line)
        if m:
            species_defs[m.group(1)] = int(m.group(2), 16) if m.group(2).startswith('0x') else int(m.group(2))

    # Parse items defines
    items_h = base / "items.h"
    item_defs = {}
    if items_h.exists():
        for line in items_h.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = re.match(r'#define\s+(\w+)\s+(0x[0-9a-fA-F]+|\d+)', line)
            if m:
                item_defs[m.group(1)] = int(m.group(2), 16) if m.group(2).startswith('0x') else int(m.group(2))

    # Parse moves defines (for EVO_MOVE param names)
    moves_h = base / "moves.h"
    move_defs = {}
    if moves_h.exists():
        for line in moves_h.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = re.match(r'#define\s+(\w+)\s+(0x[0-9a-fA-F]+|\d+)', line)
            if m:
                move_defs[m.group(1)] = int(m.group(2), 16) if m.group(2).startswith('0x') else int(m.group(2))

    EVO_METHOD_TEMPLATES = {
        "EVO_LEVEL": "Level {param}",
        "EVO_LEVEL_DAY": "Level {param} (day)",
        "EVO_LEVEL_NIGHT": "Level {param} (night)",
        "EVO_LEVEL_ATK_GT_DEF": "Level {param} (ATK>DEF)",
        "EVO_LEVEL_ATK_EQ_DEF": "Level {param} (ATK=DEF)",
        "EVO_LEVEL_ATK_LT_DEF": "Level {param} (DEF>ATK)",
        "EVO_LEVEL_HOLD_ITEM": "Level {param} holding {item}",
        "EVO_MALE_LEVEL": "Level {param} (male)",
        "EVO_FEMALE_LEVEL": "Level {param} (female)",
        "EVO_ITEM": "Use {item}",
        "EVO_ITEM_NIGHT": "Use {item} (night)",
        "EVO_ITEM_HOLD_ITEM": "Use item holding {item}",
        "EVO_HOLD_ITEM_NIGHT": "Level up holding {item} (night)",
        "EVO_HOLD_ITEM_DAY": "Level up holding {item} (day)",
        "EVO_TRADE": "Trade",
        "EVO_TRADE_ITEM": "Trade holding {item}",
        "EVO_FRIENDSHIP": "High friendship",
        "EVO_FRIENDSHIP_DAY": "High friendship (day)",
        "EVO_FRIENDSHIP_NIGHT": "High friendship (night)",
        "EVO_MOVE": "Know move: {param_name}",
        "EVO_MOVE_TYPE": "Know {param_name}-type move",
        "EVO_SPECIFIC_MON_IN_PARTY": "With {param_name} in party",
        "EVO_TYPE_IN_PARTY": "Level with {param_name}-type in party",
        "EVO_OTHER_PARTY_MON": "Level with {param_name} in party",
        "EVO_BEAUTY": "High beauty",
        "EVO_ITEM_LOCATION": "Use {item} (specific location)",
        "EVO_DAMAGE_LOCATION": "Level up (specific location)",
        "EVO_MAP": "Level up on specific map",
        "EVO_LEVEL_SPECIFIC_TIME_RANGE": "Level {param} (specific time)",
        "EVO_LEVEL_CASCOON": "Level {param}",
        "EVO_LEVEL_SILCOON": "Level {param}",
        "EVO_LEVEL_NINJASK": "Level {param}",
        "EVO_LEVEL_SHEDINJA": "Level {param} (shed)",
        "EVO_MOVE_MALE": "Know move: {param_name} (male)",
        "EVO_MOVE_FEMALE": "Know move: {param_name} (female)",
        "EVO_NATURE_HIGH": "Level {param} (nature↑)",
        "EVO_NATURE_LOW": "Level {param} (nature↓)",
        "EVO_RAINY_FOGGY_OW": "Level up in rain/fog",
        "EVO_CRITICAL_HIT": "Land a critical hit",
    }

    evo_c_text = evo_c.read_text(encoding="utf-8", errors="ignore")
    evo_table = {}  # species_id -> list of {method, param, target_id, target_name, description}

    section_re  = re.compile(r'(?=\[\w+\]\s*=\s*\{)')
    evo_tuple_re = re.compile(r'\{(EVO_\w+),\s*([^,]+),\s*(SPECIES_\w+),\s*([^}]*)\}')

    db = session.get("db") or {}
    species_names = db.get('species', {})
    item_names    = db.get('items', {})

    for sec in re.split(section_re, evo_c_text):
        label_m = re.match(r'\[(\w+)\]\s*=\s*\{', sec)
        if not label_m: continue
        sid = species_defs.get(label_m.group(1))
        if sid is None: continue

        evos = []
        for e in evo_tuple_re.finditer(sec):
            method    = e.group(1).strip()
            param_raw = e.group(2).strip()
            target    = species_defs.get(e.group(3).strip())
            if not target or method in ('EVO_MEGA', 'EVO_GIGANTAMAX'): continue

            # Resolve param
            param = 0
            try:
                param = int(param_raw, 16) if param_raw.startswith('0x') else int(param_raw)
            except ValueError:
                param = species_defs.get(param_raw) or item_defs.get(param_raw) or 0

            # Build description
            tmpl = EVO_METHOD_TEMPLATES.get(method, method.replace("EVO_","").replace("_"," ").title())
            # The 4th field (e.group(4)) is the item for HOLD_ITEM methods
            item_raw = e.group(4).strip() if e.lastindex >= 4 else ''
            if item_raw and item_raw != '0' and 'ITEM_' in item_raw:
                item_id = item_defs.get(item_raw, 0)
                item_name_str = item_names.get(item_id, item_raw.replace('ITEM_','').replace('_',' ').title())
            else:
                item_name_str = item_names.get(
                    item_defs.get(param_raw, param), param_raw.replace('ITEM_','').replace('_',' ').title()
                )
            # param_name depends on method: moves for EVO_MOVE*, types for TYPE, species otherwise
            if 'MOVE' in method:
                move_id = move_defs.get(param_raw, param)
                move_names = db.get('moves', {})
                param_name_str = move_names.get(move_id,
                    param_raw.replace('MOVE_','').replace('_',' ').title())
            elif 'TYPE' in method:
                param_name_str = param_raw.replace('TYPE_','').replace('_',' ').title()
            else:
                param_name_str = species_names.get(param,
                    param_raw.replace('SPECIES_','').replace('_',' ').title())
            desc = (tmpl
                .replace('{param}', str(param))
                .replace('{item}', item_name_str)
                .replace('{param_name}', param_name_str))

            evos.append({
                'method':      method,
                'param':       param,
                'target_id':   target,
                'target':      species_names.get(target, f'#{target}'),
                'desc':        desc,
            })

        if evos:
            evo_table[sid] = evos

    _evo_table_cache = evo_table
    print(f"  Evo table loaded: {len(evo_table)} species with evolutions")
    return evo_table


# ---------------------------------------------------------------------------
# Excel export (reuses save_reader.py)
# ---------------------------------------------------------------------------
def run_excel_export(data):
    """Generate xlsx and return as bytes."""
    import save_reader as sr
    import io, tempfile, os

    db = session['db']

    db_species   = db.get('species', {})
    db_items     = db.get('items', {})
    db_moves     = db.get('moves', {})
    db_abilities = db.get('abilities', {})
    db_ability_m = db.get('ability_meta', {})
    db_gender    = db.get('gender', {})
    db_move_pp   = {}
    db_growth    = db.get('growth', {})

    party_mons = sr.read_party(data, db_species, db_items, db_moves,
                                db_abilities, db_ability_m, db_gender, db_move_pp, db_growth)
    pc_mons    = sr.read_pc(data, db_species, db_items, db_moves,
                             db_abilities, db_ability_m, db_gender, db_move_pp, db_growth)
    all_mons   = party_mons + pc_mons

    # write_xlsx writes to a file path, so use a temp file
    with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as f:
        tmp_path = f.name
    try:
        sr.write_xlsx(all_mons, tmp_path, 'save_export')
        with open(tmp_path, 'rb') as f:
            return f.read()
    finally:
        try: os.unlink(tmp_path)
        except: pass


def run_evo_export(data):
    """Generate evolution checker xlsx and return as bytes."""
    import sys, io, tempfile, os
    # Temporarily add app dir to path so evo checker can find its siblings
    app_dir = str(BASE_DIR)
    if app_dir not in sys.path:
        sys.path.insert(0, app_dir)
    import unbound_evo_checker as ec

    db = session['db']
    db_species = db.get('species', {})
    db_items   = db.get('items', {})
    db_moves   = db.get('moves', {})
    db_growth  = db.get('growth', {})
    db_gender  = db.get('gender', {})

    base = BASE_DIR
    evo_c     = base / "Evolution Table.c"
    species_h = base / "species.h"
    items_h   = base / "items.h"
    moves_h   = base / "moves.h"

    evo_table, item_by_id, species_defs = ec.load_evolution_table(
        str(evo_c), str(species_h), str(items_h), str(moves_h)
    )

    party = ec.read_party(data, db_species, db_growth, db_gender)
    pc    = ec.read_pc(data, db_species, db_growth, db_gender)
    rows  = ec.build_evo_rows(party + pc, evo_table, db_species, db_moves)

    # Filter to only evolutions we don't already have caught in the dex
    try:
        dex_species = json.load(open(BASE_DIR / "static" / "dex_species.json", encoding="utf-8"))
        sid_to_national = {int(k): v["national"] for k, v in dex_species.items()}

        sections = find_active_sections(data)
        sec1 = sections[1]["offset"]
        DEX_CAUGHT_OFF, DEX_FLAG_SIZE = 0x38D, 0x7D
        caught_bytes = data[sec1 + DEX_CAUGHT_OFF : sec1 + DEX_CAUGHT_OFF + DEX_FLAG_SIZE]
        caught_nationals = set()
        for bi, byte in enumerate(caught_bytes):
            if byte == 0: continue
            for bit in range(8):
                if byte & (1 << bit):
                    caught_nationals.add(bi * 8 + bit + 1)

        def any_target_uncaught(row_species_id):
            for evo in evo_table.get(row_species_id, []):
                nat = sid_to_national.get(evo["target_id"])
                if nat and nat not in caught_nationals:
                    return True
            return False

        # Rebuild rows keeping only entries whose evolution target isn't caught
        filtered = []
        for row in rows:
            # Find species_id from the mon's species name
            sid = next((s for s, evos in evo_table.items()
                        if db_species.get(s) == row["species"]), None)
            if sid is None:
                filtered.append(row)
                continue
            # Find target_id for this specific evo row
            target_nat = None
            for evo in evo_table.get(sid, []):
                if db_species.get(evo["target_id"]) == row["evolves_to"]:
                    target_nat = sid_to_national.get(evo["target_id"])
                    break
            if target_nat is None or target_nat not in caught_nationals:
                filtered.append(row)
        rows = filtered
    except Exception as e:
        import traceback; traceback.print_exc()
        # If filtering fails, fall back to all rows

    with tempfile.NamedTemporaryFile(suffix='.xlsx', delete=False) as f:
        tmp_path = f.name
    try:
        ec.write_xlsx(rows, tmp_path, 'save_export')
        with open(tmp_path, 'rb') as f:
            return f.read()
    finally:
        try: os.unlink(tmp_path)
        except: pass
