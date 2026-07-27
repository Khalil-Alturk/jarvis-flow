"""
Smart Jarvis - Advanced Settings UI Page
-----------------------------------------
This module implements the settings tab layout (`SettingsPage`). It compiles tabs
for General, LLM (Brain), and Speech-To-Text configurations. It implements
the Observer Pattern to subscribe/unsubscribe dynamically to `Config` updates,
rendering the custom dictionary lists and key values automatically in real-time.
"""

import customtkinter as ctk
import logging
import sys
import os
from core.config_loader import Config

logger = logging.getLogger(__name__)

def is_windows() -> bool:
    return sys.platform == "win32"

def get_startup_status() -> bool:
    if not is_windows():
        return False
    try:
        import winreg
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_READ)
        try:
            val, _ = winreg.QueryValueEx(key, "JarvisFlow")
            return True
        except FileNotFoundError:
            return False
        finally:
            winreg.CloseKey(key)
    except Exception:
        return False

def set_startup_status(enabled: bool) -> bool:
    if not is_windows():
        return False
    try:
        import winreg
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_WRITE)
        try:
            if enabled:
                if getattr(sys, 'frozen', False):
                    cmd = f'"{sys.executable}"'
                else:
                    main_py = os.path.abspath(sys.argv[0])
                    python_exe = sys.executable.replace("python.exe", "pythonw.exe")
                    cmd = f'"{python_exe}" "{main_py}"'
                winreg.SetValueEx(key, "JarvisFlow", 0, winreg.REG_SZ, cmd)
                logger.info(f"Startup registry key set to: {cmd}")
            else:
                try:
                    winreg.DeleteValue(key, "JarvisFlow")
                    logger.info("Startup registry key deleted.")
                except FileNotFoundError:
                    pass
            return True
        finally:
            winreg.CloseKey(key)
    except Exception as e:
        logger.error(f"Failed to edit startup registry: {e}")
        return False

# Dropdown helper options
LLM_MODELS = {
    "gemini": ["gemini-3.1-flash-lite", "gemini-3.1-pro", "gemini-2.5-pro", "gemini-2.5-flash"],
    "ollama": ["llama3", "mistral", "phi3", "gemma"],
    "openai": ["gpt-4o", "gpt-4o-mini", "gpt-4-turbo", "gpt-3.5-turbo"]
}

WHISPER_MODELS = ["tiny", "base", "small", "medium", "large", "large-v2", "large-v3"]
WHISPER_LANGUAGES = ["Auto-detect", "English", "Arabic", "French", "Spanish", "German", "Chinese", "Japanese", "Russian"]

