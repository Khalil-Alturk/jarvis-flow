"""
Smart Jarvis - AppState Manager
-------------------------------
This module implements a thread-safe global state machine (`AppState`) to coordinate
variables between the backend worker threads (continuous ear listener, UIA polling loop,
dictation processor) and the GUI main thread (CustomTkinter widgets).
"""

import threading
import logging

logger = logging.getLogger(__name__)

class AppState:
    """
    AppState stores global variables representing the runtime status of Jarvis.
    Modifications are thread-guarded using a threading.Lock, and observers
    are notified immediately upon value setters to redraw the CustomTkinter GUI safely.
    """
    
    def __init__(self):
        """
        Initializes the state machine with default values.
        """
        self.lock = threading.Lock()
        self._status = "Idle"
        self._last_command = ""
        self._last_action = ""
        self._history = []
        self._is_paused = False
        
        # Observers subscribed to receive callbacks when state shifts
        self._callbacks = []

    def subscribe(self, callback):
        """
        Subscribes a callback to update GUI controls when properties alter.
        
        Parameters:
            callback (function): Callable function executing on update.
        """
        with self.lock:
            if callback not in self._callbacks:
                self._callbacks.append(callback)

    def unsubscribe(self, callback):
        """
        Removes a callback subscription.
        
        Parameters:
            callback (function): Callable function to unsubscribe.
        """
        with self.lock:
            if callback in self._callbacks:
                self._callbacks.remove(callback)

    def _notify(self):
        """
        Dispatches alerts to all registered listeners.
        """
        for callback in self._callbacks:
            try:
                callback()
            except Exception as e:
                logger.error(f"Error executing AppState callback: {e}")

    @property
    def status(self) -> str:
        """The active runtime operation status text (e.g. 'Idle', 'Dictating...', 'Processing')."""
        with self.lock:
            return self._status

    @status.setter
    def status(self, value: str):
        with self.lock:
            self._status = value
        self._notify()

    @property
    def last_command(self) -> str:
        """The last transcription command processed."""
        with self.lock:
            return self._last_command

    @last_command.setter
    def last_command(self, value: str):
        with self.lock:
            self._last_command = value
        self._notify()

    @property
    def last_action(self) -> str:
        """The last action taken by hands/scenarios automation."""
        with self.lock:
            return self._last_action

    @last_action.setter
    def last_action(self, value: str):
        with self.lock:
            self._last_action = value
        self._notify()

    @property
    def history(self) -> list:
        """Returns a snapshot copy of the command execution history list."""
        with self.lock:
            return list(self._history)

    def add_history(self, entry: dict):
        """
        Appends an entry to the assistant execution history list.
        
        Parameters:
            entry (dict): Dictionary with keys: 'timestamp', 'command', 'action', 'results'.
        """
        with self.lock:
            self._history.append(entry)
        self._notify()

    def clear_history(self):
        """
        Deletes all entries in the execution history list.
        """
        with self.lock:
            self._history.clear()
        self._notify()

    @property
    def is_paused(self) -> bool:
        """True if Jarvis is paused and should ignore wake-words."""
        with self.lock:
            return self._is_paused

    @is_paused.setter
    def is_paused(self, value: bool):
        with self.lock:
            self._is_paused = value
        self._notify()
