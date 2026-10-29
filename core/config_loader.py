"""
Smart Jarvis - Configuration
----------------------------
Loads `config/settings.yaml`, deep-merges it over typed defaults, migrates
settings written by older versions, and notifies subscribers on save.

Values are addressed with dotted paths: `config.get("stt.provider")`,
`config.set("tts.voice", "Kore")`. Writes are atomic (temp file + replace)
so a crash mid-save can never leave a truncated settings file behind.
"""

import copy
import logging
import os
import sys
import threading

import yaml

logger = logging.getLogger(__name__)

DEFAULT_SETTINGS_PATH = os.path.join("config", "settings.yaml")

DEFAULT_PROSE_PROMPT = (
    "You are a dictation editor. Clean up the dictated text below.\n"
    "- Remove filler words (um, uh, you know) and false starts.\n"
    "- Fix grammar, punctuation and capitalization.\n"
    "- Format spoken lists as real lists.\n"
    "- Apply self-corrections (\"no wait, I mean X\" -> keep only X).\n"
    "- Preserve the speaker's wording and intent; do not summarize or add content.\n"
    "Output only the final text."
)

DEFAULT_CODE_PROMPT = (
    "You are a developer dictation editor. Convert the dictated text below into what a developer meant to type.\n"
    "- Keep identifiers in their natural casing (camelCase, snake_case, PascalCase).\n"
    "- Turn spoken symbols into characters (\"dash m\" -> \"-m\", \"dot\" -> \".\").\n"
    "- Do not add trailing periods to commands or code.\n"
    "- Apply self-corrections (\"no wait, I mean X\" -> keep only X).\n"
    "Output only the final text, without markdown fences."
)

DEFAULT_CUSTOM_PROMPT = (
    "You are a dictation editor. Rewrite the dictated text below following these rules:\n"
    "- (add your own rules here)\n"
    "Output only the final text."
)

DEFAULTS = {
    "gemini": {
        "api_key": "",
    },
    "assistant": {
        "name": "Jarvis",
        "model": "gemini-3.6-flash",
        "fallback_model": "gemini-3.5-flash-lite",
        "vision_model": "gemini-3.6-flash",
        "request_timeout": 15.0,
        "thinking_level": "minimal",
        "extra_instructions": "",
        "max_history_turns": 12,
        "speak_responses": True,
    },
    "stt": {
        "provider": "gemini",  # gemini | deepgram
        "gemini_live_model": "gemini-3.5-transcribe-live",
        "gemini_batch_model": "gemini-3.5-transcribe",
        "deepgram_api_key": "",
        "deepgram_model": "nova-3",
        "language": "auto",  # "auto" or a BCP-47 code such as "en-US"
        "final_timeout": 3.0,
    },
    "tts": {
        "provider": "windows",  # windows | gemini | none
        "gemini_model": "gemini-3.8-flash-lite-tts",
        "gemini_voice": "Kore",
        "windows_voice": "",
        "rate": 0,  # SAPI rate, -10..10
        "volume": 100,
    },
    "audio": {
        "microphone": "Default (System Standard)",
    },
    "wake_word": {
        "enabled": True,
        "model": "hey_jarvis",
        "threshold": 0.5,
        "no_speech_timeout": 6.0,
        "max_command_seconds": 20.0,
    },
    "dictation": {
        "enabled": True,
        "hotkey": "ctrl+alt",
        "formatting": "instant",  # instant | smart
        "style": "prose",  # prose | code | custom
        "transcribe_mode": "smart",  # smart | verbatim (Gemini batch fallback)
        "prose_prompt": DEFAULT_PROSE_PROMPT,
        "code_prompt": DEFAULT_CODE_PROMPT,
        "custom_prompt": DEFAULT_CUSTOM_PROMPT,
        "dictionary": {},
        "dictionary_disabled": {},
        "learn_corrections": True,
        "restore_clipboard": True,
        "max_seconds": 120.0,
    },
    "memory": {
        "enabled": True,
    },
}

# Model IDs written by older versions that no longer exist or are being shut down.
RETIRED_MODELS = {
    "gemini-2.0-flash": "gemini-3.5-flash-lite",
    "gemini-2.0-flash-lite": "gemini-3.5-flash-lite",
    "gemini-3-pro-preview": "gemini-3.6-flash",
    "gemini-3.1-flash-lite-preview": "gemini-3.5-flash-lite",
    "gemini-3.5-flash": "gemini-3.6-flash",
    "gemini-3.7-flash": "gemini-3.8-flash",
    "gemini-2.5-flash-preview-tts": "gemini-3.8-flash-lite-tts",
    "gemini-2.5-pro-preview-tts": "gemini-3.8-flash-tts",
    "gemini-3.1-flash-tts-preview": "gemini-3.8-flash-lite-tts",
}


