"""
services/teambuilder.py — Showdown-paste parsing, strict legality, type coverage.

Phase 2 of the team builder. This module is PURE, READ-ONLY logic: it parses a
Pokémon Showdown paste, decides whether each set is a legal Unbound build, and
computes type coverage. It has no path that writes a save — the builder is an
advisory planning tool, so Rule 1 (conservation) holds by construction.

Legality is STRICT: a set is rejected unless the species can legally learn all
four moves, the ability is one of its slots, EVs/IVs/level/nature/item are all
valid. Move legality counts the whole pre-evolution chain (a move legal on Gible
is legal on Garchomp), via ancestors parsed from Evolution Table.c.

The ownership checklist (what you have vs. what you need) is Phase 3; it builds
on top of this. Nothing here touches the loaded save.
"""

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from core.jsonio import _atomic_write_json
from core.paths import BASE_DIR, DO_NOT_DELETE_DIR
from save.parse import NATURES, find_data_dir

STATS = ("hp", "atk", "def", "spa", "spd", "spe")
# Showdown stat tokens -> our keys.
_STAT_ALIAS = {"hp": "hp", "atk": "atk", "def": "def", "spa": "spa", "spd": "spd",
               "spe": "spe", "spatk": "spa", "spdef": "spd", "speed": "spe"}
EV_TOTAL_MAX = 510
EV_STAT_MAX = 252


def _data_dir() -> Path:
    return find_data_dir() or (BASE_DIR / "data")


def _norm(s: str) -> str:
    """Comparable key: strip diacritics + all non-alphanumerics, lower-case.
    'Mr. Mime' -> 'mrmime'; 'Landorus-Therian' -> 'landorustherian'. Gender
    symbols become letters so the game's 'Nidoran♀' meets Showdown's
    'Nidoran-F' at the same key ('nidoranf')."""
    s = s.replace("♀", "f").replace("♂", "m")
    d = unicodedata.normalize("NFKD", s)
    a = "".join(c for c in d if not unicodedata.combining(c))
    return re.sub(r"[^A-Za-z0-9]", "", a).lower()


# ── data loading (cached) ────────────────────────────────────────────────────

@lru_cache(maxsize=1)
def _moves() -> dict:
    raw = json.loads((_data_dir() / "moves.json").read_text(encoding="utf-8"))
    return {int(k): v for k, v in raw.items()}

@lru_cache(maxsize=1)
def _move_index() -> dict:
    """Normalised move name -> id. Built from BOTH the moves.h constant names
    (authoritative, complete) and the JSON display names, because the ROM display
    strings are length-capped and truncate long names (e.g. MOVE_BANEFULBUNKER
    ships as 'Baneful Bunk'). Indexing both makes either spelling resolve."""
    idx = {}
    # Display names first; moves.h constants layered on top (and win on conflict).
    for mid, m in _moves().items():
        idx.setdefault(_norm(m["name"]), mid)
    moves_h = BASE_DIR / "moves.h"
    if moves_h.exists():
        for line in moves_h.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = re.match(r"#define\s+MOVE_(\w+)\s+(0x[0-9a-fA-F]+|\d+)", line.strip())
            if m:
                mid = int(m.group(2), 0)
                if mid in _moves():
                    idx[_norm(m.group(1))] = mid
    return idx


def _resolve_move(name: str):
    """Move name (display or full) -> id, tolerating Showdown's 'Hidden Power
    [Type]' bracketed form and the ROM's truncated names."""
    mid = _move_index().get(_norm(name))
    if mid is None:
        mid = _move_index().get(_norm(re.sub(r"\s*\[.*?\]", "", name)))
    return mid

@lru_cache(maxsize=1)
def _chart() -> dict:
    return json.loads((_data_dir() / "type_chart.json").read_text(encoding="utf-8"))

@lru_cache(maxsize=1)
def _learnsets() -> dict:
    raw = json.loads((_data_dir() / "learnsets.json").read_text(encoding="utf-8"))
    return {int(k): v for k, v in raw.items()}

@lru_cache(maxsize=1)
def _species_types() -> dict:
    raw = json.loads((BASE_DIR / "static" / "species_types.json").read_text(encoding="utf-8"))
    return {int(k): v for k, v in raw.items()}

