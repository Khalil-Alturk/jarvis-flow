"""core.timer_manager: scheduling, cancelling, alarms and expiry."""

import threading
import time
from datetime import datetime, timedelta

import pytest

from core import timer_manager as tm_mod
from core.timer_manager import TimerItem, TimerManager


class FixedDatetime(datetime):
    fixed = datetime(2026, 10, 29, 10, 0, 0)

    @classmethod
    def now(cls, tz=None):
        return cls.fixed


@pytest.fixture
def fixed_now(monkeypatch):
    monkeypatch.setattr(tm_mod, "datetime", FixedDatetime)
    return FixedDatetime.fixed


@pytest.fixture
def manager(mouth, app_state):
    return TimerManager(mouth=mouth, app_state=app_state)


def wait_for(predicate, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


# --------------------------------------------------------------------- timers
def test_start_timer_defaults_and_ids(manager):
    a = manager.start_timer(60)
    b = manager.start_timer(120, "  tea  ")
    assert (a.timer_id, b.timer_id) == (1, 2)
    assert a.label == "Timer 1" and b.label == "tea"
    assert not a.is_alarm
    assert 59 <= a.remaining_seconds() <= 60


@pytest.mark.parametrize("seconds", [0, -5])
def test_start_timer_rejects_non_positive(manager, seconds):
    with pytest.raises(ValueError):
        manager.start_timer(seconds)
    assert manager.list() == []


def test_list_sorted_by_due_and_alias(manager):
    manager.start_timer(300, "later")
    manager.start_timer(30, "sooner")
    listing = manager.list()
    assert "sooner" in listing[0] and "later" in listing[1]
    assert manager.list_timers() == listing


def test_describe_formats():
    now = datetime.now()
    assert "1h 1m 1s left" in TimerItem(1, "x", now + timedelta(seconds=3661, milliseconds=500)).describe()
    assert "2m 5s left" in TimerItem(1, "x", now + timedelta(seconds=125, milliseconds=500)).describe()
    assert "42s left" in TimerItem(1, "x", now + timedelta(seconds=42, milliseconds=500)).describe()
    alarm = TimerItem(1, "wake", datetime(2026, 1, 1, 7, 5), is_alarm=True).describe()
    assert alarm == "Alarm 'wake' at 7:05 AM"
    assert TimerItem(1, "pm", datetime(2026, 1, 1, 15, 0), is_alarm=True).describe() == "Alarm 'pm' at 3:00 PM"


def test_remaining_seconds_never_negative():
    assert TimerItem(1, "x", datetime.now() - timedelta(hours=1)).remaining_seconds() == 0.0


# ---------------------------------------------------------------------- cancel
def test_cancel_by_label_substring_and_id(manager):
    manager.start_timer(100, "Pasta")
    manager.start_timer(100, "laundry")
    third = manager.start_timer(100, "pizza")
    assert manager.cancel("PAS") == ["Pasta"]
    assert manager.cancel(str(third.timer_id)) == ["pizza"]
    assert manager.cancel("nope") == []
    assert len(manager.list()) == 1


@pytest.mark.parametrize("query", ["", "all", "ALL", "everything", "timers", "alarms", None, "  "])
def test_cancel_everything_phrases(manager, query):
    manager.start_timer(100, "a")
    manager.set_alarm(3, 0, "b")
    assert sorted(manager.cancel(query)) == ["a", "b"]
    assert manager.list() == []


# ---------------------------------------------------------------------- alarms
def test_alarm_for_past_time_is_tomorrow(manager, fixed_now):
    item = manager.set_alarm(9, 30, "standup")  # now is 10:00
    assert item.is_alarm and item.label == "standup"
    assert item.due == datetime(2026, 10, 30, 9, 30)


def test_alarm_for_future_time_is_today(manager, fixed_now):
    assert manager.set_alarm(15, 45).due == datetime(2026, 10, 29, 15, 45)


def test_alarm_for_exact_current_minute_is_tomorrow(manager, fixed_now):
    assert manager.set_alarm(10, 0).due == datetime(2026, 10, 30, 10, 0)


def test_alarm_default_label_and_seconds_zeroed(manager, fixed_now):
    FixedDatetime.fixed = datetime(2026, 10, 29, 10, 0, 37, 999)
    try:
        item = manager.set_alarm(10, 1)
    finally:
        FixedDatetime.fixed = datetime(2026, 10, 29, 10, 0, 0)
    assert item.label == "Alarm"
    assert (item.due.second, item.due.microsecond) == (0, 0)


# ---------------------------------------------------------------------- expiry
def test_timer_expiry_speaks_and_notifies(manager, mouth, app_state):
    events = []
    app_state.subscribe_events(lambda kind, msg, data: events.append((kind, msg)))
    manager.start_timer(0.05, "tea")
    assert wait_for(lambda: mouth.spoken)
    assert mouth.spoken == ["Your timer tea is done."]
    assert events == [("timer", "Timer: tea")]
    assert manager.list() == []


def test_expiry_message_wording_for_default_labels(mouth, app_state):
    manager = TimerManager(mouth=mouth, app_state=app_state)
    manager._expire(TimerItem(1, "Timer 1", datetime.now()))
    manager._expire(TimerItem(2, "wake up", datetime.now(), is_alarm=True))
    manager._expire(TimerItem(3, "Alarm", datetime.now(), is_alarm=True))
    assert mouth.spoken == ["Timer 1 is done.", "Your alarm wake up is done.", "Alarm is done."]


def test_expiry_without_mouth_or_state_does_not_crash():
    manager = TimerManager()
    manager._expire(TimerItem(1, "x", datetime.now()))


def test_chime_plays_three_times(mouth, monkeypatch):
    played = []
    monkeypatch.setattr("core.sound_fx.play_sound", lambda key: played.append(key))
    monkeypatch.setattr(tm_mod.time, "sleep", lambda s: None)  # speeds up the chime thread only
    manager = TimerManager(mouth=mouth)
    manager._expire(TimerItem(1, "x", datetime.now()))
    assert wait_for(lambda: len(played) == 3)
    assert set(played) == {"activation"}


def test_timers_fire_in_due_order(manager, mouth):
    manager.start_timer(0.25, "second")
    manager.start_timer(0.05, "first")  # added later but due earlier: scheduler must re-plan
    assert wait_for(lambda: len(mouth.spoken) == 2)
    assert mouth.spoken == ["Your timer first is done.", "Your timer second is done."]


def test_short_timer_preempts_long_one(manager, mouth):
    manager.start_timer(60, "long")
    time.sleep(0.05)
    manager.start_timer(0.05, "short")
    assert wait_for(lambda: mouth.spoken)
    assert mouth.spoken == ["Your timer short is done."]
    assert len(manager.list()) == 1


def test_cancelled_timer_never_fires(manager, mouth):
    manager.start_timer(0.15, "ghost")
    assert manager.cancel("ghost") == ["ghost"]
    time.sleep(0.4)
    assert mouth.spoken == []


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_mouth_failure_does_not_kill_scheduler(app_state):
    class BadMouth:
        calls = 0

        def speak(self, text, interrupt=False):
            BadMouth.calls += 1
            raise RuntimeError("tts broke")

    manager = TimerManager(mouth=BadMouth(), app_state=app_state)
    manager.start_timer(0.05, "one")
    manager.start_timer(0.15, "two")
    assert wait_for(lambda: BadMouth.calls >= 2, timeout=1.0), "scheduler thread died after the first mouth failure"
