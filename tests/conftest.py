"""Shared fakes and fixtures for the offline core test-suite."""

import threading
from types import SimpleNamespace

import pytest

from core import gemini_client
from core.config_loader import Config
from core.hands import ActionError
from core.state import AppState


# --------------------------------------------------------------------- autouse
@pytest.fixture(autouse=True)
def _isolation(monkeypatch):
    """No sounds, no stale thinking-model cache, no leaked API keys."""
    monkeypatch.setattr("core.sound_fx.play_sound", lambda *_a, **_k: None)
    gemini_client._no_thinking_models.clear()
    for var in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "DEEPGRAM_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    yield
    gemini_client._no_thinking_models.clear()


# ------------------------------------------------------------------------ fakes
class FakeMouth:
    def __init__(self):
        self.spoken = []
        self.stopped = 0

    def speak(self, text, interrupt=False):
        self.spoken.append(text)

    def stop(self):
        self.stopped += 1


class FakeHands:
    """Records every call; nothing touches the OS."""

    def __init__(self):
        self.calls = []
        self.raise_on = {}  # method name -> exception

    def _rec(self, name, *args, **kwargs):
        self.calls.append((name, args, kwargs))
        if name in self.raise_on:
            raise self.raise_on[name]
        return f"{name} ok"

    def open_app(self, name):
        return self._rec("open_app", name)

    def open_url(self, url):
        return self._rec("open_url", url)

    def media_key(self, action, times=1):
        return self._rec("media_key", action, times)

    def window_action(self, action, query=""):
        return self._rec("window_action", action, query)

    def list_windows(self):
        return self._rec("list_windows")

    def paste_text(self, text, restore_clipboard=True):
        return self._rec("paste_text", text, restore_clipboard)

    def press_keys(self, combo):
        return self._rec("press_keys", combo)

    def click_at(self, x, y, double=False):
        return self._rec("click_at", x, y, double)


class FakeTimers:
    def __init__(self):
        self.items = []

    def start_timer(self, seconds, label=""):
        item = SimpleNamespace(seconds=seconds, label=label or "Timer", describe=lambda: f"Timer '{label}': {int(seconds)}s left")
        self.items.append(item)
        return item

    def set_alarm(self, hour, minute, label=""):
        item = SimpleNamespace(hour=hour, minute=minute, label=label or "Alarm",
                               describe=lambda: f"Alarm '{label or 'Alarm'}' at {hour}:{minute:02d}")
        self.items.append(item)
        return item

    def cancel(self, query=""):
        q = (query or "").lower()
        gone = [i for i in self.items if not q or q in i.label.lower()]
        self.items = [i for i in self.items if i not in gone]
        return [i.label for i in gone]

    def list(self):
        return [i.describe() for i in self.items]


class FakeBridge:
    def __init__(self, connected=True):
        self.connected = connected
        self.requests = []
        self.replies = {}  # op -> reply dict
        self.default_reply = {"ok": True, "result": "bridge-result"}

    def is_connected(self):
        return self.connected

    def request(self, op, params=None, timeout=None):
        self.requests.append((op, params))
        reply = self.replies.get(op, self.default_reply)
        if isinstance(reply, Exception):
            raise reply
        return reply


class FakeVision:
    def __init__(self, point=(10, 20)):
        self.point = point
        self.questions = []

    def look(self, question):
        self.questions.append(question)
        return f"I see: {question}"

    def locate(self, target):
        return self.point


class FakeToolBoxForScenarios:
    """Records `.call(name, args)`; outcomes can be scripted per tool name."""

    def __init__(self, bridge=None, mouth=None):
        self.calls = []
        self.outcomes = {}
        self.mouth = mouth
        self.bridge = bridge

    def call(self, name, args=None):
        self.calls.append((name, args))
        out = self.outcomes.get(name, {"result": "Done."})
        if isinstance(out, Exception):
            raise out
        return out


# --------------------------------------------------------------------- fixtures
@pytest.fixture
def mouth():
    return FakeMouth()


@pytest.fixture
def hands():
    return FakeHands()


@pytest.fixture
def timers():
    return FakeTimers()


@pytest.fixture
def bridge():
    return FakeBridge(connected=False)


@pytest.fixture
def app_state():
    return AppState()


@pytest.fixture
def config(tmp_path):
    cfg = Config(str(tmp_path / "settings.yaml"))
    cfg.set("gemini.api_key", "test-key")
    return cfg


class ScriptedGenerate:
    """Replacement for `generate_content`: pops scripted responses (or raises them)."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, api_key, model, contents, config=None, **kwargs):
        # Snapshot because Brain keeps appending to the same list.
        self.calls.append(SimpleNamespace(api_key=api_key, model=model, contents=list(contents) if isinstance(contents, list) else contents,
                                          config=config, kwargs=kwargs))
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture
def scripted():
    return ScriptedGenerate
