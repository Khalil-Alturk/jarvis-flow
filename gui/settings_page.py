"""Settings page: tabbed forms with a single Save button."""

import logging

import customtkinter as ctk

from gui import theme
from gui.settings_tabs.assistant import AssistantTab
from gui.settings_tabs.base import FieldError
from gui.settings_tabs.dictation import DictationTab
from gui.settings_tabs.diagnostics import DiagnosticsTab
from gui.settings_tabs.general import GeneralTab
from gui.settings_tabs.speech import SpeechTab
from gui.widgets import FlashLabel

logger = logging.getLogger(__name__)

TABS = (("General", GeneralTab), ("Assistant", AssistantTab), ("Speech", SpeechTab),
        ("Dictation", DictationTab), ("Diagnostics", DiagnosticsTab))


class SettingsPage(ctk.CTkFrame):
    def __init__(self, master, jarvis):
        super().__init__(master, fg_color="transparent")
        self.config = jarvis.config
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, padx=32, pady=(28, 8), sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        theme.page_header(header, "Settings", "Changes apply when you press Save").grid(row=0, column=0, sticky="w")
        self.status = FlashLabel(header)
        self.status.grid(row=0, column=1, padx=14, sticky="e")
        theme.button(header, "Save", self.save, "primary", width=110, height=40).grid(row=0, column=2, sticky="e")

        self.tabview = ctk.CTkTabview(self, fg_color=theme.PANEL, segmented_button_fg_color=theme.SIDEBAR,
                                      segmented_button_selected_color=theme.ACCENT,
                                      segmented_button_selected_hover_color=theme.ACCENT_HOVER,
                                      segmented_button_unselected_color=theme.SIDEBAR,
                                      segmented_button_unselected_hover_color=theme.CARD,
                                      text_color=theme.TEXT, command=self._on_tab_change)
        self.tabview.grid(row=1, column=0, padx=24, pady=(0, 20), sticky="nsew")
        self.tabview._segmented_button.configure(font=theme.font(13, True), height=36)

        self.tabs = {}
        for name, cls in TABS:
            holder = self.tabview.add(name)
            holder.grid_columnconfigure(0, weight=1)
            holder.grid_rowconfigure(0, weight=1)
            tab = cls(holder, jarvis)
            tab.grid(row=0, column=0, sticky="nsew")
            tab.load()
            self.tabs[name] = tab

    def on_show(self):
        self._on_tab_change()

    def _on_tab_change(self):
        tab = self.tabs.get(self.tabview.get())
        if tab is not None:
            tab.on_show()

    def save(self):
        """Validates every field first, then writes them all and persists the config."""
        try:
            values = {}
            for tab in self.tabs.values():
                values.update(tab.collect())
        except FieldError as e:
            self.status.flash(str(e), theme.RED, 6000)
            return
        for path, value in values.items():
            self.config.set(path, value)
        self.config.save()

        problems = [msg for tab in self.tabs.values() if (msg := tab.after_save())]
        if problems:
            self.status.flash(f"Saved. {problems[0]}", theme.AMBER, 7000)
        else:
            self.status.flash("Saved", theme.GREEN)
