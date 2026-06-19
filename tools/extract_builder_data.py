#!/usr/bin/env python3
"""
tools/extract_builder_data.py — Build the team-builder's static data tables.

Parses the Unbound / CFRU source data into three JSON files the team builder
reads at runtime (Phase 1 of the team-builder feature):

  data/moves.json       move_id -> {name, type, power, accuracy, pp, split,
                                    priority, effect}
  data/type_chart.json  attacking_type -> {defending_type: multiplier}
                        (only entries that differ from the 1.0 default)
  data/learnsets.json   species_id -> {level_up: [[level, move_id], ...],
                                       egg / tm / tutor: [move_id, ...]}

This mirrors the project's existing derived-data approach (the *_from_rom.json
tables and the bundled .h / .c game-data files): we commit the small JSON
outputs and this script, not the bulky game source.

Sources (pass --src to a directory holding these, default /tmp/builder_src):
  type_tables.h           gTypeEffectiveness matrix
  battle_moves.c          gBattleMoves (power/type/accuracy/pp/split/...)
  level_up_learnsets.c    per-species level-up movesets + the pointer table
  Egg_Moves.c             gEggMoves
  tm_compatibility/*      one "<n> - <Move>.txt" per TM, listing species
  tutor_compatibility/*   one "<n> - <Move>.txt" per tutor, listing species

The MOVE_* / SPECIES_* name->id maps come from the repo's own moves.h /
species.h, so ids line up with everything else the bank already uses.

Run: python tools/extract_builder_data.py [--src DIR] [--repo DIR]
"""

import argparse
import json
import re
import unicodedata
from pathlib import Path

MUL = {
    "TYPE_MUL_SUPER_EFFECTIVE": 2.0,
    "TYPE_MUL_NORMAL": 1.0,
    "TYPE_MUL_NOT_EFFECTIVE": 0.5,
    "TYPE_MUL_NO_EFFECT": 0.0,
}


def parse_defines(path: Path, prefix: str) -> dict:
    """#define PREFIX_NAME 0x.. / decimal  ->  {NAME: id} (NAME without prefix)."""
    out = {}
    pat = re.compile(rf"#define\s+{prefix}_(\w+)\s+(0x[0-9a-fA-F]+|\d+)")
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = pat.match(line.strip())
        if m:
            val = m.group(2)
            out[m.group(1)] = int(val, 16) if val.lower().startswith("0x") else int(val)
    return out


def _norm(token: str) -> str:
    """Display/define name -> comparable token: strip diacritics, drop
    non-alphanumerics, upper-case. 'Power-Up Punch' -> 'POWERUPPUNCH';
    'Façade' -> 'FACADE' (matches MOVE_FACADE)."""
    decomposed = unicodedata.normalize("NFKD", token)
    ascii_only = "".join(c for c in decomposed if not unicodedata.combining(c))
    return re.sub(r"[^A-Za-z0-9]", "", ascii_only).upper()


# ── type chart ───────────────────────────────────────────────────────────────

def extract_type_chart(src: Path) -> dict:
    text = (src / "type_tables.h").read_text(encoding="utf-8", errors="ignore")
    chart = {}
    # Each attacker block: [TYPE_X]= { ...rows... }
    for atk, body in re.findall(r"\[TYPE_(\w+)\]\s*=\s*\{(.*?)\}", text, re.DOTALL):
        rows = {}
        for deff, mul in re.findall(r"\[TYPE_(\w+)\]\s*=\s*(TYPE_MUL_\w+)", body):
            v = MUL[mul]
            if v != 1.0:                       # 1.0 is the implicit default
                rows[deff.title()] = v
        if rows:
            chart[atk.title()] = rows
    return chart


# ── moves ────────────────────────────────────────────────────────────────────

def extract_moves(src: Path, move_ids: dict, display_names: dict) -> dict:
    text = (src / "battle_moves.c").read_text(encoding="utf-8", errors="ignore")
    out = {}
    skipped = 0
    for name, body in re.findall(r"\[MOVE_(\w+)\]\s*=\s*\{(.*?)\}", text, re.DOTALL):
        mid = move_ids.get(name)
        if mid is None or mid == 0:
            skipped += 1
            continue

        def field(key, default=None):
            m = re.search(rf"\.{key}\s*=\s*([^,\n}}]+)", body)
            return m.group(1).strip() if m else default

        def num(key, default=0):
            v = field(key)
            if v is None:
                return default
            try:
                return int(v, 0)
            except ValueError:
                return default

        out[mid] = {
            "name": display_names.get(mid, name.title()),
            "type": (field("type") or "TYPE_MYSTERY").replace("TYPE_", "").title(),
            "power": num("power"),
            "accuracy": num("accuracy"),
            "pp": num("pp"),
            "split": (field("split") or "SPLIT_STATUS").replace("SPLIT_", "").title(),
            "priority": num("priority"),
            "effect": (field("effect") or "").replace("EFFECT_", ""),
        }
    if skipped:
        print(f"  moves: skipped {skipped} entries with no id (MOVE_NONE / unknown)")
    return out