class SettingsPage(ctk.CTkFrame):
    """
    SettingsPage handles setting updates. Subscribes to Config callbacks to synchronize
    inputs when fields change (e.g. when UIA auto-learns new vocabulary words).
    """
    
    def __init__(self, master, config: Config):
        """
        Initializes the Settings page layout and registers observer callbacks.
        
        Parameters:
            master (CTkFrame): Parent frame layout.
            config (Config): Configuration manager reading/writing to settings.yaml.
        """
        super().__init__(master, fg_color="transparent")
        self.config = config
        
        # Subscribe to config changes for live GUI updates
        self.config.subscribe(self._on_config_change)
        
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        
        title = ctk.CTkLabel(self, text="Advanced Settings", font=ctk.CTkFont(size=24, weight="bold"))
        title.grid(row=0, column=0, padx=20, pady=(20, 10), sticky="w")
        
        # --- Create Navigation Tabs ---
        self.tabview = ctk.CTkTabview(self)
        self.tabview.grid(row=1, column=0, padx=20, pady=10, sticky="nsew")
        
        self.tabview.add("General")
        self.tabview.add("LLM (Brain)")
        self.tabview.add("Speech-to-Text")
        self.tabview.add("Dictionary")
        
        self._build_general_tab()
        self._build_llm_tab()
        self._build_stt_tab()
        self._build_dictionary_tab()
        
        # --- Bottom Action Bar ---
        bottom_frame = ctk.CTkFrame(self, fg_color="transparent")
        bottom_frame.grid(row=2, column=0, padx=20, pady=10, sticky="ew")
        
        self.btn_save = ctk.CTkButton(bottom_frame, text="Save Settings", command=self.save_settings)
        self.btn_save.pack(side="left")
        
        self.lbl_status = ctk.CTkLabel(bottom_frame, text="", text_color="green")
        self.lbl_status.pack(side="left", padx=20)

    def _build_general_tab(self):
        """
        Constructs the General configuration tab.
        """
        tab = self.tabview.tab("General")
        
        ctk.CTkLabel(tab, text="Wake Word:").grid(row=0, column=0, padx=20, pady=10, sticky="w")
        self.entry_wake = ctk.CTkEntry(tab, width=200)
        self.entry_wake.insert(0, self.config.wake_word)
        self.entry_wake.grid(row=0, column=1, padx=20, pady=10, sticky="w")

        self.var_ear_enabled = ctk.BooleanVar(value=self.config.ear_enabled)
        chk_ear = ctk.CTkCheckBox(tab, text="Enable Ear Listener (Wake Word)", variable=self.var_ear_enabled)
        chk_ear.grid(row=1, column=0, columnspan=2, padx=20, pady=10, sticky="w")

        self.var_startup = ctk.BooleanVar(value=get_startup_status())
        chk_startup = ctk.CTkCheckBox(tab, text="Launch Jarvis Flow on Windows Startup", variable=self.var_startup)
        chk_startup.grid(row=2, column=0, columnspan=2, padx=20, pady=10, sticky="w")

        ctk.CTkLabel(tab, text="System Prompt:").grid(row=3, column=0, padx=20, pady=(10,0), sticky="w")
        self.txt_system_prompt = ctk.CTkTextbox(tab, width=500, height=200)
        self.txt_system_prompt.insert("1.0", self.config.system_prompt)
        self.txt_system_prompt.grid(row=4, column=0, columnspan=2, padx=20, pady=10, sticky="w")

    def _build_llm_tab(self):
        """
        Constructs the LLM (Brain) configuration tab.
        """
        tab = self.tabview.tab("LLM (Brain)")
        tab.grid_columnconfigure(1, weight=1)
        
        # LLM Provider
        ctk.CTkLabel(tab, text="LLM Provider:").grid(row=0, column=0, padx=20, pady=10, sticky="w")
        self.provider_var = ctk.StringVar(value=self.config.llm_provider)
        self.opt_provider = ctk.CTkOptionMenu(
            tab, 
            values=["gemini", "ollama", "openai"], 
            variable=self.provider_var, 
            command=self._update_llm_models
        )
        self.opt_provider.grid(row=0, column=1, padx=20, pady=10, sticky="w")
        
        # Model Name Selection
        ctk.CTkLabel(tab, text="Model Name:").grid(row=1, column=0, padx=20, pady=10, sticky="w")
        self.combo_model = ctk.CTkComboBox(tab, width=250, values=LLM_MODELS.get(self.config.llm_provider, []))
        self.combo_model.set(self.config.llm_model)
        self.combo_model.grid(row=1, column=1, padx=20, pady=10, sticky="w")
        
        # LLM API Key
        ctk.CTkLabel(tab, text="API Key (Optional):").grid(row=2, column=0, padx=20, pady=10, sticky="w")
        self.entry_llm_key = ctk.CTkEntry(tab, width=300, show="*")
        if self.config.llm_api_key:
            self.entry_llm_key.insert(0, self.config.llm_api_key)
        self.entry_llm_key.grid(row=2, column=1, padx=20, pady=10, sticky="w")

    def _update_llm_models(self, provider: str):
        """
        Dynamically adjusts listed models in the dropdown based on selected provider.
        """
        self.combo_model.configure(values=LLM_MODELS.get(provider, []))
        if LLM_MODELS.get(provider):
            self.combo_model.set(LLM_MODELS[provider][0])

    def _build_stt_tab(self):
        """
        Constructs the Speech-To-Text (Whisper/Dictation) configuration tab.
        """
        tab = self.tabview.tab("Speech-to-Text")
        tab.grid_columnconfigure(1, weight=1)
        
        # Whisper Mode selector (local vs APIs)
        ctk.CTkLabel(tab, text="Whisper Mode:").grid(row=0, column=0, padx=20, pady=10, sticky="w")
        self.stt_mode_var = ctk.StringVar(value=self.config.whisper_mode)
        self.opt_stt_mode = ctk.CTkOptionMenu(
            tab, 
            values=["local", "openai_api", "deepgram_api"], 
            variable=self.stt_mode_var, 
            command=self._toggle_stt_fields
        )
        self.opt_stt_mode.grid(row=0, column=1, padx=20, pady=10, sticky="w")
        
        # Local model size select
        self.lbl_stt_model = ctk.CTkLabel(tab, text="Local Model Size:")
        self.lbl_stt_model.grid(row=1, column=0, padx=20, pady=10, sticky="w")
        self.stt_model_var = ctk.StringVar(value=self.config.whisper_model)
        self.opt_stt_model = ctk.CTkOptionMenu(tab, values=WHISPER_MODELS, variable=self.stt_model_var)
        self.opt_stt_model.grid(row=1, column=1, padx=20, pady=10, sticky="w")
        
        # API key inputs
        self.lbl_stt_key = ctk.CTkLabel(tab, text="OpenAI API Key:")
        self.entry_stt_key = ctk.CTkEntry(tab, width=300, show="*")
        
        self.lbl_deepgram_key = ctk.CTkLabel(tab, text="Deepgram API Key:")
        self.entry_deepgram_key = ctk.CTkEntry(tab, width=300, show="*")
        
        if self.config.whisper_api_key:
            self.entry_stt_key.insert(0, self.config.whisper_api_key)
        if self.config.deepgram_api_key:
            self.entry_deepgram_key.insert(0, self.config.deepgram_api_key)
            
        # Target languages selection checkbox sub-frame
        ctk.CTkLabel(tab, text="Detection Language:").grid(row=3, column=0, padx=20, pady=10, sticky="nw")
        
        self.lang_frame = ctk.CTkScrollableFrame(tab, height=80)
        self.lang_frame.grid(row=3, column=1, padx=20, pady=10, sticky="ew")
        
        self.lang_vars = {}
        current_langs = self.config.whisper_languages
        if "auto" in current_langs or not current_langs:
            current_langs = ["Auto-detect"]
            
        for i, lang in enumerate(WHISPER_LANGUAGES):
            var = ctk.BooleanVar(value=(lang in current_langs or lang.lower() in [l.lower() for l in current_langs]))
            chk = ctk.CTkCheckBox(self.lang_frame, text=lang, variable=var, command=lambda l=lang: self._on_lang_check(l))
            chk.grid(row=i//3, column=i%3, padx=10, pady=5, sticky="w")
            self.lang_vars[lang] = var
            
        # --- Smart Dictation Segment ---
        separator = ctk.CTkFrame(tab, height=2, fg_color="gray50")
        separator.grid(row=4, column=0, columnspan=2, sticky="ew", padx=20, pady=10)
        
        self.var_smart_dict = ctk.BooleanVar(value=self.config.smart_dictation_enabled)
        chk_smart = ctk.CTkCheckBox(tab, text="Enable Smart Dictation (LLM Editor)", variable=self.var_smart_dict)
        chk_smart.grid(row=5, column=0, padx=20, pady=10, sticky="w")
        
        self.var_dict_mode = ctk.StringVar(value=self.config.dictation_mode)
        self.opt_dict_mode = ctk.CTkOptionMenu(tab, values=["Prose", "Code / Developer", "Custom"], variable=self.var_dict_mode, command=self._on_dictation_mode_change)
        self.opt_dict_mode.grid(row=5, column=1, padx=20, pady=10, sticky="w")
        
        self.lbl_dict_prompt = ctk.CTkLabel(tab, text="System Prompt:")
        self.lbl_dict_prompt.grid(row=6, column=0, padx=20, pady=(10, 0), sticky="w")
        
        self.txt_dict_prompt = ctk.CTkTextbox(tab, height=120)
        self.txt_dict_prompt.grid(row=7, column=0, columnspan=2, padx=20, pady=(0, 10), sticky="ew")
        
        self._last_dict_mode = self.config.dictation_mode
        self._load_dictation_prompt(self._last_dict_mode)
        
        self._toggle_stt_fields(self.stt_mode_var.get())
        
    def _on_lang_check(self, lang: str):
        """
        Maintains mutual exclusion between 'Auto-detect' and individual selected languages.
        """
        if lang == "Auto-detect" and self.lang_vars["Auto-detect"].get():
            for k, v in self.lang_vars.items():
                if k != "Auto-detect":
                    v.set(False)
        elif lang != "Auto-detect" and self.lang_vars[lang].get():
            self.lang_vars["Auto-detect"].set(False)

    def _load_dictation_prompt(self, mode: str):
        self.txt_dict_prompt.delete("1.0", "end")
        if mode == "Prose":
            self.txt_dict_prompt.insert("1.0", self.config.dictation_prose_prompt)
        elif mode == "Code / Developer":
            self.txt_dict_prompt.insert("1.0", self.config.dictation_code_prompt)
        elif mode == "Custom":
            self.txt_dict_prompt.insert("1.0", self.config.dictation_custom_prompt)

    def _on_dictation_mode_change(self, new_mode: str):
        text = self.txt_dict_prompt.get("1.0", "end-1c")
        if self._last_dict_mode == "Prose":
            self.config.dictation_prose_prompt = text
        elif self._last_dict_mode == "Code / Developer":
            self.config.dictation_code_prompt = text
        elif self._last_dict_mode == "Custom":
            self.config.dictation_custom_prompt = text
            
        self._last_dict_mode = new_mode
        self._load_dictation_prompt(new_mode)

    def _toggle_stt_fields(self, mode: str):
        """
        Hides or shows relevant API key entry forms depending on WhisperMode.
        """
        self.lbl_stt_model.grid_remove()
        self.opt_stt_model.grid_remove()
        self.lbl_stt_key.grid_remove()
        self.entry_stt_key.grid_remove()
        self.lbl_deepgram_key.grid_remove()
        self.entry_deepgram_key.grid_remove()
        
        if mode == "local":
            self.lbl_stt_model.grid()
            self.opt_stt_model.grid()
        elif mode == "openai_api":
            self.lbl_stt_key.grid(row=2, column=0, padx=20, pady=10, sticky="w")
            self.entry_stt_key.grid(row=2, column=1, padx=20, pady=10, sticky="w")
        elif mode == "deepgram_api":
            self.lbl_deepgram_key.grid(row=2, column=0, padx=20, pady=10, sticky="w")
            self.entry_deepgram_key.grid(row=2, column=1, padx=20, pady=10, sticky="w")

    def save_settings(self):
        """
        Extracts values from widgets, persists them to config, saves config,
        and displays visual success alerts.
        """
        self.lbl_status.configure(text="Saving...", text_color="orange")
        self.update()
        
        # General Settings
        self.config.wake_word = self.entry_wake.get()
        self.config.ear_enabled = self.var_ear_enabled.get()
        self.config.system_prompt = self.txt_system_prompt.get("1.0", "end-1c")
        
        # Windows Startup Setting
        set_startup_status(self.var_startup.get())
        
        # LLM Settings
        self.config.llm_provider = self.provider_var.get()
        self.config.llm_model = self.combo_model.get()
        self.config.llm_api_key = self.entry_llm_key.get()
        
        # STT settings
        self.config.whisper_mode = self.stt_mode_var.get()
        self.config.whisper_model = self.stt_model_var.get()
        self.config.whisper_api_key = self.entry_stt_key.get()
        self.config.deepgram_api_key = self.entry_deepgram_key.get()
        
        # Smart Dictation settings
        self.config.smart_dictation_enabled = self.var_smart_dict.get()
        self.config.dictation_mode = self.var_dict_mode.get()
        
        text = self.txt_dict_prompt.get("1.0", "end-1c")
        if self.config.dictation_mode == "Prose":
            self.config.dictation_prose_prompt = text
        elif self.config.dictation_mode == "Code / Developer":
            self.config.dictation_code_prompt = text
        elif self.config.dictation_mode == "Custom":
            self.config.dictation_custom_prompt = text
        self.config.auto_dictionary_learning = self.var_auto_dict.get()
        
        # Languages settings
        selected_langs = [lang for lang, var in self.lang_vars.items() if var.get()]
        if "Auto-detect" in selected_langs or not selected_langs:
            self.config.whisper_languages = ["auto"]
        else:
            self.config.whisper_languages = [l.lower() for l in selected_langs]
            
        self.config.save()
        self.lbl_status.configure(text="Settings saved! Applied instantly.", text_color="green")
        self.after(3000, lambda: self.lbl_status.configure(text=""))

    def _build_dictionary_tab(self):
        """
        Constructs the Custom Dictionary configuration tab.
        Allows users to search, add, delete, and toggle auto-learning of custom words.
        """
        tab = self.tabview.tab("Dictionary")
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(2, weight=1)

        # 1. Header controls (Toggle and Manual Add)
        top_frame = ctk.CTkFrame(tab, fg_color="transparent")
        top_frame.grid(row=0, column=0, padx=20, pady=(10, 0), sticky="ew")
        top_frame.grid_columnconfigure(1, weight=1)

        self.var_auto_dict = ctk.BooleanVar(value=self.config.auto_dictionary_learning)
        self.chk_auto_dict = ctk.CTkCheckBox(
            top_frame, 
            text="Auto-add corrections to Dictionary", 
            variable=self.var_auto_dict,
            command=self._on_toggle_auto_dict
        )
        self.chk_auto_dict.grid(row=0, column=0, columnspan=5, sticky="w", pady=(0, 10))

        # Original / Typo Input
        ctk.CTkLabel(top_frame, text="Original / Typo:").grid(row=1, column=0, sticky="w", padx=(0, 10))
        self.entry_add_orig = ctk.CTkEntry(top_frame, placeholder_text="e.g. Zach", width=120)
        self.entry_add_orig.grid(row=1, column=1, sticky="w", padx=(0, 10))

        # Replacement / Correction Input
        ctk.CTkLabel(top_frame, text="➔   Replacement:").grid(row=1, column=2, sticky="w", padx=(0, 10))
        self.entry_add_repl = ctk.CTkEntry(top_frame, placeholder_text="e.g. Zack", width=120)
        self.entry_add_repl.grid(row=1, column=3, sticky="w", padx=(0, 10))

        btn_add = ctk.CTkButton(top_frame, text="+ Add Mapping", width=100, command=self._add_custom_mapping)
        btn_add.grid(row=1, column=4, sticky="e")

        # 2. Search & Filter Bar
        search_frame = ctk.CTkFrame(tab, fg_color="transparent")
        search_frame.grid(row=1, column=0, padx=20, pady=(15, 5), sticky="ew")
        search_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(search_frame, text="Search:").grid(row=0, column=0, sticky="w", padx=(0, 10))
        self.entry_search_dict = ctk.CTkEntry(search_frame, placeholder_text="Search custom terms...")
        self.entry_search_dict.grid(row=0, column=1, sticky="ew")
        self.entry_search_dict.bind("<KeyRelease>", self._on_search_change)

        btn_clear_all = ctk.CTkButton(search_frame, text="Clear All", fg_color="#C0392B", hover_color="#922B21", width=80, command=self._clear_all_words)
        btn_clear_all.grid(row=0, column=2, sticky="e", padx=(10, 0))

        # 3. Scrollable List of Words
        self.dict_scroll_frame = ctk.CTkScrollableFrame(tab)
        self.dict_scroll_frame.grid(row=2, column=0, padx=20, pady=10, sticky="nsew")
        self.dict_scroll_frame.grid_columnconfigure(0, weight=1)

        # Initial render of the word list
        self._refresh_dictionary_list()

    def _on_toggle_auto_dict(self):
        """
        Updates the auto dictionary learning value immediately when checkbox is toggled.
        """
        self.config.auto_dictionary_learning = self.var_auto_dict.get()
        self.config.save()

    def _add_custom_mapping(self):
        """
        Adds a new word mapping to the dictionary, saves to config, and refreshes the list view.
        """
        orig = self.entry_add_orig.get().strip()
        repl = self.entry_add_repl.get().strip()
        if not orig or not repl:
            return
            
        dict_map = self.config.custom_dictionary
        dict_map[orig] = repl
        
        self.config.custom_dictionary = dict_map
        self.config.save()
        
        self.entry_add_orig.delete(0, ctk.END)
        self.entry_add_repl.delete(0, ctk.END)
        self._refresh_dictionary_list()

    def _delete_custom_word(self, orig: str):
        """
        Deletes a specific mapping from the dictionary, saves to config, and refreshes the list view.
        """
        dict_map = self.config.custom_dictionary
        if orig in dict_map:
            del dict_map[orig]
            self.config.custom_dictionary = dict_map
            self.config.save()
            self._refresh_dictionary_list()

    def _clear_all_words(self):
        """
        Clears all mappings in the dictionary.
        """
        from tkinter import messagebox
        if messagebox.askyesno("Confirm Clear", "Are you sure you want to delete all custom dictionary mappings?"):
            self.config.custom_dictionary = {}
            self.config.save()
            self._refresh_dictionary_list()

    def _on_search_change(self, event):
        """
        Handles keypress event in search box to filter the word list.
        """
        self._refresh_dictionary_list()

    def _refresh_dictionary_list(self):
        """
        Rebuilds the list of custom dictionary mappings in the scrollable panel,
        matching the search filter if set.
        """
        # Clear existing widgets
        for child in self.dict_scroll_frame.winfo_children():
            child.destroy()
            
        search_query = self.entry_search_dict.get().strip().lower()
        
        dict_map = self.config.custom_dictionary
        
        filtered_items = []
        for orig, repl in dict_map.items():
            if not search_query or search_query in orig.lower() or search_query in repl.lower():
                filtered_items.append((orig, repl))
                
        if not filtered_items:
            lbl_empty = ctk.CTkLabel(
                self.dict_scroll_frame, 
                text="No matching dictionary words." if search_query else "No custom words yet. Start editing or add words above.",
                text_color="gray"
            )
            lbl_empty.grid(row=0, column=0, pady=20, sticky="ew")
            return
            
        # Draw column headers if items exist
        if filtered_items:
            header_frame = ctk.CTkFrame(self.dict_scroll_frame, height=30, fg_color="transparent")
            header_frame.grid(row=0, column=0, pady=(0, 5), sticky="ew")
            header_frame.grid_columnconfigure(0, weight=1, uniform="col")
            header_frame.grid_columnconfigure(1, weight=0)
            header_frame.grid_columnconfigure(2, weight=1, uniform="col")
            header_frame.grid_columnconfigure(3, weight=0, minsize=50)
            
            ctk.CTkLabel(header_frame, text="Original / Typo", font=ctk.CTkFont(weight="bold", size=13)).grid(row=0, column=0, sticky="w", padx=15)
            ctk.CTkLabel(header_frame, text="  ->  ", text_color="gray").grid(row=0, column=1)
            ctk.CTkLabel(header_frame, text="Replacement", font=ctk.CTkFont(weight="bold", size=13)).grid(row=0, column=2, sticky="w", padx=15)
            
        # Draw the mappings
        for idx, (orig, repl) in enumerate(filtered_items):
            row_idx = idx + 1 if filtered_items else idx
            row_frame = ctk.CTkFrame(self.dict_scroll_frame, height=35)
            row_frame.grid(row=row_idx, column=0, pady=3, sticky="ew")
            row_frame.grid_columnconfigure(0, weight=1, uniform="col")
            row_frame.grid_columnconfigure(1, weight=0)
            row_frame.grid_columnconfigure(2, weight=1, uniform="col")
            row_frame.grid_columnconfigure(3, weight=0, minsize=50)
            row_frame.grid_propagate(False)
            
            lbl_orig = ctk.CTkLabel(row_frame, text=orig, font=ctk.CTkFont(size=13))
            lbl_orig.grid(row=0, column=0, sticky="w", padx=15, pady=5)
            
            lbl_arrow = ctk.CTkLabel(row_frame, text="  ->  ", text_color="gray")
            lbl_arrow.grid(row=0, column=1, pady=5)
            
            lbl_repl = ctk.CTkLabel(row_frame, text=repl, font=ctk.CTkFont(size=13, weight="bold"))
            lbl_repl.grid(row=0, column=2, sticky="w", padx=15, pady=5)
            
            # Delete button
            btn_del = ctk.CTkButton(
                row_frame, 
                text="X", 
                width=30, 
                height=25,
                fg_color="transparent", 
                text_color="#C0392B", 
                hover_color="#FDEDEC",
                command=lambda o=orig: self._delete_custom_word(o)
            )
            btn_del.grid(row=0, column=3, sticky="e", padx=10, pady=5)

    def _on_config_change(self):
        """
        Triggered dynamically when config is saved (e.g. from background dictionary learning).
        Safely invokes updates on the main thread using self.after.
        """
        try:
            if hasattr(self, 'var_auto_dict'):
                self.after(0, lambda: self.var_auto_dict.set(self.config.auto_dictionary_learning))
            if hasattr(self, 'dict_scroll_frame') and self.dict_scroll_frame.winfo_exists():
                self.after(0, self._refresh_dictionary_list)
        except Exception as e:
            logger.error(f"Failed to update custom dictionary in GUI settings page: {e}")

    def destroy(self):
        """
        Unsubscribes from Config events on widget destruction to prevent memory leak references.
        """
        try:
            self.config._callbacks.remove(self._on_config_change)
        except (ValueError, AttributeError):
            pass
        super().destroy()