@lru_cache(maxsize=1)
def _species_defs() -> dict:
    """SPECIES_* define name -> id, from the repo's species.h."""
    defs = {}
    species_h = BASE_DIR / "species.h"
    if species_h.exists():
        for line in species_h.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = re.match(r"#define\s+SPECIES_(\w+)\s+(0x[0-9a-fA-F]+|\d+)", line.strip())
            if m:
                defs[m.group(1)] = int(m.group(2), 0)
    return defs


# CFRU form-suffix tokens -> the name Showdown uses for them. (Unown's letter
# forms are excluded below: UNOWN_A is the letter A, not an Alolan form.)
_FORM_TOKEN_NAMES = {"A": "Alola", "G": "Galar", "GIGA": "Gmax"}


def _pretty_form_name(define_name: str) -> str:
    """SPECIES_* define -> Showdown-style display name: SANDSHREW_A ->
    'Sandshrew-Alola', CHARIZARD_MEGA_X -> 'Charizard-Mega-X',
    TORNADUS_THERIAN -> 'Tornadus-Therian'."""
    parts = define_name.split("_")
    if (len(parts) > 1 and parts[-1] in _FORM_TOKEN_NAMES
            and not define_name.startswith("UNOWN")):
        parts[-1] = _FORM_TOKEN_NAMES[parts[-1]]
    return "-".join(p.title() for p in parts)


@lru_cache(maxsize=1)
def _species_index() -> dict:
    """Display name -> species id. On a name shared by several forms (megas, regional
    dupes), keep the LOWEST id — the base species a trainer actually owns. The
    species.h define names (and their Showdown-style spellings) are layered on as
    aliases for keys the display names don't cover, which is what lets form names
    resolve to the right id: 'Aerodactyl-Mega' -> SPECIES_AERODACTYL_MEGA,
    'Vulpix-Alola' -> SPECIES_VULPIX_A (the display name for both is the base
    name, and without the alias the '-' fallback silently hit the base id)."""
    idx = {}
    path = _data_dir() / "pokemon.txt"
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if ":" not in line:
            continue
        left, name = line.split(":", 1)
        if not left.strip().isdigit():
            continue
        sid, key = int(left.strip()), _norm(name)
        if key and (key not in idx or sid < idx[key]):
            idx[key] = sid
    for name, sid in _species_defs().items():
        idx.setdefault(_norm(name), sid)
        idx.setdefault(_norm(_pretty_form_name(name)), sid)
    return idx


# Battle-only form suffixes: you never OWN one of these in a box — you own the
# base and the form happens in battle (mega stone / primal orb / dynamax).
_BATTLE_FORM_SUFFIXES = ("_MEGA", "_MEGA_X", "_MEGA_Y", "_PRIMAL", "_GIGA")


@lru_cache(maxsize=1)
def _form_base() -> dict:
    """Battle-only form id -> base species id (AERODACTYL_MEGA -> AERODACTYL)."""
    defs = _species_defs()
    out = {}
    for name, sid in defs.items():
        for suf in _BATTLE_FORM_SUFFIXES:
            if name.endswith(suf) and name[: -len(suf)] in defs:
                out[sid] = defs[name[: -len(suf)]]
                break
    return out

@lru_cache(maxsize=1)
def _ability_descs() -> dict:
    """normalised ability name -> short description (where the data has one)."""
    path = _data_dir() / "ability_descriptions.json"
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {_norm(k): v for k, v in raw.items()}


@lru_cache(maxsize=1)
def _ability_index() -> dict:
    """species id -> set of legal ability names (slot 1/2/hidden), normalised."""
    dd = _data_dir()
    ab_names = {}
    for line in (dd / "abilities.txt").read_text(encoding="utf-8", errors="ignore").splitlines():
        if ":" in line:
            l, r = line.split(":", 1)
            if l.strip().isdigit():
                ab_names[int(l.strip())] = r.strip()
    meta = json.loads((dd / "species_abilities_meta.json").read_text(encoding="utf-8"))
    out = {}
    for sid, m in meta.items():
        if not str(sid).isdigit():
            continue
        ids = [m.get("ability_1_id"), m.get("ability_2_id"), m.get("hidden_ability_id")]
        out[int(sid)] = {_norm(ab_names[i]): ab_names[i] for i in ids if i and i in ab_names}
    return out

