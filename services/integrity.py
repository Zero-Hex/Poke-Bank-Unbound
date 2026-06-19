"""
services/integrity.py — Pre-download integrity check.
Extracted verbatim from app.py (phase 6).

Before handing back an edited save we verify it's structurally sound: every
active section (the slot the game actually loads, ids 0-13) must carry a valid
GBA checksum, and the save must re-parse cleanly. On a known-good save this is
false-positive-free (verified against the real fixtures). If it fails we refuse
to produce the file — the user's original is safe in Backups — and emit a
copy-pasteable report (section table + the session's edit history) so the bug
can be reproduced and fixed from a GitHub issue.
"""

from flask import request, jsonify

from core.state import session
from core.version import VERSION
from save.binary import (OFF_CHECKSUM, OPAQUE_SECTION_IDS, ru16,
                         recalculate_checksum, find_active_sections)
from save.parse import load_databases, parse_save
from services.context import _get_trainer_key


def _sha256(data):
    import hashlib
    return hashlib.sha256(bytes(data)).hexdigest()


def _integrity_check(data):
    db = session.get("db") or load_databases()
    parse_ok, parse_error = True, None
    try:
        parse_save(bytearray(data), db)
    except Exception as e:
        parse_ok, parse_error = False, f"{type(e).__name__}: {e}"
    secs = find_active_sections(data)
    table, problems = [], []
    for sid in range(14):                       # only real save sections, not junk tail
        if sid not in secs:
            continue
        off = secs[sid]["offset"]
        stored = ru16(data, off + OFF_CHECKSUM)
        d2 = bytearray(data)
        recalculate_checksum(d2, off)
        computed = ru16(d2, off + OFF_CHECKSUM)
        ok = stored == computed or sid in OPAQUE_SECTION_IDS
        table.append({"section": sid, "offset": off, "idx": secs[sid]["idx"],
                      "stored": stored, "computed": computed, "ok": ok})
        if not ok:
            problems.append(table[-1])
    return {"ok": parse_ok and not problems, "parse_ok": parse_ok,
            "parse_error": parse_error, "problems": problems, "table": table}

def _integrity_report(data, check, filename=None, trainer=None):
    import sys, platform
    from datetime import datetime
    L = ["UnboundBank integrity report",
         f"Version: {VERSION}",
         f"Generated: {datetime.now().isoformat(timespec='seconds')}",
         f"Save: {filename or session.get('filename', '?')} | hash {_sha256(data)[:16]}"]
    try:
        tid, name = trainer if trainer is not None else _get_trainer_key()
        L.append(f"Trainer: {name} (TID {tid})")
    except Exception:
        pass
    L += ["",
          f"Integrity: {'PASS' if check['ok'] else 'FAIL'}",
          f"Parse: {'OK' if check['parse_ok'] else 'FAILED — ' + (check['parse_error'] or '')}"]
    if check["problems"]:
        L.append("Checksum mismatches:")
        for p in check["problems"]:
            L.append(f"  - Section {p['section']} @ 0x{p['offset']:X}: "
                     f"stored=0x{p['stored']:04X} computed=0x{p['computed']:04X}")
    L.append("")
    L.append("Active section table:")
    for r in check["table"]:
        L.append(f"  sec {r['section']:>2} @0x{r['offset']:05X} idx={r['idx']} "
                 f"stored=0x{r['stored']:04X} computed=0x{r['computed']:04X} "
                 f"{'ok' if r['ok'] else 'BAD'}")
    log = session.get("action_log") or []
    L.append("")
    L.append(f"Session edits ({len(log)}, oldest first):")
    if log:
        for i, a in enumerate(log, 1):
            L.append(f"  {i}. {a['at']} {a['path']}{(' ' + a['body']) if a.get('body') else ''}")
    else:
        L.append("  (none recorded)")
    L += ["", f"Env: python {sys.version.split()[0]} | {platform.platform()}"]
    return "\n".join(L)


def _integrity_gate(data, filename=None, trainer=None):
    """Shared pre-download guard. Returns a (jsonify, 422) tuple if `data` fails the
    integrity check, else None. `?force=1` bypasses. Used by the main download and
    the Trade primary/secondary downloads alike."""
    if request.args.get("force") == "1":
        return None
    check = _integrity_check(data)
    if check["ok"]:
        return None
    return jsonify({
        "error": "The edited save failed an integrity check and was not produced. "
                 "Your original is safe in Backups.",
        "report": _integrity_report(data, check, filename=filename, trainer=trainer),
    }), 422
