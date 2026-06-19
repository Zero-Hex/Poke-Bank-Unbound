"""Concurrency tests: the global mutation lock serializes state-changing
requests so overlapping mutations can't silently lose each other's changes.

Requires Flask. Skips if app can't be imported.
Run standalone: ``python tests/test_concurrency.py``
"""

import os
import sys
import time
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import app
    _HAVE_APP = True
except Exception as e:
    _HAVE_APP = False
    _IMPORT_ERR = e


def _ready():
    if not _HAVE_APP:
        print(f"SKIP  app import unavailable: {_IMPORT_ERR}")
        return False
    return True


def test_post_acquires_lock_get_does_not():
    """A mutating method takes the lock; a safe method does not."""
    if not _ready():
        return
    with app.app.test_request_context("/api/move", method="POST"):
        app.acquire_state_lock()
        assert getattr(app.g, "_holds_state_lock", False) is True
        app.release_state_lock()
        assert getattr(app.g, "_holds_state_lock", False) is False
    with app.app.test_request_context("/api/status", method="GET"):
        app.acquire_state_lock()
        assert getattr(app.g, "_holds_state_lock", False) is False
    print("OK    POST acquires lock, GET does not")


def test_lock_serializes_mutations():
    """Two concurrent mutating request lifecycles cannot overlap in the
    lock-held region: their enter/exit events stay grouped, never interleaved."""
    if not _ready():
        return
    order = []

    def worker(name):
        with app.app.test_request_context("/api/move", method="POST"):
            app.acquire_state_lock()
            try:
                order.append(("enter", name))
                time.sleep(0.03)
                order.append(("exit", name))
            finally:
                app.release_state_lock()

    t1 = threading.Thread(target=worker, args=("A",))
    t2 = threading.Thread(target=worker, args=("B",))
    t1.start(); t2.start(); t1.join(); t2.join()

    # Expect two non-interleaved pairs: enter X, exit X, enter Y, exit Y.
    assert len(order) == 4, order
    assert order[0][0] == "enter" and order[1] == ("exit", order[0][1]), order
    assert order[2][0] == "enter" and order[3] == ("exit", order[2][1]), order
    assert order[0][1] != order[2][1], order
    print("OK    mutations serialized (no overlap):", [f"{e}:{n}" for e, n in order])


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
