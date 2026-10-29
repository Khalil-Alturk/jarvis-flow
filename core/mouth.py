"""
Smart Jarvis - Mouth (text-to-speech)
-------------------------------------
Speaks replies through one of two backends, selected by `tts.provider`:

- "windows": the built-in SAPI voices via COM (`SAPI.SpVoice`), offline and
  instant. Speech runs asynchronously so it can be interrupted, which
  pyttsx3's blocking `runAndWait()` could not do (and it would hang when
  driven from worker threads).
- "gemini": Gemini neural TTS (`gemini-3.8-flash-lite-tts` by default),
  played through sounddevice. Falls back to Windows voices on any error.
- "none": silent.

All speech happens on one worker thread. `stop()` cuts off the current
utterance and drops anything queued (used for barge-in when the user starts
talking again).
"""

import io
import logging
import queue
import threading
import time
import wave

import numpy as np

logger = logging.getLogger(__name__)

GEMINI_VOICES = [
    "Kore", "Puck", "Charon", "Fenrir", "Aoede", "Leda", "Orus", "Zephyr",
    "Callirrhoe", "Autonoe", "Enceladus", "Iapetus", "Umbriel", "Algieba",
    "Despina", "Erinome", "Algenib", "Rasalgethi", "Laomedeia", "Achernar",
    "Alnilam", "Schedar", "Gacrux", "Pulcherrima", "Achird", "Zubenelgenubi",
    "Vindemiatrix", "Sadachbia", "Sadaltager", "Sulafat",
]

_SVSF_ASYNC = 1
_SVSF_PURGE = 2


def list_windows_voices() -> list[str]:
    """Names of installed SAPI voices (empty list if SAPI is unavailable)."""
    try:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        voice = win32com.client.Dispatch("SAPI.SpVoice")
        return [v.GetDescription() for v in voice.GetVoices()]
    except Exception as e:
        logger.debug(f"Could not enumerate SAPI voices: {e}")
        return []


def decode_audio(data: bytes, mime_type: str | None) -> tuple[np.ndarray, int]:
    """Decodes Gemini TTS output: a WAV container (3.x models) or raw 24 kHz L16 PCM (2.5)."""
    if data[:4] == b"RIFF":
        with wave.open(io.BytesIO(data)) as w:
            rate = w.getframerate()
            frames = w.readframes(w.getnframes())
            samples = np.frombuffer(frames, dtype=np.int16)
            if w.getnchannels() > 1:
                samples = samples.reshape(-1, w.getnchannels()).mean(axis=1).astype(np.int16)
            return samples, rate
    rate = 24000
    if mime_type and "rate=" in mime_type:
        try:
            rate = int(mime_type.split("rate=")[1].split(";")[0])
        except ValueError:
            pass
    return np.frombuffer(data, dtype=np.int16), rate


class Mouth:
    def __init__(self, config=None):
        self.config = config
        self._queue: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._speaking = threading.Event()
        self._generation = 0
        threading.Thread(target=self._worker, name="tts", daemon=True).start()

    # ------------------------------------------------------------ public
    def speak(self, text: str, interrupt: bool = False):
        """Queues `text` for speech. With `interrupt`, cuts off whatever is playing first."""
        text = (text or "").strip()
        if not text or self._provider() == "none":
            return
        if interrupt:
            self.stop()
        logger.info(f"Speaking: {text}")
        self._queue.put((self._generation, text))

    def stop(self):
        """Stops the current utterance and discards queued ones."""
        self._generation += 1
        self._stop.set()
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    @property
    def is_speaking(self) -> bool:
        return self._speaking.is_set()

    def wait_until_done(self, timeout: float = 30.0):
        deadline = time.monotonic() + timeout
        while (self._speaking.is_set() or not self._queue.empty()) and time.monotonic() < deadline:
            time.sleep(0.05)

    # ---------------------------------------------------------- internals
    def _provider(self) -> str:
        return (self.config.get("tts.provider", "windows") if self.config else "windows") or "windows"

    def _worker(self):
        try:
            import pythoncom

            pythoncom.CoInitialize()
        except Exception:
            pass
        sapi = None
        while True:
            generation, text = self._queue.get()
            if generation != self._generation:
                continue
            self._stop.clear()
            self._speaking.set()
            try:
                if self._provider() == "gemini":
                    try:
                        self._speak_gemini(text)
                        continue
                    except Exception as e:
                        logger.warning(f"Gemini TTS failed ({e}); using Windows voice.")
                sapi = sapi or self._create_sapi()
                if sapi is not None:
                    self._speak_sapi(sapi, text)
            except Exception as e:
                logger.error(f"TTS failed: {e}")
                sapi = None  # rebuild the COM object next time
            finally:
                self._speaking.clear()

    def _create_sapi(self):
        try:
            import win32com.client

            voice = win32com.client.Dispatch("SAPI.SpVoice")
        except Exception as e:
            logger.error(f"Windows speech (SAPI) is unavailable: {e}")
            return None
        return voice

    def _apply_sapi_settings(self, voice):
        cfg = self.config
        if cfg is None:
            return
        wanted = (cfg.get("tts.windows_voice") or "").lower()
        if wanted:
            for v in voice.GetVoices():
                if wanted in v.GetDescription().lower():
                    voice.Voice = v
                    break
        voice.Rate = max(-10, min(10, int(cfg.get("tts.rate", 0) or 0)))
        voice.Volume = max(0, min(100, int(cfg.get("tts.volume", 100) or 100)))

    def _speak_sapi(self, voice, text: str):
        self._apply_sapi_settings(voice)
        voice.Speak(text, _SVSF_ASYNC | _SVSF_PURGE)
        while not voice.WaitUntilDone(50):
            if self._stop.is_set():
                voice.Speak("", _SVSF_ASYNC | _SVSF_PURGE)
                return

    def _speak_gemini(self, text: str):
        """Streams Gemini TTS: playback starts on the first chunk (~0.7 s) instead of after the whole clip (~2.5 s)."""
        import sounddevice as sd
        from google.genai import types

        from core.gemini_client import describe_error, get_client

        model = self.config.get("tts.gemini_model", "gemini-3.8-flash-lite-tts")
        voice = self.config.get("tts.gemini_voice", "Kore")
        volume = max(0, min(100, int(self.config.get("tts.volume", 100) or 100))) / 100.0
        config = types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice))
            ),
        )
        client = get_client(self.config.gemini_api_key)
        stream = None
        try:
            for chunk in client.models.generate_content_stream(model=model, contents=text, config=config):
                if self._stop.is_set():
                    return
                try:
                    blob = chunk.candidates[0].content.parts[0].inline_data
                except (AttributeError, IndexError, TypeError):
                    continue
                if blob is None or not blob.data:
                    continue
                samples, rate = decode_audio(blob.data, blob.mime_type)
                if volume < 1.0:
                    samples = (samples.astype(np.float32) * volume).astype(np.int16)
                if stream is None:
                    stream = sd.RawOutputStream(samplerate=rate, channels=1, dtype="int16")
                    stream.start()
                stream.write(samples.tobytes())
            if stream is not None and not self._stop.is_set():
                stream.write(np.zeros(int(stream.samplerate * 0.15), dtype=np.int16).tobytes())  # flush tail
        except Exception as exc:
            if stream is None:
                raise RuntimeError(describe_error(exc, model).user_message) from exc
            logger.warning(f"Gemini TTS stream interrupted: {describe_error(exc, model).user_message}")
        finally:
            if stream is not None:
                try:
                    if self._stop.is_set():
                        stream.abort()
                    else:
                        stream.stop()
                    stream.close()
                except Exception:
                    pass
