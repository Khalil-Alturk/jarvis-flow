"""core.scenarios: trigger matching, lookup and step execution."""

import json
from types import SimpleNamespace

import pytest

from core.scenarios import ScenarioManager
from tests.conftest import FakeBridge, FakeMouth, FakeToolBoxForScenarios


def _manager(tmp_path, scenarios):
    path = tmp_path / "scenarios.json"
    path.write_text(json.dumps({"scenarios": scenarios}), encoding="utf-8")
    return ScenarioManager(str(path))


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    slept = []
    monkeypatch.setattr("core.scenarios.time", SimpleNamespace(sleep=slept.append))
    return slept


# --------------------------------------------------------------------- loading
def test_load_missing_and_corrupt(tmp_path):
    assert ScenarioManager(str(tmp_path / "none.json")).scenarios == []
    bad = tmp_path / "bad.json"
    bad.write_text("{oops", encoding="utf-8")
    assert ScenarioManager(str(bad)).scenarios == []


def test_save_and_reload(tmp_path):
    path = tmp_path / "nested" / "scenarios.json"
    mgr = ScenarioManager(str(path))
    mgr.scenarios = [{"name": "A", "trigger": "go", "steps": []}]
    mgr.save()
    assert ScenarioManager(str(path)).scenarios == mgr.scenarios