def _deep_merge(base: dict, override: dict) -> dict:
    """Returns a copy of `base` with `override` merged in recursively."""
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict) and not key.startswith("dictionary"):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _resolve_path(path: str) -> str:
    """Finds settings.yaml next to the app, including inside a PyInstaller bundle."""
    if os.path.exists(path) or os.path.isabs(path):
        return path
    candidates = [
        os.path.join(os.path.dirname(sys.executable), path),
        os.path.join(getattr(sys, "_MEIPASS", ""), path),
    ]
    for cand in candidates:
        if cand and os.path.exists(cand):
            return cand
    return path


def migrate_legacy(raw: dict) -> dict:
    """
    Converts a settings dict written by Jarvis Flow v2.x (llm/whisper/system
    sections) into the current schema. Unknown keys are dropped; values the
    user customized are carried over.
    """
    if not raw or not any(k in raw for k in ("llm", "whisper", "system")):
        return raw or {}

    llm = raw.get("llm", {}) or {}
    whisper = raw.get("whisper", {}) or {}
    system = raw.get("system", {}) or {}
    out = {k: v for k, v in raw.items() if k in DEFAULTS}

    gemini_key = whisper.get("gemini_api_key") or (llm.get("api_key") if llm.get("provider", "gemini") == "gemini" else "")
    if gemini_key:
        out.setdefault("gemini", {})["api_key"] = gemini_key

    assistant = out.setdefault("assistant", {})
    if llm.get("provider", "gemini") == "gemini" and llm.get("model"):
        assistant["model"] = llm["model"]

    stt = out.setdefault("stt", {})
    mode = whisper.get("mode", "")
    stt["provider"] = "deepgram" if mode.startswith("deepgram") else "gemini"
    if whisper.get("deepgram_api_key"):
        stt["deepgram_api_key"] = whisper["deepgram_api_key"]
    langs = whisper.get("languages") or ["auto"]
    if len(langs) == 1 and langs[0] not in ("auto", None):
        names = {"english": "en-US", "arabic": "ar-SA", "french": "fr-FR", "spanish": "es-ES", "german": "de-DE"}
        stt["language"] = names.get(str(langs[0]).lower(), langs[0])
    if "final_transcript_timeout" in whisper:
        # Old default (0.6s) was too short for Gemini Live and truncated transcripts.
        stt["final_timeout"] = max(2.0, float(whisper["final_transcript_timeout"]))

    audio = out.setdefault("audio", {})
    if system.get("microphone_device"):
        audio["microphone"] = system["microphone_device"]

    wake = out.setdefault("wake_word", {})
    if "ear_enabled" in system:
        wake["enabled"] = bool(system["ear_enabled"])
    if system.get("wake_word"):
        wake["model"] = system["wake_word"]

    dictation = out.setdefault("dictation", {})
    if isinstance(whisper.get("custom_dictionary"), dict):
        # v2's learner stored unrelated rewrites ("new" -> "nude") that corrupt every
        # dictation. Keep only plausible corrections active; park the rest, unchanged,
        # under dictionary_disabled so nothing the user entered is lost.
        from core.learning import plausible_correction

        active, disabled = {}, {}
        for orig, repl in whisper["custom_dictionary"].items():
            o, r = str(orig), str(repl)
            if o.lower() == r.lower() or plausible_correction(o, r):
                active[orig] = repl
            else:
                disabled[orig] = repl
        dictation["dictionary"] = active
        if disabled:
            dictation["dictionary_disabled"] = disabled
            logger.warning(f"Disabled {len(disabled)} suspicious dictionary entries: {disabled}")
    if "auto_dictionary_learning" in whisper:
        dictation["learn_corrections"] = bool(whisper["auto_dictionary_learning"])
    smart = whisper.get("smart_dictation_enabled") and whisper.get("dictation_processing_mode", "Instant") != "Instant"
    dictation["formatting"] = "smart" if smart else "instant"
    style = str(whisper.get("dictation_mode", "Prose")).lower()
    dictation["style"] = "code" if style.startswith("code") else ("custom" if style == "custom" else "prose")
    for old, new in (("dictation_custom_prompt", "custom_prompt"),):
        if whisper.get(old):
            dictation[new] = whisper[old]

    logger.info("Migrated settings from the legacy v2 schema.")
    return out


