"""Base class for settings tabs: card sections and form rows bound to config paths."""

import customtkinter as ctk

from gui import theme
from gui.widgets import SecretEntry

LABEL_WIDTH = 190


class FieldError(ValueError):
    """Raised by a field getter when its current text is not a valid value."""


class SettingsTab(ctk.CTkScrollableFrame):
    """
    A scrollable column of cards. Rows created with the helpers below are bound to
    dotted config paths: `load()` fills them from the config and `collect()` validates
    and returns `{path: value}` for the page-level Save.
    """

    def __init__(self, master, jarvis):
        super().__init__(master, fg_color="transparent")
        self.jarvis = jarvis
        self.config = jarvis.config
        self._bindings: list[tuple[str, callable, callable]] = []
        self._card = None
        self._rows = 0
        self._cards = 0
        self.grid_columnconfigure(0, weight=1)

    # ------------------------------------------------------------- binding
    def bind_field(self, path: str, getter, setter):
        self._bindings.append((path, getter, setter))

    def load(self):
        """Fills every bound widget from the current config."""
        for path, _get, setter in self._bindings:
            setter(self.config.get(path))

    def collect(self, only=None) -> dict:
        """Returns `{path: value}` (optionally just the paths in `only`); raises FieldError for an invalid field."""
        return {path: getter() for path, getter, _set in self._bindings if only is None or path in only}

    def after_save(self) -> str | None:
        """Hook for settings that live outside the config. Returns an error message or None."""
        return None

    def on_show(self):
        """Called when the tab becomes visible."""

    # -------------------------------------------------------------- layout
    def section(self, title: str, note: str = "") -> ctk.CTkFrame:
        card = theme.card(self)
        card.grid(row=self._cards, column=0, padx=8, pady=8, sticky="ew")
        card.grid_columnconfigure(0, weight=1)
        self._cards += 1
        self._card = card
        theme.label(card, title, 16, True).grid(row=0, column=0, padx=20, pady=(16, 2), sticky="w")
        self._rows = 1
        if note:
            theme.label(card, note, 12, color=theme.TEXT_DIM, wraplength=620, justify="left").grid(
                row=1, column=0, padx=20, pady=(0, 4), sticky="w")
            self._rows = 2
        return card

    def row(self, caption: str = "", hint: str = "", parent=None) -> ctk.CTkFrame:
        """A transparent row: caption in column 0, control in column 1, optional hint below."""
        row = ctk.CTkFrame(parent or self._card, fg_color="transparent")
        row.grid(row=self._rows, column=0, padx=20, pady=6, sticky="ew")
        self._rows += 1
        row.grid_columnconfigure(1, weight=1)
        if caption:
            theme.label(row, caption, 13, color=theme.TEXT_DIM, width=LABEL_WIDTH).grid(row=0, column=0, sticky="nw",
                                                                                       pady=(6, 0))
        if hint:
            theme.label(row, hint, 11, color=theme.TEXT_MUTED, wraplength=430, justify="left").grid(
                row=1, column=1, sticky="w", pady=(2, 0))
        return row

    @staticmethod
    def show_row(widget, visible: bool):
        """Shows or hides the row containing a control created by one of the helpers."""
        if visible:
            widget.row.grid()
        else:
            widget.row.grid_remove()

    @staticmethod
    def _finish(widget, row, sticky="ew"):
        widget.grid(row=0, column=1, sticky=sticky)
        widget.row = row
        return widget

    # ---------------------------------------------------------------- rows
    def text(self, caption: str, path: str, hint: str = "", placeholder: str = ""):
        row = self.row(caption, hint)
        widget = theme.entry(row, placeholder_text=placeholder)

        def setter(value):
            widget.delete(0, "end")
            widget.insert(0, "" if value is None else str(value))

        self.bind_field(path, lambda: widget.get().strip(), setter)
        return self._finish(widget, row)

    def secret(self, caption: str, path: str, hint: str = "", placeholder: str = ""):
        row = self.row(caption, hint)
        widget = SecretEntry(row, placeholder=placeholder)
        self.bind_field(path, widget.get, lambda v: widget.set(v or ""))
        return self._finish(widget, row)

    def number(self, caption: str, path: str, cast=float, hint: str = ""):
        row = self.row(caption, hint)
        widget = theme.entry(row, width=120)

        def getter():
            try:
                return cast(widget.get().strip())
            except ValueError:
                raise FieldError(f"'{caption}' must be a number.") from None

        def setter(value):
            widget.delete(0, "end")
            widget.insert(0, "" if value is None else str(value))

        self.bind_field(path, getter, setter)
        return self._finish(widget, row, sticky="w")

    def check(self, caption: str, path: str, hint: str = ""):
        row = self.row("", hint)
        var = ctk.BooleanVar()
        widget = theme.checkbox(row, caption, variable=var)
        self.bind_field(path, var.get, lambda v: var.set(bool(v)))
        widget.var = var
        return self._finish(widget, row, sticky="w")

    def choice(self, caption: str, path: str, values, hint: str = "", editable: bool = False, command=None,
               fallback: str = ""):
        """Dropdown (or editable combobox) whose stored value is the chosen string."""
        row = self.row(caption, hint)
        values = list(values)
        if editable:
            widget = theme.combo_box(row, values, command=command)

            def getter():
                return widget.get().strip() or fallback

            def setter(value):
                widget.set("" if value is None else str(value))
        else:
            widget = theme.option_menu(row, values, command=command)
            getter = widget.get

            def setter(value):
                value = "" if value is None else str(value)
                if value not in widget.cget("values"):
                    widget.configure(values=list(widget.cget("values")) + [value])
                widget.set(value)

        self.bind_field(path, getter, setter)
        return self._finish(widget, row)

    def slider(self, caption: str, path: str, low: float, high: float, steps: int, cast=float, fmt="{:g}",
               hint: str = ""):
        row = self.row(caption, hint)
        holder = ctk.CTkFrame(row, fg_color="transparent")
        holder.grid_columnconfigure(0, weight=1)
        value_label = theme.label(holder, "", 13, True, width=48, anchor="e")
        value_label.grid(row=0, column=1, padx=(10, 0))
        widget = theme.slider(holder, from_=low, to=high, number_of_steps=steps,
                              command=lambda v: value_label.configure(text=fmt.format(cast(round(v, 4)))))
        widget.grid(row=0, column=0, sticky="ew")

        def setter(value):
            try:
                value = min(high, max(low, float(value)))
            except (TypeError, ValueError):
                value = low
            widget.set(value)
            value_label.configure(text=fmt.format(cast(value)))

        self.bind_field(path, lambda: cast(round(widget.get(), 4)), setter)
        return self._finish(holder, row)

    def textarea(self, caption: str, path: str, height: int = 110, hint: str = ""):
        row = self.row(caption, hint)
        widget = theme.textbox(row, height=height, wrap="word")

        def setter(value):
            widget.delete("1.0", "end")
            widget.insert("1.0", value or "")

        self.bind_field(path, lambda: widget.get("1.0", "end").strip(), setter)
        return self._finish(widget, row)
