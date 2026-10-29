"""Reusable composite widgets."""

import customtkinter as ctk

from gui import theme


class SecretEntry(ctk.CTkFrame):
    """Masked text entry with a show/hide toggle."""

    def __init__(self, master, placeholder: str = "", **kw):
        super().__init__(master, fg_color="transparent", **kw)
        self.grid_columnconfigure(0, weight=1)
        self.entry = theme.entry(self, show="•", placeholder_text=placeholder)
        self.entry.grid(row=0, column=0, sticky="ew")
        self._shown = False
        self._toggle = theme.button(self, "Show", self._toggle_visibility, "secondary", width=64, height=34)
        self._toggle.grid(row=0, column=1, padx=(8, 0))

    def _toggle_visibility(self):
        self._shown = not self._shown
        self.entry.configure(show="" if self._shown else "•")
        self._toggle.configure(text="Hide" if self._shown else "Show")

    def get(self) -> str:
        return self.entry.get().strip()

    def set(self, value: str):
        self.entry.delete(0, "end")
        self.entry.insert(0, value or "")


class Banner(ctk.CTkFrame):
    """Dismissible message strip, hidden until `show()` is called."""

    def __init__(self, master, color: str = theme.RED, **kw):
        super().__init__(master, fg_color=theme.CARD, border_color=color, border_width=1, corner_radius=10, **kw)
        self.grid_columnconfigure(0, weight=1)
        self._text = ctk.CTkLabel(self, text="", font=theme.font(13), text_color=theme.TEXT, anchor="w",
                                  justify="left", wraplength=600)
        self._text.grid(row=0, column=0, padx=(14, 6), pady=10, sticky="ew")
        theme.button(self, "Dismiss", self.hide, "ghost", width=76, height=28).grid(row=0, column=1, padx=(0, 10))
        self.bind("<Configure>", self._rewrap)
        self._visible = False

    def _rewrap(self, event):
        self._text.configure(wraplength=max(200, event.width - 140))

    def show(self, message: str):
        self._text.configure(text=message)
        if not self._visible:
            self._visible = True
            self.grid()

    def hide(self):
        self._visible = False
        self.grid_remove()


class FlashLabel(ctk.CTkLabel):
    """Label that shows a message in a color and clears itself after a delay."""

    def __init__(self, master, **kw):
        super().__init__(master, text="", font=theme.font(13, True), anchor="w", **kw)
        self._job = None

    def flash(self, text: str, color: str = theme.GREEN, ms: int = 3000):
        if self._job is not None:
            self.after_cancel(self._job)
        self.configure(text=text, text_color=color)
        self._job = self.after(ms, self._clear)

    def _clear(self):
        self._job = None
        self.configure(text="")
