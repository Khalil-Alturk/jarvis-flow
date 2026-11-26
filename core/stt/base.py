"""
Smart Jarvis - Streaming STT interface
--------------------------------------
Every real-time speech-to-text provider implements `StreamingSession`.

Lifecycle:
    session.start()            # connects in the background; audio sent before the
                               # connection is ready is buffered, never dropped
    session.send_audio(pcm)    # 16 kHz mono int16 little-endian
    text = session.finish()    # end of audio; blocks until the final transcript
    session.close()

`on_speech_end` (optional) fires when the provider's voice activity detection
decides the speaker stopped talking; command capture uses it as the endpoint.
"""

import threading
from abc import ABC, abstractmethod


class STTError(Exception):
    """A speech-to-text failure with a user-facing message."""


class StreamingSession(ABC):
    def __init__(self):
        self.error: str | None = None
        self.timed_out = False  # finish() gave up before the provider confirmed the final transcript
        self.on_speech_end = None  # callable() or None
        self._segments: list[str] = []
        self._partial = ""
        self._lock = threading.Lock()

    @abstractmethod
    def start(self) -> None: ...

    @abstractmethod
    def send_audio(self, pcm: bytes) -> None: ...

    @abstractmethod
    def finish(self, timeout: float = 3.0) -> str: ...

    @abstractmethod
    def close(self) -> None: ...

    # Shared transcript bookkeeping -------------------------------------
    def _add_segment(self, text: str):
        text = (text or "").strip()
        if text:
            with self._lock:
                self._segments.append(text)
                self._partial = ""

    def _set_partial(self, text: str):
        with self._lock:
            self._partial = (text or "").strip()

    def transcript(self, include_partial: bool = True) -> str:
        with self._lock:
            parts = list(self._segments)
            if include_partial and self._partial:
                parts.append(self._partial)
        return " ".join(parts).strip()

    def partial_text(self) -> str:
        return self.transcript(include_partial=True)

    def diagnostics(self) -> dict:
        """Session state for the per-turn log line (what the provider did or didn't do)."""
        with self._lock:
            segments = len(self._segments)
        return {"segments": segments, "timed_out": self.timed_out, "error": self.error}

    def _speech_ended(self):
        callback = self.on_speech_end
        if callback:
            try:
                callback()
            except Exception:
                pass
