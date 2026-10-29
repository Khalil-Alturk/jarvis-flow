"""Modal editor for one scenario: name, trigger phrase and an ordered list of steps."""

import uuid

import customtkinter as ctk

from gui import theme

MEDIA_COMMANDS = ["play_pause", "next", "previous", "stop", "volume_up", "volume_down", "mute"]
LEGACY_MEDIA = {"pause": "play_pause", "play": "play_pause", "toggle": "play_pause",
                "volume up": "volume_up", "volume down": "volume_down"}

# step type -> list of (key, caption, kind, placeholder); kind is "entry", "number", "check" or "media".
STEP_FIELDS = {
    "speak": [("text", "Jarvis says", "entry", "e.g. Good morning")],
    "wait": [("seconds", "Seconds to wait", "number", "e.g. 1.5")],
    "open_app": [("target", "Application name", "entry", "e.g. notepad or chrome")],
    "navigate": [("url", "URL (current tab)", "entry", "e.g. https://google.com")],
    "open_tab": [("url", "URL (new tab)", "entry", "e.g. https://youtube.com")],
    "type": [("selector", "CSS selector", "entry", "e.g. input#q"),
             ("text", "Text to type", "entry", "e.g. hello world"),
             ("submit", "Press Enter after typing", "check", "")],
    "click": [("selector", "CSS selector", "entry", "e.g. button.submit")],
    "media_control": [("command", "Media action", "media", "")],
    "keys": [("keys", "Key combination", "entry", "e.g. ctrl+s")],
}
DEFAULT_STEP = {"type": "speak", "text": ""}


