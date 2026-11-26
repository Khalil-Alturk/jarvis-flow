"""
Smart Jarvis - Gemini Live streaming transcription
--------------------------------------------------
Streams microphone audio to `gemini-3.5-transcribe-live` over the Live API.

Observed server behaviour (verified against the API, Oct 2026):
- The server runs its own VAD and emits `voice_activity` ACTIVITY_START /
  ACTIVITY_END events.
- Each speech segment produces ONE `input_transcription` message with the
  full text of that segment, followed by `generation_complete`. A dictation
  containing pauses therefore yields several segments that must be
  concatenated. (v2 kept only the last message and stopped listening after
  the first `generation_complete`, silently dropping everything said after
  the first pause.)
- After `audio_stream_end`, the final segment arrives ~300-400 ms later.
- `language_codes` is rejected by the Developer API, so it is never sent.
- The model only supports the TEXT response modality.
"""

import asyncio
import logging
import queue
import threading
import time

from google.genai import types

from core.audio import rms
from core.gemini_client import describe_error, get_client
from core.stt.base import StreamingSession

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-3.5-transcribe-live"
VOICED_RMS = 0.01  # block RMS (0..1) above which we assume the block contains speech
_END = object()


class GeminiLiveSession(StreamingSession):
    # How long to wait after stream end for late voice activity when the
    # speaker was already silent.
    SETTLE_SECONDS = 0.35

    def __init__(self, api_key: str, model: str = DEFAULT_MODEL, sample_rate: int = 16000):
        super().__init__()
        self.api_key = api_key
        self.model = model or DEFAULT_MODEL
        self.sample_rate = sample_rate
        self._audio: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._connected = threading.Event()
        self._done = threading.Event()
        self._state = threading.Condition()
        self._speech_active = False
        self._ended_at: float | None = None  # when audio_stream_end was requested
        self._activity_end_after_stream_end = False
        self._activity_seen = False
        self._voiced = False
        self._closed = False
        self.t_connected: float | None = None

    # ----------------------------------------------------------- public
    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="gemini-live", daemon=True)
        self._thread.start()

    def send_audio(self, pcm: bytes) -> None:
        if not self._closed and self._ended_at is None and pcm:
            if not self._voiced and rms(pcm) > VOICED_RMS:
                self._voiced = True
            self._audio.put(pcm)

    def finish(self, timeout: float = 3.0) -> str:
        with self._state:
            if self._ended_at is None:
                self._ended_at = time.monotonic()
                self._audio.put(_END)
        deadline = time.monotonic() + timeout
        with self._state:
            while not self._is_complete():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self.timed_out = True
                    logger.warning(f"Gemini Live: timed out waiting for the final transcript. State: {self.diagnostics()}")
                    break
                self._state.wait(timeout=min(remaining, 0.05))
        return self.transcript()

    def close(self) -> None:
        self._closed = True
        self._audio.put(_END)
        with self._state:
            self._state.notify_all()

    @property
    def connected(self) -> bool:
        return self._connected.is_set()

    def diagnostics(self) -> dict:
        info = super().diagnostics()
        info.update(
            connected=self._connected.is_set(),
            connect_ms=round(self.t_connected * 1000) if self.t_connected is not None else None,
            voiced=self._voiced,           # we sent audio loud enough to be speech
            vad_seen=self._activity_seen,  # the server's VAD reacted at all
            speech_active=self._speech_active,
            vad_end_after_stop=self._activity_end_after_stream_end,
            ms_since_stop=round((time.monotonic() - self._ended_at) * 1000) if self._ended_at else None,
        )
        return info

    # ---------------------------------------------------------- internals
    def _is_complete(self) -> bool:
        if self._done.is_set() or self.error:
            return True
        if self._ended_at is None:
            return False
        if self._activity_end_after_stream_end:
            return True
        if self._voiced and not self._activity_seen:
            # We sent speech but the server's VAD hasn't reacted yet (audio backlog):
            # wait for it rather than returning an empty transcript.
            return False
        if not self._speech_active and self._connected.is_set():
            return time.monotonic() - self._ended_at >= self.SETTLE_SECONDS
        return False

    def _run(self):
        try:
            asyncio.run(self._session())
        except Exception as exc:  # pragma: no cover - defensive
            self._fail(exc)
        finally:
            self._done.set()
            with self._state:
                self._state.notify_all()

    def _fail(self, exc: Exception):
        err = describe_error(exc, self.model)
        self.error = err.user_message
        logger.error(f"Gemini Live: {err.user_message}")

    async def _session(self):
        try:
            client = get_client(self.api_key)
        except Exception as exc:
            self._fail(exc)
            return
        config = types.LiveConnectConfig(
            response_modalities=["TEXT"],
            input_audio_transcription=types.AudioTranscriptionConfig(),
        )
        t0 = time.perf_counter()
        try:
            async with client.aio.live.connect(model=self.model, config=config) as session:
                self.t_connected = time.perf_counter() - t0
                self._connected.set()
                logger.debug(f"Gemini Live connected in {self.t_connected * 1000:.0f} ms")
                sender = asyncio.create_task(self._send_loop(session))
                receiver = asyncio.create_task(self._receive_loop(session))
                watcher = asyncio.create_task(self._wait_until_finished())
                try:
                    done, _ = await asyncio.wait({receiver, watcher}, return_when=asyncio.FIRST_COMPLETED)
                    if receiver in done and receiver.exception():
                        raise receiver.exception()
                finally:
                    for task in (sender, receiver, watcher):
                        task.cancel()
        except Exception as exc:
            if not self._closed:
                self._fail(exc)

    async def _send_loop(self, session):
        loop = asyncio.get_running_loop()
        mime = f"audio/pcm;rate={self.sample_rate}"
        while True:
            item = await loop.run_in_executor(None, self._next_audio)
            if item is None:
                if self._closed:
                    return
                continue
            if item is _END:
                if not self._closed:
                    await session.send_realtime_input(audio_stream_end=True)
                return
            # Coalesce whatever is queued into one frame to cut per-message overhead.
            chunks = [item]
            while True:
                try:
                    nxt = self._audio.get_nowait()
                except queue.Empty:
                    break
                if nxt is _END:
                    self._audio.put(_END)
                    break
                chunks.append(nxt)
            await session.send_realtime_input(audio=types.Blob(data=b"".join(chunks), mime_type=mime))

    async def _wait_until_finished(self):
        while not (self._closed or self._is_complete_locked()):
            await asyncio.sleep(0.05)

    def _next_audio(self):
        try:
            return self._audio.get(timeout=0.1)
        except queue.Empty:
            return None

    async def _receive_loop(self, session):
        # `receive()` ends after each model turn, so iterate until we're done;
        # an iteration that yields nothing means the server closed the stream.
        while not self._closed:
            got_any = False
            async for msg in session.receive():
                got_any = True
                self._handle(msg)
                if self._closed or self._is_complete_locked():
                    return
            if not got_any or self._is_complete_locked():
                return

    def _is_complete_locked(self) -> bool:
        with self._state:
            return self._is_complete()

    def _handle(self, msg):
        activity = getattr(msg, "voice_activity", None)
        sc = getattr(msg, "server_content", None)
        with self._state:
            if sc is not None:
                tr = getattr(sc, "input_transcription", None)
                if tr is not None and tr.text:
                    self._add_segment(tr.text)
                    logger.debug(f"Gemini Live segment: {tr.text!r}")
            if activity is not None:
                kind = str(getattr(activity, "voice_activity_type", ""))
                self._activity_seen = True
                if "START" in kind:
                    self._speech_active = True
                elif "END" in kind:
                    self._speech_active = False
                    if self._ended_at is not None:
                        self._activity_end_after_stream_end = True
            if getattr(msg, "go_away", None) is not None:
                logger.warning("Gemini Live: server requested disconnect (go_away).")
            self._state.notify_all()
        if activity is not None and "END" in str(getattr(activity, "voice_activity_type", "")):
            self._speech_ended()
