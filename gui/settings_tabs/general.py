"""General settings: API key, name, microphone, wake word, startup."""

import logging
import webbrowser

import customtkinter as ctk

from gui import startup, theme, ui_thread
from gui.settings_tabs.base import SettingsTab

logger = logging.getLogger(__name__)

API_KEY_URL = "https://aistudio.google.com/apikey"
WAKE_MODELS = ["hey_jarvis", "alexa", "hey_mycroft"]


def _list_microphones(current: str) -> list[str]:
    try:
        from core.audio_devices import get_input_devices

        devices = get_input_devices()
    except Exception:
        logger.debug("Could not list microphones", exc_info=True)
        devices = []
    if current and current not in devices:
        devices.append(current)
    return devices or [current or "Default (System Standard)"]


class GeneralTab(SettingsTab):
    def __init__(self, master, jarvis):
        super().__init__(master, jarvis)

        self.section("Gemini")
        self.secret("API key", "gemini.api_key", placeholder="Paste your Gemini API key")
        link_row = self.row()
        link = ctk.CTkLabel(link_row, text=f"Get a free key at {API_KEY_URL}", cursor="hand2",
                            font=theme.font(12, underline=True),
                            text_color=theme.CYAN)
        link.grid(row=0, column=1, sticky="w")
        link.bind("<Button-1>", lambda _e: webbrowser.open(API_KEY_URL))

        self.section("Assistant")
        self.text("Assistant name", "assistant.name", placeholder="Jarvis")

        self.section("Microphone")
        current_mic = self.config.get("audio.microphone", "")
        self.mic = self.choice("Input device", "audio.microphone", _list_microphones(current_mic))
        refresh_row = self.row()
        theme.button(refresh_row, "Refresh devices", self._refresh_devices, "secondary", width=140, height=30).grid(
            row=0, column=1, sticky="w")

        self.section("Wake word", "Say the wake word to start a voice command hands-free.")
        self.wake_enabled = self.check("Enable wake word", "wake_word.enabled")
        self._last_wake_enabled = bool(self.config.get("wake_word.enabled", True))
        self.choice("Wake word model", "wake_word.model", WAKE_MODELS)
        self.slider("Sensitivity threshold", "wake_word.threshold", 0.1, 0.95, 85, fmt="{:.2f}",
                    hint="Lower triggers more easily; raise it if Jarvis wakes by accident.")
        self.config.subscribe(ui_thread.coalesced(self._sync_wake_enabled))

        self.section("System")
        self._startup_row = self.row()
        self.startup_var = ctk.BooleanVar(value=startup.is_enabled())
        theme.checkbox(self._startup_row, "Launch Smart Jarvis when Windows starts", variable=self.startup_var).grid(
            row=0, column=1, sticky="w")

    def _refresh_devices(self):
        current = self.mic.get()
        self.mic.configure(values=_list_microphones(current))

    def load(self):
        super().load()
        self._last_wake_enabled = bool(self.config.get("wake_word.enabled", True))
        self.startup_var.set(startup.is_enabled())

    def on_show(self):
        self._sync_wake_enabled()

    def _sync_wake_enabled(self):
        current = bool(self.config.get("wake_word.enabled", True))
        if current != self._last_wake_enabled:
            self._last_wake_enabled = current
            self.wake_enabled.var.set(current)

    def after_save(self) -> str | None:
        wanted = bool(self.startup_var.get())
        if wanted == startup.is_enabled():
            return None
        try:
            startup.set_enabled(wanted)
        except Exception as e:
            logger.warning("Could not update the startup entry: %s", e)
            return f"Could not change the Windows startup setting: {e}"
        return None
