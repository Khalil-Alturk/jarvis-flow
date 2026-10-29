"""Dictation settings: hotkey, formatting, prompts and the correction dictionary."""

import logging

import customtkinter as ctk

from gui import theme, ui_thread
from gui.settings_tabs.base import FieldError, SettingsTab

logger = logging.getLogger(__name__)

STYLES = ["prose", "code", "custom"]
PROMPT_PATHS = {style: f"dictation.{style}_prompt" for style in STYLES}
MAX_ROWS = 200


def _default_prompts() -> dict[str, str]:
    from core import config_loader

    return {"prose": config_loader.DEFAULT_PROSE_PROMPT, "code": config_loader.DEFAULT_CODE_PROMPT,
            "custom": config_loader.DEFAULT_CUSTOM_PROMPT}


def _hotkey_problem(spec: str) -> str | None:
    """Explains why `spec` is not a usable hotkey, or returns None."""
    if not spec:
        return "Enter a dictation hotkey, e.g. ctrl+alt."
    try:
        from core.dictation import parse_hotkey

        parse_hotkey(spec)
    except ImportError:
        return None  # backend module unavailable; cannot validate
    except ValueError as e:
        return f"{e}. Use modifiers (ctrl, alt, shift, win, right_alt), f1-f24, space or a single letter."
    return None


