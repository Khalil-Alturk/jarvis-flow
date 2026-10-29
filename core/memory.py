"""
Smart Jarvis - Long-term memory
-------------------------------
A small, local, persistent store of facts the user asked Jarvis to remember
("my wife's name is Sara", "I prefer Celsius"). Facts are injected into the
assistant's system prompt, so no vector database is needed for the handful
of facts a personal assistant accumulates.

Stored in `config/memory.json`. Writes are atomic.
"""

import json
import logging
import os
import threading
import time

logger = logging.getLogger(__name__)

MAX_FACTS = 200


class Memory:
    def __init__(self, path: str = os.path.join("config", "memory.json")):
        self.path = path
        self._lock = threading.Lock()
        self._facts: list[dict] = []
        self._load()

    def _load(self):
        try:
            if os.path.exists(self.path):
                with open(self.path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self._facts = [f for f in data.get("facts", []) if isinstance(f, dict) and f.get("text")]
        except Exception as e:
            logger.error(f"Could not read memory file: {e}")
            self._facts = []

    def _save(self):
        tmp = f"{self.path}.tmp"
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"facts": self._facts}, f, indent=2, ensure_ascii=False)
            os.replace(tmp, self.path)
        except Exception as e:
            logger.error(f"Could not save memory file: {e}")

    def remember(self, text: str) -> bool:
        text = " ".join((text or "").split())
        if not text:
            return False
        with self._lock:
            if any(f["text"].lower() == text.lower() for f in self._facts):
                return False
            self._facts.append({"text": text, "created": time.time()})
            self._facts = self._facts[-MAX_FACTS:]
            self._save()
        logger.info(f"Remembered: {text}")
        return True

    def forget(self, query: str) -> list[str]:
        """Removes facts containing `query` (case-insensitive). Returns what was removed."""
        query = (query or "").lower().strip()
        if not query:
            return []
        with self._lock:
            removed = [f["text"] for f in self._facts if query in f["text"].lower()]
            if removed:
                self._facts = [f for f in self._facts if query not in f["text"].lower()]
                self._save()
        return removed

    def facts(self) -> list[str]:
        with self._lock:
            return [f["text"] for f in self._facts]

    def clear(self):
        with self._lock:
            self._facts = []
            self._save()