# ── descriptions (attack_descriptions.string / ability_descriptions.string) ──

def _unescape_string(text: str) -> str:
    """CFRU .string text -> plain: literal \\n / \\l / \\p are line separators,
    \\e is é (Pok\\emon), escaped quotes drop their backslash."""
    text = text.replace("\\n", " ").replace("\\l", " ").replace("\\p", " ")
    text = text.replace("\\e", "é").replace('\\"', '"')
    return re.sub(r"\s+", " ", text).strip()


def parse_string_descs(path: Path) -> dict:
    """Parse a CFRU .string file -> {org_label: text}. Consecutive #org lines
    share the body that follows. #ifdef FROSTBITE blocks take the frostbite
    branch (Unbound 2.1 replaced freeze with frostbite)."""
    out, pending, body = {}, [], []
    in_ifdef, in_else = False, False

    def flush():
        nonlocal pending, body
        if pending and body:
            text = _unescape_string(" ".join(body))
            for label in pending:
                out[label] = text
        pending, body = [], []

    for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        ln = raw_line.strip()
        if ln.startswith("#org "):
            m = re.match(r"#org\s+@(\w+)", ln)
            if m:
                if body:                 # previous block ended
                    flush()
                pending.append(m.group(1))
            continue
        if ln.startswith("#ifdef"):
            in_ifdef, in_else = True, False
            continue
        if ln.startswith("#else"):
            in_else = True
            continue
        if ln.startswith("#endif"):
            in_ifdef, in_else = False, False
            continue
        if ln.startswith(("#include", "//")) or not ln:
            continue
        if in_ifdef and in_else:
            continue                     # keep the FROSTBITE branch, drop #else
        body.append(ln)
    flush()
    return out


_DESC_LABEL_PREFIXES = ("DESC_", "gText_AbilityDescription_")


def _desc_key(label: str) -> str:
    for p in _DESC_LABEL_PREFIXES:
        if label.startswith(p):
            return label[len(p):]
    return label


def attach_move_descs(src: Path, moves: dict, move_norm: dict) -> int:
    f = src / "attack_descriptions.string"
    if not f.exists():
        return 0
    n = 0
    for label, text in parse_string_descs(f).items():
        mid = move_norm.get(_norm(_desc_key(label)))
        if mid in moves:
            moves[mid]["desc"] = text
            n += 1
    return n


def extract_ability_descs(src: Path, repo: Path) -> dict:
    """ability display name -> description, matched through abilities.txt."""
    f = src / "ability_descriptions.string"
    if not f.exists():
        return {}
    names = {}
    for line in (repo / "data" / "abilities.txt").read_text(
            encoding="utf-8", errors="ignore").splitlines():
        if ":" in line:
            l, r = line.split(":", 1)
            if l.strip().isdigit() and r.strip():
                names[_norm(r)] = r.strip()
    out = {}
    for label, text in parse_string_descs(f).items():
        nm = names.get(_norm(_desc_key(label)))
        if nm:
            out[nm] = text
    return out


# ── learnsets ────────────────────────────────────────────────────────────────

def extract_level_up(src: Path, species_ids: dict, move_ids: dict) -> dict:
    text = (src / "level_up_learnsets.c").read_text(encoding="utf-8", errors="ignore")
    # 1) each named moveset array -> [(level, move_id), ...]
    arrays = {}
    for arr_name, body in re.findall(
            r"struct LevelUpMove\s+(\w+)\[\]\s*=\s*\{(.*?)\};", text, re.DOTALL):
        moves = []
        for lvl, mv in re.findall(r"LEVEL_UP_MOVE\(\s*(\d+)\s*,\s*MOVE_(\w+)\s*\)", body):
            mid = move_ids.get(mv)
            if mid:
                moves.append([int(lvl), mid])
        arrays[arr_name] = moves
    # 2) pointer table: [SPECIES_X] = sXLearnset,
    out = {}
    for sp, arr_name in re.findall(r"\[SPECIES_(\w+)\]\s*=\s*(\w+)\s*,", text):
        sid = species_ids.get(sp)
        if sid and arr_name in arrays and arrays[arr_name]:
            out[sid] = arrays[arr_name]
    return out