class DictationTab(SettingsTab):
    def __init__(self, master, jarvis):
        super().__init__(master, jarvis)
        self._prompts = {style: "" for style in STYLES}
        self._shown_style = "prose"
        self._editing_key = None

        self.section("Push-to-talk dictation", "Hold the hotkey, speak, release: the text is typed into the focused app.")
        self.check("Enable dictation", "dictation.enabled")
        self.text("Hotkey", "dictation.hotkey", placeholder="ctrl+alt",
                  hint="Examples: ctrl+alt, ctrl+win, right_alt, f9. On many non-US keyboards Ctrl+Alt is the same "
                       "as AltGr, which can make it trigger while typing; choose another hotkey there.")
        self.choice("Transcribe mode", "dictation.transcribe_mode", ["smart", "verbatim"],
                    hint="Used when live transcription is unavailable and the recording is transcribed in one go.")
        self.check("Restore clipboard after pasting", "dictation.restore_clipboard")
        self.check("Learn corrections I make after dictating", "dictation.learn_corrections")

        self.section("Formatting")
        self.choice("Formatting", "dictation.formatting", ["instant", "smart"],
                    hint="Instant cleans text locally; smart sends it to Gemini for a full rewrite (slower).")
        self.style = self.choice("Style", "dictation.style", STYLES, command=self._on_style_change)
        for style, path in PROMPT_PATHS.items():
            self.bind_field(path, lambda s=style: self._prompt_value(s), lambda v, s=style: self._set_prompt(s, v))
        prompt_row = self.row("Prompt for this style")
        self.prompt = theme.textbox(prompt_row, height=170, wrap="word")
        self.prompt.grid(row=0, column=1, sticky="ew")
        reset_row = self.row()
        theme.button(reset_row, "Reset prompt to default", self._reset_prompt, "secondary", width=190, height=30).grid(
            row=0, column=1, sticky="w")

        self.section("Dictionary", "Words Jarvis replaces after transcription. Changes here apply immediately.")
        self.dictionary_frame = ctk.CTkFrame(self._card, fg_color="transparent")
        self.dictionary_frame.grid(row=self._rows, column=0, padx=20, pady=4, sticky="ew")
        self.dictionary_frame.grid_columnconfigure(0, weight=1)
        self._rows += 1
        self._build_dictionary_form()

        self.section("Disabled entries",
                     "Suspicious entries parked by the migration or removed from use. Re-enable them to apply again.")
        self.disabled_frame = ctk.CTkFrame(self._card, fg_color="transparent")
        self.disabled_frame.grid(row=self._rows, column=0, padx=20, pady=(4, 14), sticky="ew")
        self.disabled_frame.grid_columnconfigure(0, weight=1)
        self._rows += 1

        self.config.subscribe(ui_thread.coalesced(self.refresh_dictionary))
        self.refresh_dictionary()

    # ------------------------------------------------------------- prompts
    def _flush_prompt(self):
        self._prompts[self._shown_style] = self.prompt.get("1.0", "end").strip()

    def _prompt_value(self, style: str) -> str:
        self._flush_prompt()
        return self._prompts[style]

    def _set_prompt(self, style: str, value):
        self._prompts[style] = value or ""
        if style == self._shown_style:
            self._render_prompt()

    def _render_prompt(self):
        self.prompt.delete("1.0", "end")
        self.prompt.insert("1.0", self._prompts[self._shown_style])

    def _on_style_change(self, style: str):
        self._flush_prompt()
        self._shown_style = style
        self._render_prompt()

    def load(self):
        super().load()
        self._shown_style = self.style.get()
        self._render_prompt()

    def _reset_prompt(self):
        self._prompts[self._shown_style] = _default_prompts()[self._shown_style]
        self._render_prompt()

    def collect(self, only=None) -> dict:
        values = super().collect(only)
        if "dictation.hotkey" in values:
            problem = _hotkey_problem(values["dictation.hotkey"])
            if problem:
                raise FieldError(problem)
        return values

    # ---------------------------------------------------------- dictionary
    def _build_dictionary_form(self):
        form = self.row()
        form.grid_columnconfigure((0, 2), weight=1)
        self.word_entry = theme.entry(form, placeholder_text="Word heard")
        self.word_entry.grid(row=0, column=0, sticky="ew")
        theme.label(form, "→", 14, color=theme.TEXT_MUTED, width=30, anchor="center").grid(row=0, column=1)
        self.replacement_entry = theme.entry(form, placeholder_text="Replace with")
        self.replacement_entry.grid(row=0, column=2, sticky="ew")
        self.add_btn = theme.button(form, "Add", self._save_entry, "primary", width=80, height=34)
        self.add_btn.grid(row=0, column=3, padx=(8, 0))
        self.cancel_btn = theme.button(form, "Cancel", self._cancel_edit, "ghost", width=80, height=34)
        self.form_error = theme.label(self._card, "", 12, color=theme.RED)
        self.form_error.grid(row=self._rows, column=0, padx=20, sticky="w")
        self._rows += 1

    def _save_entry(self):
        word = self.word_entry.get().strip()
        replacement = self.replacement_entry.get().strip()
        if not word or not replacement:
            self.form_error.configure(text="Enter both the word and its replacement.")
            return
        dictionary = self.config.custom_dictionary
        if self._editing_key is not None:
            dictionary.pop(self._editing_key, None)
        dictionary[word] = replacement
        self.config.custom_dictionary = dictionary
        self.config.save()
        self._cancel_edit()

    def _start_edit(self, word: str, replacement: str):
        self._editing_key = word
        self.word_entry.delete(0, "end")
        self.word_entry.insert(0, word)
        self.replacement_entry.delete(0, "end")
        self.replacement_entry.insert(0, replacement)
        self.add_btn.configure(text="Update")
        self.cancel_btn.grid(row=0, column=4, padx=(8, 0))
        self.form_error.configure(text="")

    def _cancel_edit(self):
        self._editing_key = None
        self.word_entry.delete(0, "end")
        self.replacement_entry.delete(0, "end")
        self.add_btn.configure(text="Add")
        self.cancel_btn.grid_forget()
        self.form_error.configure(text="")
        self.refresh_dictionary()

    def _delete_entry(self, word: str):
        dictionary = self.config.custom_dictionary
        if dictionary.pop(word, None) is not None:
            self.config.custom_dictionary = dictionary
            self.config.save()

    def _reenable(self, word: str):
        disabled = self.config.get("dictation.dictionary_disabled", {}) or {}
        if word not in disabled:
            return
        replacement = disabled.pop(word)
        dictionary = self.config.custom_dictionary
        dictionary[word] = replacement
        self.config.custom_dictionary = dictionary
        self.config.set("dictation.dictionary_disabled", disabled)
        self.config.save()

    def _delete_disabled(self, word: str):
        disabled = self.config.get("dictation.dictionary_disabled", {}) or {}
        if disabled.pop(word, None) is not None:
            self.config.set("dictation.dictionary_disabled", disabled)
            self.config.save()

    def on_show(self):
        self.refresh_dictionary()

    def refresh_dictionary(self):
        dictionary = self.config.custom_dictionary
        disabled = self.config.get("dictation.dictionary_disabled", {}) or {}
        self._fill(self.dictionary_frame, dictionary, "No entries yet.",
                   [("Edit", "secondary", self._start_edit), ("Delete", "danger", lambda w, _r: self._delete_entry(w))])
        self._fill(self.disabled_frame, disabled, "No disabled entries.",
                   [("Re-enable", "secondary", lambda w, _r: self._reenable(w)),
                    ("Delete", "danger", lambda w, _r: self._delete_disabled(w))])

    @staticmethod
    def _fill(frame, entries: dict, empty_text: str, actions: list):
        for widget in frame.winfo_children():
            widget.destroy()
        if not entries:
            theme.label(frame, empty_text, 12, color=theme.TEXT_MUTED).grid(row=0, column=0, sticky="w")
            return
        for i, (word, replacement) in enumerate(sorted(entries.items(), key=lambda kv: str(kv[0]).lower())):
            if i >= MAX_ROWS:
                theme.label(frame, f"... and {len(entries) - MAX_ROWS} more", 12, color=theme.TEXT_MUTED).grid(
                    row=i, column=0, sticky="w")
                break
            line = ctk.CTkFrame(frame, fg_color=theme.PANEL, corner_radius=8)
            line.grid(row=i, column=0, pady=3, sticky="ew")
            line.grid_columnconfigure(0, weight=1)
            theme.label(line, f"{word}  →  {replacement}", 13, wraplength=400, justify="left").grid(
                row=0, column=0, padx=12, pady=8, sticky="w")
            for col, (text, kind, handler) in enumerate(actions, start=1):
                theme.button(line, text, lambda h=handler, w=word, r=replacement: h(w, r), kind, width=84,
                             height=28).grid(row=0, column=col, padx=(0, 8))