class ScenarioEditor(ctk.CTkToplevel):
    def __init__(self, master, manager, scenario: dict | None = None, on_save=None):
        super().__init__(master)
        self.manager = manager
        self.on_save = on_save
        self.is_new = scenario is None
        self.scenario = scenario or {"id": str(uuid.uuid4()), "name": "", "trigger": "", "enabled": True, "steps": []}
        self.steps = [dict(s) for s in self.scenario.get("steps", [])]
        self._rows: list[tuple[ctk.StringVar, dict]] = []

        self.title("New Scenario" if self.is_new else "Edit Scenario")
        self.geometry("700x760")
        self.minsize(640, 600)
        self.configure(fg_color=theme.PANEL)
        self.transient(master)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        self._build_meta()
        self._build_steps_header()
        self.scroll = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.scroll.grid(row=2, column=0, padx=24, pady=8, sticky="nsew")
        self.scroll.grid_columnconfigure(0, weight=1)
        self._build_footer()
        self.refresh_steps()
        self.after(150, self._modalize)

    def _modalize(self):
        try:
            self.grab_set()
            self.focus_force()
        except Exception:
            pass  # window not viewable yet; the dialog still works non-modally

    # -------------------------------------------------------------- layout
    def _build_meta(self):
        box = theme.card(self)
        box.grid(row=0, column=0, padx=24, pady=(24, 12), sticky="ew")
        box.grid_columnconfigure(1, weight=1)
        theme.label(box, "Name", 13, True, theme.TEXT_DIM).grid(row=0, column=0, padx=20, pady=(16, 8), sticky="w")
        self.name_entry = theme.entry(box, placeholder_text="e.g. Morning routine")
        self.name_entry.insert(0, self.scenario.get("name", ""))
        self.name_entry.grid(row=0, column=1, padx=20, pady=(16, 8), sticky="ew")
        theme.label(box, "Trigger phrase", 13, True, theme.TEXT_DIM).grid(row=1, column=0, padx=20, pady=(0, 16),
                                                                          sticky="w")
        self.trigger_entry = theme.entry(box, placeholder_text="e.g. start my morning")
        self.trigger_entry.insert(0, self.scenario.get("trigger", ""))
        self.trigger_entry.grid(row=1, column=1, padx=20, pady=(0, 16), sticky="ew")

    def _build_steps_header(self):
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=1, column=0, padx=24, pady=(8, 0), sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        theme.label(header, "Steps", 18, True).grid(row=0, column=0, sticky="w")
        theme.button(header, "+ Add Step", self.add_step, "primary", width=110).grid(row=0, column=1)

    def _build_footer(self):
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(row=3, column=0, padx=24, pady=16, sticky="ew")
        footer.grid_columnconfigure(0, weight=1)
        self.error = theme.label(footer, "", 12, color=theme.RED)
        self.error.grid(row=0, column=0, sticky="w")
        theme.button(footer, "Cancel", self.destroy, "ghost", width=100, height=38).grid(row=0, column=1, padx=8)
        theme.button(footer, "Save Scenario", self.save, "primary", width=130, height=38).grid(row=0, column=2)

    # --------------------------------------------------------------- steps
    def refresh_steps(self):
        for widget in self.scroll.winfo_children():
            widget.destroy()
        self._rows.clear()
        for i, step in enumerate(self.steps):
            self._build_step(i, step)

    def _build_step(self, index: int, step: dict):
        frame = theme.card(self.scroll, corner_radius=10)
        frame.grid(row=index, column=0, pady=6, sticky="ew")
        frame.grid_columnconfigure(2, weight=1)

        theme.label(frame, f"{index + 1}.", 14, True, theme.TEXT_MUTED).grid(row=0, column=0, padx=(16, 6), pady=14,
                                                                             sticky="n")
        step_type = step.get("type", "speak")
        if step_type not in STEP_FIELDS:
            step_type = "speak"
        type_var = ctk.StringVar(value=step_type)
        theme.option_menu(frame, list(STEP_FIELDS), variable=type_var, width=130,
                          command=lambda value, i=index: self._change_type(i, value)).grid(row=0, column=1, padx=6,
                                                                                         pady=14, sticky="n")

        params = ctk.CTkFrame(frame, fg_color="transparent")
        params.grid(row=0, column=2, padx=10, pady=12, sticky="ew")
        params.grid_columnconfigure(0, weight=1)
        widgets = {}
        for key, caption, kind, placeholder in STEP_FIELDS[step_type]:
            widgets[key] = (kind, self._build_field(params, step, key, caption, kind, placeholder))

        controls = ctk.CTkFrame(frame, fg_color="transparent")
        controls.grid(row=0, column=3, padx=12, pady=14, sticky="n")
        if index > 0:
            theme.button(controls, "▲", lambda i=index: self._move(i, -1), "secondary", width=30, height=28).pack(
                side="left", padx=2)
        if index < len(self.steps) - 1:
            theme.button(controls, "▼", lambda i=index: self._move(i, 1), "secondary", width=30, height=28).pack(
                side="left", padx=2)
        theme.button(controls, "✕", lambda i=index: self._delete(i), "danger", width=30, height=28).pack(
            side="left", padx=2)
        self._rows.append((type_var, widgets))

    @staticmethod
    def _build_field(parent, step: dict, key: str, caption: str, kind: str, placeholder: str):
        if kind == "check":
            var = ctk.BooleanVar(value=bool(step.get(key, False)))
            theme.checkbox(parent, caption, variable=var).pack(anchor="w", pady=(4, 0))
            return var
        theme.label(parent, caption, 11, True, theme.TEXT_DIM).pack(fill="x", pady=(0, 2))
        if kind == "media":
            current = LEGACY_MEDIA.get(step.get(key, ""), step.get(key, "play_pause"))
            var = ctk.StringVar(value=current if current in MEDIA_COMMANDS else "play_pause")
            theme.option_menu(parent, MEDIA_COMMANDS, variable=var).pack(fill="x")
            return var
        field = theme.entry(parent, placeholder_text=placeholder)
        value = step.get(key, "1.0" if kind == "number" else "")
        field.insert(0, str(value))
        field.pack(fill="x", pady=(0, 4))
        return field

    def _collect(self) -> str | None:
        """Copies widget values into `self.steps`. Returns an error message or None."""
        error = None
        for i, (type_var, widgets) in enumerate(self._rows):
            step = {"type": type_var.get()}
            for key, (kind, widget) in widgets.items():
                if kind == "check":
                    step[key] = bool(widget.get())
                elif kind == "media":
                    step[key] = widget.get()
                elif kind == "number":
                    try:
                        step[key] = float(widget.get().strip())
                    except ValueError:
                        step[key] = 1.0
                        error = error or f"Step {i + 1}: seconds must be a number."
                else:
                    step[key] = widget.get().strip()
            self.steps[i] = step
        return error

    def _change_type(self, index: int, new_type: str):
        self._collect()
        self.steps[index] = {"type": new_type}
        self.refresh_steps()

    def add_step(self):
        self._collect()
        self.steps.append(dict(DEFAULT_STEP))
        self.refresh_steps()

    def _delete(self, index: int):
        self._collect()
        self.steps.pop(index)
        self.refresh_steps()

    def _move(self, index: int, direction: int):
        self._collect()
        other = index + direction
        self.steps[index], self.steps[other] = self.steps[other], self.steps[index]
        self.refresh_steps()

    # ---------------------------------------------------------------- save
    def save(self):
        error = self._collect()
        name = self.name_entry.get().strip()
        trigger = self.trigger_entry.get().strip().lower()
        if not name:
            error = "Give the scenario a name."
        elif not trigger:
            error = "Enter the phrase that triggers this scenario."
        if error:
            self.error.configure(text=error)
            return
        self.scenario.update(name=name, trigger=trigger, steps=self.steps)
        if self.is_new:
            self.manager.scenarios.append(self.scenario)
        self.manager.save()
        if self.on_save:
            self.on_save()
        self.destroy()
