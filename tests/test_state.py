"""core.state.AppState: change notifications, events, history cap."""

from core.state import AppState, MAX_HISTORY


def test_property_notifications_only_on_change():
    s = AppState()
    hits = []
    s.subscribe(lambda: hits.append(s.status))
    s.status = "Idle"
    assert hits == ["Idle"]
    s.status = "Idle"  # unchanged
    assert hits == ["Idle"]
    s.status = "Thinking"
    assert hits == ["Idle", "Thinking"]


def test_all_properties_notify_and_store():
    s = AppState()
    hits = []
    s.subscribe(lambda: hits.append(1))
    s.last_command = "hi"
    s.last_action = "act"
    s.is_paused = True
    s.is_paused = True
    s.is_paused = 0  # coerced to bool
    assert (s.last_command, s.last_action, s.is_paused) == ("hi", "act", False)
    assert len(hits) == 4
    s.last_command = "hi"
    assert len(hits) == 4


def test_initial_state():
    s = AppState()
    assert s.status == "Starting" and s.last_command == "" and s.last_action == "" and s.last_error == ""
    assert s.history == [] and s.is_paused is False


def test_subscribe_is_idempotent_and_unsubscribe_works():
    s = AppState()
    hits = []

    def cb():
        hits.append(1)

    s.subscribe(cb)
    s.subscribe(cb)
    s.status = "A"
    assert hits == [1]
    s.unsubscribe(cb)
    s.unsubscribe(cb)
    s.status = "B"
    assert hits == [1]


def test_failing_subscriber_does_not_break_state():
    s = AppState()
    seen = []
    s.subscribe(lambda: 1 / 0)
    s.subscribe(lambda: seen.append(1))
    s.status = "X"
    assert s.status == "X" and seen == [1]


def test_events_delivered_with_data():
    s = AppState()
    got = []
    s.subscribe_events(lambda kind, msg, data: got.append((kind, msg, data)))
    s.subscribe_events(lambda *a: 1 / 0)  # failing subscriber is isolated
    s.notify_event("learned", "a -> b", original="a", corrected="b")
    s.notify_event("done")
    assert got == [("learned", "a -> b", {"original": "a", "corrected": "b"}), ("done", "", {})]


def test_events_do_not_trigger_property_callbacks():
    s = AppState()
    hits = []
    s.subscribe(lambda: hits.append(1))
    s.notify_event("thinking", "x")
    assert hits == []


def test_last_error_comes_only_from_error_events():
    s = AppState()
    s.notify_event("failed", "not an error")
    s.notify_event("done", "ok")
    assert s.last_error == ""
    s.notify_event("error", "")
    assert s.last_error == ""
    s.notify_event("error", "Gemini is down")
    assert s.last_error == "Gemini is down"
    s.notify_event("done", "ok")
    assert s.last_error == "Gemini is down"  # sticky until the next error


def test_history_entries_and_notification():
    s = AppState()
    hits = []
    s.subscribe(lambda: hits.append(1))
    s.add_history("open notepad", "open_app", [{"status": "success", "action": "x"}], "Done.")
    s.add_history("bare", "Reply")
    first, second = s.history
    assert first["command"] == "open notepad" and first["reply"] == "Done." and first["results"][0]["status"] == "success"
    assert second["results"] == [] and second["reply"] == ""
    assert first["timestamp"] <= second["timestamp"]
    assert len(hits) == 2


def test_history_is_capped_keeping_newest():
    s = AppState()
    for i in range(MAX_HISTORY + 30):
        s.add_history(f"cmd {i}", "a")
    h = s.history
    assert len(h) == MAX_HISTORY
    assert h[0]["command"] == "cmd 30" and h[-1]["command"] == f"cmd {MAX_HISTORY + 29}"


def test_history_property_is_a_copy_and_clear_notifies():
    s = AppState()
    s.add_history("a", "b")
    s.history.clear()
    assert len(s.history) == 1
    hits = []
    s.subscribe(lambda: hits.append(1))
    s.clear_history()
    assert s.history == [] and hits == [1]
