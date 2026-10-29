"""core.stt.gemini_live: transcript assembly and completion logic (no network, no start())."""

import time
from types import SimpleNamespace

import numpy as np
import pytest
from google.genai import types

from core.stt.gemini_live import GeminiLiveSession, VOICED_RMS


# ------------------------------------------------------------------ message builders
def seg(text):
    return types.LiveServerMessage(server_content=types.LiveServerContent(input_transcription=types.Transcription(text=text)))


def activity(kind):
    return types.LiveServerMessage(voice_activity=types.VoiceActivity(voice_activity_type=getattr(types.VoiceActivityType, kind)))


START, END = "ACTIVITY_START", "ACTIVITY_END"


def loud(n=1280, amp=8000):
    t = np.arange(n)
    return (amp * np.sin(2 * np.pi * 440 * t / 16000)).astype(np.int16).tobytes()


def silence(n=1280):
    return np.zeros(n, dtype=np.int16).tobytes()


@pytest.fixture
def s():
    session = GeminiLiveSession("key")
    session._connected.set()
    return session


def end_stream(session, ago=0.0):
    session._ended_at = time.monotonic() - ago


# --------------------------------------------------------------- transcript
def test_multi_segment_concatenation(s):
    for text in ("Hello there.", "  This is the second part. ", "And a third."):
        s._handle(seg(text))
    assert s.transcript() == "Hello there. This is the second part. And a third."
    assert s.partial_text() == s.transcript()


def test_empty_and_whitespace_segments_ignored(s):
    s._handle(seg(""))
    s._handle(seg("   "))
    s._handle(types.LiveServerMessage())  # no content at all
    s._handle(types.LiveServerMessage(server_content=types.LiveServerContent()))
    assert s.transcript() == ""


def test_plain_namespace_messages_work_too(s):
    msg = SimpleNamespace(server_content=SimpleNamespace(input_transcription=SimpleNamespace(text="hi")),
                          voice_activity=None, go_away=None)
    s._handle(msg)
    assert s.transcript() == "hi"


def test_go_away_is_tolerated(s):
    s._handle(SimpleNamespace(go_away=SimpleNamespace(time_left="5s"), server_content=None, voice_activity=None))
    assert s.error is None


def test_model_name_defaults(s):
    assert GeminiLiveSession("k", model="").model == "gemini-3.5-transcribe-live"
    assert GeminiLiveSession("k", model="x").model == "x"


# ------------------------------------------------------------- completion logic
def test_not_complete_before_stream_end(s):
    s._handle(seg("hello"))
    s._handle(activity(START))
    s._handle(activity(END))
    assert not s._is_complete()  # stream end was never requested


def test_complete_on_activity_end_after_stream_end(s):
    s._voiced = True
    s._handle(activity(START))
    end_stream(s)
    assert not s._is_complete()  # speaker still "active" per server VAD
    s._handle(seg("done"))
    assert not s._is_complete()
    s._handle(activity(END))
    assert s._is_complete()
    assert s.transcript() == "done"


def test_activity_end_before_stream_end_does_not_short_circuit(s):
    s._handle(activity(START))
    s._handle(activity(END))
    end_stream(s)  # just now: settle time has not elapsed
    assert not s._activity_end_after_stream_end
    assert not s._is_complete()
    end_stream(s, ago=s.SETTLE_SECONDS + 0.1)
    assert s._is_complete()


def test_settle_time_completion_when_silent(s):
    end_stream(s)
    assert not s._is_complete()  # inside settle window
    end_stream(s, ago=s.SETTLE_SECONDS + 0.05)
    assert s._is_complete()


def test_settle_requires_connection():
    session = GeminiLiveSession("k")  # never connected
    end_stream(session, ago=10)
    assert not session._is_complete()
    session._connected.set()
    assert session._is_complete()


def test_voiced_but_no_activity_does_not_complete(s):
    s.send_audio(loud())
    assert s._voiced
    end_stream(s, ago=5)  # far past the settle time
    assert not s._is_complete()
    # ... until the server's VAD finally reacts
    s._handle(activity(START))
    assert not s._is_complete()  # active speech
    s._handle(activity(END))
    assert s._is_complete()


