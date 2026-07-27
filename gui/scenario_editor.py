"""
Smart Jarvis - Scenario Editor Modal Window
--------------------------------------------
This module implements the `ScenarioEditor` popup modal frame. It enables users
to specify metadata (name, voice trigger phrase) and compile/arrange a list of
ordered action steps (type, click, wait, open app, media command) visually,
updating scenarios.json upon saving.
"""

import customtkinter as ctk
import uuid

class ScenarioEditor(ctk.CTkToplevel):
    """
    ScenarioEditor presents a modal top-level editor view to customize scenarios.
    Ensures input variables are synchronized back to configuration dictionaries.
    """
    
    def __init__(self, master, scenario_manager, scenario=None, on_save=None):
        """
        Constructs the modal dialog window.
        
        Parameters:
            master (CTk): Root window to lock parent interactions.
            scenario_manager (ScenarioManager): Config database controller.
            scenario (dict): Optional existing scenario to edit.
            on_save (function): Callback dispatched upon saving.
        """
        super().__init__(master)
        self.scenario_manager = scenario_manager
        self.on_save = on_save
        self.is_new = scenario is None
        
        # Instantiate model schema structure
        self.scenario = scenario if scenario else {
            "id": str(uuid.uuid4()),
            "name": "",
            "trigger": "",
            "enabled": True,
            "steps": []
        }
        
        # Copy step items to local working copy to support cancel/revert actions
        self.steps = list(self.scenario.get("steps", []))
        
        self.title("Edit Scenario" if not self.is_new else "New Scenario")
        self.geometry("650x750")
        self.configure(fg_color="#1E1E24")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)
        
        # --- Metadata Text Inputs ---
        info_frame = ctk.CTkFrame(self, fg_color="#2A2A35", corner_radius=12)
        info_frame.grid(row=0, column=0, padx=20, pady=20, sticky="ew")
        info_frame.grid_columnconfigure(1, weight=1)
        
        lbl_font = ctk.CTkFont(family="Inter", size=14, weight="bold")
        
        ctk.CTkLabel(info_frame, text="Name:", font=lbl_font).grid(row=0, column=0, padx=20, pady=15, sticky="w")
        self.entry_name = ctk.CTkEntry(info_frame, height=35)
        self.entry_name.insert(0, self.scenario.get("name", ""))
        self.entry_name.grid(row=0, column=1, padx=20, pady=15, sticky="ew")
        
        ctk.CTkLabel(info_frame, text="Voice Trigger:", font=lbl_font).grid(row=1, column=0, padx=20, pady=15, sticky="w")
        self.entry_trigger = ctk.CTkEntry(info_frame, height=35)
        self.entry_trigger.insert(0, self.scenario.get("trigger", ""))
        self.entry_trigger.grid(row=1, column=1, padx=20, pady=15, sticky="ew")
        
        # --- Steps Section Header ---
        header_frame = ctk.CTkFrame(self, fg_color="transparent")
        header_frame.grid(row=1, column=0, padx=20, sticky="ew")
        header_frame.grid_columnconfigure(0, weight=1)
        
        ctk.CTkLabel(header_frame, text="Action Steps", font=ctk.CTkFont(family="Inter", size=18, weight="bold")).grid(row=0, column=0, sticky="w")
        ctk.CTkButton(header_frame, text="+ Add Step", font=ctk.CTkFont(family="Inter", weight="bold"), width=100, height=35, corner_radius=6, command=self.add_step).grid(row=0, column=1, sticky="e")
        
        # --- Steps Layout Panel ---
        self.scroll_frame = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.scroll_frame.grid(row=2, column=0, padx=20, pady=10, sticky="nsew")
        self.scroll_frame.grid_columnconfigure(0, weight=1)
        
        self.step_widgets = []
        self.refresh_steps()
        
        # --- Bottom Save / Cancel Actions ---
        save_frame = ctk.CTkFrame(self, fg_color="transparent")
        save_frame.grid(row=3, column=0, padx=20, pady=20, sticky="e")
        
        ctk.CTkButton(save_frame, text="Cancel", width=100, fg_color="transparent", border_width=1, command=self.destroy).pack(side="left", padx=10)
        ctk.CTkButton(save_frame, text="Save", width=100, command=self.save).pack(side="left")

        # Make the dialog modal (captures focus and blocks parent window clicks)
        self.grab_set()

    def refresh_steps(self):
        """
        Rebuilds the steps editing list based on self.steps list state.
        Generates contextual inputs dynamically matching each step's type.
        """
        # Clear past elements
        for w in self.scroll_frame.winfo_children():
            w.destroy()
        self.step_widgets.clear()
        
        for i, step in enumerate(self.steps):
            frame = ctk.CTkFrame(self.scroll_frame, fg_color="#2A2A35", corner_radius=8)
            frame.grid(row=i, column=0, pady=5, sticky="ew")
            frame.grid_columnconfigure(2, weight=1)
            
            # Step Number Label
            lbl_step = ctk.CTkLabel(frame, text=f"{i+1}.", font=ctk.CTkFont(family="Inter", size=14, weight="bold"), text_color="gray")
            lbl_step.grid(row=0, column=0, padx=(15, 5), pady=15)
            
            # Step Action Dropdown Selector
            type_var = ctk.StringVar(value=step.get("type", "speak"))
            opt_type = ctk.CTkOptionMenu(
                frame, 
                values=["speak", "wait", "open_app", "navigate", "open_tab", "click", "type", "media_control"], 
                variable=type_var, 
                command=lambda v, idx=i: self.change_step_type(idx, v), 
                width=130,
                height=30
            )
            opt_type.grid(row=0, column=1, padx=5, pady=15)
            
            # Contextual inputs panel
            param_frame = ctk.CTkFrame(frame, fg_color="transparent")
            param_frame.grid(row=0, column=2, padx=10, pady=15, sticky="ew")
            param_frame.grid_columnconfigure(0, weight=1)
            
            widgets = {}
            step_type = type_var.get()
            
            # DYNAMIC INPUT DISPATCH
            if step_type == "speak":
                ctk.CTkLabel(param_frame, text="Speech Output (Jarvis will say this):", font=ctk.CTkFont(size=11, weight="bold"), text_color="#A1A1AA", anchor="w").pack(fill="x", pady=(0, 2))
                entry = ctk.CTkEntry(param_frame, placeholder_text="e.g. Welcome back, master.", height=32)
                entry.insert(0, step.get("text", ""))
                entry.pack(fill="x")
                widgets["text"] = entry
            elif step_type == "wait":
                ctk.CTkLabel(param_frame, text="Pause Duration (Seconds to wait):", font=ctk.CTkFont(size=11, weight="bold"), text_color="#A1A1AA", anchor="w").pack(fill="x", pady=(0, 2))
                entry = ctk.CTkEntry(param_frame, placeholder_text="e.g. 1.5", height=32)
                entry.insert(0, str(step.get("seconds", "1.0")))
                entry.pack(fill="x")
                widgets["seconds"] = entry
            elif step_type == "open_app":
                ctk.CTkLabel(param_frame, text="Open App (Natively on Windows):", font=ctk.CTkFont(size=11, weight="bold"), text_color="#A1A1AA", anchor="w").pack(fill="x", pady=(0, 2))
                entry = ctk.CTkEntry(param_frame, placeholder_text="e.g. notepad or chrome", height=32)
                entry.insert(0, step.get("target", ""))
                entry.pack(fill="x")
                widgets["target"] = entry
            elif step_type in ["navigate", "open_tab"]:
                ctk.CTkLabel(param_frame, text="Navigate/Open Tab (Enter URL):", font=ctk.CTkFont(size=11, weight="bold"), text_color="#A1A1AA", anchor="w").pack(fill="x", pady=(0, 2))
                entry = ctk.CTkEntry(param_frame, placeholder_text="e.g. https://google.com", height=32)
                entry.insert(0, step.get("url", ""))
                entry.pack(fill="x")
                widgets["url"] = entry
            elif step_type == "click":
                ctk.CTkLabel(param_frame, text="Browser Click Target (CSS Selector):", font=ctk.CTkFont(size=11, weight="bold"), text_color="#A1A1AA", anchor="w").pack(fill="x", pady=(0, 2))
                entry = ctk.CTkEntry(param_frame, placeholder_text="e.g. button.submit or #search-bar", height=32)
                entry.insert(0, step.get("selector", ""))
                entry.pack(fill="x")
                widgets["selector"] = entry
            elif step_type == "type":
                ctk.CTkLabel(param_frame, text="Browser Input Target (CSS Selector):", font=ctk.CTkFont(size=11, weight="bold"), text_color="#A1A1AA", anchor="w").pack(fill="x", pady=(0, 2))
                entry1 = ctk.CTkEntry(param_frame, placeholder_text="CSS Selector (e.g. input#q)", height=32)
                entry1.insert(0, step.get("selector", ""))
                entry1.pack(fill="x", pady=(0, 5))
                ctk.CTkLabel(param_frame, text="Text to Type:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#A1A1AA", anchor="w").pack(fill="x", pady=(0, 2))
                entry2 = ctk.CTkEntry(param_frame, placeholder_text="e.g. Hello world", height=32)
                entry2.insert(0, step.get("text", ""))
                entry2.pack(fill="x")
                widgets["selector"] = entry1
                widgets["text"] = entry2
            elif step_type == "media_control":
                ctk.CTkLabel(param_frame, text="Media Action:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#A1A1AA", anchor="w").pack(fill="x", pady=(0, 2))
                cmd_var = ctk.StringVar(value=step.get("command", "pause"))
                opt_cmd = ctk.CTkOptionMenu(param_frame, values=["play", "pause", "toggle", "next", "previous", "volume up", "volume down", "mute"], variable=cmd_var, height=32)
                opt_cmd.pack(fill="x")
                widgets["command"] = opt_cmd
                
            # Rearrangement controls (Up/Down arrows and Delete 'X')
            ctrl_frame = ctk.CTkFrame(frame, fg_color="transparent")
            ctrl_frame.grid(row=0, column=3, padx=10, pady=15)
            
            if i > 0:
                ctk.CTkButton(ctrl_frame, text="▲", width=30, height=30, command=lambda idx=i: self.move_step(idx, -1)).pack(side="left", padx=2)
            if i < len(self.steps) - 1:
                ctk.CTkButton(ctrl_frame, text="▼", width=30, height=30, command=lambda idx=i: self.move_step(idx, 1)).pack(side="left", padx=2)
                
            ctk.CTkButton(ctrl_frame, text="X", width=30, height=30, fg_color="#EF4444", hover_color="#B91C1C", command=lambda idx=i: self.delete_step(idx)).pack(side="left", padx=2)
            
            self.step_widgets.append((type_var, widgets))

    def change_step_type(self, index: int, new_type: str):
        """
        Alters the type of a step at the index and re-renders parameters inputs.
        """
        self.sync_steps()
        self.steps[index] = {"type": new_type}
        self.refresh_steps()

    def add_step(self):
        """
        Appends a blank step block to the list.
        """
        self.sync_steps()
        self.steps.append({"type": "speak", "text": ""})
        self.refresh_steps()
        
    def delete_step(self, index: int):
        """
        Removes a step from the scenario list.
        """
        self.sync_steps()
        self.steps.pop(index)
        self.refresh_steps()
        
    def move_step(self, index: int, direction: int):
        """
        Swaps step ordering up or down.
        """
        self.sync_steps()
        new_idx = index + direction
        self.steps[index], self.steps[new_idx] = self.steps[new_idx], self.steps[index]
        self.refresh_steps()

    def sync_steps(self):
        """
        Reads values entered in CustomTkinter UI widgets back into self.steps.
        Called before any rearrangement, insertions, or deletions to prevent data loss.
        """
        for i, (type_var, widgets) in enumerate(self.step_widgets):
            step = {"type": type_var.get()}
            for key, widget in widgets.items():
                if isinstance(widget, ctk.CTkEntry):
                    step[key] = widget.get()
                elif isinstance(widget, ctk.CTkOptionMenu):
                    step[key] = widget.get()
            self.steps[i] = step

    def save(self):
        """
        Synchronizes step widgets data, commits changes to self.scenario database copy,
        triggers settings.json disk save, invokes callback, and closes.
        """
        self.sync_steps()
        name = self.entry_name.get()
        trigger = self.entry_trigger.get()
        
        self.scenario["name"] = name
        self.scenario["trigger"] = trigger.lower()
        self.scenario["steps"] = self.steps
        
        if self.is_new:
            self.scenario_manager.scenarios.append(self.scenario)
            
        self.scenario_manager.save()
        if self.on_save:
            self.on_save()
        self.destroy()
