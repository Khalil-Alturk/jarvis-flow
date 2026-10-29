"""
Marshals work from background threads onto the Tk main thread.

Backend callbacks (state, config, diagnostics) fire on worker threads, and
Tkinter is not thread-safe. Background code calls `ui_call(fn, ...)`, which
only puts the callable on a queue; the main thread drains it from an
`after()` polling loop installed once by `App` via `install(root)`.

`coalesced(fn)` wraps a no-argument refresh function so that a burst of
notifications schedules at most one pending call.
"""

import logging
import queue
import threading
import time

logger = logging.getLogger(__name__)

POLL_MS = 30
MAX_BATCH_SECONDS = 0.02  # leave time for painting even if the queue is long

_queue: "queue.Queue[tuple]" = queue.Queue()
_root = None
_job = None


def ui_call(fn, *args, **kwargs):
    """Schedules `fn(*args, **kwargs)` on the main thread. Safe to call from any thread."""
    _queue.put((fn, args, kwargs))


def coalesced(fn):
    """Returns a thread-safe callable that runs `fn()` on the main thread, at most once per pending burst."""
    lock = threading.Lock()
    pending = False

    def run():
        nonlocal pending
        with lock:
            pending = False
        fn()

    def trigger(*_ignored):
        nonlocal pending
        with lock:
            if pending:
                return
            pending = True
        ui_call(run)

    return trigger


def install(root, interval_ms: int = POLL_MS):
    """Starts draining the queue on `root`'s thread. Call from the main thread."""
    global _root, _job
    uninstall()
    _root = root

    def poll():
        global _job
        _drain()
        if _root is not None:
            _job = _root.after(interval_ms, poll)

    _job = root.after(interval_ms, poll)


def uninstall():
    global _root, _job
    if _root is not None and _job is not None:
        try:
            _root.after_cancel(_job)
        except Exception:
            pass
    _root = None
    _job = None


def _drain():
    deadline = time.monotonic() + MAX_BATCH_SECONDS
    while time.monotonic() < deadline:
        try:
            fn, args, kwargs = _queue.get_nowait()
        except queue.Empty:
            return
        try:
            fn(*args, **kwargs)
        except Exception:
            logger.exception("UI callback failed")
