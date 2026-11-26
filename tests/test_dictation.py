"""core.dictation: hotkey parsing and the push-to-talk pipeline driven with fakes (no listeners, no real keys)."""

import threading
import time

import numpy as np
import pytest
from pynput import keyboard

from core import dictation as dmod
from core.audio import AudioHub
from core.dictation import Dictation, parse_hotkey, _MODIFIER_GROUPS
from core.local_formatter import LocalFormatter
from core.stt import STTError

K = keyboard.Key


# ---------------------------------------------------------------- parse_hotkey
def test_default_hotkey_is_ctrl_alt():
    expected = [_MODIFIER_GROUPS["ctrl"], _MODIFIER_GROUPS["alt"]]
    assert parse_hotkey("ctrl+alt") == expected
    for blank in ("", None, "+", " + "):
        assert parse_hotkey(blank) == expected


def test_modifier_groups_cover_left_and_right_variants():
    ctrl, alt = parse_hotkey("ctrl+alt")
    assert {K.ctrl_l, K.ctrl_r} <= ctrl
    assert {K.alt_l, K.alt_r} <= alt
    assert parse_hotkey("win") == [_MODIFIER_GROUPS["win"]]
    assert {K.cmd_l, K.cmd_r} <= _MODIFIER_GROUPS["win"]


def test_parse_is_case_and_space_insensitive():
    assert parse_hotkey("Ctrl + Shift + F9") == [_MODIFIER_GROUPS["ctrl"], _MODIFIER_GROUPS["shift"], {K.f9}]
    assert parse_hotkey("CONTROL+alt") == parse_hotkey("ctrl+alt")


def test_parse_function_keys_space_and_characters():
    assert parse_hotkey("f9") == [{K.f9}]
    assert parse_hotkey("f24") == [{K.f24}]
    assert parse_hotkey("ctrl+space") == [_MODIFIER_GROUPS["ctrl"], {K.space}]
    assert parse_hotkey("ctrl+k") == [_MODIFIER_GROUPS["ctrl"], {keyboard.KeyCode.from_char("k")}]
    assert parse_hotkey("win+shift+s")[2] == {keyboard.KeyCode.from_char("s")}


def test_parse_side_specific_modifiers():
    assert parse_hotkey("right_ctrl") == [{K.ctrl_r}]
    assert K.alt_r in parse_hotkey("right_alt")[0]
    assert K.alt_l not in parse_hotkey("right_alt")[0]


def test_parse_skips_empty_parts():
    assert parse_hotkey("ctrl++alt") == parse_hotkey("ctrl+alt")


@pytest.mark.parametrize("spec", ["ctrl+banana", "f1x", "ctrl+enter", "esc", "alt_gr", "ctrl+ab"])
def test_parse_unknown_parts_raise_valueerror(spec):
    with pytest.raises(ValueError, match="Unknown hotkey part"):
        parse_hotkey(spec)


@pytest.mark.parametrize("spec", ["f99", "f0"])
def test_parse_nonexistent_function_key_is_a_valueerror(spec):
    with pytest.raises(ValueError):
        parse_hotkey(spec)


# ---------------------------------------------------------------------- fakes
class FakeSession:
    def __init__(self, text="", error=None):
        self.text, self.error = text, error
        self.audio, self.closed, self.finish_timeouts = [], False, []

    def send_audio(self, pcm):
        self.audio.append(pcm)

    def finish(self, timeout=3.0):
        self.finish_timeouts.append(timeout)
        return self.text

    def close(self):
        self.closed = True


class FakeSTT:
    provider = "gemini"

    def __init__(self, session=None, batch="", batch_error=None):
        self.session, self.batch, self.batch_error = session, batch, batch_error
        self.batch_calls = []

    def create_stream(self):
        return self.session

    def transcribe(self, pcm):
        self.batch_calls.append(pcm)
        if self.batch_error:
            raise self.batch_error
        return self.batch


class FakeBrain:
    def __init__(self, result=None, raises=None):
        self.result, self.raises, self.calls = result, raises, []

    def format_dictation(self, text):
        self.calls.append(text)
        return self.result if self.result is not None else text


class FakeLearner:
    def __init__(self):
        self.watched = []

    def watch(self, text):
        self.watched.append(text)


BLOCK = np.full(1280, 3000, dtype=np.int16).tobytes()


