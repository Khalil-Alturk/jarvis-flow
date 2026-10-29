"""
Smart Jarvis - Timers and alarms
--------------------------------
Countdown timers and clock-time alarms that live inside Jarvis. One
scheduler thread wakes for the next due item, so any number of timers costs
a single thread. On expiry, a chime plays and the label is spoken.
"""

import itertools
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from core import sound_fx

logger = logging.getLogger(__name__)


@dataclass
class TimerItem:
    timer_id: int
    label: str
    due: datetime
    is_alarm: bool = False
    created: datetime = field(default_factory=datetime.now)

    def remaining_seconds(self) -> float:
        return max(0.0, (self.due - datetime.now()).total_seconds())

    def describe(self) -> str:
        kind = "Alarm" if self.is_alarm else "Timer"
        if self.is_alarm:
            return f"{kind} '{self.label}' at {self.due.strftime('%I:%M %p').lstrip('0')}"
        rem = int(self.remaining_seconds())
        h, rem = divmod(rem, 3600)
        m, s = divmod(rem, 60)
        left = f"{h}h {m}m {s}s" if h else (f"{m}m {s}s" if m else f"{s}s")
        return f"{kind} '{self.label}': {left} left"


class TimerManager:
    def __init__(self, mouth=None, app_state=None):
        self.mouth = mouth
        self.app_state = app_state
        self._items: list[TimerItem] = []
        self._ids = itertools.count(1)
        self._cond = threading.Condition()
        threading.Thread(target=self._scheduler, name="timers", daemon=True).start()

    def start_timer(self, seconds: float, label: str = "") -> TimerItem:
        if seconds <= 0:
            raise ValueError("Timer duration must be positive.")
        with self._cond:
            tid = next(self._ids)
            item = TimerItem(tid, (label or "").strip() or f"Timer {tid}", datetime.now() + timedelta(seconds=seconds))
            self._items.append(item)
            self._cond.notify()
        logger.info(f"Timer set: {item.describe()}")
        return item

    def set_alarm(self, hour: int, minute: int, label: str = "") -> TimerItem:
        now = datetime.now()
        due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if due <= now:
            due += timedelta(days=1)
        with self._cond:
            tid = next(self._ids)
            item = TimerItem(tid, (label or "").strip() or "Alarm", due, is_alarm=True)
            self._items.append(item)
            self._cond.notify()
        logger.info(f"Alarm set: {item.describe()}")
        return item

    def cancel(self, query: str = "") -> list[str]:
        """Cancels items whose label contains `query`; empty/'all' cancels everything."""
        q = (query or "").strip().lower()
        everything = q in ("", "all", "everything", "timers", "alarms")
        with self._cond:
            cancelled = [i for i in self._items if everything or q in i.label.lower() or q == str(i.timer_id)]
            self._items = [i for i in self._items if i not in cancelled]
            self._cond.notify()
        return [i.label for i in cancelled]

    def list(self) -> list[str]:
        with self._cond:
            return [i.describe() for i in sorted(self._items, key=lambda i: i.due)]

    # Backwards-compatible name used by older callers.
    list_timers = list

    def _scheduler(self):
        while True:
            with self._cond:
                if not self._items:
                    self._cond.wait()
                    continue
                nxt = min(self._items, key=lambda i: i.due)
                wait = (nxt.due - datetime.now()).total_seconds()
                if wait > 0:
                    self._cond.wait(timeout=min(wait, 30.0))
                    continue
                self._items.remove(nxt)
            try:
                self._expire(nxt)
            except Exception:
                logger.exception(f"Timer expiry handler failed for '{nxt.label}'")

    def _expire(self, item: TimerItem):
        kind = "alarm" if item.is_alarm else "timer"
        logger.info(f"{kind.capitalize()} done: {item.label}")
        if self.app_state:
            self.app_state.notify_event("timer", f"{kind.capitalize()}: {item.label}")

        def chime():
            for _ in range(3):
                sound_fx.play_sound("activation")
                time.sleep(0.5)

        threading.Thread(target=chime, daemon=True).start()
        if self.mouth:
            self.mouth.speak(f"Your {kind} {item.label} is done." if not item.label.lower().startswith(kind) else f"{item.label} is done.")
