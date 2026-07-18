"""
Smart Jarvis - Dynamic Island Overlay
--------------------------------------
A floating, frameless, always-on-top pill-shaped overlay positioned just above
the Windows taskbar (bottom-center). Provides real-time visual feedback for
WhisperFlow states and dictionary learning notifications.
"""

import ctypes
from ctypes import wintypes
import logging
import customtkinter as ctk

logger = logging.getLogger(__name__)

# Win32 constant to query usable desktop area (excludes taskbar)
SPI_GETWORKAREA = 0x0030


class DynamicIsland(ctk.CTkToplevel):
    """
    A small pill-shaped overlay window that floats above the Windows taskbar.
    Shows WhisperFlow recording states and dictionary learning notifications.
    """

    PILL_WIDTH = 320
    PILL_HEIGHT = 48
    MARGIN_BOTTOM = 12  # Gap between pill and taskbar

    def __init__(self, master):
        super().__init__(master)

        # Frameless, always-on-top, slightly transparent
        self.overrideredirect(True)
        self.attributes('-topmost', True)
        self.attributes('-alpha', 0.93)

        # Make the window background transparent so only the pill frame shows
        transparent_color = '#010101'
        self.configure(fg_color=transparent_color)
        # Also set the raw tkinter-level background for any uncovered pixels
        self.winfo_toplevel().configure(bg=transparent_color)
        self.attributes('-transparentcolor', transparent_color)

        # Pill container
        self.pill = ctk.CTkFrame(
            self,
            corner_radius=22,
            fg_color="#1C1C1E",
            border_width=1,
            border_color="#333333",
            width=self.PILL_WIDTH,
            height=self.PILL_HEIGHT
        )
        self.pill.pack(padx=6, pady=6)
        self.pill.pack_propagate(False)

        # Inner layout: icon + text + optional button
        self.inner_frame = ctk.CTkFrame(self.pill, fg_color="transparent")
        self.inner_frame.pack(expand=True, fill="both", padx=16, pady=4)
        self.inner_frame.grid_columnconfigure(1, weight=1)

        # Status dot (pulsing indicator)
        self.dot = ctk.CTkLabel(
            self.inner_frame, text="●", width=20,
            font=ctk.CTkFont(size=16), text_color="#FF3B30"
        )
        self.dot.grid(row=0, column=0, padx=(0, 8), sticky="w")

        # Status text label
        self.label = ctk.CTkLabel(
            self.inner_frame, text="",
            font=ctk.CTkFont(family="Inter", size=13, weight="bold"),
            text_color="#FFFFFF",
            anchor="w"
        )
        self.label.grid(row=0, column=1, sticky="w")

        # Undo button (hidden by default)
        self.undo_btn = ctk.CTkButton(
            self.inner_frame, text="Undo", width=52, height=26,
            corner_radius=13,
            fg_color="#FF9500", hover_color="#CC7A00",
            text_color="#FFFFFF",
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self._on_undo
        )
        self._undo_callback = None

        # Animation state
        self._pulse_job = None
        self._hide_job = None
        self._dot_visible = True

        # Position above taskbar, then hide until needed
        self._position_above_taskbar()
        self.withdraw()

    # ── Positioning ─────────────────────────────────────────────────

    def _position_above_taskbar(self):
        """Places the pill at bottom-center of the usable desktop area."""
        try:
            rect = wintypes.RECT()
            ctypes.windll.user32.SystemParametersInfoW(
                SPI_GETWORKAREA, 0, ctypes.byref(rect), 0
            )
            work_left = rect.left
            work_bottom = rect.bottom
            work_width = rect.right - rect.left

            total_width = self.PILL_WIDTH + 12   # pill + padding
            total_height = self.PILL_HEIGHT + 12

            x = work_left + (work_width - total_width) // 2
            y = work_bottom - total_height - self.MARGIN_BOTTOM

            self.geometry(f"{total_width}x{total_height}+{x}+{y}")
        except Exception as e:
            logger.error(f"Failed to position overlay: {e}")
            self.geometry(f"{self.PILL_WIDTH + 12}x{self.PILL_HEIGHT + 12}")

    # ── Thread-safe public API ──────────────────────────────────────
    # All public methods dispatch to the Tkinter main thread via after().

    def show_listening(self):
        """Show 'Listening...' state with a pulsing red dot."""
        self.after(0, self._do_show_listening)

    def show_transcribing(self):
        """Show 'Transcribing...' state with a spinner dot."""
        self.after(0, self._do_show_transcribing)

    def show_done(self):
        """Show 'Done' briefly, then auto-hide."""
        self.after(0, self._do_show_done)

    def show_failed(self):
        """Show 'Failed' briefly, then auto-hide."""
        self.after(0, self._do_show_failed)

    def show_learned(self, orig: str, corr: str, undo_callback=None):
        """Show a dictionary learning notification with optional Undo."""
        self.after(0, lambda: self._do_show_learned(orig, corr, undo_callback))

    def hide(self):
        """Hide the overlay."""
        self.after(0, self._do_hide)

    # ── Internal state renderers ────────────────────────────────────

    def _do_show_listening(self):
        self._cancel_timers()
        self._hide_undo_btn()
        self.dot.configure(text="●", text_color="#FF3B30")
        self.label.configure(text="Listening...")
        self._position_above_taskbar()
        self.deiconify()
        self.lift()
        self._start_pulse()

    def _do_show_transcribing(self):
        self._cancel_timers()
        self._hide_undo_btn()
        self._stop_pulse()
        self.dot.configure(text="◌", text_color="#FFD60A")
        self.label.configure(text="Transcribing...")
        self.deiconify()
        self.lift()

    def _do_show_done(self):
        self._cancel_timers()
        self._hide_undo_btn()
        self._stop_pulse()
        self.dot.configure(text="✓", text_color="#30D158")
        self.label.configure(text="Done")
        self.deiconify()
        self.lift()
        self._hide_job = self.after(1500, self._do_hide)

    def _do_show_failed(self):
        self._cancel_timers()
        self._hide_undo_btn()
        self._stop_pulse()
        self.dot.configure(text="✕", text_color="#FF453A")
        self.label.configure(text="Failed")
        self.deiconify()
        self.lift()
        self._hide_job = self.after(1500, self._do_hide)

    def _do_show_learned(self, orig, corr, undo_callback):
        self._cancel_timers()
        self._stop_pulse()
        self.dot.configure(text="📖", text_color="#FFFFFF")

        # Truncate long text to fit the pill
        display = f'"{orig}" → "{corr}"'
        if len(display) > 28:
            display = display[:25] + "..."
        self.label.configure(text=display)

        # Show undo button
        self._undo_callback = undo_callback
        if undo_callback:
            self.undo_btn.grid(row=0, column=2, padx=(8, 0), sticky="e")

        self._position_above_taskbar()
        self.deiconify()
        self.lift()
        self._hide_job = self.after(5000, self._do_hide)

    def _do_hide(self):
        self._stop_pulse()
        self._hide_undo_btn()
        self.withdraw()

    # ── Pulse animation ─────────────────────────────────────────────

    def _start_pulse(self):
        self._dot_visible = True
        self._pulse_tick()

    def _pulse_tick(self):
        if self._dot_visible:
            self.dot.configure(text_color="#FF3B30")
        else:
            self.dot.configure(text_color="#661118")
        self._dot_visible = not self._dot_visible
        self._pulse_job = self.after(500, self._pulse_tick)

    def _stop_pulse(self):
        if self._pulse_job:
            self.after_cancel(self._pulse_job)
            self._pulse_job = None

    # ── Undo button ─────────────────────────────────────────────────

    def _hide_undo_btn(self):
        self.undo_btn.grid_forget()
        self._undo_callback = None

    def _on_undo(self):
        if self._undo_callback:
            try:
                self._undo_callback()
            except Exception as e:
                logger.error(f"Undo callback failed: {e}")
        self._cancel_timers()
        self.dot.configure(text="↩", text_color="#FFD60A")
        self.label.configure(text="Undone")
        self._hide_undo_btn()
        self._hide_job = self.after(1500, self._do_hide)

    # ── Timer management ────────────────────────────────────────────

    def _cancel_timers(self):
        if self._hide_job:
            self.after_cancel(self._hide_job)
            self._hide_job = None