@pytest.fixture
def rig(config, hands, mouth, app_state, monkeypatch, tmp_path):
    """Builds a Dictation wired to fakes; returns a helper namespace."""
    monkeypatch.setattr(dmod, "MIN_HOLD_SECONDS", 0.05)
    monkeypatch.setattr(dmod, "POST_ROLL_SECONDS", 0.0)
    for name in ("set_cursor_listening", "set_cursor_transcribing", "restore_cursor", "set_cursor_failed"):
        monkeypatch.setattr(f"core.cursor_fx.{name}", lambda *a, **k: None)

    class Rig:
        pass

    r = Rig()
    r.events = []
    app_state.subscribe_events(lambda kind, msg, data: r.events.append((kind, msg)))
    r.hub = AudioHub(None)
    r.config, r.hands, r.state, r.mouth = config, hands, app_state, mouth
    r.learner = FakeLearner()

    def build(session=None, batch="", batch_error=None, brain=None):
        r.stt = FakeSTT(session, batch, batch_error)
        r.dictation = d = Dictation(config, r.hub, r.stt, hands, app_state=app_state, brain=brain, mouth=mouth, learner=r.learner)
        d.formatter = LocalFormatter(config, str(tmp_path / "snippets.json"))
        r.finished = threading.Event()
        original = d._process_turn

        def wrapped():
            try:
                original()
            finally:
                r.finished.set()

        d._process_turn = wrapped
        return d

    def press():
        r.dictation._on_press(K.ctrl)
        r.dictation._on_press(K.alt)

    def release():
        r.dictation._on_release(K.alt)

    def publish(n=2):
        for _ in range(n):
            r.hub._publish(BLOCK, np.frombuffer(BLOCK, dtype=np.int16))

    def dictate(hold=0.12, blocks=2):
        press()
        publish(blocks)
        time.sleep(hold)
        release()
        assert r.finished.wait(5), "dictation turn never finished"

    r.build, r.press, r.release, r.publish, r.dictate = build, press, release, publish, dictate
    return r


# -------------------------------------------------------------------- pipeline
def test_streaming_dictation_pastes_formatted_text(rig):
    rig.config.custom_dictionary = {"zac": "Zack"}
    session = FakeSession("hello zac")
    rig.build(session)
    rig.dictate()
    assert rig.hands.calls == [("paste_text", ("Hello Zack", True), {})]
    assert session.closed
    assert session.audio and all(chunk == BLOCK for chunk in session.audio)
    assert session.finish_timeouts == [3.0]
    assert rig.learner.watched == ["Hello Zack"]
    assert rig.state.last_command == "[Dictated] Hello Zack"
    entry = rig.state.history[-1]
    assert entry["action"] == "Dictation" and entry["command"] == "Hello Zack"
    assert [k for k, _ in rig.events] == ["listening", "transcribing", "done"]
    assert rig.state.status == "Idle"
    assert rig.stt.batch_calls == []
    assert rig.mouth.stopped == 1  # barge-in: stops any speech when the hotkey goes down


def test_restore_clipboard_setting_is_forwarded(rig):
    rig.config.set("dictation.restore_clipboard", False)
    rig.build(FakeSession("hi there"))
    rig.dictate()
    assert rig.hands.calls[0][1] == ("Hi there", False)


def test_empty_stream_falls_back_to_batch_with_recorded_audio(rig):
    session = FakeSession("", error="stream died")
    rig.build(session, batch="from batch")
    rig.dictate(blocks=3)
    assert rig.stt.batch_calls == [BLOCK * 3]
    assert rig.hands.calls[0][1][0] == "From batch"
    assert session.closed


def test_no_stream_at_all_uses_batch(rig):
    rig.build(None, batch="batch only")
    rig.dictate()
    assert rig.hands.calls[0][1][0] == "Batch only"


def test_nothing_recognised_reports_failure_and_pastes_nothing(rig):
    rig.build(FakeSession(""), batch="")
    rig.dictate()
    assert rig.hands.calls == []
    assert ("failed", "I didn't catch anything (the transcriber returned no text). Try again a little louder.") in rig.events
    assert rig.state.status == "Idle"
    entry = rig.state.history[-1]
    assert entry["results"][0]["status"] == "error" and "didn't catch" in entry["results"][0]["action"]


def test_stream_error_with_empty_batch_is_shown(rig):
    rig.build(FakeSession("", error="Gemini Live hit a server error. Try again."), batch="")
    rig.dictate()
    assert ("error", "Live transcription failed: Gemini Live hit a server error. Try again.") in rig.events
    assert rig.state.last_error.startswith("Live transcription failed")


def test_timed_out_stream_prefers_whole_clip_transcript(rig):
    session = FakeSession("partial words")
    session.timed_out = True
    rig.build(session, batch="the full sentence")
    rig.dictate()
    assert rig.hands.calls[0][1][0] == "The full sentence"


def test_timed_out_stream_partial_used_when_batch_empty(rig):
    session = FakeSession("partial words")
    session.timed_out = True
    rig.build(session, batch="")
    rig.dictate()
    assert rig.hands.calls[0][1][0] == "Partial words"


def test_busy_hotkey_press_is_reported(rig):
    rig.build(FakeSession("x"))
    with rig.dictation._busy:
        for _ in range(5):  # key auto-repeat while held
            rig.press()
    assert not rig.dictation.is_recording
    busy = [e for e in rig.events if e == ("failed", "Still finishing the previous dictation. Try again in a moment.")]
    assert len(busy) == 1


