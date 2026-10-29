"""Scenarios page: list, enable/disable, edit and delete voice-triggered macros."""

import customtkinter as ctk

from gui import theme
from gui.scenario_editor import ScenarioEditor


class ScenariosPage(ctk.CTkFrame):
    def __init__(self, master, jarvis):
        super().__init__(master, fg_color="transparent")
        self.manager = jarvis.scenarios
        self._confirm_delete = None
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, padx=32, pady=(28, 14), sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        theme.page_header(header, "Scenarios", "Run several actions with one spoken phrase").grid(row=0, column=0,
                                                                                                 sticky="w")
        theme.button(header, "+ New Scenario", self.add_scenario, "primary", width=150, height=40).grid(row=0, column=1)

        self.list = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.list.grid(row=1, column=0, padx=24, pady=(0, 20), sticky="nsew")
        self.list.grid_columnconfigure(0, weight=1)
        self.refresh_list()

    def on_show(self):
        self.manager.load()
        self.refresh_list()

    def refresh_list(self):
        for widget in self.list.winfo_children():
            widget.destroy()
        scenarios = self.manager.scenarios
        if not scenarios:
            box = theme.card(self.list)
            box.grid(row=0, column=0, padx=6, pady=20, sticky="ew")
            theme.label(box, "No scenarios yet. Click '+ New Scenario' to create one.", 13,
                        color=theme.TEXT_MUTED).pack(pady=36)
            return
        for i, scenario in enumerate(scenarios):
            self._build_card(i, scenario)

    def _build_card(self, row: int, scenario: dict):
        card = theme.card(self.list)
        card.grid(row=row, column=0, padx=6, pady=6, sticky="ew")
        card.grid_columnconfigure(0, weight=1)

        info = ctk.CTkFrame(card, fg_color="transparent")
        info.grid(row=0, column=0, padx=20, pady=16, sticky="ew")
        theme.label(info, scenario.get("name") or "Unnamed scenario", 17, True).pack(fill="x")
        badges = ctk.CTkFrame(info, fg_color="transparent")
        badges.pack(fill="x", pady=(6, 0))
        steps = scenario.get("steps", [])
        for text, color in ((f"Trigger: \"{scenario.get('trigger', '')}\"", theme.TEXT_DIM),
                            (f"{len(steps)} step{'s' if len(steps) != 1 else ''}", theme.CYAN)):
            ctk.CTkLabel(badges, text=text, font=theme.font(12), fg_color=theme.PANEL, text_color=color,
                         corner_radius=6, padx=8, pady=2).pack(side="left", padx=(0, 8))

        controls = ctk.CTkFrame(card, fg_color="transparent")
        controls.grid(row=0, column=1, padx=16, pady=16)
        enabled = ctk.BooleanVar(value=bool(scenario.get("enabled", True)))
        theme.switch(controls, "Enabled", variable=enabled, width=90,
                     command=lambda s=scenario, v=enabled: self._set_enabled(s, v.get())).pack(side="left", padx=8)
        theme.button(controls, "Edit", lambda s=scenario: self.edit_scenario(s), "secondary", width=72).pack(
            side="left", padx=4)
        delete = theme.button(controls, "Delete", None, "danger", width=84)
        delete.configure(command=lambda s=scenario, b=delete: self._delete(s, b))
        delete.pack(side="left", padx=4)

    # ------------------------------------------------------------- actions
    def _set_enabled(self, scenario: dict, value: bool):
        scenario["enabled"] = bool(value)
        self.manager.save()

    def _delete(self, scenario: dict, button):
        """Two-step delete: the first click arms the button, the second removes the scenario."""
        if self._confirm_delete is not scenario:
            self._confirm_delete = scenario
            button.configure(text="Confirm?")
            button.after(3000, lambda: self._disarm(scenario, button))
            return
        self._confirm_delete = None
        if scenario in self.manager.scenarios:
            self.manager.scenarios.remove(scenario)
            self.manager.save()
        self.refresh_list()

    def _disarm(self, scenario: dict, button):
        if self._confirm_delete is scenario:
            self._confirm_delete = None
        try:
            button.configure(text="Delete")
        except Exception:
            pass  # card was rebuilt

    def add_scenario(self):
        ScenarioEditor(self.winfo_toplevel(), self.manager, on_save=self.refresh_list)

    def edit_scenario(self, scenario: dict):
        ScenarioEditor(self.winfo_toplevel(), self.manager, scenario=scenario, on_save=self.refresh_list)
