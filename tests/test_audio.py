"""core.audio: resampler, hub fan-out/preroll, recorder, rms, wav helper (no devices opened)."""

import io
import threading
import time
import wave

import numpy as np
import pytest

from core.audio import (AudioHub, AudioRecorder, BLOCK_BYTES, BLOCK_SAMPLES, PREROLL_BLOCKS, SAMPLE_RATE,
                        _Resampler, pcm_to_wav, rms)


def sine(rate, seconds=2.0, freq=440.0, amp=10000):
    n = int(rate * seconds)
    return (amp * np.sin(2 * np.pi * freq * np.arange(n) / rate)).astype(np.int16)


def resample_in_blocks(rate, x, block_sizes):
    r = _Resampler(rate)
    outs, i, k = [], 0, 0
    while i < len(x):
        size = block_sizes[k % len(block_sizes)]
        outs.append(r.process(x[i:i + size]))
        i += size
        k += 1
    return np.concatenate(outs)


def fit_sine(out, freq=440.0, skip=2000):
    """Least-squares amplitude and residual RMS of a 16 kHz sine (ignores the filter warm-up)."""
    y = out[skip:-200].astype(float)
    n = np.arange(len(y)) + skip
    basis = np.stack([np.sin(2 * np.pi * freq * n / SAMPLE_RATE), np.cos(2 * np.pi * freq * n / SAMPLE_RATE)], axis=1)
    coef, *_ = np.linalg.lstsq(basis, y, rcond=None)
    return float(np.hypot(*coef)), float(np.sqrt(np.mean((y - basis @ coef) ** 2)))


# ------------------------------------------------------------------ resampler
@pytest.mark.parametrize("rate", [48000, 44100, 32000])
def test_resampler_output_length(rate):
    x = sine(rate, 2.0)
    out = resample_in_blocks(rate, x, [int(rate * 0.04)])
    assert out.dtype == np.int16
    assert abs(len(out) - 2 * SAMPLE_RATE) <= 2


@pytest.mark.parametrize("rate", [48000, 44100])
def test_resampler_sine_accuracy_over_many_small_blocks(rate):
    x = sine(rate, 2.0, amp=10000)
    out = resample_in_blocks(rate, x, [int(rate * 0.04)])
    amp, resid = fit_sine(out)
    assert amp == pytest.approx(10000, rel=0.02)
    assert resid < 30  # < 0.3 % of amplitude: no clicks, no phase jumps at block seams


@pytest.mark.parametrize("rate", [48000, 44100])
@pytest.mark.parametrize("blocks", [[100], [37, 91, 1, 500, 2], [1280], [61]])
def test_resampler_is_block_size_invariant(rate, blocks):
    x = sine(rate, 1.0)
    reference = resample_in_blocks(rate, x, [len(x)])
    out = resample_in_blocks(rate, x, blocks)
    n = min(len(out), len(reference))
    assert abs(len(out) - len(reference)) <= 1
    assert np.abs(out[:n].astype(int) - reference[:n].astype(int)).max() <= 1


def test_resampler_rejects_aliasing_frequencies():
    # 10 kHz is above the 8 kHz output Nyquist; without the low-pass it would alias to 6 kHz.
    x = sine(48000, 1.0, freq=10000.0, amp=10000)
    out = resample_in_blocks(48000, x, [1920])
    assert np.abs(out[500:]).max() < 400  # >28 dB down


def test_resampler_passes_speech_band_frequencies():
    for freq in (300.0, 1000.0, 3400.0):
        out = resample_in_blocks(48000, sine(48000, 1.0, freq=freq), [1920])
        amp, _ = fit_sine(out[:12000], freq=freq, skip=1000)
        assert amp == pytest.approx(10000, rel=0.05), freq


def test_resampler_silence_and_clipping():
    r = _Resampler(48000)
    assert not r.process(np.zeros(4800, dtype=np.int16)).any()
    loud = np.full(9600, 32767, dtype=np.int16)
    out = r.process(loud)
    assert out.max() <= 32767 and out.min() >= -32768


