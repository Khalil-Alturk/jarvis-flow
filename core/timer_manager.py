"""
Smart Jarvis - Timer & Alarm Manager
------------------------------------
This module manages background timers and alarms. It supports setting countdown
timers and alarms, listing active timers/alarms, cancelling them, and playing
audio/speech notifications when they expire.
"""

import logging
import threading
import time
from datetime import datetime, timedelta
from core import sound_fx

logger = logging.getLogger(__name__)

class TimerItem:
    def __init__(self, timer_id: str, label: str, duration: float, is_alarm: bool = False, target_time: datetime = None):
        self.timer_id = timer_id
        self.label = label
        self.duration = duration  # seconds
        self.is_alarm = is_alarm
        self.start_time = datetime.now()
        self.target_time = target_time if target_time else (self.start_time + timedelta(seconds=duration))
        self.timer_thread = None
        self.cancelled = False

    def remaining_seconds(self) -> float:
        rem = (self.target_time - datetime.now()).total_seconds()
        return max(0.0, rem)

    def formatted_remaining(self) -> str:
        rem = int(self.remaining_seconds())
        mins, secs = divmod(rem, 60)
        hours, mins = divmod(mins, 60)
        if hours > 0:
            return f"{hours}h {mins}m {secs}s"
        elif mins > 0:
            return f"{mins}m {secs}s"
        else:
            return f"{secs}s"

class TimerManager:
    """
    Manages timers and alarms running in background threads.
    """
    def __init__(self, mouth=None, app_state=None):
        self.mouth = mouth
        self.app_state = app_state
        self.active_timers = []
        self._lock = threading.Lock()
        self._timer_counter = 0
        logger.info("TimerManager initialized.")

    def start_timer(self, duration: float, label: str = "Timer", is_alarm: bool = False) -> TimerItem:
        """
        Starts a timer or alarm for a given duration in seconds.
        """
        if duration <= 0:
            logger.warning(f"Invalid duration for timer: {duration}")
            return None

        with self._lock:
            self._timer_counter += 1
            t_id = str(self._timer_counter)
            if not label or label.strip().lower() in ["timer", "alarm", "none", ""]:
                label = f"Alarm" if is_alarm else f"Timer #{t_id}"

            item = TimerItem(
                timer_id=t_id,
                label=label,
                duration=duration,
                is_alarm=is_alarm
            )
            self.active_timers.append(item)

        # Spawn background thread to wait for duration
        def _wait_and_trigger():
            time.sleep(duration)
            if not item.cancelled:
                self._on_timer_expire(item)

        t_thread = threading.Thread(target=_wait_and_trigger, daemon=True)
        item.timer_thread = t_thread
        t_thread.start()

        item_type = "Alarm" if is_alarm else "Timer"
        logger.info(f"Started {item_type} '{item.label}' for {duration} seconds (expires at {item.target_time.strftime('%I:%M:%S %p')}).")
        return item

    def cancel_timer(self, query: str = "") -> list[str]:
        """
        Cancels active timers or alarms matching query. If query is empty or "all", cancels all.
        """
        cancelled_labels = []
        with self._lock:
            query_clean = query.strip().lower()
            remaining_items = []
            for item in self.active_timers:
                match = False
                if not query_clean or query_clean in ["all", "everything", "timers", "alarms"]:
                    match = True
                elif query_clean in item.label.lower() or item.timer_id == query_clean:
                    match = True

                if match:
                    item.cancelled = True
                    cancelled_labels.append(item.label)
                    logger.info(f"Cancelled timer/alarm '{item.label}'")
                else:
                    remaining_items.append(item)

            self.active_timers = remaining_items
        return cancelled_labels

    def list_timers(self) -> list[str]:
        """
        Returns descriptions of all active timers and alarms.
        """
        with self._lock:
            # Filter out expired items
            self.active_timers = [t for t in self.active_timers if not t.cancelled and t.remaining_seconds() > 0]
            descriptions = []
            for item in self.active_timers:
                kind = "Alarm" if item.is_alarm else "Timer"
                descriptions.append(f"{kind} '{item.label}': {item.formatted_remaining()} remaining (expires at {item.target_time.strftime('%I:%M %p')})")
            return descriptions

    def _on_timer_expire(self, item: TimerItem):
        """
        Triggered when a timer or alarm expires.
        """
        kind = "Alarm" if item.is_alarm else "Timer"
        logger.info(f"{kind} expired: '{item.label}'")

        # Remove from active list
        with self._lock:
            if item in self.active_timers:
                self.active_timers.remove(item)

        # Update app_state status
        if self.app_state:
            self.app_state.status = f"{kind} Up: {item.label}"
            overlay = getattr(self.app_state, 'overlay', None)
            if overlay:
                try:
                    overlay.show_done()
                except Exception:
                    pass

        # Play sound chimes in a short loop (3 times)
        def _play_alarm_sounds():
            for _ in range(3):
                if item.cancelled:
                    break
                sound_fx.play_sound("activation")
                time.sleep(0.4)
                sound_fx.play_sound("deactivation")
                time.sleep(0.4)

        threading.Thread(target=_play_alarm_sounds, daemon=True).start()

        # Announce expiry via Text-to-Speech
        if self.mouth:
            announce_text = f"Your {kind.lower()} for {item.label} is done!"
            self.mouth.speak(announce_text)

        if self.app_state:
            def _reset():
                time.sleep(4.0)
                if self.app_state.status.startswith(f"{kind} Up:"):
                    self.app_state.status = "Idle"
            threading.Thread(target=_reset, daemon=True).start()
