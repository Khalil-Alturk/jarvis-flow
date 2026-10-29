"""Main window: sidebar navigation, page container, footer status and overlay."""

import logging

import customtkinter as ctk

from gui import theme, ui_thread
from gui.dashboard import DashboardPage
from gui.history_page import HistoryPage
from gui.overlay import StatusOverlay
from gui.scenarios_page import ScenariosPage
from gui.settings_page import SettingsPage

logger = logging.getLogger(__name__)

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

PAGES = ("Dashboard", "History", "Scenarios", "Settings")


class App(ctk.CTk):
    def __init__(self, jarvis):
        super().__init__()
        self.jarvis = jarvis
        self.title("Smart Jarvis")
        self.geometry("1040x700")
        self.minsize(940, 620)
        self.configure(fg_color=theme.BG)

        ui_thread.install(self)

        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)
        self._build_sidebar()

        self.main = ctk.CTkFrame(self, corner_radius=0, fg_color=theme.PANEL)
        self.main.grid(row=0, column=1, sticky="nsew")
        self.main.grid_rowconfigure(0, weight=1)
        self.main.grid_columnconfigure(0, weight=1)

        # Each page lives in its own holder: tkraise() only works on plain frames,
        # not on CTkScrollableFrame (it would raise the inner canvas frame).
        self.pages, self._holders = {}, {}
        for name, cls in (("Dashboard", DashboardPage), ("History", HistoryPage), ("Scenarios", ScenariosPage),
                          ("Settings", SettingsPage)):
            holder = ctk.CTkFrame(self.main, fg_color="transparent", corner_radius=0)
            holder.grid(row=0, column=0, sticky="nsew")
            page = cls(holder, jarvis)
            page.pack(fill="both", expand=True)
            self.pages[name], self._holders[name] = page, holder

        self.overlay = StatusOverlay(self, jarvis)

        self._refresh_footer_soon = ui_thread.coalesced(self._refresh_footer)
        jarvis.state.subscribe(self._refresh_footer_soon)
        self._refresh_footer()
        self.select_page("Dashboard")

    # -------------------------------------------------------------- sidebar
    def _build_sidebar(self):
        side = ctk.CTkFrame(self, width=220, corner_radius=0, fg_color=theme.SIDEBAR)
        side.grid(row=0, column=0, sticky="nsew")
        side.grid_propagate(False)
        side.grid_rowconfigure(len(PAGES) + 1, weight=1)

        theme.label(side, "SMART JARVIS", 18, True).grid(row=0, column=0, padx=22, pady=(28, 28), sticky="w")

        self._nav = {}
        for row, name in enumerate(PAGES, start=1):
            btn = ctk.CTkButton(side, text=name, anchor="w", height=42, corner_radius=8, font=theme.font(13, True),
                                fg_color="transparent", hover_color=theme.CARD, text_color=theme.TEXT_DIM,
                                command=lambda n=name: self.select_page(n))
            btn.grid(row=row, column=0, padx=14, pady=3, sticky="ew")
            self._nav[name] = btn
        side.grid_columnconfigure(0, weight=1)

        footer = ctk.CTkFrame(side, fg_color=theme.PANEL, corner_radius=10)
        footer.grid(row=len(PAGES) + 2, column=0, padx=14, pady=20, sticky="ew")
        footer.grid_columnconfigure(1, weight=1)
        self._footer_dot = ctk.CTkLabel(footer, text="●", font=theme.font(14), text_color=theme.GREEN, width=20)
        self._footer_dot.grid(row=0, column=0, padx=(12, 4), pady=12)
        self._footer_text = theme.label(footer, "Starting", 12, True, theme.TEXT)
        self._footer_text.grid(row=0, column=1, padx=(0, 12), pady=12, sticky="w")

    def select_page(self, name: str):
        for key, btn in self._nav.items():
            active = key == name
            btn.configure(fg_color=theme.ACCENT if active else "transparent",
                          text_color="#FFFFFF" if active else theme.TEXT_DIM)
        page = self.pages[name]
        self._holders[name].tkraise()
        on_show = getattr(page, "on_show", None)
        if on_show:
            on_show()

    # --------------------------------------------------------------- footer
    def _refresh_footer(self):
        state = self.jarvis.state
        if state.is_paused:
            text, color = "Paused", theme.RED
        else:
            text = state.status or "Idle"
            color = theme.status_color(text)
        self._footer_dot.configure(text_color=color)
        self._footer_text.configure(text=text)

    def destroy(self):
        ui_thread.uninstall()
        super().destroy()