def test_resampler_handles_empty_block():
    r = _Resampler(44100)
    r.process(sine(44100, 0.1))
    assert len(r.process(np.zeros(0, dtype=np.int16))) in (0, 1)


# --------------------------------------------------------------------- helpers
def test_rms():
    assert rms(b"") == 0.0
    assert rms(np.zeros(100, dtype=np.int16).tobytes()) == 0.0
    full = np.full(100, 32767, dtype=np.int16).tobytes()
    assert rms(full) == pytest.approx(1.0, abs=1e-3)
    assert rms(sine(16000, 0.1, amp=16384).tobytes()) == pytest.approx(0.5 / np.sqrt(2), rel=0.02)


def test_pcm_to_wav_header_and_payload():
    pcm = sine(16000, 0.25).tobytes()
    wav = pcm_to_wav(pcm)
    assert wav[:4] == b"RIFF" and wav[8:12] == b"WAVE"
    with wave.open(io.BytesIO(wav)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 16000)
        assert w.readframes(w.getnframes()) == pcm
    with wave.open(io.BytesIO(pcm_to_wav(pcm, 24000))) as w:
        assert w.getframerate() == 24000


def test_pcm_to_wav_empty():
    with wave.open(io.BytesIO(pcm_to_wav(b""))) as w:
        assert w.getnframes() == 0


# -------------------------------------------------------------------------- hub
def block(value=1000):
    samples = np.full(BLOCK_SAMPLES, value, dtype=np.int16)
    return samples.tobytes(), samples


def test_block_constants():
    assert BLOCK_SAMPLES == 1280 and BLOCK_BYTES == 2560 and PREROLL_BLOCKS == 6 and SAMPLE_RATE == 16000


def test_publish_fans_out_updates_level_and_preroll():
    hub = AudioHub(config=None)
    got_a, got_b = [], []
    ta = hub.subscribe(got_a.append)
    tb = hub.subscribe(got_b.append)
    assert ta != tb
    data, samples = block(16384)
    hub._publish(data, samples)
    assert got_a == [data] and got_b == [data]
    assert hub.level == pytest.approx(0.5, abs=1e-3)
    assert hub.preroll() == [data]
    hub.unsubscribe(ta)
    hub._publish(data, samples)
    assert len(got_a) == 1 and len(got_b) == 2
    hub.unsubscribe(ta)  # unknown token is harmless
    hub.unsubscribe(999)


def test_failing_subscriber_does_not_block_others():
    hub = AudioHub(config=None)
    got = []

    def bad(_):
        raise RuntimeError("consumer bug")

    hub.subscribe(bad)
    hub.subscribe(got.append)
    data, samples = block()
    hub._publish(data, samples)
    assert got == [data]


def test_preroll_is_bounded_and_oldest_first():
    hub = AudioHub(config=None)
    blocks = [block(i + 1) for i in range(PREROLL_BLOCKS + 3)]
    for data, samples in blocks:
        hub._publish(data, samples)
    pre = hub.preroll()
    assert len(pre) == PREROLL_BLOCKS
    assert pre == [d for d, _ in blocks[-PREROLL_BLOCKS:]]


def test_hub_not_open_by_default_and_level_for_silence():
    hub = AudioHub(config=None)
    assert not hub.is_open
    data, samples = block(0)
    hub._publish(data, samples)
    assert hub.level == 0.0


def test_hub_subscribes_to_config_and_ignores_changes_when_stopped(config):
    hub = AudioHub(config)
    opened = []
    hub._open_stream = lambda: opened.append(1)
    config.set("audio.microphone", "Other mic")
    config.save()
    assert opened == []  # not running -> never touches a device


