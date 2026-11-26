"""
Smart Jarvis - Speech-to-text engine
------------------------------------
`SpeechToText` hides provider details from the rest of the app:

    stt = SpeechToText(config)
    session = stt.create_stream()        # streaming session or None
    text = stt.transcribe(pcm_bytes)     # batch, with provider fallback

Providers: Gemini (default; Live streaming + `gemini-3.5-transcribe` batch)
and Deepgram (Nova-3). If the selected provider fails, batch transcription
falls back to the other one when its key is configured.
"""

import logging

from core.stt.base import STTError, StreamingSession
from core.stt.batch import transcribe_deepgram, transcribe_gemini
from core.stt.deepgram_live import DeepgramLiveSession
from core.stt.gemini_live import GeminiLiveSession
from core.stt.turn import TurnResult, finalize_turn

logger = logging.getLogger(__name__)

__all__ = ["SpeechToText", "StreamingSession", "STTError", "TurnResult", "finalize_turn"]

MIN_PCM_BYTES = 16000 * 2 // 5  # 200 ms


class SpeechToText:
    def __init__(self, config):
        self.config = config
        self.last_error: str | None = None

    @property
    def provider(self) -> str:
        return self.config.get("stt.provider", "gemini")

    def vocabulary(self) -> list[str]:
        """Words the recognizer should prefer: dictionary targets plus the assistant's name."""
        words = [str(v) for v in self.config.custom_dictionary.values() if v]
        name = self.config.get("assistant.name")
        if name:
            words.append(name)
        return list(dict.fromkeys(w.strip() for w in words if w.strip()))

    def create_stream(self) -> StreamingSession | None:
        """Starts a streaming session for the configured provider (None if it has no key)."""
        provider = self.provider
        if provider == "deepgram":
            key = self.config.deepgram_api_key
            if not key:
                self.last_error = "No Deepgram API key is configured."
                return None
            session = DeepgramLiveSession(
                key,
                model=self.config.get("stt.deepgram_model", "nova-3"),
                language=self.config.stt_language,
                keyterms=self.vocabulary(),
            )
        else:
            key = self.config.gemini_api_key
            if not key:
                self.last_error = "No Gemini API key is configured. Add it in Settings, on the General tab."
                return None
            session = GeminiLiveSession(key, model=self.config.get("stt.gemini_live_model"))
        self.last_error = None
        session.start()
        return session

    def transcribe(self, pcm: bytes) -> str:
        """Transcribes a whole clip. Raises STTError if every provider fails."""
        if len(pcm) < MIN_PCM_BYTES:
            return ""
        order = ["deepgram", "gemini"] if self.provider == "deepgram" else ["gemini", "deepgram"]
        errors = []
        for provider in order:
            try:
                if provider == "gemini" and self.config.gemini_api_key:
                    return transcribe_gemini(
                        pcm,
                        self.config.gemini_api_key,
                        model=self.config.get("stt.gemini_batch_model"),
                        mode=self.config.get("dictation.transcribe_mode", "smart"),
                        language=self.config.stt_language,
                        vocabulary=self.vocabulary(),
                    )
                if provider == "deepgram" and self.config.deepgram_api_key:
                    return transcribe_deepgram(
                        pcm,
                        self.config.deepgram_api_key,
                        model=self.config.get("stt.deepgram_model", "nova-3"),
                        language=self.config.stt_language,
                        vocabulary=self.vocabulary(),
                    )
            except STTError as e:
                logger.warning(f"{provider} batch transcription failed: {e}")
                errors.append(str(e))
        if len(errors) > 1:
            logger.warning(f"Every speech-to-text provider failed: {errors}")
        self.last_error = errors[0] if errors else "No speech-to-text provider is configured. Add a Gemini API key."
        raise STTError(self.last_error)
