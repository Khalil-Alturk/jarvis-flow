"""
Smart Jarvis - Application state
--------------------------------
Shared, thread-safe state between backend workers and the GUI.

- Properties (`status`, `last_command`, `last_action`, `is_paused`, history)
  notify `subscribe()` callbacks when they change.
- Transient UI events (`notify_event(kind, message)`) go to
  `subscribe_events()` callbacks. Kinds used by the backend:
  listening, transcribing, thinking, done, failed, error, learned, timer.

Callbacks run on the backend thread that triggered them. GUI code must
marshal to the Tk main thread itself (see gui/ui_thread.py).
"""

import logging
import threading
import time

logger = logging.getLogger(__name__)

MAX_HISTORY = 200


class AppState:
    def __init__(self):
        self.lock = threading.RLock()
        self._status = "Starting"
        self._last_command = ""
        self._last_action = ""
        self._last_error = ""
        self._history: list[dict] = []
        self._is_paused = False
        self._callbacks = []
        self._event_callbacks = []

    # ----------------------------------------------------------- observers
    def subscribe(self, callback):
        with self.lock:
            if callback not in self._callbacks:
                self._callbacks.append(callback)

    def unsubscribe(self, callback):
        with self.lock:
            if callback in self._callbacks:
                self._callbacks.remove(callback)

    def subscribe_events(self, callback):
        """`callback(kind: str, message: str, data: dict)` for transient UI events."""
        with self.lock:
            if callback not in self._event_callbacks:
                self._event_callbacks.append(callback)

    def _notify(self):
        with self.lock:
            callbacks = list(self._callbacks)
        for callback in callbacks:
            try:
                callback()
            except Exception as e:
                logger.error(f"State subscriber failed: {e}")

    def notify_event(self, kind: str, message: str = "", **data):
        if kind == "error" and message:
            with self.lock:
                self._last_error = message
        with self.lock:
            callbacks = list(self._event_callbacks)
        for callback in callbacks:
            try:
                callback(kind, message, data)
            except Exception as e:
                logger.error(f"Event subscriber failed: {e}")

    # ---------------------------------------------------------- properties
    def _set(self, attr: str, value):
        with self.lock:
            if getattr(self, attr) == value:
                return
            setattr(self, attr, value)
        self._notify()

    @property
    def status(self) -> str:
        with self.lock:
            return self._status

    @status.setter
    def status(self, value: str):
        self._set("_status", value)

    @property
    def last_command(self) -> str:
        with self.lock:
            return self._last_command

    @last_command.setter
    def last_command(self, value: str):
        self._set("_last_command", value)

    @property
    def last_action(self) -> str:
        with self.lock:
            return self._last_action

    @last_action.setter
    def last_action(self, value: str):
        self._set("_last_action", value)

    @property
    def last_error(self) -> str:
        with self.lock:
            return self._last_error

    @property
    def is_paused(self) -> bool:
        with self.lock:
            return self._is_paused

    @is_paused.setter
    def is_paused(self, value: bool):
        self._set("_is_paused", bool(value))

    # ------------------------------------------------------------- history
    @property
    def history(self) -> list:
        with self.lock:
            return list(self._history)

    def add_history(self, command: str, action: str, results: list[dict] | None = None, reply: str = ""):
        """Records one interaction. `results` items look like {"status": "success"|"error", "action": str}."""
        entry = {
            "timestamp": time.time(),
            "command": command,
            "action": action,
            "reply": reply,
            "results": results or [],
        }
        with self.lock:
            self._history.append(entry)
            del self._history[:-MAX_HISTORY]
        self._notify()

    def clear_history(self):
        with self.lock:
            self._history.clear()
        self._notify()
