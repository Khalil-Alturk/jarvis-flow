"""
Smart Jarvis - Audio capture hub
--------------------------------
Opens the microphone exactly once and fans 16 kHz / mono / int16 PCM out to any
number of consumers (wake word detector, dictation, command capture).

Previous versions opened the microphone three different ways at once
(PyAudio, sounddevice and SpeechRecognition), which fails on drivers that
don't allow shared capture. Everything now goes through this hub.

Consumers receive fixed 80 ms blocks (1280 samples), the frame size
openWakeWord expects, on a dispatcher thread - never on the real-time audio
callback - so a slow consumer cannot cause audio glitches.
"""

import collections
import logging
import queue
import threading
import time

import numpy as np

from core.audio_devices import get_device_index

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
BLOCK_SAMPLES = 1280  # 80 ms
BLOCK_BYTES = BLOCK_SAMPLES * 2
PREROLL_BLOCKS = 6  # ~480 ms kept so the first word before a hotkey press isn't lost


class _Resampler:
    """Streaming anti-aliased resampler from the device rate to 16 kHz."""

    def __init__(self, src_rate: int):
        from scipy import signal

        self.src_rate = src_rate
        self._signal = signal
        # Low-pass at ~7.2 kHz to avoid aliasing when decimating.
        self._taps = signal.firwin(63, 0.9 * (SAMPLE_RATE / 2), fs=src_rate)
        self._zi = np.zeros(len(self._taps) - 1)
        self._step = src_rate / SAMPLE_RATE  # input samples per output sample
        # Position of the next output sample, in coordinates of `buf` below
        # (buf[0] is the last filtered sample of the previous block).
        self._pos = 1.0
        self._last = 0.0

    def process(self, samples: np.ndarray) -> np.ndarray:
        if len(samples) == 0:
            return np.zeros(0, dtype=np.int16)
        filtered, self._zi = self._signal.lfilter(self._taps, 1.0, samples.astype(np.float64), zi=self._zi)
        buf = np.concatenate(([self._last], filtered))
        positions = np.arange(self._pos, len(buf) - 1 + 1e-9, self._step)
        out = np.interp(positions, np.arange(len(buf)), buf)
        next_pos = positions[-1] + self._step if len(positions) else self._pos
        self._pos = next_pos - len(filtered)
        self._last = buf[-1]
        return np.clip(np.round(out), -32768, 32767).astype(np.int16)


