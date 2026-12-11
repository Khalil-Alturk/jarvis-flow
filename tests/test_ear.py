"""core.ear: lazy wake word loading, live on/off toggling, and UI sync."""

import sys
import threading
import time
import types

import numpy as np
import pytest

from core.audio import AudioHub, BLOCK_SAMPLES
from core.ear import Ear
from gui.dashboard import DashboardPage
from gui.settings_tabs.general import GeneralTab


# ---------------------------------------------------------------------- fakes
class FakeWakeModel:
    def __init__(self, score: float = 0.0):
        self.score = score
        self.predictions = 0
        self.resets = 0
        self.predicted_event = threading.Event()
        self.reset_event = threading.Event()

    def predict(self, samples):
        self.predictions += 1
        self.predicted_event.set()
        return {"hey_jarvis": self.score}

    def reset(self):
        self.resets += 1
        self.reset_event.set()


class FakeSession:
    def __init__(self, text="open chrome"):
        self.text = text
        self.error = None
        self.on_speech_end = None
        self.audio = []
        self.closed = False

    def send_audio(self, pcm):
        self.audio.append(pcm)
        if self.on_speech_end and len(self.audio) >= 2:
            self.on_speech_end()

    def finish(self, timeout=3.0):
        return self.text

    def close(self):
        self.closed = True


class FakeSTT:
    provider = "gemini"

    def __init__(self, session=None):
        self.session = session

    def create_stream(self):
        return self.session

    def transcribe(self, pcm):
        return ""


class FakeBrain:
    def __init__(self):
        self.commands = []
        self.done = threading.Event()

    def process_command(self, text):
        self.commands.append(text)
        self.done.set()
        return "ok"


def _install_fake_openwakeword(monkeypatch, factory):
    """Installs a fake openwakeword package into sys.modules."""
    oww = types.ModuleType("openwakeword")
    oww_model = types.ModuleType("openwakeword.model")
    oww_utils = types.ModuleType("openwakeword.utils")

    def fake_model_ctor(wakeword_models, inference_framework="onnx"):
        return factory(wakeword_models[0])

    oww_model.Model = fake_model_ctor
    oww_utils.download_models = lambda model_names=None: None
    oww.model = oww_model
    oww.utils = oww_utils
    monkeypatch.setitem(sys.modules, "openwakeword", oww)
    monkeypatch.setitem(sys.modules, "openwakeword.model", oww_model)
    monkeypatch.setitem(sys.modules, "openwakeword.utils", oww_utils)


