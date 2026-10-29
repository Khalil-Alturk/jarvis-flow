"""Speech settings: speech-to-text and text-to-speech."""

import logging
import threading

from gui import theme, ui_thread
from gui.widgets import FlashLabel
from gui.settings_tabs.base import FieldError, SettingsTab

logger = logging.getLogger(__name__)

STT_PROVIDERS = ["gemini", "deepgram"]
TTS_PROVIDERS = ["windows", "gemini", "none"]
LANGUAGES = ["auto", "en-US", "en-GB", "ar-SA", "ar-EG", "fr-FR", "es-ES", "de-DE"]
DEFAULT_VOICE = "(system default)"
TTS_PATHS = ("tts.provider", "tts.windows_voice", "tts.gemini_voice", "tts.rate", "tts.volume")


class SpeechTab(SettingsTab):
    def __init__(self, master, jarvis):
        super().__init__(master, jarvis)

        try:
            from core.mouth import GEMINI_VOICES
        except Exception:
            GEMINI_VOICES = ["Kore"]

        self.section("Speech recognition")
        self.stt_provider = self.choice("Provider", "stt.provider", STT_PROVIDERS, command=lambda _v: self._sync())
        self.deepgram_key = self.secret("Deepgram API key", "stt.deepgram_api_key", placeholder="Deepgram API key")
        self.choice("Language", "stt.language", LANGUAGES, editable=True, fallback="auto",
                    hint="'auto' detects the language, or enter a BCP-47 code such as en-US.")
        self.number("Final transcript timeout (s)", "stt.final_timeout", float,
                    hint="How long to wait for the last words after you stop speaking.")

        self.section("Voice")
        self.tts_provider = self.choice("Provider", "tts.provider", TTS_PROVIDERS, command=lambda _v: self._sync())
        self.windows_voice = self.choice("Windows voice", "tts.windows_voice", [DEFAULT_VOICE])
        self.gemini_voice = self.choice("Gemini voice", "tts.gemini_voice", GEMINI_VOICES)
        self.rate = self.slider("Speech rate", "tts.rate", -10, 10, 20, cast=int, fmt="{:d}",
                                hint="Windows voices only. 0 is normal.")
        self.volume = self.slider("Volume", "tts.volume", 0, 100, 20, cast=int, fmt="{:d}")

        test_row = self.row()
        self.test_btn = theme.button(test_row, "Test voice", self._test_voice, "secondary", width=110)
        self.test_btn.grid(row=0, column=1, sticky="w")
        self.test_status = FlashLabel(test_row)
        self.test_status.grid(row=0, column=2, padx=12, sticky="w")

        self._load_windows_voices()

    # ------------------------------------------------------------- binding
    def load(self):
        super().load()
        self._sync()

    def collect(self, only=None) -> dict:
        values = super().collect(only)
        if values.get("tts.windows_voice") == DEFAULT_VOICE:
            values["tts.windows_voice"] = ""
        return values

    def _sync(self):
        """Shows only the fields relevant to the selected providers."""
        self.show_row(self.deepgram_key, self.stt_provider.get() == "deepgram")
        tts = self.tts_provider.get()
        self.show_row(self.windows_voice, tts == "windows")
        self.show_row(self.gemini_voice, tts == "gemini")
        self.show_row(self.rate, tts == "windows")
        self.show_row(self.volume, tts != "none")
        self.test_btn.configure(state="disabled" if tts == "none" else "normal")

    # --------------------------------------------------------------- voices
    def _load_windows_voices(self):
        """SAPI enumeration can take a moment, so it runs off the main thread."""

        def work():
            try:
                from core.mouth import list_windows_voices

                voices = list_windows_voices()
            except Exception:
                voices = []
            ui_thread.ui_call(self._set_windows_voices, voices)

        threading.Thread(target=work, name="gui-voices", daemon=True).start()

    def _set_windows_voices(self, voices: list[str]):
        current = self.windows_voice.get()
        values = [DEFAULT_VOICE] + voices
        if current and current not in values:
            values.append(current)
        self.windows_voice.configure(values=values)
        self.windows_voice.set(current or DEFAULT_VOICE)

    def _test_voice(self):
        """Writes the voice fields to the config first so the test uses what is on screen."""
        try:
            values = self.collect(only=TTS_PATHS)
        except FieldError as e:
            self.test_status.flash(str(e), theme.RED)
            return
        for path, value in values.items():
            self.config.set(path, value)
        name = self.config.get("assistant.name", "Jarvis") or "Jarvis"
        threading.Thread(target=self._speak, args=(f"Hello, I'm {name}.",), name="gui-test-voice",
                         daemon=True).start()
        self.test_status.flash("Speaking...", theme.TEXT_DIM, 2000)

    def _speak(self, text: str):
        try:
            self.jarvis.mouth.speak(text, interrupt=True)
        except Exception as e:
            logger.exception("Voice test failed")
            ui_thread.ui_call(self.test_status.flash, f"Voice test failed: {e}", theme.RED, 5000)
