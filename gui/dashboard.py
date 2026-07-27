"""
Smart Jarvis - Dashboard View Page
----------------------------------
This module renders the main Jarvis Dashboard page showing system operational status
(e.g., listening, processing), the last voice command heard, the last action executed,
and controls to pause or resume wake word detection.
It subscribes to thread-safe `AppState` updates and schedules GUI redraw calls.
"""

import customtkinter as ctk

class DashboardPage(ctk.CTkFrame):
    """
    DashboardPage renders cards displaying system state.
    Registers callbacks to AppState to update status fields in real time.
    """
    
    def __init__(self, master, app_state):
        """
        Initializes the Dashboard page and constructs layout cards.
        
        Parameters:
            master (CTkFrame): Parent layout container.
            app_state (AppState): Global state manager.
        """
        super().__init__(master, fg_color="transparent")
        self.app_state = app_state
        
        # Subscribe to global state changes to automate UI redrawing
        self.app_state.subscribe(self.update_ui)
        
        self.grid_columnconfigure(0, weight=1)
        
        # Header title
        title = ctk.CTkLabel(self, text="Dashboard", font=ctk.CTkFont(family="Inter", size=28, weight="bold"))
        title.grid(row=0, column=0, padx=30, pady=(30, 20), sticky="w")
        
        # --- Operational Status Card ---
        self.status_frame = ctk.CTkFrame(self, fg_color="#2A2A35", corner_radius=12)
        self.status_frame.grid(row=1, column=0, padx=30, pady=10, sticky="ew")
        self.status_frame.grid_columnconfigure(1, weight=1)
        
        ctk.CTkLabel(self.status_frame, text="Current Status", font=ctk.CTkFont(family="Inter", size=14), text_color="gray").grid(row=0, column=0, padx=20, pady=20, sticky="w")
        self.lbl_status = ctk.CTkLabel(self.status_frame, text="Idle", font=ctk.CTkFont(family="Inter", size=18, weight="bold"))
        self.lbl_status.grid(row=0, column=1, padx=20, pady=20, sticky="e")
        
        # --- Automation Activity Card ---
        self.cmd_frame = ctk.CTkFrame(self, fg_color="#2A2A35", corner_radius=12)
        self.cmd_frame.grid(row=2, column=0, padx=30, pady=10, sticky="ew")
        self.cmd_frame.grid_columnconfigure(1, weight=1)
        
        ctk.CTkLabel(self.cmd_frame, text="Last Heard", font=ctk.CTkFont(family="Inter", size=14), text_color="gray").grid(row=0, column=0, padx=20, pady=(20, 10), sticky="w")
        self.lbl_last_cmd = ctk.CTkLabel(self.cmd_frame, text="None", font=ctk.CTkFont(family="Inter", size=16, weight="bold"))
        self.lbl_last_cmd.grid(row=0, column=1, padx=20, pady=(20, 10), sticky="e")
        
        ctk.CTkLabel(self.cmd_frame, text="Last Action", font=ctk.CTkFont(family="Inter", size=14), text_color="gray").grid(row=1, column=0, padx=20, pady=(10, 20), sticky="w")
        self.lbl_last_action = ctk.CTkLabel(self.cmd_frame, text="None", font=ctk.CTkFont(family="Inter", size=16, weight="bold"))
        self.lbl_last_action.grid(row=1, column=1, padx=20, pady=(10, 20), sticky="e")
        
        # --- Pause / Resume Control Button ---
        self.btn_toggle_pause = ctk.CTkButton(self, text="Pause Jarvis", font=ctk.CTkFont(family="Inter", size=16, weight="bold"), height=50, corner_radius=8, command=self.toggle_pause)
        self.btn_toggle_pause.grid(row=3, column=0, padx=30, pady=30, sticky="ew")
        
        # Perform initial UI state render
        self.update_ui()
        
    def toggle_pause(self):
        """
        Pauses or resumes Jarvis wake-word processing.
        """
        self.app_state.is_paused = not self.app_state.is_paused
        
    def update_ui(self):
        """
        Public trigger to schedule a thread-safe UI update on the Tkinter main loop thread.
        """
        self.after(0, self._safe_update_ui)
        
    def _safe_update_ui(self):
        """
        Performs the actual Tkinter widget modification.
        Colors text dynamically based on the active state (listening, processing, paused).
        """
        self.lbl_status.configure(text=self.app_state.status)
        self.lbl_last_cmd.configure(text=self.app_state.last_command or "None")
        self.lbl_last_action.configure(text=self.app_state.last_action or "None")
        
        # Style controls based on pause state
        if self.app_state.is_paused:
            self.btn_toggle_pause.configure(text="Resume Jarvis", fg_color="#F43F5E", hover_color="#E11D48")
            self.lbl_status.configure(text_color="#F43F5E")
        else:
            self.btn_toggle_pause.configure(text="Pause Jarvis", fg_color=["#7C3AED", "#6D28D9"], hover_color=["#6D28D9", "#5B21B6"])
            
            # Recolor status text dynamically based on what background services report
            if "Listening" in self.app_state.status:
                self.lbl_status.configure(text_color="#10B981") # emerald-500
            elif "Processing" in self.app_state.status or "Smart" in self.app_state.status:
                self.lbl_status.configure(text_color="#F59E0B") # amber-500
            elif "Learned" in self.app_state.status:
                self.lbl_status.configure(text_color="#06B6D4") # cyan-500
            else:
                self.lbl_status.configure(text_color=["#E4E4E7", "#D4D4D8"])
