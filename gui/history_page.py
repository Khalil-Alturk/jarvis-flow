"""History page: past commands with their action, reply and per-step results."""

import time

import customtkinter as ctk

from gui import theme, ui_thread

MAX_SHOWN = 100
WRAP = 600


class HistoryPage(ctk.CTkFrame):
    def __init__(self, master, jarvis):
        super().__init__(master, fg_color="transparent")
        self.state = jarvis.state
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        self._cards: dict[tuple, ctk.CTkFrame] = {}

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, padx=32, pady=(28, 14), sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        theme.page_header(header, "History", "Recent commands and what Jarvis did").grid(row=0, column=0, sticky="w")
        theme.button(header, "Clear", self._clear, "danger", width=90, height=38).grid(row=0, column=1, sticky="e")

        self.list = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.list.grid(row=1, column=0, padx=24, pady=(0, 20), sticky="nsew")
        self.list.grid_columnconfigure(0, weight=1)

        self.empty = theme.label(self.list, "No commands yet.", 13, color=theme.TEXT_MUTED)
        self.empty.pack(pady=40)

        self.state.subscribe(ui_thread.coalesced(self.refresh))
        self.refresh()

    # ------------------------------------------------------------- refresh
    @staticmethod
    def _key(entry: dict) -> tuple:
        return (entry.get("timestamp"), entry.get("command"), entry.get("action"))

    def refresh(self):
        """Adds cards for new entries (newest on top) and drops cards no longer in the history."""
        entries = self.state.history[-MAX_SHOWN:]
        wanted = {self._key(e) for e in entries}
        for key in [k for k in self._cards if k not in wanted]:
            self._cards.pop(key).destroy()
        for entry in entries:  # oldest first, so each new card lands above the previous ones
            key = self._key(entry)
            if key in self._cards:
                continue
            card = self._build_card(entry)
            card.pack(fill="x", pady=6, padx=6, before=self._topmost(exclude=card))
            self._cards[key] = card
        if entries:
            self.empty.pack_forget()
        elif not self.empty.winfo_ismapped():
            self.empty.pack(pady=40)

    def _topmost(self, exclude):
        """The card currently on top (first in pack order), or None when the list is empty."""
        for widget in self.list.pack_slaves():
            if widget is not self.empty and widget is not exclude:
                return widget
        return None

    def _build_card(self, entry: dict) -> ctk.CTkFrame:
        card = theme.card(self.list)
        card.grid_columnconfigure(0, weight=1)
        stamp = time.strftime("%b %d  %H:%M:%S", time.localtime(entry.get("timestamp") or time.time()))
        theme.label(card, stamp, 11, True, theme.TEXT_MUTED).grid(row=0, column=0, padx=18, pady=(12, 0), sticky="w")
        theme.label(card, entry.get("command") or "(empty)", 15, True, wraplength=WRAP,
                    justify="left").grid(row=1, column=0, padx=18, pady=(2, 0), sticky="w")
        row = 2
        action = entry.get("action")
        if action:
            theme.label(card, f"Action: {action}", 12, color=theme.CYAN, wraplength=WRAP,
                        justify="left").grid(row=row, column=0, padx=18, pady=(4, 0), sticky="w")
            row += 1
        reply = entry.get("reply")
        if reply:
            theme.label(card, reply, 13, color=theme.TEXT_DIM, wraplength=WRAP,
                        justify="left").grid(row=row, column=0, padx=18, pady=(4, 0), sticky="w")
            row += 1
        for result in entry.get("results") or []:
            ok = result.get("status") == "success"
            theme.label(card, ("✓  " if ok else "✕  ") + str(result.get("action", "")), 12,
                        color=theme.GREEN if ok else theme.RED, wraplength=WRAP,
                        justify="left").grid(row=row, column=0, padx=18, pady=(2, 0), sticky="w")
            row += 1
        ctk.CTkFrame(card, height=8, fg_color="transparent").grid(row=row, column=0)
        return card

    def _clear(self):
        self.state.clear_history()