def test_batch_error_is_surfaced(rig):
    rig.build(None, batch_error=STTError("No Gemini API key"))
    rig.dictate()
    assert rig.hands.calls == []
    assert ("error", "No Gemini API key") in rig.events
    assert rig.state.last_error == "No Gemini API key"


def test_escape_cancels_without_pasting(rig):
    session = FakeSession("should not be pasted")
    rig.build(session)
    rig.press()
    rig.publish()
    time.sleep(0.1)
    rig.dictation._on_press(K.esc)
    assert rig.finished.wait(5)
    assert rig.hands.calls == []
    assert session.closed and session.finish_timeouts == []
    assert ("done", "Cancelled") in rig.events
    assert rig.state.status == "Idle"


def test_too_short_hold_is_ignored(rig):
    session = FakeSession("accidental tap")
    rig.build(session)
    rig.press()
    rig.release()  # immediately: shorter than MIN_HOLD
    assert rig.finished.wait(5)
    assert rig.hands.calls == []
    assert session.closed
    assert not any(k in ("done", "failed", "error") for k, _ in rig.events)
    assert rig.state.status == "Idle"


def test_smart_formatting_goes_through_brain_then_local_formatter(rig):
    rig.config.set("dictation.formatting", "smart")
    brain = FakeBrain(result="cleaned up text")
    rig.build(FakeSession("um cleaned uh up text"), brain=brain)
    rig.dictate()
    assert brain.calls == ["um cleaned uh up text"]
    assert rig.hands.calls[0][1][0] == "Cleaned up text"


def test_instant_formatting_never_calls_brain(rig):
    brain = FakeBrain(result="WRONG")
    rig.build(FakeSession("plain text"), brain=brain)
    rig.dictate()
    assert brain.calls == []
    assert rig.hands.calls[0][1][0] == "Plain text"


def test_snippet_expansion_in_pipeline(rig, tmp_path):
    (tmp_path / "snippets.json").write_text('{"my email": "me@example.com"}', encoding="utf-8")
    rig.build(FakeSession("My email."))
    rig.dictate()
    assert rig.hands.calls[0][1][0] == "me@example.com"


def test_paste_failure_is_reported_and_state_recovers(rig):
    rig.hands.raise_on["paste_text"] = RuntimeError("clipboard locked")
    rig.build(FakeSession("hello"))
    rig.dictate()
    assert ("error", "Dictation failed: clipboard locked") in rig.events
    assert rig.state.status == "Idle"
    assert rig.learner.watched == []


def test_second_dictation_after_first_works(rig):
    session1, session2 = FakeSession("first"), FakeSession("second")
    rig.build(session1)
    rig.dictate()
    rig.stt.session = session2
    rig.finished.clear()
    rig.dictate()
    assert [c[1][0] for c in rig.hands.calls] == ["First", "Second"]


# ----------------------------------------------------------- hotkey handling
def test_partial_hotkey_does_not_start(rig):
    rig.build(FakeSession("x"))
    rig.dictation._on_press(K.ctrl)
    assert not rig.dictation._recording
    rig.dictation._on_press(K.alt_r)  # right alt satisfies the alt group
    assert rig.dictation._recording
    rig.dictation._on_release(K.alt_r)
    assert rig.finished.wait(5)


def test_disabled_or_paused_ignores_hotkey(rig):
    rig.build(FakeSession("x"))
    rig.config.set("dictation.enabled", False)
    rig.press()
    assert not rig.dictation._recording
    rig.dictation._pressed.clear()
    rig.config.set("dictation.enabled", True)
    rig.state.is_paused = True
    rig.press()
    assert not rig.dictation._recording
    assert rig.stt.session is not None and not rig.hands.calls


def test_hotkey_change_via_config_and_invalid_value_kept(rig):
    d = rig.build(FakeSession("x"))
    rig.config.set("dictation.hotkey", "f9")
    rig.config.save()
    assert d._hotkey == [{K.f9}]
    rig.config.set("dictation.hotkey", "ctrl+banana")
    rig.config.save()
    assert d._hotkey == [{K.f9}]  # invalid spec ignored, old hotkey kept
    assert d._hotkey_spec == "f9"
    d._on_press(K.f9)
    assert d._recording
    d._on_release(K.f9)
    assert rig.finished.wait(5)


def test_max_duration_guard_stops_a_stuck_recording(rig):
    """A missed key-up must not record forever: dictation.max_seconds stops it."""
    rig.config.set("dictation.max_seconds", 0.3)
    d = rig.build(FakeSession("hello"))
    d._on_press(K.ctrl)
    d._on_press(K.alt)
    assert d._recording
    assert rig.finished.wait(5)  # finished without any key-up
    assert not d._recording
