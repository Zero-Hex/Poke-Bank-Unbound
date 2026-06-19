"""
vault_boxes.py — Per-trainer vault storage for Pokémon outside any save file.

Each trainer gets their own vault file: data/vault_{tid}_{name}.json
This ensures Zach's vault is separate from Tont's vault, etc.
"""

import json, os, re
from pathlib import Path

CLOUD_BOX_COUNT   = 30
SLOTS_PER_BOX     = 30

# ── helpers ─────────────────────────────────────────────────────────────────

def _safe(s: str) -> str:
    """Sanitise a string for use in a filename."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", str(s))


def _vault_path(data_dir: Path, tid: int, trainer_name: str) -> Path:
    data_dir.mkdir(parents=True, exist_ok=True)
    filename = f"vault_{tid}_{_safe(trainer_name)}.json"
    return data_dir / filename


def _empty_box(index: int) -> dict:
    return {
        "box":   index,
        "name":  f"Vault {index}",
        "slots": [{"mon": None} for _ in range(SLOTS_PER_BOX)],
    }


def _default_cloud() -> list:
    return [_empty_box(i + 1) for i in range(CLOUD_BOX_COUNT)]


# ── public API ───────────────────────────────────────────────────────────────

# Content cache: maps str(path) -> ((mtime_ns, size), json_text). A batch
# deposit calls load_cloud once per item, each re-reading + re-parsing the vault
# file from disk; caching the file text (validated by mtime+size, so an external
# change is detected) collapses those to one disk read. We cache the TEXT and
# json.loads it fresh on every load, so callers still get an independent object
# they can safely mutate. Kept here (not in app.py) so internal cb.* calls
# benefit too, and Flask-free so the CLI tools still work.
_text_cache: dict = {}

def _read_text_cached(p: Path) -> str:
    key = str(p)
    st = p.stat()
    sig = (st.st_mtime_ns, st.st_size)
    ent = _text_cache.get(key)
    if ent is not None and ent[0] == sig:
        return ent[1]
    text = p.read_text(encoding="utf-8")
    _text_cache[key] = (sig, text)
    return text


def load_cloud(data_dir: Path, tid: int = 0, trainer_name: str = "default") -> list:
    """Return list of box dicts for this trainer. Creates file if missing."""
    p = _vault_path(data_dir, tid, trainer_name)
    if not p.exists():
        cloud = _default_cloud()
        save_cloud(data_dir, cloud, tid, trainer_name)
        return cloud
    try:
        cloud = json.loads(_read_text_cached(p))
        while len(cloud) < CLOUD_BOX_COUNT:
            cloud.append(_empty_box(len(cloud) + 1))
        # Shrinking the configured count only drops EMPTY, unnamed trailing boxes —
        # a box that holds Pokémon or has a custom name is never removed.
        while len(cloud) > CLOUD_BOX_COUNT:
            last = cloud[-1]
            if any(s.get("mon") for s in last["slots"]):
                break
            nm = (last.get("name") or "").strip()
            if nm and nm != f"Vault {last['box']}":
                break
            cloud.pop()
        return cloud
    except Exception:
        return _default_cloud()


def save_cloud(data_dir: Path, cloud: list, tid: int = 0, trainer_name: str = "default") -> None:
    # Atomic write: a crash mid-deposit must never leave a truncated vault and
    # lose Pokémon. Write a sibling temp file, then os.replace() (atomic on the
    # same filesystem) to swap it in.
    p = _vault_path(data_dir, tid, trainer_name)
    tmp = p.with_name(p.name + ".tmp")
    text = json.dumps(cloud, ensure_ascii=False, indent=2)
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)
    # Refresh the cache with what we just wrote so the next load_cloud (e.g. the
    # next item in a batch) doesn't re-read from disk.
    try:
        st = p.stat()
        _text_cache[str(p)] = ((st.st_mtime_ns, st.st_size), text)
    except OSError:
        _text_cache.pop(str(p), None)


def deposit(data_dir: Path, box: int, slot: int,
            mon_dict: dict, raw: list,
            tid: int = 0, trainer_name: str = "default") -> dict:
    cloud = load_cloud(data_dir, tid, trainer_name)
    b = next((x for x in cloud if x["box"] == box), None)
    if b is None:
        raise ValueError(f"Vault box {box} does not exist")
    if slot < 1 or slot > SLOTS_PER_BOX:
        raise ValueError(f"Slot {slot} out of range")
    # Never silently overwrite an occupied slot — that would delete a Pokémon.
    if b["slots"][slot - 1].get("mon") is not None:
        raise ValueError(f"Vault box {box} slot {slot} is already occupied")
    b["slots"][slot - 1] = {"mon": {**mon_dict, "raw": raw}}
    save_cloud(data_dir, cloud, tid, trainer_name)
    return cloud


def withdraw(data_dir: Path, box: int, slot: int,
             tid: int = 0, trainer_name: str = "default") -> tuple:
    cloud = load_cloud(data_dir, tid, trainer_name)
    b = next((x for x in cloud if x["box"] == box), None)
    if b is None:
        raise ValueError(f"Vault box {box} does not exist")
    if slot < 1 or slot > SLOTS_PER_BOX:
        raise ValueError(f"Slot {slot} out of range")
    entry = b["slots"][slot - 1]
    mon = entry.get("mon")
    if mon is None:
        return None, None, cloud
    raw = mon.get("raw")
    b["slots"][slot - 1] = {"mon": None}
    save_cloud(data_dir, cloud, tid, trainer_name)
    return mon, raw, cloud


def sort_vault(data_dir: Path, mode: str = "national",
               scope: str = "all", box: int = None,
               tid: int = 0, trainer_name: str = "default",
               include_named: bool = False) -> list:
    """
    Sort vault mons.
    mode: 'national' | 'name' | 'level'
    scope: 'all' (all boxes, repack from box 1 slot 1) | 'box' (single box)
    box: required when scope='box'
    include_named: when False (default), boxes the user has renamed (name isn't the
        default 'Vault N') are left untouched — only unnamed boxes are gathered and
        repacked into themselves. A single-box sort always runs (explicit choice).
    """
    cloud = load_cloud(data_dir, tid, trainer_name)

    def is_named(b):
        nm = (b.get("name") or "").strip()
        return bool(nm) and nm not in (f"Vault {b['box']}", f"Vault{b['box']}")

    def sort_key(mon):
        if mon is None:
            return (999999, "", 0)
        if mode == "name":
            return (0, (mon.get("nick") or mon.get("name") or "").lower(), 0)
        elif mode == "level":
            return (0, -(mon.get("level") or 0), (mon.get("nick") or mon.get("name") or "").lower())
        else:  # national dex number
            return (0, mon.get("national_dex") or mon.get("species") or 0,
                    (mon.get("nick") or mon.get("name") or "").lower())

    if scope == "box":
        b = next((x for x in cloud if x["box"] == box), None)
        if b is None:
            raise ValueError(f"Vault box {box} not found")
        mons = [s["mon"] for s in b["slots"]]
        filled = sorted([m for m in mons if m is not None], key=sort_key)
        empty_count = mons.count(None)
        b["slots"] = [{"mon": m} for m in filled] + [{"mon": None}] * empty_count
    else:
        # Only sortable boxes participate; named boxes are skipped unless asked.
        sortable = [b for b in cloud if include_named or not is_named(b)]
        all_mons = [s["mon"] for b in sortable for s in b["slots"] if s["mon"] is not None]
        all_mons.sort(key=sort_key)
        # Repack into the sortable boxes only (named boxes keep their contents).
        idx = 0
        for b in sortable:
            for i in range(SLOTS_PER_BOX):
                b["slots"][i] = {"mon": all_mons[idx] if idx < len(all_mons) else None}
                idx += 1

    save_cloud(data_dir, cloud, tid, trainer_name)
    return cloud


def reconcile_with_save(cloud: list, save_keys: set) -> tuple:
    """Drop vault mons that still exist in the just-loaded save.

    A Pokémon should live in EITHER the save or the vault, never both. A deposit
    writes the mon into the vault file immediately but only removes it from the
    save in memory — so if the user never downloads the modified save, the mon
    ends up in both places and is duplicated on the next load.

    This reconciliation runs on every save load: any vault entry whose
    (pid, species) is still present in the loaded save is removed from the vault
    (the save "wins"). The save is never modified here, so a Pokémon can never be
    lost — at worst an un-downloaded deposit is rolled back.

    save_keys: set of (pid, species) tuples for every mon in the loaded save.
    Returns (cloud, removed) where ``removed`` is the list of removed mon dicts.
    """
    removed = []
    for box in cloud:
        for i, slot in enumerate(box["slots"]):
            mon = slot.get("mon")
            if mon is None:
                continue
            pid = mon.get("pid")
            if pid is None:
                continue
            if (pid, mon.get("species")) in save_keys:
                removed.append(mon)
                box["slots"][i] = {"mon": None}
    return cloud, removed


def rename_box(data_dir: Path, box: int, name: str,
               tid: int = 0, trainer_name: str = "default") -> list:
    cloud = load_cloud(data_dir, tid, trainer_name)
    b = next((x for x in cloud if x["box"] == box), None)
    if b is None:
        raise ValueError(f"Vault box {box} does not exist")
    b["name"] = name[:20]
    save_cloud(data_dir, cloud, tid, trainer_name)
    return cloud
