"""
Smart Jarvis - Local text formatting
------------------------------------
Deterministic, instant post-processing applied to every dictation:
snippet expansion (say a trigger phrase, paste a saved block of text),
custom dictionary replacements, whitespace cleanup and capitalization.

Note: v2 also dropped transcripts like "thank you" / "yeah" / "bye" as
"Whisper hallucinations". With Gemini/Deepgram that filter only deleted
things the user really said, so it is gone.
"""

import json
import logging
import os
import re
import string

logger = logging.getLogger(__name__)

_NO_CAPITALIZE = ("http", "www.", "git ", "cd ", "pip ", "npm ", "npx ", "python ", "ls ", "./")


def apply_dictionary(text: str, dictionary: dict) -> str:
    """Whole-word, case-insensitive replacements (literal matching for entries with symbols)."""
    for original, replacement in (dictionary or {}).items():
        if not original or not replacement:
            continue
        if re.fullmatch(r"\w+", str(original)):
            pattern = re.compile(r"\b" + re.escape(str(original)) + r"\b", re.IGNORECASE)
        else:
            pattern = re.compile(re.escape(str(original)), re.IGNORECASE)
        text = pattern.sub(lambda _m, r=str(replacement): r, text)
    return text


class LocalFormatter:
    def __init__(self, config=None, snippets_path: str = os.path.join("config", "snippets.json")):
        self.config = config
        self.snippets_path = snippets_path
        self._snippets: dict = {}
        self._mtime = 0.0

    def snippets(self) -> dict:
        try:
            mtime = os.path.getmtime(self.snippets_path)
        except OSError:
            return {}
        if mtime != self._mtime:
            try:
                with open(self.snippets_path, "r", encoding="utf-8") as f:
                    self._snippets = {k.lower().strip(): v for k, v in json.load(f).items()}
                self._mtime = mtime
            except Exception as e:
                logger.error(f"Could not read snippets: {e}")
        return self._snippets

    def format(self, raw_text: str) -> str:
        text = (raw_text or "").strip()
        if not text:
            return ""
        key = text.lower().rstrip(string.punctuation).strip()
        snippets = self.snippets()
        if key in snippets:
            return snippets[key]
        if self.config is not None:
            text = apply_dictionary(text, self.config.custom_dictionary)
        text = re.sub(r"\s+", " ", text).strip()
        if text and text[0].islower() and not text.lower().startswith(_NO_CAPITALIZE):
            text = text[0].upper() + text[1:]
        return text

    # v2 name, kept for compatibility
    format_instant = format