def test_voiced_with_prior_complete_activity_completes_on_settle(s):
    s.send_audio(loud())
    s._handle(activity(START))
    s._handle(activity(END))  # before stream end
    end_stream(s, ago=s.SETTLE_SECONDS + 0.05)
    assert s._is_complete()


def test_speech_active_blocks_settle(s):
    s._handle(activity(START))
    end_stream(s, ago=30)
    assert not s._is_complete()


def test_error_or_done_completes_anytime(s):
    assert not s._is_complete()
    s.error = "boom"
    assert s._is_complete()
    other = GeminiLiveSession("k")
    other._done.set()
    assert other._is_complete()


# --------------------------------------------------------------- on_speech_end
def test_on_speech_end_fires_only_for_end(s):
    calls = []
    s.on_speech_end = lambda: calls.append(1)
    s._handle(activity(START))
    assert calls == []
    s._handle(activity(END))
    assert calls == [1]
    s._handle(seg("text"))
    assert calls == [1]


def test_on_speech_end_exception_is_swallowed(s):
    def boom():
        raise RuntimeError("callback bug")

    s.on_speech_end = boom
    s._handle(activity(END))  # must not raise
    assert not s._speech_active


def test_on_speech_end_may_be_unset(s):
    s._handle(activity(END))


# --------------------------------------------------------------------- send_audio
def test_send_audio_voiced_detection_and_queueing(s):
    s.send_audio(silence())
    assert not s._voiced
    s.send_audio(b"")
    assert s._audio.qsize() == 1  # empty chunks are not queued
    loud_chunk = loud()
    assert np.sqrt(np.mean(np.frombuffer(loud_chunk, dtype=np.int16).astype(float) ** 2)) / 32768 > VOICED_RMS
    s.send_audio(loud_chunk)
    assert s._voiced
    assert s._audio.qsize() == 2


def test_send_audio_dropped_after_finish_or_close(s):
    s.finish(timeout=0.0)
    s.send_audio(loud())
    assert not s._voiced
    assert s._audio.qsize() == 1  # only the end marker
    other = GeminiLiveSession("k")
    other.close()
    other.send_audio(loud())
    assert other._audio.qsize() == 1


# ----------------------------------------------------------------------- finish
def test_finish_returns_promptly_when_complete(s):
    s._handle(seg("first part"))
    s._handle(seg("second part"))
    s._voiced = True
    s._handle(activity(START))

    import threading

    threading.Timer(0.1, lambda: s._handle(activity(END))).start()
    t0 = time.monotonic()
    text = s.finish(timeout=3.0)
    assert time.monotonic() - t0 < 1.0
    assert text == "first part second part"
    assert s._activity_end_after_stream_end


def test_finish_settle_path_for_silent_session(s):
    s._handle(seg("short"))
    t0 = time.monotonic()
    assert s.finish(timeout=3.0) == "short"
    elapsed = time.monotonic() - t0
    assert s.SETTLE_SECONDS - 0.05 <= elapsed < 1.0


def test_finish_timeout_returns_partial_transcript():
    session = GeminiLiveSession("k")  # never connects -> can never complete
    session._handle(seg("partial words"))
    t0 = time.monotonic()
    text = session.finish(timeout=0.25)
    elapsed = time.monotonic() - t0
    assert text == "partial words"
    assert 0.2 <= elapsed < 1.0


def test_finish_twice_keeps_original_end_time(s):
    s.finish(timeout=0.0)
    first = s._ended_at
    time.sleep(0.01)
    s.finish(timeout=0.0)
    assert s._ended_at == first
    assert s._audio.qsize() == 1  # only one end marker queued


def test_finish_returns_immediately_on_error():
    session = GeminiLiveSession("k")
    session.error = "Your Gemini API key was rejected."
    t0 = time.monotonic()
    assert session.finish(timeout=3.0) == ""
    assert time.monotonic() - t0 < 0.5


def test_connected_property():
    session = GeminiLiveSession("k")
    assert not session.connected
    session._connected.set()
    assert session.connected


def test_fail_maps_exception_to_user_message(s):
    s._fail(RuntimeError("Connection reset by peer"))
    assert "internet connection" in s.error
