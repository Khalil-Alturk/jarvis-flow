"""
Smart Jarvis - Push-to-talk dictation
-------------------------------------
Hold the dictation hotkey (default Ctrl+Alt), speak, release: the text is
transcribed and pasted into the focused app. Press Esc while holding to cancel.

Pipeline per turn:
    hotkey down ─► stream audio (with ~0.5 s pre-roll) to the streaming STT session
    hotkey up   ─► 150 ms post-roll ─► finish() for the final transcript
                ─► batch transcription fallback if streaming failed or was empty
                ─► instant (local) or smart (LLM) formatting ─► paste ─► learn corrections
"""

import logging
import threading
import time

from pynput import keyboard

from core import cursor_fx, sound_fx
from core.audio import AudioRecorder
from core.hands import mask_alt
from core.local_formatter import LocalFormatter
from core.stt import finalize_turn

logger = logging.getLogger(__name__)

POST_ROLL_SECONDS = 0.15
MIN_HOLD_SECONDS = 0.25

_MODIFIER_GROUPS = {
    "ctrl": {keyboard.Key.ctrl, keyboard.Key.ctrl_l, keyboard.Key.ctrl_r},
    "alt": {keyboard.Key.alt, keyboard.Key.alt_l, keyboard.Key.alt_r, keyboard.Key.alt_gr},
    "shift": {keyboard.Key.shift, keyboard.Key.shift_l, keyboard.Key.shift_r},
    "win": {keyboard.Key.cmd, keyboard.Key.cmd_l, keyboard.Key.cmd_r},
    "right_ctrl": {keyboard.Key.ctrl_r},
    "right_alt": {keyboard.Key.alt_r, keyboard.Key.alt_gr},
}


def parse_hotkey(spec: str) -> list[set]:
    """'ctrl+alt' -> [{ctrl keys}, {alt keys}]. Supports modifiers, f1-f24 and single characters."""
    groups = []
    for part in (spec or "ctrl+alt").lower().replace(" ", "").split("+"):
        if not part:
            continue
        if part in _MODIFIER_GROUPS:
            groups.append(_MODIFIER_GROUPS[part])
        elif part in ("control",):
            groups.append(_MODIFIER_GROUPS["ctrl"])
        elif part.startswith("f") and part[1:].isdigit() and hasattr(keyboard.Key, part):
            groups.append({getattr(keyboard.Key, part)})
        elif part == "space":
            groups.append({keyboard.Key.space})
        elif len(part) == 1:
            groups.append({keyboard.KeyCode.from_char(part)})
        else:
            raise ValueError(f"Unknown hotkey part '{part}'")
    return groups or [_MODIFIER_GROUPS["ctrl"], _MODIFIER_GROUPS["alt"]]


