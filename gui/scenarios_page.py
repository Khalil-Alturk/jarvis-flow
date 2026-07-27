"""
Smart Jarvis - Custom Scenarios List Page
-----------------------------------------
This module renders the custom scenarios registry view (`ScenariosPage`).
It lists all custom automation macros, displays trigger phrases and titles,
and supports opening the Scenario Editor to add, modify, or delete scenarios.
"""

import customtkinter as ctk
import uuid

class ScenariosPage(ctk.CTkFrame):
    """
    ScenariosPage provides a list of custom scenarios loaded from configurations.
    Enables users to manage macros visually.
    """
    
    def __init__(self, master, scenario_manager):
        """
        Initializes the Scenarios page layout.
        
        Parameters:
            master (CTkFrame): Parent frame layout.
            scenario_manager (ScenarioManager): Custom macros database controller.
        """
        super().__init__(master, fg_color="transparent")
        self.scenario_manager = scenario_manager
        
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        
        # --- Header Section ---
        header_frame = ctk.CTkFrame(self, fg_color="transparent")
        header_frame.grid(row=0, column=0, padx=30, pady=(30, 10), sticky="ew")
        header_frame.grid_columnconfigure(0, weight=1)
        
        title = ctk.CTkLabel(header_frame, text="Custom Scenarios", font=ctk.CTkFont(family="Inter", size=28, weight="bold"))
        title.grid(row=0, column=0, sticky="w")
        
        btn_add = ctk.CTkButton(header_frame, text="+ Add Scenario", font=ctk.CTkFont(family="Inter", size=14, weight="bold"), width=140, height=40, corner_radius=8, command=self.add_scenario)
        btn_add.grid(row=0, column=1, sticky="e")
        
        # --- Scrollable List Section ---
        self.scrollable_frame = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.scrollable_frame.grid(row=1, column=0, padx=20, pady=10, sticky="nsew")
        self.scrollable_frame.grid_columnconfigure(0, weight=1)
        
        self.refresh_list()
        
    def refresh_list(self):
        """
        Clears the listed elements and re-draws updated scenario lists from settings.
        """
        for widget in self.scrollable_frame.winfo_children():
            widget.destroy()
            
        scenarios = self.scenario_manager.scenarios
        if not scenarios:
            lbl = ctk.CTkLabel(self.scrollable_frame, text="No scenarios defined.", text_color="gray")
            lbl.grid(row=0, column=0, pady=20)
            return
            
        # Draw each scenario card block
        for i, scenario in enumerate(scenarios):
            frame = ctk.CTkFrame(self.scrollable_frame, fg_color="#2A2A35", corner_radius=12)
            frame.grid(row=i, column=0, pady=8, padx=10, sticky="ew")
            frame.grid_columnconfigure(1, weight=1)
            
            # Scenario details sub-panel
            details_frame = ctk.CTkFrame(frame, fg_color="transparent")
            details_frame.grid(row=0, column=1, padx=20, pady=15, sticky="ew")
            
            name = scenario.get("name", "Unnamed Scenario")
            trigger = scenario.get("trigger", "No trigger phrase defined")
            
            lbl_name = ctk.CTkLabel(details_frame, text=name, font=ctk.CTkFont(family="Inter", size=18, weight="bold"), anchor="w")
            lbl_name.pack(fill="x", anchor="w")
            
            lbl_trigger = ctk.CTkLabel(details_frame, text=f"Trigger: '{trigger}'", font=ctk.CTkFont(family="Inter", size=14), text_color="gray", anchor="w")
            lbl_trigger.pack(fill="x", anchor="w", pady=(5, 0))
            
            # Action button controls (Edit, Delete)
            btn_frame = ctk.CTkFrame(frame, fg_color="transparent")
            btn_frame.grid(row=0, column=2, padx=20, pady=15)
            
            btn_font = ctk.CTkFont(family="Inter", size=14, weight="bold")
            btn_edit = ctk.CTkButton(btn_frame, text="Edit", width=70, height=35, corner_radius=6, font=btn_font, command=lambda s=scenario: self.edit_scenario(s))
            btn_edit.pack(side="left", padx=5)
            
            btn_delete = ctk.CTkButton(btn_frame, text="Delete", width=70, height=35, corner_radius=6, font=btn_font, fg_color="#EF4444", hover_color="#B91C1C", 
                                       command=lambda s=scenario: self.delete_scenario(s))
            btn_delete.pack(side="left", padx=5)
            
    def delete_scenario(self, scenario):
        """
        Deletes a scenario and updates scenarios.json config on disk.
        
        Parameters:
            scenario (dict): The target scenario dictionary to delete.
        """
        self.scenario_manager.scenarios.remove(scenario)
        self.scenario_manager.save()
        self.refresh_list()
        
    def add_scenario(self):
        """
        Opens the ScenarioEditor popup window to construct a new scenario.
        """
        from gui.scenario_editor import ScenarioEditor
        # winfo_toplevel gets the root window so modal can block interaction correctly
        ScenarioEditor(self.winfo_toplevel(), self.scenario_manager, on_save=self.refresh_list)
            
    def edit_scenario(self, scenario):
        """
        Opens the ScenarioEditor popup containing fields filled with the selected scenario.
        
        Parameters:
            scenario (dict): The scenario config loaded into the editor.
        """
        from gui.scenario_editor import ScenarioEditor
        ScenarioEditor(self.winfo_toplevel(), self.scenario_manager, scenario=scenario, on_save=self.refresh_list)