def _wait_until(predicate, timeout: float = 2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def _pcm_block(amplitude: int = 5000) -> bytes:
    return np.full(BLOCK_SAMPLES, amplitude, dtype=np.int16).tobytes()


# ------------------------------------------------------------------ Ear tests
def test_disabled_at_startup_skips_model_load_and_audio_subscription(monkeypatch, config, app_state):
    loads = []
    _install_fake_openwakeword(monkeypatch, lambda name: (loads.append(name), FakeWakeModel())[1])
    config.set("wake_word.enabled", False)

    hub = AudioHub()
    ear = Ear(config, hub, FakeSTT(), FakeBrain(), app_state)
    ear.start()
    try:
        time.sleep(0.05)
        assert loads == []
        assert ear.model is None
        assert not ear.is_listening_for_wake_word
        assert not ear.is_loading
        assert len(hub._subscribers) == 0
    finally:
        ear.stop()


def test_manual_trigger_still_works_when_wake_word_disabled(monkeypatch, config, app_state):
    monkeypatch.setattr("core.cursor_fx.set_cursor_listening", lambda: None)
    monkeypatch.setattr("core.cursor_fx.restore_cursor", lambda: None)
    loads = []
    _install_fake_openwakeword(monkeypatch, lambda name: (loads.append(name), FakeWakeModel())[1])
    config.set("wake_word.enabled", False)

    hub = AudioHub()
    brain = FakeBrain()
    stt = FakeSTT(FakeSession("what time is it"))
    ear = Ear(config, hub, stt, brain, app_state)
    ear.start()
    try:
        ear.trigger()
        assert _wait_until(lambda: len(hub._subscribers) == 1)
        block = _pcm_block(8000)
        for _ in range(3):
            hub._publish(block, np.frombuffer(block, dtype=np.int16))
        assert brain.done.wait(timeout=2.0)
        assert brain.commands == ["what time is it"]
        assert loads == []
    finally:
        ear.stop()


def test_enable_at_runtime_loads_lazily_and_detects_wake_word(monkeypatch, config, app_state):
    loads = []
    models = {}

    def make_model(name):
        loads.append(name)
        m = FakeWakeModel(score=0.9)
        models[name] = m
        return m

    _install_fake_openwakeword(monkeypatch, make_model)
    config.set("wake_word.enabled", False)

    hub = AudioHub()
    ear = Ear(config, hub, FakeSTT(), FakeBrain(), app_state)
    triggered = threading.Event()
    monkeypatch.setattr(ear, "trigger", triggered.set)

    ear.start()
    try:
        assert loads == []
        assert not ear.is_listening_for_wake_word

        # Turn wake word ON at runtime.
        config.set("wake_word.enabled", True)
        config.save()

        assert _wait_until(lambda: ear.model is not None)
        assert loads == ["hey_jarvis"]
        assert ear.is_listening_for_wake_word
        assert len(hub._subscribers) == 1

        block = _pcm_block(1000)
        hub._publish(block, np.frombuffer(block, dtype=np.int16))
        assert triggered.wait(timeout=2.0)
        assert models["hey_jarvis"].resets >= 1
    finally:
        ear.stop()


def test_disable_stops_listening_and_reenable_reuses_loaded_model(monkeypatch, config, app_state):
    loads = []
    model = FakeWakeModel(score=0.1)

    def make_model(name):
        loads.append(name)
        return model

    _install_fake_openwakeword(monkeypatch, make_model)
    config.set("wake_word.enabled", True)

    hub = AudioHub()
    ear = Ear(config, hub, FakeSTT(), FakeBrain(), app_state)
    ear.start()
    try:
        assert _wait_until(lambda: ear.model is not None)
        assert loads == ["hey_jarvis"]
        assert ear.is_listening_for_wake_word

        # Disable wake word: must unsubscribe, stop loop, reset model, ignore audio.
        config.set("wake_word.enabled", False)
        config.save()

        assert not ear.is_listening_for_wake_word
        assert len(hub._subscribers) == 0
        assert _wait_until(lambda: ear._loop_thread is None)
        assert model.reset_event.wait(timeout=2.0)

        before = model.predictions
        block = _pcm_block(1000)
        hub._publish(block, np.frombuffer(block, dtype=np.int16))
        time.sleep(0.05)
        assert model.predictions == before

        # Re-enable: should subscribe and run predictions immediately without reloading model.
        model.predicted_event.clear()
        config.set("wake_word.enabled", True)
        config.save()

        assert ear.is_listening_for_wake_word
        assert len(hub._subscribers) == 1
        hub._publish(block, np.frombuffer(block, dtype=np.int16))
        assert model.predicted_event.wait(timeout=2.0)
        assert loads == ["hey_jarvis"]
    finally:
        ear.stop()


def test_model_switch_loads_new_model_and_failed_load_retries_after_toggle(monkeypatch, config, app_state):
    attempts = []
    should_fail = {"flag": True}

    def make_model(name):
        attempts.append(name)
        if should_fail["flag"]:
            raise RuntimeError("boom")
        return FakeWakeModel(score=0.0)

    _install_fake_openwakeword(monkeypatch, make_model)
    events = []
    app_state.subscribe_events(lambda kind, msg, data: events.append((kind, msg)))
    config.set("wake_word.enabled", True)

    hub = AudioHub()
    ear = Ear(config, hub, FakeSTT(), FakeBrain(), app_state)
    ear.start()
    try:
        assert _wait_until(lambda: len(attempts) == 1 and not ear.is_loading and any(kind == "error" for kind, _ in events))

        # Unrelated config save should not re-attempt the failed model load.
        config.set("tts.volume", 80)
        config.save()
        time.sleep(0.05)
        assert attempts == ["hey_jarvis"]

        # Toggling off and back on retries loading.
        should_fail["flag"] = False
        config.set("wake_word.enabled", False)
        config.save()
        config.set("wake_word.enabled", True)
        config.save()
        assert _wait_until(lambda: ear.model is not None)
        assert attempts == ["hey_jarvis", "hey_jarvis"]
        assert ear.model_name == "hey_jarvis"

        # Switching wake word model loads the new model.
        config.set("wake_word.model", "alexa")
        config.save()
        assert _wait_until(lambda: ear.model_name == "alexa")
        assert attempts == ["hey_jarvis", "hey_jarvis", "alexa"]
    finally:
        ear.stop()


def test_stop_unsubscribes_from_config_and_audio(monkeypatch, config, app_state):
    _install_fake_openwakeword(monkeypatch, lambda name: FakeWakeModel())
    hub = AudioHub()
    ear = Ear(config, hub, FakeSTT(), FakeBrain(), app_state)
    ear.start()
    assert _wait_until(lambda: ear.model is not None)
    ear.stop()
    assert len(hub._subscribers) == 0
    assert ear._on_config_change not in config._callbacks


# ------------------------------------------------------- Dashboard/Settings sync
class _DummyVar:
    def __init__(self, value=False):
        self._v = value

    def get(self):
        return self._v

    def set(self, value):
        self._v = value


class _DummyWidget:
    def __init__(self):
        self.configured = {}

    def configure(self, **kw):
        self.configured.update(kw)


def test_dashboard_toggle_and_general_tab_stay_in_sync(config):
    ear = types.SimpleNamespace(is_loading=False)
    jarvis = types.SimpleNamespace(config=config, ear=ear)

    # Lightweight DashboardPage instance without spawning a Tk window.
    dash = DashboardPage.__new__(DashboardPage)
    dash.jarvis = jarvis
    dash.wake_var = _DummyVar(True)
    dash.ind_wake = _DummyWidget()
    dash.wake_hint = _DummyWidget()

    # Lightweight GeneralTab instance without spawning a Tk window.
    tab = GeneralTab.__new__(GeneralTab)
    tab.config = config
    tab.wake_enabled = types.SimpleNamespace(var=_DummyVar(True))
    tab._last_wake_enabled = True

    # 1. User toggles wake word OFF from Dashboard.
    dash.wake_var.set(False)
    DashboardPage._toggle_wake_word(dash)
    assert config.get("wake_word.enabled") is False

    DashboardPage._refresh_wake_status(dash)
    assert "off" in dash.ind_wake.configured["text"].lower()
    assert "Dictation only" in dash.wake_hint.configured["text"]

    # GeneralTab syncs to False so saving another Settings tab will not clobber it.
    GeneralTab._sync_wake_enabled(tab)
    assert tab.wake_enabled.var.get() is False

    # 2. User manually unchecks/checks in GeneralTab without saving; unrelated config change keeps unsaved edit.
    tab.wake_enabled.var.set(True)
    config.set("tts.volume", 75)
    GeneralTab._sync_wake_enabled(tab)
    assert tab.wake_enabled.var.get() is True

    # 3. User saves wake_word.enabled = True from Settings -> Dashboard switch and status update.
    config.set("wake_word.enabled", True)
    config.save()
    ear.is_loading = True
    DashboardPage._refresh_wake_status(dash)
    assert dash.wake_var.get() is True
    assert "loading" in dash.ind_wake.configured["text"].lower()

    ear.is_loading = False
    DashboardPage._refresh_wake_status(dash)
    assert "on (hey_jarvis)" in dash.ind_wake.configured["text"]
