"""
Smart Jarvis - Configuration Loader
-----------------------------------
This module handles loading, editing, saving, and observing user settings
from the YAML configuration file (`config/settings.yaml`). It exposes properties
with getters and setters, and implements an observer pattern to notify registered
components immediately when any configuration changes.
"""

import os
import yaml
import logging

logger = logging.getLogger(__name__)

class Config:
    """
    Config wraps the settings.yaml configuration dictionary.
    Supports runtime subscriptions to configuration changes (Observer Pattern)
    and exposes configuration nodes as type-safe python properties.
    """
    
    def __init__(self, path="config/settings.yaml"):
        """
        Initializes the Config class and loads settings from disk.
        
        Parameters:
            path (str): File path to settings.yaml.
        """
        self.path = path
        self.data = {}
        self._callbacks = []
        self.reload()

    def subscribe(self, callback):
        """
        Registers a callback function to be executed when configuration changes.
        
        Parameters:
            callback (function): Callable with no arguments.
        """
        if callback not in self._callbacks:
            self._callbacks.append(callback)

    def _notify(self):
        """
        Notifies all registered subscribers of a configuration update.
        """
        for callback in self._callbacks:
            try:
                callback()
            except Exception as e:
                logger.error(f"Error executing config callback: {e}")

    def reload(self):
        """
        Reloads configuration from the settings.yaml file and notifies subscribers.
        """
        try:
            if os.path.exists(self.path):
                with open(self.path, "r", encoding="utf-8") as f:
                    self.data = yaml.safe_load(f) or {}
            else:
                self.data = {}
        except Exception as e:
            logger.error(f"Failed to load config file: {e}")
            self.data = {}
        self._notify()

    def save(self):
        """
        Saves the current configuration back to settings.yaml and notifies subscribers.
        """
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as f:
                yaml.dump(self.data, f)
            self._notify()
        except Exception as e:
            logger.error(f"Failed to save config file: {e}")

    # --- System Config Properties ---
    @property
    def wake_word(self) -> str:
        """The active wake-word string (e.g. 'hey_jarvis')."""
        return self.data.get("system", {}).get("wake_word", "hey_jarvis")

    @wake_word.setter
    def wake_word(self, value):
        self.data.setdefault("system", {})["wake_word"] = value

    @property
    def listening_mode(self) -> str:
        """The continuous wake-word listening mode ('continuous' or 'push_to_talk')."""
        return self.data.get("system", {}).get("listening_mode", "continuous")

    @listening_mode.setter
    def listening_mode(self, value):
        self.data.setdefault("system", {})["listening_mode"] = value

    # --- LLM Brain Config Properties ---
    @property
    def llm_provider(self) -> str:
        """The selected LLM backend API ('gemini', 'openai', or 'ollama')."""
        return self.data.get("llm", {}).get("provider", "gemini")

    @llm_provider.setter
    def llm_provider(self, value):
        self.data.setdefault("llm", {})["provider"] = value

    @property
    def llm_model(self) -> str:
        """The model ID for the selected LLM provider (e.g. 'gemini-3.1-flash-lite')."""
        return self.data.get("llm", {}).get("model", "gemini-3.1-flash-lite")

    @llm_model.setter
    def llm_model(self, value):
        self.data.setdefault("llm", {})["model"] = value

    @property
    def llm_api_key(self) -> str:
        """The API key string for the selected LLM provider."""
        return self.data.get("llm", {}).get("api_key", "")

    @llm_api_key.setter
    def llm_api_key(self, value):
        self.data.setdefault("llm", {})["api_key"] = value

    # --- Speech-To-Text (Whisper) Properties ---
    @property
    def whisper_mode(self) -> str:
        """The STT processing method ('local', 'openai_api', or 'deepgram_api')."""
        return self.data.get("whisper", {}).get("mode", "local")

    @whisper_mode.setter
    def whisper_mode(self, value):
        self.data.setdefault("whisper", {})["mode"] = value

    @property
    def whisper_model(self) -> str:
        """Local Whisper model size if mode is local ('tiny', 'base', 'small', etc.)."""
        return self.data.get("whisper", {}).get("model", "base")

    @whisper_model.setter
    def whisper_model(self, value):
        self.data.setdefault("whisper", {})["model"] = value

    @property
    def whisper_languages(self) -> list:
        """List of target transcription languages (e.g. ['english', 'arabic'])."""
        return self.data.get("whisper", {}).get("languages", ["auto"])

    @whisper_languages.setter
    def whisper_languages(self, value):
        self.data.setdefault("whisper", {})["languages"] = value

    @property
    def whisper_api_key(self) -> str:
        """API key used for OpenAI Whisper API."""
        return self.data.get("whisper", {}).get("openai_api_key", "")

    @whisper_api_key.setter
    def whisper_api_key(self, value):
        self.data.setdefault("whisper", {})["openai_api_key"] = value

    @property
    def deepgram_api_key(self) -> str:
        """API key used for Deepgram Nova-2 API."""
        return self.data.get("whisper", {}).get("deepgram_api_key", "")

    @deepgram_api_key.setter
    def deepgram_api_key(self, value):
        self.data.setdefault("whisper", {})["deepgram_api_key"] = value

    # --- Smart Dictation Properties ---
    @property
    def smart_dictation_enabled(self) -> bool:
        """True if dictated text should be post-processed and formatted by the LLM Brain."""
        return self.data.get("whisper", {}).get("smart_dictation_enabled", False)

    @smart_dictation_enabled.setter
    def smart_dictation_enabled(self, value: bool):
        self.data.setdefault("whisper", {})["smart_dictation_enabled"] = value

    @property
    def dictation_mode(self) -> str:
        """Active dictation formatting guidelines mode ('Prose' or 'Code / Developer')."""
        return self.data.get("whisper", {}).get("dictation_mode", "Prose")

    @dictation_mode.setter
    def dictation_mode(self, value: str):
        self.data.setdefault("whisper", {})["dictation_mode"] = value

    @property
    def custom_dictionary(self) -> dict:
        """Dictionary mapping of misspelled/original words to corrected/replacement words."""
        val = self.data.get("whisper", {}).get("custom_dictionary", {})
        if isinstance(val, str):
            # Convert legacy comma-separated list to empty dict
            return {}
        return val if isinstance(val, dict) else {}

    @custom_dictionary.setter
    def custom_dictionary(self, value: dict):
        self.data.setdefault("whisper", {})["custom_dictionary"] = value

    @property
    def auto_dictionary_learning(self) -> bool:
        """True if UIA monitoring is enabled to auto-learn vocabulary corrections made by the user."""
        return self.data.get("whisper", {}).get("auto_dictionary_learning", False)

    @auto_dictionary_learning.setter
    def auto_dictionary_learning(self, value: bool):
        self.data.setdefault("whisper", {})["auto_dictionary_learning"] = value