def test_hub_reopens_stream_when_microphone_changes_while_running(config):
    hub = AudioHub(config)
    hub._running = True
    hub._device_label = config.get("audio.microphone")
    log = []
    hub._close_stream = lambda: log.append("close")
    hub._open_stream = lambda: log.append("open")
    config.save()  # unchanged -> nothing
    assert log == []
    config.set("audio.microphone", "USB Mic (Device 3)")
    config.save()
    assert log == ["close", "open"]


def test_dispatch_loop_reblocks_resampled_audio_into_80ms_blocks():
    hub = AudioHub(config=None)
    hub._running = True
    hub._resampler = _Resampler(48000)
    received = []
    hub.subscribe(received.append)
    thread = threading.Thread(target=hub._dispatch_loop, daemon=True)
    thread.start()
    x = sine(48000, 1.0)
    for i in range(0, len(x), 1920):  # 40 ms device callbacks
        hub._raw.put(x[i:i + 1920].tobytes())
    deadline = time.monotonic() + 3
    while len(received) < 12 and time.monotonic() < deadline:
        time.sleep(0.01)
    hub._running = False
    assert len(received) == 12  # 16000 / 1280 = 12.5 complete blocks
    assert all(len(b) == BLOCK_BYTES for b in received)
    joined = np.frombuffer(b"".join(received), dtype=np.int16)
    amp, resid = fit_sine(joined[:15000], skip=1000)
    assert amp == pytest.approx(10000, rel=0.03) and resid < 40


def test_dispatch_loop_without_resampler_passes_blocks_through():
    hub = AudioHub(config=None)
    hub._running = True
    received = []
    hub.subscribe(received.append)
    threading.Thread(target=hub._dispatch_loop, daemon=True).start()
    pcm = sine(16000, 0.5).tobytes()
    for i in range(0, len(pcm), 1000):  # odd-sized chunks
        hub._raw.put(pcm[i:i + 1000])
    deadline = time.monotonic() + 3
    while len(received) < 6 and time.monotonic() < deadline:
        time.sleep(0.01)
    hub._running = False
    assert b"".join(received) == pcm[:6 * BLOCK_BYTES]


def test_callback_drops_when_queue_full():
    hub = AudioHub(config=None)
    for _ in range(hub._raw.maxsize + 20):
        hub._callback(b"\x00\x00", 1, None, None)  # must never block or raise
    assert hub._raw.qsize() == hub._raw.maxsize


# --------------------------------------------------------------------- recorder
def test_recorder_collects_blocks_and_stops():
    hub = AudioHub(config=None)
    rec = AudioRecorder(hub).start()
    blocks = [block(i + 1)[0] for i in range(3)]
    for b in blocks:
        hub._publish(b, np.frombuffer(b, dtype=np.int16))
    assert rec.stop() == b"".join(blocks)
    hub._publish(blocks[0], np.frombuffer(blocks[0], dtype=np.int16))
    assert rec.stop() == b"".join(blocks)  # unsubscribed; second stop is harmless
    assert rec.queue.qsize() == 3
    assert rec.queue.get_nowait() == blocks[0]


def test_recorder_with_preroll_includes_earlier_audio():
    hub = AudioHub(config=None)
    all_blocks = [block(i + 1)[0] for i in range(8)]
    for b in all_blocks[:7]:
        hub._publish(b, np.frombuffer(b, dtype=np.int16))
    rec = AudioRecorder(hub, include_preroll=True).start()
    hub._publish(all_blocks[7], np.frombuffer(all_blocks[7], dtype=np.int16))
    pcm = rec.stop()
    assert pcm == b"".join(all_blocks[-(PREROLL_BLOCKS + 1):])  # 6 pre-roll blocks + 1 live block
    assert rec.queue.qsize() == PREROLL_BLOCKS + 1


def test_recorder_without_preroll_ignores_earlier_audio():
    hub = AudioHub(config=None)
    b = block(5)
    hub._publish(*b)
    rec = AudioRecorder(hub).start()
    assert rec.stop() == b""
