"""Dashboard: live status, microphone level, quick controls and error banner."""

import logging
import threading
import tkinter as tk

import customtkinter as ctk

from gui import theme, ui_thread
from gui.widgets import Banner

logger = logging.getLogger(__name__)

METER_MS = 100
SLOW_EVERY = 10  # slow refresh (timers, extension) every N meter ticks
ACTIVE_PREFIXES = ("listening", "dictating", "transcribing", "formatting", "thinking", "running")


class DashboardPage(ctk.CTkScrollableFrame):
    def __init__(self, master, jarvis):
        super().__init__(master, fg_color="transparent")
        self.jarvis = jarvis
        self.state = jarvis.state
        self.grid_columnconfigure(0, weight=1)
        self._tick_count = 0
        self._meter_value = 0.0
        self._busy = False
        self._active = False

        theme.page_header(self, "Dashboard", "Live assistant status").grid(row=0, column=0, padx=32, pady=(28, 14),
                                                                          sticky="w")
        self.banner = Banner(self)
        self.banner.grid(row=1, column=0, padx=32, pady=(0, 12), sticky="ew")
        self.banner.hide()

        self._build_status_card(2)
        self._build_meter_card(3)
        self._build_command_card(4)
        self._build_indicator_card(5)

        # Backend callbacks only enqueue work; everything else runs on the main thread.
        self.state.subscribe(ui_thread.coalesced(self.refresh))
        self.state.subscribe_events(lambda kind, msg, data: ui_thread.ui_call(self._on_event, kind, msg))
        jarvis.config.subscribe(ui_thread.coalesced(self._refresh_indicators))

        last_error = self.state.last_error
        if last_error:
            self.banner.show(last_error)
        self.refresh()
        self._refresh_indicators()
        self._refresh_timers()
        self.after(METER_MS, self._tick)

    # --------------------------------------------------------------- layout
    def _build_status_card(self, row: int):
        box = theme.card(self)
        box.grid(row=row, column=0, padx=32, pady=8, sticky="ew")
        box.grid_columnconfigure(1, weight=1)

        self.canvas = tk.Canvas(box, width=72, height=72, bg=theme.CARD, highlightthickness=0)
        self.canvas.grid(row=0, column=0, rowspan=2, padx=(22, 14), pady=18)
        self._ring = self.canvas.create_oval(6, 6, 66, 66, outline=theme.GREEN, width=3)
        self._core = self.canvas.create_oval(22, 22, 50, 50, fill=theme.GREEN, outline="")

        self.status_label = theme.label(box, "Starting", 28, True)
        self.status_label.grid(row=0, column=1, sticky="sw", pady=(18, 0))
        self.action_label = theme.label(box, "", 12, color=theme.TEXT_DIM)
        self.action_label.grid(row=1, column=1, sticky="nw", pady=(0, 18))

        buttons = ctk.CTkFrame(box, fg_color="transparent")
        buttons.grid(row=0, column=2, rowspan=2, padx=22)
        self.talk_btn = theme.button(buttons, "Talk", self._talk, "primary", width=110, height=40)
        self.talk_btn.pack(side="left", padx=4)
        self.pause_btn = theme.button(buttons, "Pause", self._toggle_pause, "secondary", width=110, height=40)
        self.pause_btn.pack(side="left", padx=4)

        ctk.CTkFrame(box, height=1, fg_color=theme.BORDER).grid(row=2, column=0, columnspan=3, padx=22, sticky="ew")
        wake_row = ctk.CTkFrame(box, fg_color="transparent")
        wake_row.grid(row=3, column=0, columnspan=3, padx=22, pady=(12, 14), sticky="ew")
        wake_row.grid_columnconfigure(1, weight=1)
        self.wake_var = ctk.BooleanVar(value=bool(self.jarvis.config.get("wake_word.enabled", True)))
        self.wake_switch = theme.switch(wake_row, "Wake word", variable=self.wake_var, command=self._toggle_wake_word)
        self.wake_switch.grid(row=0, column=0, sticky="w")
        self.wake_hint = theme.label(wake_row, "", 12, color=theme.TEXT_DIM, anchor="e")
        self.wake_hint.grid(row=0, column=1, padx=(16, 0), sticky="e")

    def _build_meter_card(self, row: int):
        box = theme.card(self)
        box.grid(row=row, column=0, padx=32, pady=8, sticky="ew")
        box.grid_columnconfigure(1, weight=1)
        theme.label(box, "MICROPHONE", 11, True, theme.TEXT_MUTED).grid(row=0, column=0, padx=(22, 14), pady=(16, 0),
                                                                          sticky="w")
        self.mic_label = theme.label(box, "", 12, color=theme.TEXT_DIM)
        self.mic_label.grid(row=0, column=1, pady=(16, 0), sticky="w")
        self.meter = ctk.CTkProgressBar(box, height=12, corner_radius=6, fg_color=theme.INPUT,
                                        progress_color=theme.GREEN)
        self.meter.set(0)
        self.meter.grid(row=1, column=0, columnspan=2, padx=22, pady=(8, 18), sticky="ew")

    def _build_command_card(self, row: int):
        box = theme.card(self)
        box.grid(row=row, column=0, padx=32, pady=8, sticky="ew")
        box.grid_columnconfigure(0, weight=1)
        theme.label(box, "LAST COMMAND", 11, True, theme.TEXT_MUTED).grid(row=0, column=0, padx=22, pady=(16, 0),
                                                                           sticky="w")
        self.command_label = theme.label(box, "-", 14, wraplength=620, justify="left")
        self.command_label.grid(row=1, column=0, padx=22, pady=(2, 10), sticky="ew")
        theme.label(box, "REPLY", 11, True, theme.TEXT_MUTED).grid(row=2, column=0, padx=22, sticky="w")
        self.reply_label = theme.label(box, "-", 14, color=theme.TEXT_DIM, wraplength=620, justify="left")
        self.reply_label.grid(row=3, column=0, padx=22, pady=(2, 14), sticky="ew")

        row_frame = ctk.CTkFrame(box, fg_color="transparent")
        row_frame.grid(row=4, column=0, padx=22, pady=(0, 18), sticky="ew")
        row_frame.grid_columnconfigure(0, weight=1)
        self.input = theme.entry(row_frame, height=38, placeholder_text="Type a command and press Enter")
        self.input.grid(row=0, column=0, sticky="ew")
        self.input.bind("<Return>", lambda _e: self._send())
        self.send_btn = theme.button(row_frame, "Send", self._send, "primary", width=90, height=38)
        self.send_btn.grid(row=0, column=1, padx=(8, 0))

    def _build_indicator_card(self, row: int):
        box = theme.card(self)
        box.grid(row=row, column=0, padx=32, pady=(8, 28), sticky="ew")
        box.grid_columnconfigure((0, 1), weight=1, uniform="cols")
        theme.label(box, "STATUS", 11, True, theme.TEXT_MUTED).grid(row=0, column=0, padx=22, pady=(16, 6),
                                                                     sticky="w")
        theme.label(box, "ACTIVE TIMERS", 11, True, theme.TEXT_MUTED).grid(row=0, column=1, padx=22, pady=(16, 6),
                                                                           sticky="w")
        inds = ctk.CTkFrame(box, fg_color="transparent")
        inds.grid(row=1, column=0, padx=22, pady=(0, 18), sticky="nw")
        self.ind_key = self._indicator(inds)
        self.ind_ext = self._indicator(inds)
        self.ind_wake = self._indicator(inds)
        self.timers_label = theme.label(box, "None", 13, color=theme.TEXT_DIM, justify="left", wraplength=360)
        self.timers_label.grid(row=1, column=1, padx=22, pady=(0, 18), sticky="nw")

    @staticmethod
    def _indicator(master) -> ctk.CTkLabel:
        lbl = ctk.CTkLabel(master, text="", font=theme.font(13), anchor="w", justify="left")
        lbl.pack(anchor="w", pady=2)
        return lbl

    # -------------------------------------------------------------- refresh
    def refresh(self):
        """Redraws everything derived from AppState."""
        status = self.state.status or "Idle"
        paused = self.state.is_paused
        shown, color = ("Paused", theme.RED) if paused else (status, theme.status_color(status))
        self.status_label.configure(text=shown)
        self.canvas.itemconfigure(self._core, fill=color)
        self.canvas.itemconfigure(self._ring, outline=color)
        self._active = (not paused) and status.lower().startswith(ACTIVE_PREFIXES)
        action = self.state.last_action
        self.action_label.configure(text=f"Last action: {action}" if action else "")
        self.pause_btn.configure(text="Resume" if paused else "Pause")

        command = self.state.last_command
        history = self.state.history
        reply = ""
        if history and history[-1].get("command") == command:
            reply = history[-1].get("reply", "")
        self.command_label.configure(text=command or "-")
        if not self._busy:
            self.reply_label.configure(text=reply or ("..." if command and self._active else "-"))

    def _refresh_indicators(self):
        config = self.jarvis.config
        has_key = bool(config.gemini_api_key)
        self._set_indicator(self.ind_key, "Gemini API key: " + ("set" if has_key else "missing (Settings > General)"),
                            theme.GREEN if has_key else theme.RED)
        self._refresh_wake_status()
        self._refresh_extension()

    def _refresh_wake_status(self):
        config = self.jarvis.config
        wake = bool(config.get("wake_word.enabled", True))
        model = config.get("wake_word.model", "")
        phrase = (model or "hey_jarvis").replace("_", " ")
        hotkey = config.get("dictation.hotkey", "ctrl+alt")
        dictation_on = bool(config.get("dictation.enabled", True))
        ear = getattr(self.jarvis, "ear", None)
        loading = bool(getattr(ear, "is_loading", False)) if ear is not None else False

        if bool(self.wake_var.get()) != wake:
            self.wake_var.set(wake)

        if wake and loading:
            self._set_indicator(self.ind_wake, f"Wake word: loading ({model})...", theme.AMBER)
            self.wake_hint.configure(text=f"Loading '{phrase}' model...", text_color=theme.AMBER)
        elif wake:
            self._set_indicator(self.ind_wake, f"Wake word: on ({model})", theme.GREEN)
            self.wake_hint.configure(text=f"Say \"{phrase}\" or press Talk", text_color=theme.TEXT_DIM)
        else:
            self._set_indicator(self.ind_wake, "Wake word: off (dictation only)" if dictation_on else "Wake word: off",
                                theme.TEXT_MUTED)
            hint = f"Dictation only (hold {hotkey})" if dictation_on else "Off — use Talk or type commands"
            self.wake_hint.configure(text=hint, text_color=theme.TEXT_MUTED)

    def _refresh_extension(self):
        try:
            connected = bool(self.jarvis.bridge.is_connected())
        except Exception:
            connected = False
        self._set_indicator(self.ind_ext, "Browser extension: " + ("connected" if connected else "not connected"),
                            theme.GREEN if connected else theme.AMBER)

    def _refresh_timers(self):
        try:
            timers = self.jarvis.timers.list()
        except Exception:
            timers = []
        self.timers_label.configure(text="\n".join(timers) if timers else "None")

    @staticmethod
    def _set_indicator(widget, text: str, color: str):
        widget.configure(text="●  " + text, text_color=color)

    def _on_event(self, kind: str, message: str):
        if kind == "error" and message:
            self.banner.show(message)
        elif kind == "timer":
            self._refresh_timers()

    # ---------------------------------------------------------------- ticks
    def _tick(self):
        """Main-thread poll: mic level meter, pulse animation and slower refreshes."""
        self._tick_count += 1
        try:
            audio = self.jarvis.audio
            level = min(1.0, (max(0.0, float(audio.level)) ** 0.5) * 1.6)
            # Fast attack, slow decay keeps the bar readable.
            self._meter_value = level if level > self._meter_value else self._meter_value * 0.7 + level * 0.3
            self.meter.set(self._meter_value)
            if self._tick_count % SLOW_EVERY == 1:
                self.mic_label.configure(text=audio.device_description if audio.is_open else "No microphone open")
        except Exception:
            logger.debug("Meter update failed", exc_info=True)

        if self._active:
            pad = 3 if (self._tick_count // 4) % 2 == 0 else 8
            self.canvas.coords(self._ring, pad, pad, 72 - pad, 72 - pad)
        else:
            self.canvas.coords(self._ring, 6, 6, 66, 66)

        if self._tick_count % SLOW_EVERY == 0:
            self._refresh_extension()
            self._refresh_timers()
            self._refresh_wake_status()
        self.after(METER_MS, self._tick)

    # -------------------------------------------------------------- actions
    def _talk(self):
        threading.Thread(target=self._safe, args=(self.jarvis.talk,), name="gui-talk", daemon=True).start()

    def _toggle_pause(self):
        self.state.is_paused = not self.state.is_paused

    def _toggle_wake_word(self):
        enabled = bool(self.wake_var.get())
        if bool(self.jarvis.config.get("wake_word.enabled", True)) == enabled:
            return
        self.jarvis.config.set("wake_word.enabled", enabled)
        self.jarvis.config.save()

    def _send(self):
        text = self.input.get().strip()
        if not text or self._busy:
            return
        self._busy = True
        self.send_btn.configure(state="disabled", text="...")
        self.input.delete(0, "end")
        self.reply_label.configure(text="...")
        threading.Thread(target=self._run_text, args=(text,), name="gui-command", daemon=True).start()

    def _run_text(self, text: str):
        try:
            reply = self.jarvis.run_text_command(text)
            ui_thread.ui_call(self._command_done, reply or "")
        except Exception as e:
            logger.exception("Typed command failed")
            ui_thread.ui_call(self._command_failed, str(e))

    def _command_done(self, reply: str):
        self._busy = False
        self.send_btn.configure(state="normal", text="Send")
        self.reply_label.configure(text=reply or "-")

    def _command_failed(self, message: str):
        self._command_done("")
        self.banner.show(f"The command could not be run: {message}")

    @staticmethod
    def _safe(fn):
        try:
            fn()
        except Exception:
            logger.exception("GUI action failed")