@lru_cache(maxsize=1)
def _item_index() -> dict:
    """item name -> id (normalised), for validating a set's held item. The items.h
    constant names are layered on as aliases — the ROM display list is incomplete
    for newer items (e.g. ITEM_AERODACTYLITE is missing from items.txt)."""
    idx = {}
    path = _data_dir() / "items.txt"
    if path.exists():
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if ":" in line:
                l, r = line.split(":", 1)
                if l.strip().isdigit() and r.strip():
                    idx[_norm(r)] = int(l.strip())
    items_h = BASE_DIR / "items.h"
    if items_h.exists():
        for line in items_h.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = re.match(r"#define\s+ITEM_(\w+)\s+(0x[0-9a-fA-F]+|\d+)", line.strip())
            if m:
                idx.setdefault(_norm(m.group(1)), int(m.group(2), 0))
    return idx

@lru_cache(maxsize=1)
def _ancestors_map() -> dict:
    """species id -> set of all pre-evolution ids, from Evolution Table.c."""
    evo_c = BASE_DIR / "Evolution Table.c"
    species_h = BASE_DIR / "species.h"
    if not evo_c.exists() or not species_h.exists():
        return {}
    defs = {}
    for line in species_h.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = re.match(r"#define\s+(\w+)\s+(0x[0-9a-fA-F]+|\d+)", line)
        if m:
            defs[m.group(1)] = int(m.group(2), 0)
    text = evo_c.read_text(encoding="utf-8", errors="ignore")
    forward = {}   # source id -> {target ids}
    tuple_re = re.compile(r"\{(EVO_\w+),\s*[^,]+,\s*(SPECIES_\w+),\s*[^}]+\}")
    for section in re.split(r"(?=\[\w+\]\s*=\s*\{)", text):
        lab = re.match(r"\[(\w+)\]\s*=\s*\{", section)
        if not lab:
            continue
        sid = defs.get(lab.group(1))
        if sid is None:
            continue
        for e in tuple_re.finditer(section):
            if e.group(1) in ("EVO_MEGA", "EVO_GIGANTAMAX"):
                continue
            t = defs.get(e.group(2))
            if t:
                forward.setdefault(sid, set()).add(t)
    # invert to direct pre-evos, then take the transitive closure
    pre = {}
    for src, targets in forward.items():
        for t in targets:
            pre.setdefault(t, set()).add(src)
    out = {}
    for sid in set(pre) | set(forward):
        seen, stack = set(), list(pre.get(sid, ()))
        while stack:
            p = stack.pop()
            if p in seen:
                continue
            seen.add(p)
            stack.extend(pre.get(p, ()))
        out[sid] = seen
    return out


@lru_cache(maxsize=None)
def legal_pool(species_id: int) -> frozenset:
    """All move ids the species can legally know — its own learnset plus every
    pre-evolution's (level-up + egg + TM + tutor). A battle-only form (mega/
    primal) also inherits its base form's pool: the mega IS the owned base mon
    mid-battle, and the ROM tables often only carry its level-up list."""
    learn = _learnsets()
    ids = {species_id}
    base = _form_base().get(species_id)
    if base:
        ids.add(base)
    for s in list(ids):
        ids |= _ancestors_map().get(s, set())
    pool = set()
    for sid in ids:
        ls = learn.get(sid)
        if not ls:
            continue
        pool.update(m for _lvl, m in ls["level_up"])
        pool.update(ls["egg"])
        pool.update(ls["tm"])
        pool.update(ls["tutor"])
    return frozenset(pool)


# ── Showdown paste parsing ───────────────────────────────────────────────────

_HEADER_RE = re.compile(
    r"^(?:(?P<nick>.+?)\s*\()?"          # optional "Nickname ("
    r"(?P<species>[^()@]+?)"             # species
    r"(?:\)\s*)?"                        # optional ")"
    r"(?:\(\s*(?P<gender>[MF])\s*\)\s*)?"  # optional (M)/(F)
    r"(?:@\s*(?P<item>.+))?$")           # optional "@ Item"


