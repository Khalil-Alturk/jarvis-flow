"""Assistant settings: models, thinking level, instructions, memory."""

import logging

import customtkinter as ctk

from gui import theme
from gui.settings_tabs.base import SettingsTab

logger = logging.getLogger(__name__)

MODELS = ["gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.8-flash",
          "gemini-2.5-flash"]
THINKING_LEVELS = ["minimal", "low", "medium", "high"]


class AssistantTab(SettingsTab):
    def __init__(self, master, jarvis):
        super().__init__(master, jarvis)
        self._confirm_forget = False

        self.section("Models", "Model names are editable; type any Gemini model ID your key can use.")
        self.choice("Model", "assistant.model", MODELS, editable=True, fallback=MODELS[0])
        self.choice("Fallback model", "assistant.fallback_model", MODELS, editable=True, fallback=MODELS[1],
                    hint="Used when the main model is overloaded or unavailable.")
        self.choice("Vision model", "assistant.vision_model", MODELS, editable=True, fallback=MODELS[0],
                    hint="Used when Jarvis looks at the screen.")
        self.choice("Thinking level", "assistant.thinking_level", THINKING_LEVELS,
                    hint="Higher is smarter but slower.")
        self.number("Request timeout (s)", "assistant.request_timeout", float)

        self.section("Behavior")
        self.textarea("Extra instructions", "assistant.extra_instructions", 110,
                      hint="Added to every request, e.g. 'Keep answers short.'")
        self.check("Speak responses aloud", "assistant.speak_responses")

        self.section("Memory", "Facts Jarvis remembers between sessions (\"remember that...\").")
        self.check("Enable memory", "memory.enabled")
        self.facts_frame = ctk.CTkFrame(self._card, fg_color="transparent")
        self.facts_frame.grid(row=self._rows, column=0, padx=20, pady=(4, 4), sticky="ew")
        self.facts_frame.grid_columnconfigure(0, weight=1)
        self._rows += 1
        buttons = self.row()
        theme.button(buttons, "Refresh", self.refresh_facts, "secondary", width=90, height=32).grid(
            row=0, column=1, sticky="w")
        self.forget_btn = theme.button(buttons, "Forget all", self._forget_all, "danger", width=110, height=32)
        self.forget_btn.grid(row=0, column=2, padx=8)
        buttons.grid_columnconfigure(1, weight=0)
        buttons.grid_columnconfigure(3, weight=1)
        self.refresh_facts()

    def on_show(self):
        self.refresh_facts()

    # -------------------------------------------------------------- memory
    def refresh_facts(self):
        for widget in self.facts_frame.winfo_children():
            widget.destroy()
        try:
            facts = self.jarvis.memory.facts()
        except Exception:
            logger.debug("Could not read memory", exc_info=True)
            facts = []
        if not facts:
            theme.label(self.facts_frame, "Nothing remembered yet.", 12, color=theme.TEXT_MUTED).grid(
                row=0, column=0, sticky="w")
            return
        for i, fact in enumerate(facts):
            line = ctk.CTkFrame(self.facts_frame, fg_color=theme.PANEL, corner_radius=8)
            line.grid(row=i, column=0, pady=3, sticky="ew")
            line.grid_columnconfigure(0, weight=1)
            theme.label(line, fact, 13, wraplength=520, justify="left").grid(row=0, column=0, padx=12, pady=8,
                                                                            sticky="w")
            theme.button(line, "Forget", lambda f=fact: self._forget(f), "ghost", width=70, height=28).grid(
                row=0, column=1, padx=8)

    def _forget(self, fact: str):
        try:
            self.jarvis.memory.forget(fact)
        except Exception:
            logger.exception("Forget failed")
        self.refresh_facts()

    def _forget_all(self):
        """Two-step: the first click arms the button, the second clears the memory."""
        if not self._confirm_forget:
            self._confirm_forget = True
            self.forget_btn.configure(text="Click to confirm")
            self.after(3000, self._disarm)
            return
        self._disarm()
        try:
            self.jarvis.memory.clear()
        except Exception:
            logger.exception("Clearing memory failed")
        self.refresh_facts()

    def _disarm(self):
        self._confirm_forget = False
        self.forget_btn.configure(text="Forget all")
