"""Design tokens and small widget factories shared by every GUI module."""

import functools

import customtkinter as ctk

# Surfaces
BG = "#09090B"
SIDEBAR = "#121215"
PANEL = "#18181B"
CARD = "#202025"
INPUT = "#121215"
BORDER = "#27272A"
HOVER = "#3F3F46"

# Text
TEXT = "#F4F4F5"
TEXT_DIM = "#A1A1AA"
TEXT_MUTED = "#71717A"

# Accents
ACCENT = "#7C3AED"
ACCENT_HOVER = "#6D28D9"
GREEN = "#10B981"
AMBER = "#F59E0B"
RED = "#F43F5E"
RED_HOVER = "#E11D48"
RED_DARK = "#881337"
CYAN = "#06B6D4"

FONT_FAMILY = "Segoe UI"
MONO_FAMILY = "Consolas"


@functools.lru_cache(maxsize=None)
def font(size: int = 13, bold: bool = False, mono: bool = False, underline: bool = False) -> ctk.CTkFont:
    """Cached: fonts are shared so rebuilt widgets never leave Tk font objects for the GC to free on a worker thread."""
    return ctk.CTkFont(family=MONO_FAMILY if mono else FONT_FAMILY, size=size, weight="bold" if bold else "normal",
                       underline=underline)


def card(master, **kw) -> ctk.CTkFrame:
    kw.setdefault("fg_color", CARD)
    kw.setdefault("border_color", BORDER)
    kw.setdefault("border_width", 1)
    kw.setdefault("corner_radius", 12)
    return ctk.CTkFrame(master, **kw)


def label(master, text="", size=13, bold=False, color=TEXT, **kw) -> ctk.CTkLabel:
    kw.setdefault("anchor", "w")
    return ctk.CTkLabel(master, text=text, font=font(size, bold), text_color=color, **kw)


def button(master, text, command=None, kind="primary", width=110, height=36, **kw) -> ctk.CTkButton:
    """kind: primary (violet), secondary (grey), danger (red), ghost (outlined)."""
    styles = {
        "primary": dict(fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#FFFFFF"),
        "secondary": dict(fg_color=BORDER, hover_color=HOVER, text_color=TEXT),
        "danger": dict(fg_color=RED, hover_color=RED_HOVER, text_color="#FFFFFF"),
        "ghost": dict(fg_color="transparent", hover_color=BORDER, border_width=1, border_color=HOVER,
                      text_color=TEXT_DIM),
    }[kind]
    return ctk.CTkButton(master, text=text, command=command, width=width, height=height, corner_radius=8,
                         font=font(13, True), **styles, **kw)


def entry(master, **kw) -> ctk.CTkEntry:
    kw.setdefault("height", 34)
    return ctk.CTkEntry(master, fg_color=INPUT, border_color=BORDER, text_color=TEXT, font=font(13), **kw)


def textbox(master, **kw) -> ctk.CTkTextbox:
    return ctk.CTkTextbox(master, fg_color=INPUT, border_color=BORDER, border_width=1, text_color=TEXT,
                          font=font(13), **kw)


def option_menu(master, values, **kw) -> ctk.CTkOptionMenu:
    kw.setdefault("height", 34)
    return ctk.CTkOptionMenu(master, values=list(values) or [""], fg_color=INPUT, button_color=BORDER,
                             button_hover_color=HOVER, dropdown_fg_color=PANEL, dropdown_hover_color=BORDER,
                             text_color=TEXT, font=font(13), dropdown_font=font(13), **kw)


def combo_box(master, values, **kw) -> ctk.CTkComboBox:
    kw.setdefault("height", 34)
    return ctk.CTkComboBox(master, values=list(values) or [""], fg_color=INPUT, border_color=BORDER,
                           button_color=BORDER, button_hover_color=HOVER, dropdown_fg_color=PANEL,
                           dropdown_hover_color=BORDER, text_color=TEXT, font=font(13), dropdown_font=font(13),
                           **kw)


def checkbox(master, text, **kw) -> ctk.CTkCheckBox:
    return ctk.CTkCheckBox(master, text=text, font=font(13), text_color=TEXT, fg_color=ACCENT,
                           hover_color=ACCENT_HOVER, border_color=HOVER, **kw)


def switch(master, text="", **kw) -> ctk.CTkSwitch:
    return ctk.CTkSwitch(master, text=text, font=font(13), text_color=TEXT, progress_color=ACCENT,
                         button_color="#E4E4E7", button_hover_color="#FFFFFF", fg_color=HOVER, **kw)


def slider(master, **kw) -> ctk.CTkSlider:
    return ctk.CTkSlider(master, button_color=ACCENT, button_hover_color=ACCENT_HOVER, progress_color=ACCENT,
                         fg_color=BORDER, **kw)


def page_header(master, title: str, subtitle: str = "") -> ctk.CTkFrame:
    frame = ctk.CTkFrame(master, fg_color="transparent")
    label(frame, title, 26, True).pack(anchor="w")
    if subtitle:
        label(frame, subtitle, 13, color=TEXT_DIM).pack(anchor="w", pady=(2, 0))
    return frame


def status_color(status: str) -> str:
    """Accent color for a backend status string."""
    s = (status or "").lower()
    if s.startswith(("listening", "dictating")):
        return RED
    if s.startswith(("transcribing", "formatting")):
        return AMBER
    if s.startswith(("thinking", "running")):
        return ACCENT
    if s.startswith("starting"):
        return TEXT_MUTED
    return GREEN