def _parse_member(block: str) -> dict:
    lines = [ln.rstrip() for ln in block.splitlines() if ln.strip()]
    if not lines:
        return {}
    member = {"nickname": None, "species": None, "species_id": None, "gender": None,
              "item": None, "item_id": None, "ability": None, "level": 100,
              "shiny": False, "nature": None, "evs": {}, "ivs": {}, "moves": [],
              "move_ids": [], "tera_type": None, "raw": block.strip()}

    h = _HEADER_RE.match(lines[0])
    if h:
        member["nickname"] = (h.group("nick") or "").strip() or None
        member["species"] = (h.group("species") or "").strip()
        member["gender"] = h.group("gender")
        if h.group("item"):
            member["item"] = h.group("item").strip()
        # 'Garchomp (M) @ Item' (gender, no nickname): the regex reads the species
        # into nick and the gender letter into species — swap them back.
        if member["species"] in ("M", "F") and member["nickname"]:
            member["gender"] = member["species"]
            member["species"] = member["nickname"]
            member["nickname"] = None

    for ln in lines[1:]:
        if ln.startswith("-"):
            mv = ln[1:].strip()
            # Hidden Power [Type] / move with a desc in brackets: keep the move name.
            member["moves"].append(mv)
            continue
        if ":" not in ln:
            if ln.lower().endswith("nature"):
                member["nature"] = ln[:-6].strip()
            continue
        key, val = (s.strip() for s in ln.split(":", 1))
        kl = key.lower()
        if kl == "ability":
            member["ability"] = val
        elif kl == "level":
            try: member["level"] = int(val)
            except ValueError: pass
        elif kl == "shiny":
            member["shiny"] = val.strip().lower() in ("yes", "true")
        elif kl in ("evs", "ivs"):
            spread = {}
            for part in val.split("/"):
                m = re.match(r"(\d+)\s+(\w+)", part.strip())
                if m and _STAT_ALIAS.get(m.group(2).lower()):
                    spread[_STAT_ALIAS[m.group(2).lower()]] = int(m.group(1))
            member[kl] = spread
        elif kl in ("tera type", "teratype"):
            member["tera_type"] = val

    # Resolve names -> ids (None when unresolved; legality reports it).
    member["species_id"] = _species_index().get(_norm(member["species"] or ""))
    if member["species_id"] is None and member["species"]:
        # Fall back to the base form before a Showdown form hyphen (Landorus-Therian).
        base = member["species"].split("-")[0]
        member["species_id"] = _species_index().get(_norm(base))
    if member["item"]:
        member["item_id"] = _item_index().get(_norm(member["item"]))
    for mv in member["moves"]:
        member["move_ids"].append(_resolve_move(mv))
    return member


def parse_showdown(text: str) -> list:
    """Parse a full paste into member dicts (split on blank lines)."""
    blocks = re.split(r"\n\s*\n", text.strip())
    return [m for b in blocks if (m := _parse_member(b))]


def format_showdown(mon: dict) -> str:
    """Render one owned mon (parsed-save shape) as a Showdown set, so a player can
    take their in-game team straight to Showdown / Poképaste."""
    name = mon.get("name") or mon.get("species") or "Pokemon"
    nick = mon.get("nick")
    head = f"{nick} ({name})" if nick and nick != name else name
    g = mon.get("gender")
    if g in ("M", "F"):
        head += f" ({g})"
    if mon.get("item"):
        head += f" @ {mon['item']}"
    lines = [head]
    if mon.get("ability") and mon["ability"] not in ("—", ""):
        lines.append(f"Ability: {mon['ability']}")
    if mon.get("level") and mon["level"] != 100:
        lines.append(f"Level: {mon['level']}")
    if mon.get("shiny"):
        lines.append("Shiny: Yes")
    evs = mon.get("evs") or {}
    ev_parts = [f"{evs[s]} {s.upper()}" for s in STATS if evs.get(s)]
    if ev_parts:
        lines.append("EVs: " + " / ".join(ev_parts))
    if mon.get("nature") and mon["nature"] not in ("—", ""):
        lines.append(f"{mon['nature']} Nature")
    ivs = mon.get("ivs") or {}
    iv_parts = [f"{ivs[s]} {s.upper()}" for s in STATS if s in ivs and ivs[s] != 31]
    if iv_parts:
        lines.append("IVs: " + " / ".join(iv_parts))
    for mv in mon.get("moves", []):
        if mv:
            lines.append(f"- {mv}")
    return "\n".join(lines)


