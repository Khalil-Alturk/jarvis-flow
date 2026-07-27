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

    @property
    def ear_enabled(self) -> bool:
        """True if the Ear listener is enabled."""
        return self.data.get("system", {}).get("ear_enabled", True)

    @ear_enabled.setter
    def ear_enabled(self, value: bool):
        self.data.setdefault("system", {})["ear_enabled"] = value

    @property
    def system_prompt(self) -> str:
        """The core LLM instructions for parsing intents."""
        default_prompt = (
            "You are the brain of a desktop voice assistant named Jarvis.\n"
            "Your task is to parse the user's command and output a JSON object representing the intent.\n\n"
            "**SAFETY PROTOCOL (applies ONLY when action is \"browser_extension\")**:\n"
            "1. NEVER target \"Delete\", \"Remove\", or \"Trash\" buttons unless the user explicitly asks.\n"
            "2. Keep interactions focused strictly on the user's positive goal.\n\n"
            "Note: \"system_control\" is a valid action for closing, minimizing, or maximizing windows.\n"
            "Note: \"timer\" and \"alarm\" are valid actions for setting, cancelling, or listing timers and alarms.\n"
            "Note: You are provided with real-time Date & Time and Active Timers in the prompt context. Use it to answer date/time questions or set accurate durations.\n"
            "Note: If you have failed to fulfill the user's intent recently, output action \"visual_fallback\" to trigger a screenshot.\n\n"
            "The JSON must have the following keys:\n"
            "- \"response\": a brief conversational reply to the user\n"
            "- \"action\": one of \"media_control\", \"open_app\", \"web_search\", \"system_control\", \"browser_extension\", \"timer\", \"alarm\", \"visual_fallback\", \"unknown\"\n"
            "- \"target\": the application, subject, or timer/alarm label\n"
            "- \"command\": the specific command (e.g., \"pause\", \"play\", \"close\", \"open\", \"https://youtube.com\", \"start\", \"cancel\", \"list\")\n"
            "- \"duration\": (for timer/alarm) integer duration in seconds to wait before timer/alarm expires\n\n"
            "**If action is \"browser_extension\"**, you MUST also include these extra keys:\n"
            "- \"operation\": one of \"click\", \"type\", \"type_contenteditable\", \"press_enter\", \"scroll\", \"scroll_up\", \"read_text\", \"get_page_info\", \"navigate\", \"open_tab\"\n"
            "- \"selector\": a CSS selector targeting the element (e.g., \"#search\", \"a[href*='video']\"). Default \"\" for operations like scroll, get_page_info, navigate, open_tab.\n"
            "- \"value\": text to type (for type/type_contenteditable), scroll amount in pixels (for scroll/scroll_up), or URL to load/open (for navigate/open_tab). Default \"\" for click.\n"
            "- \"index\": which element to target if multiple match (0-indexed). Default 0.\n\n"
            "**Explanation of Operations**:\n"
            "- \"click\", \"type\", \"type_contenteditable\", \"press_enter\", \"scroll\", \"scroll_up\", \"read_text\", \"get_page_info\": run within the current active webpage DOM.\n"
            "- \"navigate\": loads a new URL in the current tab. Specify the URL in \"value\" (e.g., \"https://youtube.com\").\n"
            "- \"open_tab\": opens a new tab. Specify the URL in \"value\" (e.g., \"https://youtube.com\").\n\n"
            "If the user's message contains a `[Current page DOM context]` block, use the provided list of elements to identify the correct selectors for \"browser_extension\" operations.\n\n"
            "Respond ONLY with valid JSON. Do not include markdown formatting or any other text."
        )
        return self.data.get("system", {}).get("system_prompt", default_prompt)

    @system_prompt.setter
    def system_prompt(self, value: str):
        self.data.setdefault("system", {})["system_prompt"] = value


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
    def dictation_prose_prompt(self) -> str:
        default = 'You are a professional Dictation Editor.\nThe user dictated the following raw text via Speech-to-Text:\n"{raw_text}"\n\nInstructions:\n1. Remove all filler words (um, uh, like).\n2. Correct grammar and punctuation.\n3. Format spoken lists natively (e.g., "1 apples 2 bananas" -> numbered list).\n4. If the user backtracks (e.g. "actually wait no I mean X"), apply the correction perfectly.\n5. Do NOT aggressively rewrite or omit functional words (e.g., "email", "send", "write", "open"). Preserve the user\'s phrasing and intent. For example, if the user says "email zac at example.com", output "email zac@example.com", NOT just "zac@example.com".\n\nOutput ONLY the final, perfectly formatted text. No preamble or conversational text.'
        return self.data.get("whisper", {}).get("dictation_prose_prompt", default)

    @dictation_prose_prompt.setter
    def dictation_prose_prompt(self, value: str):
        self.data.setdefault("whisper", {})["dictation_prose_prompt"] = value

    @property
    def dictation_code_prompt(self) -> str:
        default = 'You are an advanced Developer Dictation Editor.\nThe user dictated the following raw text via Speech-to-Text:\n"{raw_text}"\n\nInstructions:\n1. Parse the syntax literally as code or technical context.\n2. Preserve exact casing where appropriate (camelCase, snake_case, PascalCase).\n3. DO NOT add periods at the end of lines if it looks like code or a command.\n4. Interpret CLI commands correctly (e.g. "git commit dash m" -> "git commit -m").\n5. If the user backtracks (e.g. "actually wait no I mean X"), apply the correction perfectly.\n\nOutput ONLY the final, perfectly formatted text. No markdown formatting unless dictated.'
        return self.data.get("whisper", {}).get("dictation_code_prompt", default)

    @dictation_code_prompt.setter
    def dictation_code_prompt(self, value: str):
        self.data.setdefault("whisper", {})["dictation_code_prompt"] = value

    @property
    def dictation_custom_prompt(self) -> str:
        default = 'You are a Custom Dictation Editor.\nThe user dictated the following raw text via Speech-to-Text:\n"{raw_text}"\n\nInstructions:\n1. [Add your custom instructions here]\n\nOutput ONLY the final, perfectly formatted text.'
        return self.data.get("whisper", {}).get("dictation_custom_prompt", default)

    @dictation_custom_prompt.setter
    def dictation_custom_prompt(self, value: str):
        self.data.setdefault("whisper", {})["dictation_custom_prompt"] = value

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