def test_save_to_bare_filename(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    mgr = ScenarioManager("scenarios.json")
    mgr.scenarios = [{"name": "A", "trigger": "go", "steps": []}]
    mgr.save()
    assert (tmp_path / "scenarios.json").exists()


# ----------------------------------------------------------------------- match
def test_match_whole_words_only(tmp_path):
    mgr = _manager(tmp_path, [{"name": "T", "trigger": "test", "steps": []}])
    assert mgr.match("run the test now")["name"] == "T"
    assert mgr.match("Test") is not None
    assert mgr.match("what is the latest news") is None
    assert mgr.match("contest results") is None
    assert mgr.match("testing") is None


def test_match_ignores_punctuation_and_case(tmp_path):
    mgr = _manager(tmp_path, [{"name": "M", "trigger": "Good  Morning!", "steps": []}])
    assert mgr.match("hey jarvis, good morning.") is not None
    assert mgr.match("GOOD-MORNING") is not None
    assert mgr.match("good evening") is None


def test_match_longest_trigger_wins(tmp_path):
    mgr = _manager(tmp_path, [
        {"name": "short", "trigger": "open work", "steps": []},
        {"name": "long", "trigger": "open work project files", "steps": []},
        {"name": "mid", "trigger": "work project", "steps": []},
    ])
    assert mgr.match("please open work project files")["name"] == "long"
    assert mgr.match("open work")["name"] == "short"


def test_match_ignores_disabled_and_empty_triggers(tmp_path):
    mgr = _manager(tmp_path, [
        {"name": "off", "trigger": "party", "enabled": False, "steps": []},
        {"name": "blank", "trigger": "", "steps": []},
        {"name": "punct", "trigger": "!!!", "steps": []},
        {"name": "on", "trigger": "party time", "steps": []},
    ])
    assert mgr.match("party") is None
    assert mgr.match("party time")["name"] == "on"
    assert mgr.match("anything at all") is None


def test_match_disabled_longer_trigger_does_not_shadow(tmp_path):
    mgr = _manager(tmp_path, [
        {"name": "off", "trigger": "start my day now", "enabled": False, "steps": []},
        {"name": "on", "trigger": "start my day", "steps": []},
    ])
    assert mgr.match("start my day now")["name"] == "on"


def test_match_unicode_trigger(tmp_path):
    mgr = _manager(tmp_path, [{"name": "ar", "trigger": "صباح الخير", "steps": []}])
    assert mgr.match("صباح الخير يا جارفيس") is not None


# ------------------------------------------------------------------------ find
def test_find_exact_then_partial_case_insensitive(tmp_path):
    mgr = _manager(tmp_path, [{"name": "Morning Routine"}, {"name": "Morning"}, {"name": "Work Setup"}])
    assert mgr.find("morning")["name"] == "Morning"          # exact beats partial
    assert mgr.find("MORNING ROUTINE")["name"] == "Morning Routine"
    assert mgr.find("setup")["name"] == "Work Setup"         # partial
    assert mgr.find("nothing") is None
    assert mgr.find("") is None
    assert mgr.find(None) is None


# --------------------------------------------------------------------- execute
def _run(scenario_steps, toolbox=None, tmp_path=None):
    toolbox = toolbox or FakeToolBoxForScenarios()
    mgr = ScenarioManager("does-not-exist/none.json")
    return mgr.execute({"name": "S", "steps": scenario_steps}, toolbox), toolbox


def test_execute_empty_scenario():
    results, tb = _run([])
    assert results == []
    assert tb.calls == []


def test_execute_speak_uses_mouth_or_skips():
    mouth = FakeMouth()
    results, _ = _run([{"type": "speak", "text": "Hello"}], FakeToolBoxForScenarios(mouth=mouth))
    assert mouth.spoken == ["Hello"]
    assert results == [{"status": "success", "action": "Speak: Hello"}]
    results, _ = _run([{"type": "speak", "text": "Hello"}])  # mouth is None
    assert results[0]["status"] == "success"


def test_execute_wait_sleeps(_no_sleep):
    results, _ = _run([{"type": "wait", "seconds": 2.5}, {"type": "wait"}])
    assert _no_sleep == [2.5, 1.0]
    assert [r["status"] for r in results] == ["success", "success"]
    assert results[0]["action"] == "Wait 2.5s"


def test_execute_wait_bad_value_is_an_error_not_a_crash():
    results, _ = _run([{"type": "wait", "seconds": "soon"}, {"type": "speak", "text": "x"}])
    assert results[0]["status"] == "error"
    assert results[1]["status"] == "success"  # later steps still run


def test_execute_open_app():
    results, tb = _run([{"type": "open_app", "target": "notepad"}])
    assert tb.calls == [("open_app", {"name": "notepad"})]
    assert results == [{"status": "success", "action": "Open app: notepad"}]


@pytest.mark.parametrize("kind,new_tab", [("navigate", False), ("open_tab", True)])
def test_execute_navigate_and_open_tab(kind, new_tab):
    results, tb = _run([{"type": kind, "url": "example.com"}])
    assert tb.calls == [("open_website", {"url": "example.com", "new_tab": new_tab})]
    assert results[0]["action"] == f"{kind}: example.com"


def test_execute_click_and_type_use_bridge():
    bridge = FakeBridge()
    tb = FakeToolBoxForScenarios(bridge=bridge)
    results, _ = _run([
        {"type": "click", "selector": "#go"},
        {"type": "type", "selector": "input", "text": "hi", "submit": True},
        {"type": "type", "selector": "input"},
    ], tb)
    assert bridge.requests == [
        ("click", {"selector": "#go"}),
        ("type", {"selector": "input", "text": "hi", "submit": True}),
        ("type", {"selector": "input", "text": "", "submit": False}),
    ]
    assert all(r["status"] == "success" for r in results)


def test_execute_browser_steps_without_bridge_fail():
    results, _ = _run([{"type": "click", "selector": "#x"}, {"type": "type", "selector": "#y", "text": "t"}])
    assert [r["status"] for r in results] == ["error", "error"]
    assert "Browser bridge unavailable" in results[0]["action"]


def test_execute_bridge_failure_and_exception():
    bridge = FakeBridge()
    bridge.replies["click"] = {"ok": False, "error": "no such element"}
    bridge.replies["type"] = RuntimeError("socket died")
    tb = FakeToolBoxForScenarios(bridge=bridge)
    results, _ = _run([{"type": "click", "selector": "#x"}, {"type": "type", "selector": "#y", "text": "t"}], tb)
    assert results[0] == {"status": "error", "action": "click #x - no such element"}
    assert results[1]["status"] == "error" and "socket died" in results[1]["action"]


@pytest.mark.parametrize("command,expected", [
    ("pause", "play_pause"), ("play", "play_pause"), ("toggle", "play_pause"),
    ("volume up", "volume_up"), ("volume down", "volume_down"),
    ("next", "next"), ("mute", "mute"), ("volume_up", "volume_up"),
])
def test_execute_media_control_legacy_commands(command, expected):
    results, tb = _run([{"type": "media_control", "command": command}])
    assert tb.calls == [("media_control", {"action": expected})]
    assert results[0]["status"] == "success"


def test_execute_media_control_default_command():
    _, tb = _run([{"type": "media_control"}])
    assert tb.calls == [("media_control", {"action": "play_pause"})]


def test_execute_keys():
    results, tb = _run([{"type": "keys", "keys": "ctrl+s"}])
    assert tb.calls == [("press_keys", {"keys": "ctrl+s"})]
    assert results[0]["action"] == "Keys: ctrl+s"


def test_execute_tool_error_is_reported_and_execution_continues():
    tb = FakeToolBoxForScenarios()
    tb.outcomes["open_app"] = {"error": "I couldn't find that app"}
    results, _ = _run([{"type": "open_app", "target": "nope"}, {"type": "keys", "keys": "enter"}], tb)
    assert results[0] == {"status": "error", "action": "Open app: nope - I couldn't find that app"}
    assert results[1]["status"] == "success"
    assert len(tb.calls) == 2


def test_execute_toolbox_exception_is_caught():
    tb = FakeToolBoxForScenarios()
    tb.outcomes["press_keys"] = RuntimeError("kaboom")
    results, _ = _run([{"type": "keys", "keys": "x"}], tb)
    assert results[0]["status"] == "error" and "kaboom" in results[0]["action"]


def test_execute_unknown_step_type():
    results, _ = _run([{"type": "teleport"}, {}])
    assert results[0]["status"] == "error" and "Unknown step type teleport" in results[0]["action"]
    assert results[1]["status"] == "error"


def test_execute_returns_one_result_per_step_in_order():
    steps = [{"type": "speak", "text": "a"}, {"type": "wait", "seconds": 0}, {"type": "keys", "keys": "enter"},
             {"type": "nope"}]
    results, _ = _run(steps)
    assert len(results) == 4
    assert [r["status"] for r in results] == ["success", "success", "success", "error"]