# ── strict legality ──────────────────────────────────────────────────────────

def validate_member(member: dict) -> list:
    """Return a list of human-readable legality errors ([] == legal)."""
    errs = []
    sid = member.get("species_id")
    if sid is None:
        return [f"Unknown species: {member.get('species') or '(blank)'}"]

    lvl = member.get("level", 100)
    if not (1 <= lvl <= 100):
        errs.append(f"Level {lvl} is out of range (1–100)")

    if member.get("nature") and _norm(member["nature"]) not in {_norm(n) for n in NATURES}:
        errs.append(f"Unknown nature: {member['nature']}")

    ab = member.get("ability")
    if ab:
        legal_ab = _ability_index().get(sid, {})
        if _norm(ab) not in legal_ab:
            names = ", ".join(sorted(legal_ab.values())) or "(none on record)"
            errs.append(f"{member['species']} can't have ability '{ab}' (legal: {names})")

    if member.get("item") and member.get("item_id") is None:
        errs.append(f"Unknown item: {member['item']}")

    evs = member.get("evs", {})
    total = sum(evs.values())
    if total > EV_TOTAL_MAX:
        errs.append(f"EVs total {total} exceeds {EV_TOTAL_MAX}")
    for s, v in evs.items():
        if not (0 <= v <= EV_STAT_MAX):
            errs.append(f"EV {s.upper()} {v} out of range (0–{EV_STAT_MAX})")
    for s, v in member.get("ivs", {}).items():
        if not (0 <= v <= 31):
            errs.append(f"IV {s.upper()} {v} out of range (0–31)")

    pool = legal_pool(sid)
    for name, mid in zip(member["moves"], member["move_ids"]):
        if mid is None:
            errs.append(f"Unknown move: {name}")
        elif mid not in pool:
            errs.append(f"{member['species']} can't legally learn {name}")
    return errs


def validate_team(members: list) -> dict:
    """Per-member legality + an overall flag. Strict: any error => not legal."""
    results = []
    for m in members:
        e = validate_member(m)
        results.append({"species": m.get("species"), "nickname": m.get("nickname"),
                        "legal": not e, "errors": e})
    return {"legal": all(r["legal"] for r in results), "members": results}


# ── type coverage ────────────────────────────────────────────────────────────

def type_multiplier(atk_type: str, def_types: list) -> float:
    """Combined effectiveness of one attacking type against a (1- or 2-) type mon."""
    mult = 1.0
    for d in def_types:
        mult *= _chart().get(atk_type, {}).get(d, 1.0)
    return mult


def member_types(member: dict) -> list:
    return _species_types().get(member.get("species_id"), [])


def offensive_coverage(members: list) -> dict:
    """For each of the 18 defending types, the BEST multiplier any damaging move on
    the team reaches against a mon of that single type. Flags coverage holes."""
    moves = _moves()
    atk_types = set()
    for m in members:
        for mid in m.get("move_ids", []):
            mv = moves.get(mid)
            if mv and mv["split"] in ("Physical", "Special") and mv["power"] > 0:
                atk_types.add(mv["type"])
    best = {}
    for d in sorted(_all_types()):
        best[d] = max((type_multiplier(a, [d]) for a in atk_types), default=0.0)
    holes = [d for d, v in best.items() if v < 2.0]   # nothing hits it super-effectively
    return {"attacking_types": sorted(atk_types), "by_defending_type": best,
            "super_effective_holes": holes}


