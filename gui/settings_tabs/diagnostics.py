"""Diagnostics tab: runs the backend health checks and shows each result live."""

import logging
import os
import threading

import customtkinter as ctk

from gui import theme, ui_thread
from gui.settings_tabs.base import SettingsTab

logger = logging.getLogger(__name__)


class DiagnosticsTab(SettingsTab):
    def __init__(self, master, jarvis):
        super().__init__(master, jarvis)
        self._running = False
        self._row_count = 0

        self.section("Diagnostics", "Checks the API key, models, microphone, wake word and browser extension, "
                                    "and explains anything that is wrong.")
        controls = self.row()
        self.run_btn = theme.button(controls, "Run diagnostics", self._run, "primary", width=150)
        self.run_btn.grid(row=0, column=0, sticky="w")
        theme.button(controls, "Open log folder", self._open_logs, "secondary", width=150).grid(row=0, column=1,
                                                                                               padx=10)
        self.summary = theme.label(controls, "", 13, True, theme.TEXT_DIM)
        self.summary.grid(row=0, column=2, padx=10, sticky="w")

        self.results = ctk.CTkFrame(self._card, fg_color="transparent")
        self.results.grid(row=self._rows, column=0, padx=20, pady=(4, 16), sticky="ew")
        self.results.grid_columnconfigure(1, weight=1)
        self._rows += 1

    # ------------------------------------------------------------- running
    def _run(self):
        if self._running:
            return
        self._running = True
        self._row_count = 0
        for widget in self.results.winfo_children():
            widget.destroy()
        self.run_btn.configure(state="disabled", text="Running...")
        self.summary.configure(text="", text_color=theme.TEXT_DIM)
        threading.Thread(target=self._worker, name="gui-diagnostics", daemon=True).start()

    def _worker(self):
        try:
            from core.diagnostics import run_diagnostics

            jarvis = self.jarvis
            results = run_diagnostics(jarvis.config, jarvis.audio, jarvis.bridge,
                                      progress=lambda r: ui_thread.ui_call(self._add_result, r))
            ui_thread.ui_call(self._finished, results, None)
        except Exception as e:
            logger.exception("Diagnostics crashed")
            ui_thread.ui_call(self._finished, [], str(e))

    def _add_result(self, result):
        if result.warning:
            badge, color = "WARN", theme.AMBER
        elif result.ok:
            badge, color = "OK", theme.GREEN
        else:
            badge, color = "FAIL", theme.RED
        row = self._row_count
        self._row_count += 1
        ctk.CTkLabel(self.results, text=badge, width=52, height=22, corner_radius=6, fg_color=color,
                     text_color="#000000", font=theme.font(11, True)).grid(row=row, column=0, padx=(0, 12), pady=5,
                                                                          sticky="nw")
        timing = f"   {result.ms:.0f} ms" if result.ms is not None else ""
        text = ctk.CTkFrame(self.results, fg_color="transparent")
        text.grid(row=row, column=1, pady=3, sticky="ew")
        theme.label(text, result.name + timing, 13, True).pack(fill="x")
        theme.label(text, result.detail, 12, color=theme.TEXT_DIM, wraplength=520, justify="left").pack(fill="x")

    def _finished(self, results: list, error: str | None):
        self._running = False
        self.run_btn.configure(state="normal", text="Run diagnostics")
        if error:
            self.summary.configure(text=f"Diagnostics could not run: {error}", text_color=theme.RED)
            return
        failed = [r for r in results if not r.ok and not r.warning]
        warned = [r for r in results if r.warning]
        passed = len(results) - len(failed) - len(warned)
        color = theme.RED if failed else (theme.AMBER if warned else theme.GREEN)
        self.summary.configure(text=f"{passed} passed, {len(warned)} warnings, {len(failed)} failed", text_color=color)

    # ---------------------------------------------------------------- logs
    def _open_logs(self):
        folder = os.path.abspath("logs")
        try:
            os.makedirs(folder, exist_ok=True)
            os.startfile(folder)
        except Exception as e:
            self.summary.configure(text=f"Could not open {folder}: {e}", text_color=theme.RED)
