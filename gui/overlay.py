"""
Floating status pill near the top-center of the screen.

Driven only by `state.subscribe_events`. The window is borderless, always on
top and never takes focus (WS_EX_NOACTIVATE), so the text a dictation pastes
still goes to the user's own application.
"""

import ctypes
import logging
import threading
import tkinter
from ctypes import wintypes

import customtkinter as ctk

from gui import theme, ui_thread

logger = logging.getLogger(__name__)

SPI_GETWORKAREA = 0x0030
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED = 0x1, 0x2, 0x4, 0x10, 0x20

TRANSPARENT = "#010101"
TOP_MARGIN = 16
MIN_WIDTH = 260
MAX_MESSAGE = 200

try:
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _get_long = getattr(_user32, "GetWindowLongPtrW", _user32.GetWindowLongW)
    _set_long = getattr(_user32, "SetWindowLongPtrW", _user32.SetWindowLongW)
    _get_long.restype = ctypes.c_ssize_t
    _get_long.argtypes = (wintypes.HWND, ctypes.c_int)
    _set_long.restype = ctypes.c_ssize_t
    _set_long.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
    _user32.GetParent.argtypes = (wintypes.HWND,)
    _user32.GetParent.restype = wintypes.HWND
    _user32.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_int, ctypes.c_uint)
    _HAS_WIN32 = True
except (AttributeError, OSError):  # not on Windows
    _HAS_WIN32 = False


def _make_non_activating(window) -> None:
    """Adds WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW so showing/clicking the window never steals focus."""
    if not _HAS_WIN32:
        return
    try:
        child = window.winfo_id()
        hwnd = _user32.GetParent(child) or child
        style = _get_long(hwnd, GWL_EXSTYLE)
        _set_long(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
        _user32.SetWindowPos(hwnd, None, 0, 0, 0, 0,
                             SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
    except Exception:
        logger.debug("Could not set overlay window styles", exc_info=True)


def _work_area() -> tuple[int, int, int, int]:
    """(left, top, right, bottom) of the primary monitor's usable area."""
    if _HAS_WIN32:
        rect = wintypes.RECT()
        if _user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
            return rect.left, rect.top, rect.right, rect.bottom
    return 0, 0, 1920, 1080


class StatusOverlay(tkinter.Toplevel):
    """Plain Tk toplevel: CTkToplevel's title-bar tweaks would withdraw/re-show the window behind our back."""

    def __init__(self, master, jarvis):
        super().__init__(master)
        self.jarvis = jarvis
        self._hide_job = None
        self._pulse_job = None
        self._pulse_on = True
        self._kind = ""
        self._undo_original = None

        self.withdraw()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-alpha", 0.95)
        self.configure(bg=TRANSPARENT)
        self.attributes("-transparentcolor", TRANSPARENT)

        self.pill = ctk.CTkFrame(self, corner_radius=24, fg_color=theme.SIDEBAR, border_width=1,
                                 border_color=theme.BORDER)
        self.pill.pack(padx=6, pady=6)
        self.dot = ctk.CTkLabel(self.pill, text="●", width=20, font=theme.font(15), text_color=theme.RED)
        self.dot.grid(row=0, column=0, padx=(18, 6), pady=12)
        self.text = ctk.CTkLabel(self.pill, text="", font=theme.font(13, True), text_color=theme.TEXT, anchor="w",
                                 justify="left", wraplength=340)
        self.text.grid(row=0, column=1, padx=(0, 18), pady=10, sticky="w")
        self.undo_btn = theme.button(self.pill, "Undo", self._on_undo, "primary", width=58, height=28)
        self.undo_btn.configure(fg_color=theme.AMBER, hover_color="#D97706", text_color="#000000")

        # Create the native window now and mark it non-activating before it is ever shown.
        self.update_idletasks()
        _make_non_activating(self)

        jarvis.state.subscribe_events(lambda kind, msg, data: ui_thread.ui_call(self.handle_event, kind, msg, data))

    # -------------------------------------------------------------- events
    def handle_event(self, kind: str, message: str, data: dict):
        message = (message or "").strip()
        if len(message) > MAX_MESSAGE:
            message = message[:MAX_MESSAGE - 1] + "…"
        if kind == "listening":
            self._show(kind, "Dictating..." if message == "Dictation" else "Listening...", theme.RED, pulse=True)
        elif kind == "transcribing":
            self._show(kind, "Transcribing...", theme.AMBER)
        elif kind == "thinking":
            self._show(kind, "Thinking...", theme.ACCENT)
        elif kind == "done":
            self._show(kind, "Done", theme.GREEN, hide_ms=1500)
        elif kind == "failed":
            if self._kind == "error":
                return  # keep the explanatory error text that was just shown
            self._show(kind, message or "Failed", theme.RED, hide_ms=4000)
        elif kind == "error":
            self._show(kind, message or "Something went wrong", theme.RED, hide_ms=4000)
        elif kind == "learned":
            original = (data or {}).get("original", "")
            corrected = (data or {}).get("corrected", "")
            self._undo_original = original or None
            self._show(kind, f"{original} → {corrected}" if original else message, theme.CYAN, hide_ms=5000,
                       undo=bool(original))
        elif kind == "timer":
            self._show(kind, message or "Timer", theme.CYAN, hide_ms=6000)

    # ------------------------------------------------------------- display
    def _show(self, kind: str, text: str, color: str, hide_ms: int = 0, pulse: bool = False, undo: bool = False):
        self._cancel_jobs()
        self._kind = kind
        self.dot.configure(text_color=color)
        self.text.configure(text=text)
        if undo:
            self.undo_btn.grid(row=0, column=2, padx=(0, 14))
        else:
            self.undo_btn.grid_forget()
        self._place()
        if pulse:
            self._pulse_on = True
            self._pulse(color)
        if hide_ms:
            self._hide_job = self.after(hide_ms, self.hide)

    def _place(self):
        """Resizes to fit the content, centers at the top of the work area and shows without activating."""
        self.update_idletasks()
        width = max(MIN_WIDTH, self.pill.winfo_reqwidth() + 12)
        height = self.pill.winfo_reqheight() + 12
        left, top, right, _bottom = _work_area()
        x = left + (right - left - width) // 2
        self.geometry(f"{width}x{height}+{x}+{top + TOP_MARGIN}")
        self.deiconify()
        _make_non_activating(self)
        self.attributes("-topmost", True)

    def hide(self):
        self._cancel_jobs()
        self._kind = ""
        self._undo_original = None
        self.withdraw()

    def _pulse(self, color: str):
        self.dot.configure(text_color=color if self._pulse_on else theme.RED_DARK)
        self._pulse_on = not self._pulse_on
        self._pulse_job = self.after(500, self._pulse, color)

    def _cancel_jobs(self):
        for attr in ("_hide_job", "_pulse_job"):
            job = getattr(self, attr)
            if job is not None:
                try:
                    self.after_cancel(job)
                except Exception:
                    pass
                setattr(self, attr, None)

    # ---------------------------------------------------------------- undo
    def _on_undo(self):
        original = self._undo_original
        if not original:
            return
        threading.Thread(target=self._undo, args=(original,), name="gui-undo", daemon=True).start()
        self._show("undone", "Undone", theme.AMBER, hide_ms=1500)

    def _undo(self, original: str):
        try:
            self.jarvis.learner.undo(original)
        except Exception:
            logger.exception("Undo failed")