def defensive_summary(members: list) -> dict:
    """Per-member weaknesses/resistances + the team's shared weaknesses (an
    attacking type that's super-effective on many members is a soft spot)."""
    per, weak_counts = [], {}
    for m in members:
        types = member_types(m)
        weak, resist, immune = [], [], []
        for atk in sorted(_all_types()):
            mult = type_multiplier(atk, types)
            if mult >= 2.0:
                weak.append(atk); weak_counts[atk] = weak_counts.get(atk, 0) + 1
            elif mult == 0.0:
                immune.append(atk)
            elif mult < 1.0:
                resist.append(atk)
        per.append({"species": m.get("species"), "types": types,
                    "weak": weak, "resist": resist, "immune": immune})
    shared = sorted((a for a, c in weak_counts.items() if c >= 3),
                    key=lambda a: -weak_counts[a])
    return {"members": per, "shared_weaknesses": shared, "weak_counts": weak_counts}


@lru_cache(maxsize=1)
def _all_types() -> frozenset:
    t = set(_chart())
    for rows in _chart().values():
        t.update(rows)
    return frozenset(t)


# ── in-app editor support: catalogs + per-species legal options ───────────────
#
# The "Build a Team" editor doesn't invent a new format: it generates the same
# Showdown paste the textarea takes, but only OFFERS legal choices, so a user
# never has to learn the format (or Showdown) to design a team.

def editor_catalog() -> dict:
    """Everything the editor needs to populate pickers: the species list (dex
    order, plus battle/alt forms prettified from species.h), all item names,
    and the nature list."""
    dex = json.loads((BASE_DIR / "static" / "dex_species.json").read_text(encoding="utf-8"))
    rev_defs = {sid: name for name, sid in _species_defs().items()}
    species, label_seen = [], set()
    for k, v in sorted(dex.items(), key=lambda kv: kv[1]["national"]):
        sid, label = int(k), v["name"]
        # Two dex ids can share a display name (Sandshrew vs Alolan Sandshrew):
        # disambiguate the later one with its Showdown-style form name, so the
        # picker's choice round-trips to the right id through the paste.
        if _norm(label) in label_seen and sid in rev_defs:
            label = _pretty_form_name(rev_defs[sid])
        label_seen.add(_norm(label))
        species.append({"id": sid, "name": label})
    seen_ids = {s["id"] for s in species}
    # Forms only species.h knows (Aerodactyl-Mega, Vulpix-Alola, ...):
    # prettify the define name into the Showdown spelling.
    forms = []
    for name, sid in _species_defs().items():
        if sid in seen_ids or (sid not in _learnsets() and sid not in _ability_index()):
            continue
        pretty = _pretty_form_name(name)
        if _norm(pretty) in label_seen:
            continue
        forms.append({"id": sid, "name": pretty})
    forms.sort(key=lambda f: f["name"])
    items = sorted({v for v in _item_display_names().values()})
    return {"species": species + forms, "items": items, "natures": list(NATURES)}


@lru_cache(maxsize=1)
def _item_display_names() -> dict:
    """item id -> display name (items.txt where present, else a prettified
    items.h constant — the display list lacks newer items like mega stones)."""
    out = {}
    items_h = BASE_DIR / "items.h"
    if items_h.exists():
        for line in items_h.read_text(encoding="utf-8", errors="ignore").splitlines():
            m = re.match(r"#define\s+ITEM_(\w+)\s+(0x[0-9a-fA-F]+|\d+)", line.strip())
            if m:
                out[int(m.group(2), 0)] = " ".join(
                    p.title() for p in m.group(1).split("_"))
    path = _data_dir() / "items.txt"
    if path.exists():
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if ":" in line:
                l, r = line.split(":", 1)
                if l.strip().isdigit() and r.strip():
                    out[int(l.strip())] = r.strip()
    return out


def species_editor_data(species_id: int) -> dict:
    """The legal building blocks for one species: its ability slots, its full
    legal move pool (with the data the picker shows), and its typing."""
    abilities = sorted(set(_ability_index().get(species_id, {}).values()))
    moves = []
    for mid in sorted(legal_pool(species_id)):
        mv = _moves().get(mid)
        if mv:
            moves.append({"id": mid, "name": mv["name"], "type": mv["type"],
                          "power": mv["power"], "split": mv["split"],
                          "desc": mv.get("desc")})
    moves.sort(key=lambda m: m["name"])
    return {"abilities": abilities, "moves": moves,
            "types": _species_types().get(species_id, [])}