class Config:
    """Thread-safe settings store with dotted-path access and change notifications."""

    def __init__(self, path: str = DEFAULT_SETTINGS_PATH):
        self.path = _resolve_path(path)
        self._lock = threading.RLock()
        self._callbacks = []
        self.data = copy.deepcopy(DEFAULTS)
        self.reload()

    # ------------------------------------------------------------------ io
    def reload(self):
        """Reads settings from disk (migrating legacy files) and notifies subscribers."""
        raw = {}
        migrated = False
        try:
            if os.path.exists(self.path):
                with open(self.path, "r", encoding="utf-8") as f:
                    raw = yaml.safe_load(f) or {}
        except Exception as e:
            logger.error(f"Could not read {self.path}: {e}. Using defaults.")
            raw = {}

        if any(k in raw for k in ("llm", "whisper", "system")):
            raw = migrate_legacy(raw)
            migrated = True

        with self._lock:
            self.data = _deep_merge(DEFAULTS, raw)
            self._upgrade_retired_models()

        if migrated:
            self.save()
        else:
            self._notify()

    def save(self):
        """Atomically writes settings to disk and notifies subscribers."""
        with self._lock:
            snapshot = copy.deepcopy(self.data)
        try:
            folder = os.path.dirname(self.path)
            if folder:
                os.makedirs(folder, exist_ok=True)
            tmp = f"{self.path}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                yaml.safe_dump(snapshot, f, sort_keys=False, allow_unicode=True)
            os.replace(tmp, self.path)
        except Exception as e:
            logger.error(f"Failed to save settings: {e}")
        self._notify()

    def _upgrade_retired_models(self):
        for path in ("assistant.model", "assistant.fallback_model", "assistant.vision_model", "tts.gemini_model"):
            current = self.get(path)
            if current in RETIRED_MODELS:
                replacement = RETIRED_MODELS[current]
                logger.warning(f"Model '{current}' is retired; using '{replacement}' for {path}.")
                self.set(path, replacement)

    # ------------------------------------------------------------ observers
    def subscribe(self, callback):
        with self._lock:
            if callback not in self._callbacks:
                self._callbacks.append(callback)

    def unsubscribe(self, callback):
        with self._lock:
            if callback in self._callbacks:
                self._callbacks.remove(callback)

    def _notify(self):
        with self._lock:
            callbacks = list(self._callbacks)
        for callback in callbacks:
            try:
                callback()
            except Exception as e:
                logger.error(f"Config subscriber failed: {e}")

    # -------------------------------------------------------------- access
    def get(self, path: str, default=None):
        """Returns the value at a dotted path, e.g. `get("stt.provider")`."""
        with self._lock:
            node = self.data
            for part in path.split("."):
                if not isinstance(node, dict) or part not in node:
                    return default
                node = node[part]
            return copy.deepcopy(node) if isinstance(node, (dict, list)) else node

    def set(self, path: str, value):
        """Sets the value at a dotted path. Call `save()` to persist."""
        with self._lock:
            parts = path.split(".")
            node = self.data
            for part in parts[:-1]:
                node = node.setdefault(part, {})
            node[parts[-1]] = value

    def section(self, name: str) -> dict:
        return self.get(name, {}) or {}

    # ---------------------------------------------------------- shortcuts
    @property
    def gemini_api_key(self) -> str:
        """Gemini key from settings, falling back to GEMINI_API_KEY / GOOGLE_API_KEY."""
        return (
            (self.get("gemini.api_key") or "").strip()
            or os.environ.get("GEMINI_API_KEY", "").strip()
            or os.environ.get("GOOGLE_API_KEY", "").strip()
        )

    @property
    def deepgram_api_key(self) -> str:
        return (self.get("stt.deepgram_api_key") or "").strip() or os.environ.get("DEEPGRAM_API_KEY", "").strip()

    @property
    def custom_dictionary(self) -> dict:
        value = self.get("dictation.dictionary", {})
        return value if isinstance(value, dict) else {}

    @custom_dictionary.setter
    def custom_dictionary(self, value: dict):
        self.set("dictation.dictionary", dict(value or {}))

    @property
    def stt_language(self) -> str | None:
        """BCP-47 language code, or None for automatic detection."""
        lang = (self.get("stt.language") or "auto").strip()
        return None if lang.lower() == "auto" else lang
