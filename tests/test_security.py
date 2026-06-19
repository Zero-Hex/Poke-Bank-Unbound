"""Security tests: CSRF (cross-site) guard and load_recent path validation.

Requires Flask (in requirements-dev.txt). Skips if app can't be imported.
Run standalone: ``python tests/test_security.py``
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import app
    _client = app.app.test_client()
    _HAVE_APP = True
except Exception as e:
    _HAVE_APP = False
    _IMPORT_ERR = e


def _ready():
    if not _HAVE_APP:
        print(f"SKIP  app import unavailable: {_IMPORT_ERR}")
        return False
    return True


def test_cross_site_post_is_blocked():
    """A POST claiming a cross-site fetch is rejected with 403."""
    if not _ready():
        return
    r = _client.post("/api/move", headers={"Sec-Fetch-Site": "cross-site"}, json={})
    assert r.status_code == 403, f"expected 403, got {r.status_code}"
    print("OK    cross-site POST blocked (403)")


def test_foreign_origin_post_is_blocked():
    """A POST with an Origin from another host is rejected."""
    if not _ready():
        return
    r = _client.post("/api/move", headers={"Origin": "https://evil.example"}, json={})
    assert r.status_code == 403, f"expected 403, got {r.status_code}"
    print("OK    foreign-origin POST blocked (403)")


def test_same_origin_post_passes_guard():
    """A same-origin POST passes the CSRF guard (then fails for lack of a save)."""
    if not _ready():
        return
    r = _client.post("/api/move", headers={"Sec-Fetch-Site": "same-origin"}, json={})
    assert r.status_code != 403, f"same-origin should not be 403, got {r.status_code}"
    print(f"OK    same-origin POST passed guard ({r.status_code})")


def test_non_browser_client_passes_guard():
    """No Sec-Fetch/Origin headers (curl, desktop wrapper) is allowed."""
    if not _ready():
        return
    r = _client.post("/api/move", json={})
    assert r.status_code != 403, f"non-browser client should not be 403, got {r.status_code}"
    print(f"OK    non-browser POST passed guard ({r.status_code})")


def test_cross_site_get_is_allowed():
    """Safe methods are not blocked (cross-site reads are stopped by the browser)."""
    if not _ready():
        return
    r = _client.get("/api/status", headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code != 403, f"GET should not be 403, got {r.status_code}"
    print(f"OK    cross-site GET allowed ({r.status_code})")


def test_load_recent_rejects_non_save_path():
    """load_recent refuses to read a non-save file (e.g. /etc/passwd)."""
    if not _ready():
        return
    r = _client.post("/api/load_recent",
                     headers={"Sec-Fetch-Site": "same-origin"},
                     json={"path": "/etc/passwd"})
    assert r.status_code == 400, f"expected 400, got {r.status_code}"
    assert "save file" in r.get_json().get("error", "").lower()
    print("OK    load_recent rejects /etc/passwd (400)")


def test_load_recent_missing_save_is_404():
    """A save-looking path that doesn't exist returns 404, not a read."""
    if not _ready():
        return
    r = _client.post("/api/load_recent",
                     headers={"Sec-Fetch-Site": "same-origin"},
                     json={"path": "/nonexistent/whatever.sav"})
    assert r.status_code == 404, f"expected 404, got {r.status_code}"
    print("OK    load_recent missing .sav is 404")


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failures = 0
    for t in tests:
        try:
            t()
        except AssertionError as e:
            failures += 1
            print(f"FAIL  {t.__name__}: {e}")
    print(f"\n{len(tests) - failures}/{len(tests)} test functions passed")
    sys.exit(1 if failures else 0)
