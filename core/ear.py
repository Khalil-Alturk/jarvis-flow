"""
Smart Jarvis - Ear (wake word + voice commands)
-----------------------------------------------
Listens for the wake word with openWakeWord on the shared audio hub, then
captures the spoken command and hands its transcript to the Brain.

Command endpointing: the streaming STT provider's own voice-activity
detection signals the end of speech (Gemini Live ACTIVITY_END / Deepgram
speech_final). A local energy detector backs it up: the command ends after
`END_SILENCE_SECONDS` of quiet following speech, or is abandoned if nothing
is said within `wake_word.no_speech_timeout`.

`trigger()` starts command capture without the wake word (GUI "Talk" button).
"""

import logging
import queue
import threading
import time

import numpy as np

from core import cursor_fx, sound_fx
from core.audio import AudioRecorder, rms
from core.stt import finalize_turn

logger = logging.getLogger(__name__)

SPEECH_RMS = 0.015
END_SILENCE_SECONDS = 1.3
SPEAKING_THRESHOLD_BOOST = 0.25  # harder to trigger while Jarvis itself is talking


class Ear:
    def __init__(self, config, audio_hub, stt, brain, app_state=None, mouth=None):
        self.config = config
        self.audio = audio_hub
        self.stt = stt
        self.brain = brain
        self.app_state = app_state
        self.mouth = mouth
        self.model = None
        self.model_name = None
        self._blocks: queue.Queue = queue.Queue(maxsize=200)
        self._token = None
        self._busy = threading.Event()
        self._running = False
        self._lock = threading.Lock()
        self._loading: str | None = None
        self._failed_model: str | None = None
        self._loop_thread: threading.Thread | None = None
        self.blocked = lambda: False  # set by the runtime, e.g. "dictation is recording"

    @property
    def is_listening_for_wake_word(self) -> bool:
        with self._lock:
            return self._running and self._token is not None

    @property
    def is_loading(self) -> bool:
        with self._lock:
            return self._loading is not None

    # ------------------------------------------------------------ lifecycle
    def start(self):
        with self._lock:
            if self._running:
                return
            self._running = True
        if hasattr(self.config, "subscribe"):
            self.config.subscribe(self._on_config_change)
        if not self.config.get("wake_word.enabled", True):
            logger.info("Wake word disabled at startup; skipping model load.")
        self._sync_state()

    def stop(self):
        if hasattr(self.config, "unsubscribe"):
            self.config.unsubscribe(self._on_config_change)
        with self._lock:
            self._running = False
            token, self._token = self._token, None
            self._loop_thread = None
        if token is not None:
            self.audio.unsubscribe(token)
        self._drain_blocks()
        self._wake_loop()

    def _on_config_change(self):
        self._sync_state()

    def _sync_state(self):
        enabled = bool(self.config.get("wake_word.enabled", True))
        wanted_model = self.config.get("wake_word.model", "hey_jarvis")
        start_load = None
        start_loop = False
        unsubscribe_token = None

        with self._lock:
            if not self._running:
                return
            if not enabled:
                self._failed_model = None
                if self._token is not None:
                    unsubscribe_token, self._token = self._token, None
            else:
                if self._token is None:
                    self._token = self.audio.subscribe(self._on_block)
                if self._loop_thread is None:
                    self._loop_thread = threading.Thread(target=self._loop, name="wakeword", daemon=True)
                    start_loop = True
                if self.model_name != wanted_model:
                    if self.model is not None:
                        self.model = None
                        self.model_name = None
                    if self._failed_model != wanted_model and self._loading != wanted_model:
                        self._loading = wanted_model
                        start_load = wanted_model

        if unsubscribe_token is not None:
            self.audio.unsubscribe(unsubscribe_token)
            self._drain_blocks()
            self._wake_loop()
            logger.info("Wake word disabled.")
        if start_loop:
            self._loop_thread.start()
        if start_load is not None:
            threading.Thread(target=self._load_model, args=(start_load,), name="wakeword-load", daemon=True).start()

    def _drain_blocks(self):
        while not self._blocks.empty():
            try:
                self._blocks.get_nowait()
            except queue.Empty:
                break

    def _wake_loop(self):
        try:
            self._blocks.put_nowait(None)
        except queue.Full:
            pass

    def _load_model(self, name: str | None = None):
        name = name or self.config.get("wake_word.model", "hey_jarvis")
        try:
            from openwakeword.model import Model
            from openwakeword.utils import download_models

            try:
                download_models(model_names=[name])
            except Exception as e:
                logger.debug(f"openWakeWord download skipped: {e}")
            loaded = Model(wakeword_models=[name], inference_framework="onnx")
            stale = False
            with self._lock:
                if self._loading == name:
                    self._loading = None
                if self.config.get("wake_word.model", "hey_jarvis") == name:
                    self.model = loaded
                    self.model_name = name
                    self._failed_model = None
                else:
                    stale = True
            if stale:
                self._sync_state()
                return
            logger.info(f"Wake word ready: '{name.replace('_', ' ')}'")
            if self.app_state and self.app_state.status == "Starting":
                self.app_state.status = "Idle"
        except Exception as e:
            with self._lock:
                if self._loading == name:
                    self._loading = None
                self._failed_model = name
                notify = self._running and bool(self.config.get("wake_word.enabled", True))
            logger.error(f"Wake word model '{name}' failed to load: {e}. Voice commands still work via the Talk button.")
            if notify and self.app_state:
                self.app_state.notify_event("error", f"Wake word unavailable: {e}")

    # ------------------------------------------------------------ detection
    def _on_block(self, data: bytes):
        if self._token is None:
            return
        try:
            self._blocks.put_nowait(data)
        except queue.Full:
            pass

    def _loop(self):
        me = threading.current_thread()
        try:
            while self._running:
                try:
                    block = self._blocks.get(timeout=0.5)
                except queue.Empty:
                    block = None
                if block is None:
                    with self._lock:
                        if not self._running or self._token is None:
                            if self.model is not None:
                                try:
                                    self.model.reset()
                                except Exception:
                                    pass
                            if self._loop_thread is me:
                                self._loop_thread = None
                            return
                    continue
                model = self.model
                if model is None or self._busy.is_set() or self.blocked():
                    continue
                if not self.config.get("wake_word.enabled", True) or (self.app_state and self.app_state.is_paused):
                    continue
                if self.config.get("wake_word.model", "hey_jarvis") != self.model_name:
                    self._sync_state()
                    continue
                scores = model.predict(np.frombuffer(block, dtype=np.int16))
                score = max(scores.values()) if scores else 0.0
                threshold = float(self.config.get("wake_word.threshold", 0.5))
                if self.mouth and self.mouth.is_speaking:
                    threshold += SPEAKING_THRESHOLD_BOOST
                if score >= threshold:
                    logger.info(f"Wake word detected (score {score:.2f})")
                    model.reset()
                    self.trigger()
        finally:
            with self._lock:
                if self._loop_thread is me:
                    self._loop_thread = None

    # -------------------------------------------------------------- command
    def trigger(self):
        """Starts listening for a command (non-blocking). Ignored if one is already in progress."""
        if self._busy.is_set():
            return
        self._busy.set()
        threading.Thread(target=self._command_turn, name="voice-command", daemon=True).start()

    def _command_turn(self):
        try:
            if self.mouth:
                self.mouth.stop()
            sound_fx.play_sound("activation")
            cursor_fx.set_cursor_listening()
            if self.app_state:
                self.app_state.status = "Listening"
                self.app_state.notify_event("listening", "Command")

            text, reason, is_error = self._capture_command()
            cursor_fx.restore_cursor()
            if not text:
                self._report_nothing(reason, is_error)
                return
            self.brain.process_command(text)
        except Exception as e:
            logger.exception("Voice command failed")
            cursor_fx.restore_cursor()
            self._report_nothing(f"Voice command failed: {e}", True)
        finally:
            # Drop audio that queued up while we were busy so it can't re-trigger.
            self._drain_blocks()
            model = self.model
            if model is not None:
                model.reset()
            self._busy.clear()

    def _report_nothing(self, reason: str, is_error: bool):
        """Says why no command ran (overlay, banner, History) instead of a silent "Done"."""
        if self.app_state:
            self.app_state.status = "Idle"
        if is_error:
            sound_fx.play_sound("failed")
            if self.mouth:
                self.mouth.speak(reason)
            if self.app_state:
                self.app_state.add_history("(voice command)", "Command", [{"status": "error", "action": reason}])
                self.app_state.notify_event("error", reason)
        else:
            sound_fx.play_sound("deactivation")
            if self.app_state:
                self.app_state.notify_event("failed", reason or "I didn't hear a command.")

    def _capture_command(self) -> tuple[str, str, bool]:
        """Returns (text, reason-if-empty, reason-is-an-error)."""
        no_speech_timeout = float(self.config.get("wake_word.no_speech_timeout", 6.0))
        max_seconds = float(self.config.get("wake_word.max_command_seconds", 20.0))
        speech_end = threading.Event()

        session = self.stt.create_stream()
        if session is not None:
            session.on_speech_end = speech_end.set
        recorder = AudioRecorder(self.audio).start()

        started = time.monotonic()
        heard_speech = False
        last_voice = started
        first_voice_ms = None   # when local energy first crossed the speech gate
        early_peak = 0.0        # loudest block in the first 0.5 s (activation sound / wake word tail?)
        end_cause = "max_seconds"
        stream_error = None
        try:
            while True:
                try:
                    block = recorder.queue.get(timeout=0.2)
                except queue.Empty:
                    block = None
                now = time.monotonic()
                if block is not None:
                    if session is not None:
                        session.send_audio(block)
                    level = rms(block)
                    if now - started < 0.5:
                        early_peak = max(early_peak, level)
                    if level > SPEECH_RMS:
                        if not heard_speech:
                            first_voice_ms = round((now - started) * 1000)
                        heard_speech = True
                        last_voice = now
                if heard_speech and (speech_end.is_set() or now - last_voice > END_SILENCE_SECONDS):
                    end_cause = "server_vad" if speech_end.is_set() else "local_silence"
                    break
                if not heard_speech and now - started > no_speech_timeout and not speech_end.is_set():
                    logger.info(f"No command heard (loudest early block {early_peak:.4f}).")
                    if session is not None:
                        session.close()
                    return "", "I didn't hear a command.", False
                if now - started > max_seconds:
                    break
                if session is not None and session.error:
                    stream_error = session.error
                    logger.warning(f"Streaming STT failed: {session.error}")
                    session.close()
                    session = None
        finally:
            pcm = recorder.stop()

        if self.app_state:
            self.app_state.status = "Transcribing"
            self.app_state.notify_event("transcribing", "")
        extra = {"end": end_cause, "first_voice_ms": first_voice_ms, "early_peak_rms": round(early_peak, 4)}
        if stream_error:
            extra["stream_error"] = stream_error
        result = finalize_turn(
            self.stt, session, pcm, float(self.config.get("stt.final_timeout", 3.0)),
            device=getattr(self.audio, "device_description", ""), kind="Command", extra=extra,
        )
        if result.text:
            logger.info(f"Heard: {result.text!r}")
        return result.text.strip(), result.reason, result.is_error