class Dictation:
    def __init__(self, config, audio_hub, stt, hands, app_state=None, brain=None, mouth=None, learner=None):
        self.config = config
        self.audio = audio_hub
        self.stt = stt
        self.hands = hands
        self.app_state = app_state
        self.brain = brain
        self.mouth = mouth
        self.learner = learner
        self.formatter = LocalFormatter(config)

        self._pressed: set = set()
        self._hotkey = parse_hotkey(config.get("dictation.hotkey", "ctrl+alt"))
        self._hotkey_spec = config.get("dictation.hotkey", "ctrl+alt")
        self._recording = False
        self._busy = threading.Lock()
        self._cancelled = False
        self._busy_reported = False  # held keys auto-repeat: say "still busy" once per busy period
        self._recorder: AudioRecorder | None = None
        self._session = None
        self._feeder: threading.Thread | None = None
        self._t_down = 0.0
        self._listener = None
        config.subscribe(self._on_config_change)

    # -------------------------------------------------------------- setup
    def start(self):
        self._listener = keyboard.Listener(on_press=self._on_press, on_release=self._on_release)
        self._listener.daemon = True
        self._listener.start()
        logger.info(f"Dictation ready: hold {self._hotkey_spec} to dictate.")

    def stop(self):
        if self._listener:
            self._listener.stop()

    def _on_config_change(self):
        spec = self.config.get("dictation.hotkey", "ctrl+alt")
        if spec != self._hotkey_spec:
            try:
                self._hotkey = parse_hotkey(spec)
                self._hotkey_spec = spec
                logger.info(f"Dictation hotkey changed to {spec}")
            except ValueError as e:
                logger.error(f"Invalid dictation hotkey: {e}")

    @property
    def is_recording(self) -> bool:
        return self._recording

    # ------------------------------------------------------------ hotkeys
    def _hotkey_held(self) -> bool:
        return all(self._pressed & group for group in self._hotkey)

    def _max_duration_guard(self, started: float):
        """
        Safety valve for a missed key-up (pynput can't see key events while an
        elevated window has focus): stop recording after dictation.max_seconds.
        Polling GetAsyncKeyState isn't reliable for this - on some systems Alt
        always reads as released while held.
        """
        limit = float(self.config.get("dictation.max_seconds", 120.0))
        while self._recording and self._t_down == started:
            if time.perf_counter() - started > limit:
                logger.warning(f"Dictation exceeded {limit:.0f}s; stopping (hotkey release may have been missed).")
                self._pressed.clear()
                self._finish_recording()
                return
            time.sleep(0.25)

    def _on_press(self, key):
        self._pressed.add(key)
        if self._recording and key == keyboard.Key.esc:
            self._cancelled = True
            self._finish_recording()
            return
        if not self._recording and self._hotkey_held() and self.config.get("dictation.enabled", True):
            if self.app_state and self.app_state.is_paused:
                return
            self._start_recording()

    def _on_release(self, key):
        self._pressed.discard(key)
        if self._recording and not self._hotkey_held():
            self._finish_recording()

    # ---------------------------------------------------------- recording
    def _start_recording(self):
        if self._busy.locked():
            if not self._busy_reported:
                self._busy_reported = True
                logger.warning("Previous dictation still processing; ignoring hotkey.")
                if self.app_state:
                    self.app_state.notify_event("failed", "Still finishing the previous dictation. Try again in a moment.")
            return
        self._busy_reported = False
        self._recording = True
        self._cancelled = False
        mask_alt()  # releasing an Alt-based hotkey must not open the focused app's menu bar
        self._t_down = time.perf_counter()
        if self.mouth:
            self.mouth.stop()
        self._recorder = AudioRecorder(self.audio, include_preroll=True).start()
        self._session = self.stt.create_stream()
        self._feeder = threading.Thread(target=self._feed, args=(self._recorder, self._session), daemon=True)
        self._feeder.start()
        threading.Thread(target=self._max_duration_guard, args=(self._t_down,), daemon=True).start()
        sound_fx.play_sound("activation")
        cursor_fx.set_cursor_listening()
        if self.app_state:
            self.app_state.status = "Dictating"
            self.app_state.notify_event("listening", "Dictation")

    def _feed(self, recorder: AudioRecorder, session):
        while True:
            chunk = recorder.queue.get()
            if chunk is None:
                return
            if session is not None:
                session.send_audio(chunk)

    def _finish_recording(self):
        if not self._recording:
            return
        self._recording = False
        threading.Thread(target=self._process_turn, name="dictation-turn", daemon=True).start()

    def _process_turn(self):
        with self._busy:
            recorder, session, feeder = self._recorder, self._session, self._feeder
            held = time.perf_counter() - self._t_down
            if not self._cancelled:
                time.sleep(POST_ROLL_SECONDS)
            pcm = recorder.stop()
            recorder.queue.put(None)
            feeder.join(timeout=1.0)
            cursor_fx.set_cursor_transcribing()
            sound_fx.play_sound("deactivation")

            try:
                if self._cancelled or held < MIN_HOLD_SECONDS:
                    if session:
                        session.close()
                    self._end("Idle", "done" if self._cancelled else None, "Cancelled" if self._cancelled else "")
                    return
                if self.app_state:
                    self.app_state.status = "Transcribing"
                    self.app_state.notify_event("transcribing", "")
                t_up = time.perf_counter()
                result = finalize_turn(
                    self.stt, session, pcm, float(self.config.get("stt.final_timeout", 3.0)),
                    held_ms=round(held * 1000), live_audio_ms=recorder.live_ms,
                    device=getattr(self.audio, "device_description", ""), kind="Dictation",
                )
                text, source = result.text, result.source
                t_stt = time.perf_counter()
                if not text:
                    self._fail(result.reason, result.is_error)
                    return
                formatted = self._format(text)
                if not formatted:
                    self._end("Idle", "done", "")
                    return
                self.hands.paste_text(formatted, restore_clipboard=self.config.get("dictation.restore_clipboard", True))
                t_paste = time.perf_counter()
                logger.info(
                    f"Dictation ({source}): {len(formatted)} chars | release->text {(t_stt - t_up) * 1000:.0f} ms, "
                    f"format+paste {(t_paste - t_stt) * 1000:.0f} ms"
                )
                if self.app_state:
                    self.app_state.last_command = f"[Dictated] {formatted}"
                    self.app_state.add_history(formatted, "Dictation", [{"status": "success", "action": f"Pasted via {source}"}])
                if self.learner:
                    self.learner.watch(formatted)
                self._end("Idle", "done", formatted)
            except Exception as e:
                logger.exception("Dictation failed")
                self._fail(f"Dictation failed: {e}", True)

    def _fail(self, reason: str, is_error: bool):
        """Shows why nothing was pasted (overlay, dashboard banner, History) instead of failing silently."""
        sound_fx.play_sound("failed")
        if self.app_state:
            self.app_state.add_history("(nothing pasted)", "Dictation", [{"status": "error", "action": reason}])
        self._end("Idle", "error" if is_error else "failed", reason)

    def _format(self, text: str) -> str:
        if self.config.get("dictation.formatting", "instant") == "smart" and self.brain is not None:
            if self.app_state:
                self.app_state.status = "Formatting"
            text = self.brain.format_dictation(text)
        return self.formatter.format(text)

    def _end(self, status: str, event: str | None, message: str):
        cursor_fx.restore_cursor()
        if self.app_state:
            self.app_state.status = status
            if event:
                self.app_state.notify_event(event, message)