# ── saved builds (named pokepaste-format designs) ──────────────────────────────
#
# Stored GLOBALLY (not per trainer): a design is a plan, not save data, so it
# shouldn't vanish when a different save is loaded. The checklist still runs
# against whichever save is open.

BUILDS_FILE = DO_NOT_DELETE_DIR / "data" / "saved_builds.json"


def load_builds() -> dict:
    try:
        if BUILDS_FILE.exists():
            return json.loads(BUILDS_FILE.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def save_build(name: str, paste: str) -> dict:
    builds = load_builds()
    builds[name] = paste
    _atomic_write_json(BUILDS_FILE, builds)
    return builds


def delete_build(name: str) -> dict:
    builds = load_builds()
    builds.pop(name, None)
    _atomic_write_json(BUILDS_FILE, builds)
    return builds


# ── ownership checklist (what you have vs. what you need) ─────────────────────
#
# Pure: takes an already-gathered list of owned mons + bag counts, so it stays
# testable without a Flask session. The route layer (Phase 3) reads the loaded
# save + vault + bag and hands them in. It NEVER writes anything — this is the
# "real look at what you have vs. what the build needs" the user asked for.

def _descendants_map() -> dict:
    """species id -> set of all evolved forms (inverse of the ancestor map)."""
    out = {}
    for sid, ancestors in _ancestors_map().items():
        for a in ancestors:
            out.setdefault(a, set()).add(sid)
    return out


def _score_match(member: dict, mon: dict) -> tuple:
    """Rank an owned mon as a candidate for a build member: more satisfied
    criteria first (moves already known, then ability, then nature, then level)."""
    want_ids = {mid for mid in member["move_ids"] if mid is not None}
    have_ids = {_resolve_move(m) for m in mon.get("moves", []) if m}
    known = len(want_ids & have_ids)
    ability_ok = member.get("ability") and _norm(member["ability"]) == _norm(mon.get("ability") or "")
    nature_ok = member.get("nature") and _norm(member["nature"]) == _norm(mon.get("nature") or "")
    return (known, int(bool(ability_ok)), int(bool(nature_ok)), mon.get("level", 0))


@lru_cache(maxsize=1)
def _base_stats() -> dict:
    """species id -> {hp,atk,def,spa,spd,spe} base stats (covers alt forms)."""
    raw = json.loads(
        (BASE_DIR / "static" / "species_base_stats.json").read_text(encoding="utf-8"))
    return {int(k): v for k, v in raw.items()}


# Nature i (canonical pid%25 order) raises _NATURE_ORDER[i//5] and lowers
# _NATURE_ORDER[i%5]; equal indices = neutral. Matches the game.
_NATURE_ORDER = ("atk", "def", "spe", "spa", "spd")
_STAT_KEYS = ("hp", "atk", "def", "spa", "spd", "spe")


def _nature_effect(nature) -> tuple:
    """(raised_stat, lowered_stat) for a nature name, or (None, None)."""
    if not nature:
        return (None, None)
    names = {_norm(n): i for i, n in enumerate(NATURES)}
    i = names.get(_norm(nature))
    if i is None or i // 5 == i % 5:
        return (None, None)
    return (_NATURE_ORDER[i // 5], _NATURE_ORDER[i % 5])


def computed_stats(member: dict) -> dict:
    """The build's final in-game stats — pure derivation from base + level +
    nature + IVs + EVs (Gen III formula). Stats are never chosen, only computed.
    Returns None if base stats for the species are unknown."""
    base = _base_stats().get(member.get("species_id"))
    if not base:
        return None
    level = max(1, min(100, member.get("level", 100) or 100))
    evs, ivs = member.get("evs") or {}, member.get("ivs") or {}
    up, down = _nature_effect(member.get("nature"))
    out = {}
    for st in _STAT_KEYS:
        b = base.get(st, 0)
        iv = ivs.get(st, 31)
        ev = evs.get(st, 0)
        core = (2 * b + iv + ev // 4) * level // 100
        if st == "hp":
            out[st] = 1 if b == 1 else core + level + 10
        else:
            v = core + 5
            if up == st:
                v = v * 11 // 10
            elif down == st:
                v = v * 9 // 10
            out[st] = v
    return {"stats": out, "nature_up": up, "nature_down": down}


def checklist_member(member: dict, owned: list, bag_counts: dict) -> dict:
    """One build member vs. what the trainer owns. owned = list of mon dicts with
    {species_id, nature, ability, item_id, moves:[names], level, location, pid,
    shiny}. bag_counts = {item_id: qty}."""
    sid = member.get("species_id")
    out = {"species": member.get("species"), "nickname": member.get("nickname"),
           "legal": not validate_member(member)}
    if sid is None:
        out["owned"] = False
        return out

    # A battle-only form (mega/primal) is OWNED through its base species — the
    # form happens in battle; the mon in the box is the base.
    base = _form_base().get(sid)
    own_ids = {sid} | ({base} if base else set())
    exact = [m for m in owned if m.get("species_id") in own_ids]
    # Owned pre-evolutions that can still evolve up into the wanted species.
    pre_ids = set()
    for s in own_ids:
        pre_ids |= _ancestors_map().get(s, set())
    pre = [m for m in owned if m.get("species_id") in pre_ids]

    out["owned"] = bool(exact)
    out["owned_count"] = len(exact)
    out["via_preevo"] = sorted({m["species_id"] for m in pre})

    best = max(exact, key=lambda m: _score_match(member, m), default=None)
    pool = legal_pool(sid)
    move_rows = []
    # Compare by resolved move id, not name — the ROM's truncated display names
    # ('Baneful Bunk') would otherwise miss the full name on the build side.
    have_ids = {_resolve_move(x) for x in (best.get("moves") if best else []) if x}
    for name, mid in zip(member["moves"], member["move_ids"]):
        if best and mid is not None and mid in have_ids:
            status = "known"            # the owned mon already has it
        elif mid in pool:
            status = "teachable"        # legal for the species, needs to be taught
        else:
            status = "illegal"          # only on an illegal build (blocked upstream)
        move_rows.append({"move": name, "status": status,
                          "desc": (_moves().get(mid) or {}).get("desc")})

    if best:
        out["best_match"] = {
            "pid": best.get("pid"), "location": best.get("location"),
            "level": best.get("level"), "nature": best.get("nature"),
            "ability": best.get("ability"), "item": best.get("item"),
            "shiny": best.get("shiny"),
            "nature_ok": bool(member.get("nature")) and
                         _norm(member["nature"]) == _norm(best.get("nature") or ""),
            # A battle-only form's ability comes WITH the form (Tough Claws on a
            # mega), so the owned base mon's ability is irrelevant — always ok.
            "ability_ok": bool(base) or (bool(member.get("ability")) and
                          _norm(member["ability"]) == _norm(best.get("ability") or "")),
        }
    else:
        out["best_match"] = None
    out["moves"] = move_rows

    # Echo the build's intended spread + its derived stats, so the card shows the
    # design itself (works for pasted and editor-built teams alike).
    out["build"] = {
        "level": member.get("level", 100), "nature": member.get("nature"),
        "ability": member.get("ability"),
        "evs": {k: v for k, v in (member.get("evs") or {}).items() if v},
        "ivs": {k: v for k, v in (member.get("ivs") or {}).items() if v != 31},
        **( computed_stats(member) or {"stats": None}),
    }

    if member.get("ability"):
        out["ability_desc"] = _ability_descs().get(_norm(member["ability"]))

    iid = member.get("item_id")
    if member.get("item"):
        out["item"] = {"name": member["item"], "needed": True,
                       "in_bag": bool(iid) and bag_counts.get(iid, 0) > 0,
                       "have_qty": bag_counts.get(iid, 0) if iid else 0}
    else:
        out["item"] = None
    return out


def build_checklist(members: list, owned: list, bag_counts: dict) -> dict:
    rows = [checklist_member(m, owned, bag_counts) for m in members]
    return {
        "members": rows,
        "summary": {
            "team_size": len(rows),
            "ownable": sum(1 for r in rows if r.get("owned") or r.get("via_preevo")),
            "owned_outright": sum(1 for r in rows if r.get("owned")),
            "need_to_obtain": [r["species"] for r in rows
                               if not r.get("owned") and not r.get("via_preevo")],
        },
    }
