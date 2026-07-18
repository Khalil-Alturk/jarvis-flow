"""
Smart Jarvis - Main GUI Application Frame
------------------------------------------
This module implements the CustomTkinter root window (`App`). It configures the
dark theme, builds the sidebar navigation frame, initializes the page layouts
(Dashboard, Scenarios, History, Settings), and handles page raising navigation.
"""

import customtkinter as ctk
from gui.dashboard import DashboardPage
from gui.scenarios_page import ScenariosPage
from gui.history_page import HistoryPage
from gui.settings_page import SettingsPage
from gui.overlay import DynamicIsland

# Configure global CustomTkinter appearance settings
ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

class App(ctk.CTk):
    """
    App acts as the root window for the Smart Jarvis desktop interface.
    Builds a two-column grid: Sidebar navigation and main content.
    """
    
    def __init__(self, app_state, scenario_manager, config):
        """
        Initializes the root window, creates sidebar menus, and builds pages.
        
        Parameters:
            app_state (AppState): Thread-safe state manager.
            scenario_manager (ScenarioManager): Custom macros list.
            config (Config): System config loader.
        """
        super().__init__()
        self.app_state = app_state
        self.scenario_manager = scenario_manager
        self.config = config
        
        self.title("Jarvis Flow Control Panel")
        self.geometry("900x600")
        
        # Configure layout grid (Sidebar: col 0, Main contents: col 1)
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)
        
        # --- Sidebar Navigation Frame ---
        self.sidebar_frame = ctk.CTkFrame(self, width=220, corner_radius=0, fg_color="#0F0F11")
        self.sidebar_frame.grid(row=0, column=0, sticky="nsew")
        self.sidebar_frame.grid_rowconfigure(5, weight=1)
        
        # Brand logo title
        self.logo_label = ctk.CTkLabel(self.sidebar_frame, text="Jarvis Flow", font=ctk.CTkFont(family="Inter", size=22, weight="bold"))
        self.logo_label.grid(row=0, column=0, padx=20, pady=(30, 30))
        
        # Sidebar page routing buttons
        btn_font = ctk.CTkFont(family="Inter", size=14, weight="bold")
        
        self.btn_dashboard = ctk.CTkButton(self.sidebar_frame, text="Dashboard", font=btn_font, anchor="w", fg_color="transparent", hover_color="#27272A", height=40, command=lambda: self.select_page("Dashboard"))
        self.btn_dashboard.grid(row=1, column=0, padx=15, pady=5, sticky="ew")
        
        self.btn_scenarios = ctk.CTkButton(self.sidebar_frame, text="Scenarios", font=btn_font, anchor="w", fg_color="transparent", hover_color="#27272A", height=40, command=lambda: self.select_page("Scenarios"))
        self.btn_scenarios.grid(row=2, column=0, padx=15, pady=5, sticky="ew")
        
        self.btn_history = ctk.CTkButton(self.sidebar_frame, text="History", font=btn_font, anchor="w", fg_color="transparent", hover_color="#27272A", height=40, command=lambda: self.select_page("History"))
        self.btn_history.grid(row=3, column=0, padx=15, pady=5, sticky="ew")
        
        self.btn_settings = ctk.CTkButton(self.sidebar_frame, text="Settings", font=btn_font, anchor="w", fg_color="transparent", hover_color="#27272A", height=40, command=lambda: self.select_page("Settings"))
        self.btn_settings.grid(row=4, column=0, padx=15, pady=5, sticky="ew")
        
        # --- Main Content Frame ---
        self.main_frame = ctk.CTkFrame(self, corner_radius=0, fg_color="#18181B")
        self.main_frame.grid(row=0, column=1, sticky="nsew")
        self.main_frame.grid_rowconfigure(0, weight=1)
        self.main_frame.grid_columnconfigure(0, weight=1)
        
        # Page frames dictionary
        self.pages = {}
        
        # Instantiate page child components
        self.pages["Dashboard"] = DashboardPage(self.main_frame, self.app_state)
        self.pages["Scenarios"] = ScenariosPage(self.main_frame, self.scenario_manager)
        self.pages["History"] = HistoryPage(self.main_frame, self.app_state)
        self.pages["Settings"] = SettingsPage(self.main_frame, self.config)
        
        # Add all pages to grid overlapping so they occupy the same space
        for page in self.pages.values():
            page.grid(row=0, column=0, sticky="nsew")
            
        # Initialize the floating Dynamic Island overlay (above taskbar)
        self.overlay = DynamicIsland(self)
        self.app_state.overlay = self.overlay
        
        # Select initial page
        self.select_page("Dashboard")
        
    def select_page(self, page_name: str):
        """
        Switches the main view by raising the targeted page frame to the top
        and updates sidebar button accent highlight styling.
        
        Parameters:
            page_name (str): Key matching targeted page frame.
        """
        # Recolor buttons to indicate the selected page
        selected_color = "#3B8ED0"
        self.btn_dashboard.configure(fg_color=selected_color if page_name == "Dashboard" else "transparent")
        self.btn_scenarios.configure(fg_color=selected_color if page_name == "Scenarios" else "transparent")
        self.btn_history.configure(fg_color=selected_color if page_name == "History" else "transparent")
        self.btn_settings.configure(fg_color=selected_color if page_name == "Settings" else "transparent")
        
        # Bring targeted page layout to front
        self.pages[page_name].tkraise()