class AudioHub:
    """Single shared microphone stream with subscriber fan-out."""

    def __init__(self, config=None):
        self.config = config
        self._subscribers: dict[int, callable] = {}
        self._next_token = 1
        self._lock = threading.Lock()
        self._raw = queue.Queue(maxsize=500)
        self._preroll = collections.deque(maxlen=PREROLL_BLOCKS)
        self._stream = None
        self._resampler = None
        self._device_label = None
        self._running = False
        self._last_data = 0.0
        self.level = 0.0  # RMS of the latest block, 0..1, for UI meters
        self.device_description = "not started"

        if config is not None:
            config.subscribe(self._on_config_change)

    # ------------------------------------------------------------ lifecycle
    def start(self):
        if self._running:
            return
        self._running = True
        self._open_stream()
        threading.Thread(target=self._dispatch_loop, name="audio-dispatch", daemon=True).start()
        threading.Thread(target=self._watchdog_loop, name="audio-watchdog", daemon=True).start()

    def stop(self):
        self._running = False
        self._close_stream()

    def _on_config_change(self):
        label = self.config.get("audio.microphone") if self.config else None
        if self._running and label != self._device_label:
            logger.info(f"Microphone changed to '{label}'. Reopening audio stream.")
            self._close_stream()
            self._open_stream()

    def _open_stream(self):
        import sounddevice as sd

        label = self.config.get("audio.microphone") if self.config else None
        self._device_label = label
        dev_idx = get_device_index(label)

        candidates = []
        devices = [dev_idx, None] if dev_idx is not None else [None]
        for dev in devices:
            native = None
            try:
                native = int(sd.query_devices(dev, "input")["default_samplerate"])
            except Exception:
                pass
            for rate in (SAMPLE_RATE, native, 48000, 44100):
                if rate and (dev, rate) not in candidates:
                    candidates.append((dev, rate))

        for dev, rate in candidates:
            try:
                stream = sd.RawInputStream(
                    samplerate=rate,
                    channels=1,
                    dtype="int16",
                    blocksize=int(rate * 0.04),
                    device=dev,
                    callback=self._callback,
                )
                stream.start()
            except Exception as e:
                logger.debug(f"Could not open microphone (device={dev}, rate={rate}): {e}")
                continue
            self._stream = stream
            self._resampler = None if rate == SAMPLE_RATE else _Resampler(rate)
            self._last_data = time.monotonic()
            name = sd.query_devices(stream.device)["name"] if stream.device is not None else "default"
            self.device_description = f"{name} @ {rate} Hz"
            logger.info(f"Microphone open: {self.device_description}")
            return
        self.device_description = "unavailable"
        logger.error("No working microphone could be opened. Check Windows privacy settings and the selected device.")

    def _close_stream(self):
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

    # -------------------------------------------------------------- capture
    def _callback(self, indata, frames, time_info, status):
        if status:
            logger.debug(f"Audio status: {status}")
        try:
            self._raw.put_nowait(bytes(indata))
        except queue.Full:
            pass  # consumer side is stalled; dropping is better than blocking the audio thread

    def _dispatch_loop(self):
        pending = np.zeros(0, dtype=np.int16)
        while self._running:
            try:
                chunk = self._raw.get(timeout=0.5)
            except queue.Empty:
                continue
            self._last_data = time.monotonic()
            try:
                samples = np.frombuffer(chunk, dtype=np.int16)
                resampler = self._resampler
                if resampler is not None:
                    samples = resampler.process(samples)
            except Exception as e:
                logger.error(f"Dropping unreadable audio chunk: {e}")
                continue
            pending = np.concatenate((pending, samples))
            while len(pending) >= BLOCK_SAMPLES:
                block, pending = pending[:BLOCK_SAMPLES], pending[BLOCK_SAMPLES:]
                self._publish(block.tobytes(), block)

    def _publish(self, data: bytes, samples: np.ndarray):
        self.level = float(np.sqrt(np.mean(samples.astype(np.float32) ** 2)) / 32768.0)
        self._preroll.append(data)
        with self._lock:
            subscribers = list(self._subscribers.values())
        for callback in subscribers:
            try:
                callback(data)
            except Exception as e:
                logger.error(f"Audio subscriber failed: {e}")

    def _watchdog_loop(self):
        """Reopens the stream if the device disappears (unplugged headset, driver reset)."""
        while self._running:
            time.sleep(2.0)
            stalled = time.monotonic() - self._last_data > 3.0
            inactive = self._stream is None or not getattr(self._stream, "active", False)
            if self._running and (stalled or inactive):
                logger.warning("Microphone stream stalled or closed. Reopening...")
                self._close_stream()
                self._open_stream()

    # ---------------------------------------------------------- consumers
    def subscribe(self, callback) -> int:
        """Registers `callback(pcm_bytes)` for every 80 ms block. Returns a token."""
        with self._lock:
            token = self._next_token
            self._next_token += 1
            self._subscribers[token] = callback
            return token

    def unsubscribe(self, token: int):
        with self._lock:
            self._subscribers.pop(token, None)

    def preroll(self) -> list[bytes]:
        """The most recent ~0.5 s of audio, oldest first."""
        return list(self._preroll)

    @property
    def is_open(self) -> bool:
        return self._stream is not None


class AudioRecorder:
    """Collects blocks from the hub into a queue for one capture session."""

    def __init__(self, hub: AudioHub, include_preroll: bool = False):
        self.hub = hub
        self.queue: queue.Queue = queue.Queue()
        self.chunks: list[bytes] = []
        self._token = None
        self.preroll_blocks = 0
        if include_preroll:
            for block in hub.preroll():
                self._on_block(block)
            self.preroll_blocks = len(self.chunks)

    def _on_block(self, data: bytes):
        self.chunks.append(data)
        self.queue.put(data)

    def start(self):
        self._token = self.hub.subscribe(self._on_block)
        return self

    def stop(self) -> bytes:
        if self._token is not None:
            self.hub.unsubscribe(self._token)
            self._token = None
        return b"".join(self.chunks)

    @property
    def live_ms(self) -> int:
        """Milliseconds of audio the microphone delivered after start() (pre-roll excluded)."""
        return (len(self.chunks) - self.preroll_blocks) * BLOCK_SAMPLES * 1000 // SAMPLE_RATE


def rms(data: bytes) -> float:
    samples = np.frombuffer(data, dtype=np.int16).astype(np.float32)
    return float(np.sqrt(np.mean(samples ** 2)) / 32768.0) if len(samples) else 0.0


def peak_block_rms(pcm: bytes, block_bytes: int = BLOCK_BYTES) -> float:
    """Loudest 80 ms block's RMS (0..1). ~0 means the microphone delivered silence."""
    if not pcm:
        return 0.0
    usable = len(pcm) - len(pcm) % 2
    samples = np.frombuffer(pcm[:usable], dtype=np.int16).astype(np.float32)
    n = block_bytes // 2
    peak = 0.0
    for i in range(0, len(samples), n):
        block = samples[i:i + n]
        if len(block):
            peak = max(peak, float(np.sqrt(np.mean(block ** 2)) / 32768.0))
    return peak


def pcm_to_wav(pcm: bytes, sample_rate: int = SAMPLE_RATE) -> bytes:
    import io
    import wave

    bio = io.BytesIO()
    with wave.open(bio, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm)
    return bio.getvalue()
