"""finalize_turn: the transcript of one speech turn, or a specific reason why there is none."""

import logging

import numpy as np

from core.stt import STTError, finalize_turn

LOUD = np.full(1280 * 10, 3000, dtype=np.int16).tobytes()   # 0.8 s of "speech"
SILENT = np.zeros(1280 * 10, dtype=np.int16).tobytes()


class Session:
    def __init__(self, text="", error=None, timed_out=False):
        self.text, self.error, self.timed_out, self.closed = text, error, timed_out, False

    def finish(self, timeout=3.0):
        return self.text

    def close(self):
        self.closed = True

    def diagnostics(self):
        return {"connected": True, "vad_seen": False, "timed_out": self.timed_out}


class STT:
    provider = "gemini"
    last_error = None

    def __init__(self, text="", error=None):
        self.text, self.error, self.calls = text, error, 0

    def transcribe(self, pcm):
        self.calls += 1
        if self.error:
            raise STTError(self.error)
        return self.text


def test_confirmed_stream_text_skips_batch(caplog):
    stt, session = STT("batch"), Session("streamed")
    with caplog.at_level(logging.INFO):
        r = finalize_turn(stt, session, LOUD, 1.0)
    assert (r.text, r.source, stt.calls) == ("streamed", "gemini streaming", 0)
    assert session.closed
    assert "STT turn ok [Dictation] via gemini streaming" in caplog.text


def test_batch_error_is_the_reason(caplog):
    r = finalize_turn(STT(error="Gemini is overloaded right now (high demand). Try again shortly."), None, LOUD, 1.0)
    assert r.text == "" and r.is_error
    assert r.reason == "Gemini is overloaded right now (high demand). Try again shortly."
    assert "STT turn FAILED" in caplog.text and "batch_error" in caplog.text


def test_dead_microphone_is_detected():
    r = finalize_turn(STT(""), Session(""), LOUD[:2560], 1.0, held_ms=3000, live_audio_ms=160, device="Fifine")
    assert r.is_error and r.reason.startswith("The microphone stopped sending audio (Fifine)")


def test_silent_microphone_is_detected():
    r = finalize_turn(STT(""), Session(""), SILENT, 1.0, held_ms=800, live_audio_ms=800, device="Mic")
    assert r.is_error and "silent" in r.reason


def test_zero_length_pcm_reports_instead_of_crashing():
    r = finalize_turn(STT(""), None, b"", 1.0, held_ms=100, live_audio_ms=0)
    assert r.text == "" and r.reason


def test_session_finish_crash_still_falls_back_to_batch():
    class Broken(Session):
        def finish(self, timeout=3.0):
            raise RuntimeError("boom")

    r = finalize_turn(STT("from batch"), Broken(), LOUD, 1.0)
    assert (r.text, r.source) == ("from batch", "gemini batch")


def test_stream_diagnostics_are_logged_on_failure(caplog):
    finalize_turn(STT(""), Session("", timed_out=True), LOUD, 1.0)
    assert "'vad_seen': False" in caplog.text and "'timed_out': True" in caplog.text


def test_stream_error_from_capture_reaches_reason(caplog):
    r = finalize_turn(STT(""), None, LOUD, 1.0, kind="Command", extra={"stream_error": "Gemini Live hit a server error."})
    assert r.is_error and r.reason == "Live transcription failed: Gemini Live hit a server error."
    assert "failed during capture" in caplog.text
