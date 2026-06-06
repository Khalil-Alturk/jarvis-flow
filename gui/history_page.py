"""
Smart Jarvis - Command History View Page
-----------------------------------------
This module renders a scrollable audit log panel (`HistoryPage`) listing commands
interpreted, structural actions taken, and execution status outcomes (color-coded green
for success, red for errors) in reverse-chronological order.
"""

import customtkinter as ctk
import time
from datetime import datetime

class HistoryPage(ctk.CTkFrame):
    """
    HistoryPage displays past assistant events inside a scrollable frame.
    Redraws elements automatically when AppState history updates.
    """
    
    def __init__(self, master, app_state):
        """
        Initializes the History page layout.
        
        Parameters:
            master (CTkFrame): Parent frame layout.
            app_state (AppState): Global status manager.
        """
        super().__init__(master, fg_color="transparent")
        self.app_state = app_state
        self.app_state.subscribe(self.update_ui)
        
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        
        # --- Header Section ---
        header_frame = ctk.CTkFrame(self, fg_color="transparent")
        header_frame.grid(row=0, column=0, padx=30, pady=(30, 10), sticky="ew")
        header_frame.grid_columnconfigure(0, weight=1)
        
        title = ctk.CTkLabel(header_frame, text="Command History", font=ctk.CTkFont(family="Inter", size=28, weight="bold"))
        title.grid(row=0, column=0, sticky="w")
        
        btn_clear = ctk.CTkButton(header_frame, text="Clear", font=ctk.CTkFont(family="Inter", size=14, weight="bold"), width=80, height=40, corner_radius=8, fg_color="transparent", border_width=1, hover_color="#27272A", command=self.clear_history)
        btn_clear.grid(row=0, column=1, sticky="e")
        
        # --- Scrollable Logs List ---
        self.scrollable_frame = ctk.CTkScrollableFrame(self, fg_color="transparent")
        self.scrollable_frame.grid(row=1, column=0, padx=20, pady=10, sticky="nsew")
        self.scrollable_frame.grid_columnconfigure(0, weight=1)
        
        # Initial populate
        self.update_ui()
        
    def clear_history(self):
        """
        Clears the persistent history log in AppState.
        """
        self.app_state.clear_history()
        
    def update_ui(self):
        """
        Schedules a thread-safe UI update.
        """
        self.after(0, self._safe_update_ui)
        
    def _safe_update_ui(self):
        """
        Re-renders log entries, placing the newest actions at the top of the list.
        """
        # Delete old visual elements
        for widget in self.scrollable_frame.winfo_children():
            widget.destroy()
            
        history = self.app_state.history
        
        if not history:
            lbl = ctk.CTkLabel(self.scrollable_frame, text="No history entries yet.", text_color="gray")
            lbl.grid(row=0, column=0, pady=20)
            return
            
        # Draw cards (newest entries first)
        for i, entry in enumerate(reversed(history)):
            frame = ctk.CTkFrame(self.scrollable_frame, fg_color="#27272A", corner_radius=12)
            frame.grid(row=i, column=0, pady=8, padx=10, sticky="ew")
            frame.grid_columnconfigure(1, weight=1)
            
            # Timestamp formatting
            dt = datetime.fromtimestamp(entry.get("timestamp", time.time()))
            time_str = dt.strftime("%H:%M:%S")
            lbl_time = ctk.CTkLabel(frame, text=time_str, font=ctk.CTkFont(family="Inter", size=12), text_color="gray")
            lbl_time.grid(row=0, column=0, padx=15, pady=15, sticky="nw")
            
            # Action detail entries
            details_frame = ctk.CTkFrame(frame, fg_color="transparent")
            details_frame.grid(row=0, column=1, padx=15, pady=15, sticky="ew")
            
            lbl_cmd = ctk.CTkLabel(details_frame, text=f"You: {entry.get('command', '')}", font=ctk.CTkFont(family="Inter", size=16, weight="bold"), anchor="w", justify="left")
            lbl_cmd.pack(fill="x", anchor="w", pady=(0, 5))
            
            lbl_action = ctk.CTkLabel(details_frame, text=f"Jarvis: {entry.get('action', '')}", font=ctk.CTkFont(family="Inter", size=14), text_color="#A1A1AA", anchor="w", justify="left")
            lbl_action.pack(fill="x", anchor="w")
            
            # Command results log list
            results = entry.get("results", [])
            for res in results:
                # Color code depending on success or failure outcomes
                color = "green" if res.get("status") == "success" else "red"
                lbl_res = ctk.CTkLabel(details_frame, text=f"→ {res.get('action')}", text_color=color, font=ctk.CTkFont(size=11), anchor="w", justify="left")
                lbl_res.pack(fill="x", anchor="w")
