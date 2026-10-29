"""core.mouth: audio decoding and queue/worker behaviour (SAPI and speakers are never touched)."""

import io
import wave

import numpy as np
import pytest

from core.mouth import Mouth, decode_audio


def make_wav(samples, rate=24000, channels=1):
    bio = io.BytesIO()
    with wave.open(bio, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(np.asarray(samples, dtype=np.int16).tobytes())
    return bio.getvalue()


# --------------------------------------------------------------- decode_audio
def test_decode_wav_mono():
    samples = np.arange(-50, 50, dtype=np.int16)
    out, rate = decode_audio(make_wav(samples, 22050), "audio/wav")
    assert rate == 22050
    assert out.dtype == np.int16
    assert np.array_equal(out, samples)


def test_decode_wav_ignores_mime_and_rate_hint():
    out, rate = decode_audio(make_wav([1, 2, 3], 16000), "audio/L16;rate=48000")
    assert rate == 16000 and list(out) == [1, 2, 3]


def test_decode_wav_stereo_is_mixed_down():
    interleaved = np.array([100, 300, 200, 400, -100, -300], dtype=np.int16)  # 3 frames L/R
    out, rate = decode_audio(make_wav(interleaved, 24000, channels=2), None)
    assert list(out) == [200, 300, -200]
    assert rate == 24000


def test_decode_raw_l16_defaults_to_24k():
    raw = np.array([1, -2, 3, -4], dtype=np.int16).tobytes()
    out, rate = decode_audio(raw, None)
    assert rate == 24000 and list(out) == [1, -2, 3, -4]
    out, rate = decode_audio(raw, "audio/L16;codec=pcm")
    assert rate == 24000


@pytest.mark.parametrize("mime,expected", [
    ("audio/L16;codec=pcm;rate=16000", 16000),
    ("audio/L16;rate=44100", 44100),
    ("audio/pcm;rate=22050;channels=1", 22050),
    ("audio/L16;rate=bogus", 24000),
    ("audio/L16;rate=", 24000),
])
def test_decode_raw_l16_reads_rate_from_mime(mime, expected):
    raw = np.zeros(10, dtype=np.int16).tobytes()
    assert decode_audio(raw, mime)[1] == expected


def test_decode_short_riff_lookalike_raw_data_not_confused():
    # raw PCM that does not start with RIFF is never parsed as a container
    raw = b"\x01\x00\x02\x00"
    out, _ = decode_audio(raw, None)
    assert list(out) == [1, 2]


# ----------------------------------------------------------------- Mouth queue
class NoWorkerMouth(Mouth):
    """Same public behaviour, but nothing consumes the queue, so state is deterministic."""

    def _worker(self):
        return


class Cfg:
    def __init__(self, provider="windows"):
        self.provider = provider

    def get(self, key, default=None):
        return {"tts.provider": self.provider}.get(key, default)


def test_provider_none_never_queues():
    m = NoWorkerMouth(Cfg("none"))
    m.speak("hello")
    m.speak("hello", interrupt=True)
    assert m._queue.qsize() == 0
    assert m._generation == 0  # interrupt did not even stop anything


def test_blank_text_never_queues():
    m = NoWorkerMouth(Cfg("windows"))
    for text in ("", "   ", None, "\n"):
        m.speak(text)
    assert m._queue.qsize() == 0


def test_speak_queues_stripped_text_with_generation():
    m = NoWorkerMouth(Cfg("windows"))
    m.speak("  hello world \n")
    assert m._queue.get_nowait() == (0, "hello world")


def test_interrupt_and_stop_drop_queued_speech():
    m = NoWorkerMouth(Cfg("windows"))
    m.speak("one")
    m.speak("two")
    assert m._queue.qsize() == 2
    m.speak("three", interrupt=True)
    assert m._generation == 1
    assert m._queue.get_nowait() == (1, "three")
    assert m._queue.empty()
    assert m._stop.is_set()
    m.speak("four")
    m.stop()
    assert m._queue.empty() and m._generation == 2


def test_provider_defaults_to_windows_without_config_or_value():
    assert NoWorkerMouth(None)._provider() == "windows"
    assert NoWorkerMouth(Cfg(""))._provider() == "windows"
    assert NoWorkerMouth(Cfg(None))._provider() == "windows"
    assert NoWorkerMouth(Cfg("gemini"))._provider() == "gemini"


def test_wait_until_done_returns_when_idle():
    m = NoWorkerMouth(Cfg("none"))
    m.wait_until_done(timeout=1.0)
    assert not m.is_speaking


def test_wait_until_done_times_out_when_queue_never_drains():
    import time

    m = NoWorkerMouth(Cfg("windows"))
    m.speak("stuck")
    t0 = time.monotonic()
    m.wait_until_done(timeout=0.2)
    assert 0.15 <= time.monotonic() - t0 < 1.0


# ---------------------------------------------------------------- Mouth worker
class RecordingMouth(Mouth):
    """Real worker thread, but SAPI/Gemini are replaced with recorders."""

    def __init__(self, config, gemini_error=None):
        self.spoken, self.gemini_spoken = [], []
        self.gemini_error = gemini_error
        super().__init__(config)

    def _create_sapi(self):
        return object()

    def _speak_sapi(self, voice, text):
        self.spoken.append(text)

    def _speak_gemini(self, text):
        if self.gemini_error:
            raise self.gemini_error
        self.gemini_spoken.append(text)


def test_worker_speaks_in_order_and_clears_speaking_flag():
    m = RecordingMouth(Cfg("windows"))
    m.speak("a")
    m.speak("b")
    m.wait_until_done(timeout=3.0)
    assert m.spoken == ["a", "b"]
    assert not m.is_speaking


def test_worker_skips_stale_generation_items():
    m = RecordingMouth(Cfg("windows"))
    m._queue.put((m._generation - 1, "stale"))
    m.speak("fresh")
    m.wait_until_done(timeout=3.0)
    assert m.spoken == ["fresh"]


def test_gemini_provider_uses_gemini_backend():
    m = RecordingMouth(Cfg("gemini"))
    m.speak("neural voice")
    m.wait_until_done(timeout=3.0)
    assert m.gemini_spoken == ["neural voice"] and m.spoken == []


def test_gemini_failure_falls_back_to_windows_voice():
    m = RecordingMouth(Cfg("gemini"), gemini_error=RuntimeError("quota"))
    m.speak("still audible")
    m.wait_until_done(timeout=3.0)
    assert m.spoken == ["still audible"]


def test_worker_survives_backend_exception():
    class Flaky(RecordingMouth):
        calls = 0

        def _speak_sapi(self, voice, text):
            Flaky.calls += 1
            if Flaky.calls == 1:
                raise RuntimeError("COM error")
            self.spoken.append(text)

    m = Flaky(Cfg("windows"))
    m.speak("first")
    m.wait_until_done(timeout=3.0)
    m.speak("second")
    m.wait_until_done(timeout=3.0)
    assert m.spoken == ["second"]