def extract_egg(src: Path, species_ids: dict, move_ids: dict) -> dict:
    text = (src / "Egg_Moves.c").read_text(encoding="utf-8", errors="ignore")
    out = {}
    for sp, body in re.findall(r"egg_moves\(\s*(\w+)\s*,(.*?)\)", text, re.DOTALL):
        sid = species_ids.get(sp)
        if not sid:
            continue
        mids = [move_ids[mv] for mv in re.findall(r"MOVE_(\w+)", body) if mv in move_ids]
        if mids:
            out[sid] = sorted(set(mids))
    return out


def _extract_compat(folder: Path, species_ids: dict, move_norm: dict) -> dict:
    """Parse a tm_/tutor_ compatibility folder. Each file: a header naming the
    move, then one species token per line. Returns species_id -> [move_id]."""
    out = {}
    unknown_moves, unknown_species = set(), set()
    for f in sorted(folder.iterdir()):
        if not f.is_file():
            continue
        lines = f.read_text(encoding="utf-8", errors="ignore").splitlines()
        if not lines:
            continue
        # Header e.g. "TM28: Dig" or "Tutor 1: Fire Punch" -> the move name.
        header = lines[0].split(":", 1)
        if len(header) < 2:
            continue
        mid = move_norm.get(_norm(header[1]))
        if mid is None:
            unknown_moves.add(lines[0].strip())
            continue
        for ln in lines[1:]:
            tok = ln.strip()
            if not tok:
                continue
            sid = species_ids.get(tok)
            if sid is None:
                unknown_species.add(tok)
                continue
            out.setdefault(sid, set()).add(mid)
    if unknown_moves:
        print(f"  {folder.name}: {len(unknown_moves)} headers with no move id "
              f"(e.g. {sorted(unknown_moves)[:3]})")
    if unknown_species:
        print(f"  {folder.name}: {len(unknown_species)} unknown species tokens "
              f"(e.g. {sorted(unknown_species)[:3]})")
    return {sid: sorted(mids) for sid, mids in out.items()}


def build_learnsets(src, species_ids, move_ids, move_norm) -> dict:
    level_up = extract_level_up(src, species_ids, move_ids)
    egg = extract_egg(src, species_ids, move_ids)
    tm = _extract_compat(src / "tm_compatibility", species_ids, move_norm)
    tutor = _extract_compat(src / "tutor_compatibility", species_ids, move_norm)

    all_sids = set(level_up) | set(egg) | set(tm) | set(tutor)
    out = {}
    for sid in sorted(all_sids):
        out[sid] = {
            "level_up": level_up.get(sid, []),
            "egg": egg.get(sid, []),
            "tm": tm.get(sid, []),
            "tutor": tutor.get(sid, []),
        }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="/tmp/builder_src",
                    help="directory with the Unbound/CFRU source data")
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent),
                    help="repo root (for moves.h / species.h and the data/ output)")
    args = ap.parse_args()
    src, repo = Path(args.src), Path(args.repo)
    out_dir = repo / "data"

    move_ids = parse_defines(repo / "moves.h", "MOVE")
    species_ids = parse_defines(repo / "species.h", "SPECIES")
    move_norm = {_norm(name): mid for name, mid in move_ids.items()}
    print(f"id maps: {len(move_ids)} moves, {len(species_ids)} species")

    # Display names from the bank's existing ROM extraction (move_id -> "Dig").
    display = {}
    mt = out_dir / "move_table_from_rom.json"
    if mt.exists():
        for m in json.loads(mt.read_text())["moves"]:
            display[m["move_id"]] = m["name"]

    type_chart = extract_type_chart(src)
    print(f"type_chart: {len(type_chart)} attacking types")
    moves = extract_moves(src, move_ids, display)
    print(f"moves: {len(moves)} battle moves")
    n_desc = attach_move_descs(src, moves, move_norm)
    print(f"move descriptions attached: {n_desc}")
    ability_descs = extract_ability_descs(src, repo)
    print(f"ability descriptions: {len(ability_descs)}")
    learnsets = build_learnsets(src, species_ids, move_ids, move_norm)
    print(f"learnsets: {len(learnsets)} species")

    (out_dir / "type_chart.json").write_text(
        json.dumps(type_chart, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "moves.json").write_text(
        json.dumps({str(k): v for k, v in sorted(moves.items())},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "learnsets.json").write_text(
        json.dumps({str(k): v for k, v in sorted(learnsets.items())},
                   ensure_ascii=False), encoding="utf-8")
    if ability_descs:
        (out_dir / "ability_descriptions.json").write_text(
            json.dumps(dict(sorted(ability_descs.items())),
                       ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote data/type_chart.json, data/moves.json, data/learnsets.json"
          + (", data/ability_descriptions.json" if ability_descs else ""))


if __name__ == "__main__":
    main()
