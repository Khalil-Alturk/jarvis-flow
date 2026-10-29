"""core.tools: ToolBox registry, call() error mapping, builtin handlers, plugins."""

import textwrap

import pytest
from google.genai import types

from core.hands import ActionError
from core.memory import Memory
from core.scenarios import ScenarioManager
from core.tools import ToolBox
from tests.conftest import FakeBridge, FakeHands, FakeTimers, FakeVision


@pytest.fixture
def memory(tmp_path):
    return Memory(str(tmp_path / "memory.json"))


@pytest.fixture
def box(hands, timers, memory):
    return ToolBox(hands, timers, memory)


@pytest.fixture
def full_box(hands, timers, memory, mouth, tmp_path):
    scenarios = ScenarioManager(str(tmp_path / "sc.json"))
    scenarios.scenarios = [{"name": "Morning", "trigger": "morning", "steps": [{"type": "open_app", "target": "notepad"}]},
                           {"name": "Broken", "trigger": "broken", "steps": [{"type": "nope"}]}]
    bridge = FakeBridge(connected=False)
    return ToolBox(hands, timers, memory, bridge=bridge, vision=FakeVision(), scenarios=scenarios, mouth=mouth)


# ---------------------------------------------------------------- declarations
def test_declarations_valid_and_unique(full_box):
    decls = full_box.declarations()
    assert decls and all(isinstance(d, types.FunctionDeclaration) for d in decls)
    names = [d.name for d in decls]
    assert len(names) == len(set(names))
    assert names == full_box.names()
    for d in decls:
        assert d.description
        schema = d.parameters_json_schema
        assert schema["type"] == "object" and "properties" in schema
        assert set(schema["required"]) <= set(schema["properties"])


def test_declarations_serialize_in_a_generate_config(full_box):
    cfg = types.GenerateContentConfig(tools=[types.Tool(function_declarations=full_box.declarations())])
    dumped = cfg.model_dump(exclude_none=True)
    assert len(dumped["tools"][0]["function_declarations"]) == len(full_box.names())


def test_optional_tools_depend_on_collaborators(box, full_box):
    base = set(box.names())
    assert {"open_app", "web_search", "media_control", "set_timer", "set_alarm", "remember", "forget"} <= base
    assert not base & {"look_at_screen", "click_on_screen", "run_scenario", "browser_get_page"}
    extra = set(full_box.names()) - base
    assert extra == {"look_at_screen", "click_on_screen", "run_scenario", "browser_get_page", "browser_click",
                     "browser_type", "browser_scroll", "browser_read", "browser_tabs"}


def test_media_enum_matches_hands(full_box):
    media = next(d for d in full_box.declarations() if d.name == "media_control")
    enum = media.parameters_json_schema["properties"]["action"]["enum"]
    assert {"play_pause", "next", "previous", "volume_up", "volume_down", "mute"} <= set(enum)


# ------------------------------------------------------------------------ call
def test_call_unknown_tool(box):
    assert box.call("does_not_exist") == {"error": "Unknown tool does_not_exist."}


def test_call_returns_result_and_default_done(box, hands):
    assert box.call("open_app", {"name": "notepad"}) == {"result": "open_app ok"}
    box.add("quiet", "returns None", {"type": "object", "properties": {}}, lambda: None)
    assert box.call("quiet") == {"result": "Done."}
    assert box.call("quiet", None) == {"result": "Done."}


def test_call_maps_action_error(box, hands):
    hands.raise_on["open_app"] = ActionError("I couldn't find Foo.")
    assert box.call("open_app", {"name": "foo"}) == {"error": "I couldn't find Foo."}


def test_call_maps_type_error_for_bad_args(box):
    out = box.call("open_app", {"wrong_arg": 1})
    assert "error" in out and out["error"].startswith("Bad arguments for open_app")
    out = box.call("open_app", {})
    assert out["error"].startswith("Bad arguments for open_app")


def test_call_maps_generic_exception(box, hands):
    hands.raise_on["list_windows"] = RuntimeError("COM exploded")
    out = box.call("list_windows")
    assert out == {"error": "list_windows failed: COM exploded"}


def test_call_never_raises_for_model_supplied_garbage(box):
    assert "error" in box.call("set_timer", {"seconds": "abc"})
    assert "error" in box.call("set_timer", {"seconds": None})


def test_call_type_error_inside_handler_is_reported_as_bad_arguments(box):
    # A TypeError from deep inside a handler is indistinguishable from a signature error; still no crash.
    box.add("buggy", "", {"type": "object", "properties": {}}, lambda: 1 + "a")
    assert box.call("buggy")["error"].startswith("Bad arguments for buggy")


# ---------------------------------------------------------------- simple tools
def test_media_and_window_tools_forward_to_hands(box, hands):
    box.call("media_control", {"action": "volume_up", "times": 3})
    box.call("window_control", {"action": "minimize"})
    box.call("window_control", {"action": "focus", "window": "chrome"})
    box.call("press_keys", {"keys": "ctrl+s"})
    box.call("type_text", {"text": "hello"})
    assert hands.calls == [
        ("media_key", ("volume_up", 3), {}),
        ("window_action", ("minimize", ""), {}),
        ("window_action", ("focus", "chrome"), {}),
        ("press_keys", ("ctrl+s",), {}),
        ("paste_text", ("hello", True), {}),
    ]


# ------------------------------------------------------------------ web search
@pytest.mark.parametrize("site,prefix", [
    ("", "https://www.google.com/search?q="),
    ("google", "https://www.google.com/search?q="),
    ("youtube", "https://www.youtube.com/results?search_query="),
    ("YouTube", "https://www.youtube.com/results?search_query="),
    ("maps", "https://www.google.com/maps/search/"),
    ("google maps", "https://www.google.com/maps/search/"),
    ("images", "https://www.google.com/search?tbm=isch&q="),
])
def test_web_search_urls_without_bridge(box, hands, site, prefix):
    out = box.call("web_search", {"query": "cats & dogs?", "site": site})
    assert out == {"result": "Searched for cats & dogs?."}
    assert hands.calls == [("open_url", (f"{prefix}cats+%26+dogs%3F",), {})]


def test_web_search_without_site_argument(box, hands):
    box.call("web_search", {"query": "hello world"})
    assert hands.calls[0][1] == ("https://www.google.com/search?q=hello+world",)


def test_web_search_uses_bridge_when_connected(full_box, hands):
    full_box.bridge.connected = True
    out = full_box.call("web_search", {"query": "jazz", "site": "youtube"})
    assert "error" not in out
    assert full_box.bridge.requests == [("open_tab", {"url": "https://www.youtube.com/results?search_query=jazz"})]
    assert hands.calls == []


def test_open_website_bridge_failure_falls_back_to_hands(full_box, hands):
    full_box.bridge.connected = True
    full_box.bridge.replies["open_tab"] = {"ok": False, "error": "tab refused"}
    full_box.call("open_website", {"url": "example.com"})
    assert hands.calls == [("open_url", ("example.com",), {})]


def test_open_website_new_tab_false_navigates(full_box):
    full_box.bridge.connected = True
    out = full_box.call("open_website", {"url": "example.com", "new_tab": False})
    assert out == {"result": "Opened example.com."}
    assert full_box.bridge.requests == [("navigate", {"url": "example.com"})]


def test_open_website_disconnected_bridge_uses_hands(full_box, hands):
    full_box.call("open_website", {"url": "example.com"})
    assert full_box.bridge.requests == []
    assert hands.calls == [("open_url", ("example.com",), {})]


# ---------------------------------------------------------------------- timers
def test_set_timer_and_list_and_cancel(box, timers):
    out = box.call("set_timer", {"seconds": 90, "label": "tea"})
    assert out["result"].startswith("Timer set: Timer 'tea'")
    assert box.call("list_timers")["result"] == ["Timer 'tea': 90s left"]
    assert box.call("cancel_timers", {"query": "tea"}) == {"result": "Cancelled: tea."}
    assert box.call("cancel_timers", {"query": "tea"}) == {"result": "No matching timers."}
    assert box.call("list_timers") == {"result": "No active timers."}
    assert box.call("cancel_timers") == {"result": "No matching timers."}


@pytest.mark.parametrize("value,hour,minute", [("07:30", 7, 30), ("0:00", 0, 0), ("23:59", 23, 59), (" 15:00 ", 15, 0), ("9:05", 9, 5), ("18", None, None)])
def test_set_alarm_accepts_valid_times(box, timers, value, hour, minute):
    out = box.call("set_alarm", {"time": value, "label": "x"})
    if hour is None:
        assert "error" in out and "not a valid 24-hour time" in out["error"]
        return
    assert "error" not in out
    assert (timers.items[-1].hour, timers.items[-1].minute) == (hour, minute)


@pytest.mark.parametrize("value", ["24:00", "12:60", "-1:30", "ab:cd", "", "7pm", "noon", "12:"])
def test_set_alarm_rejects_invalid_times(box, timers, value):
    out = box.call("set_alarm", {"time": value})
    assert "error" in out and "not a valid 24-hour time" in out["error"]
    assert timers.items == []


def test_set_alarm_ignores_seconds_component(box, timers):
    assert "error" not in box.call("set_alarm", {"time": "07:30:45"})
    assert (timers.items[-1].hour, timers.items[-1].minute) == (7, 30)


# ---------------------------------------------------------------------- memory
def test_remember_and_forget_tools(box, memory):
    assert box.call("remember", {"fact": "My dog is Max"}) == {"result": "Saved."}
    assert box.call("remember", {"fact": "my dog is max"}) == {"result": "I already knew that."}
    assert box.call("forget", {"query": "cat"}) == {"result": "Nothing matched."}
    assert box.call("forget", {"query": "dog"}) == {"result": "Forgot 1 fact(s)."}
    assert memory.facts() == []


# -------------------------------------------------------------- vision / bridge
def test_look_and_click_on_screen(full_box, hands):
    assert full_box.call("look_at_screen", {"question": "what is this"}) == {"result": "I see: what is this"}
    full_box.call("click_on_screen", {"target": "send", "double_click": True})
    assert hands.calls == [("click_at", (10, 20, True), {})]


def test_click_on_screen_target_not_found(full_box, hands):
    full_box.vision.point = None
    out = full_box.call("click_on_screen", {"target": "ghost button"})
    assert out == {"error": "I couldn't see ghost button on the screen."}
    assert hands.calls == []


def test_browser_tools_map_to_bridge_ops(full_box):
    b = full_box.bridge
    full_box.call("browser_get_page")
    full_box.call("browser_click", {"ref": 4})
    full_box.call("browser_type", {"text": "hi", "ref": 2, "submit": True})
    full_box.call("browser_type", {"text": "no ref"})
    full_box.call("browser_scroll", {"direction": "down"})
    full_box.call("browser_read")
    for action in ("list", "close", "back", "forward", "reload"):
        full_box.call("browser_tabs", {"action": action})
    full_box.call("browser_tabs", {"action": "switch", "query": "docs"})
    assert b.requests == [
        ("get_page", {}),
        ("click", {"ref": 4}),
        ("type", {"ref": 2, "text": "hi", "submit": True}),
        ("type", {"text": "no ref", "submit": False}),
        ("scroll", {"direction": "down"}),
        ("read_text", {}),
        ("list_tabs", {}), ("close_tab", {}), ("go_back", {}), ("go_forward", {}), ("reload", {}),
        ("switch_tab", {"query": "docs"}),
    ]


def test_browser_tool_error_and_unknown_tab_action(full_box):
    full_box.bridge.replies["get_page"] = {"ok": False, "error": "Browser extension isn't connected."}
    assert full_box.call("browser_get_page") == {"error": "Browser extension isn't connected."}
    full_box.bridge.replies["click"] = {"ok": False}
    assert full_box.call("browser_click", {"ref": 1}) == {"error": "Browser action click failed."}
    assert "Unknown tab action" in full_box.call("browser_tabs", {"action": "explode"})["error"]


def test_browser_tool_returns_result_payload(full_box):
    full_box.bridge.replies["read_text"] = {"ok": True, "result": {"text": "page"}}
    assert full_box.call("browser_read") == {"result": {"text": "page"}}


# ------------------------------------------------------------------- scenarios
def test_run_scenario_tool(full_box, hands):
    assert full_box.call("run_scenario", {"name": "morning"}) == {"result": "Ran Morning."}
    assert hands.calls == [("open_app", ("notepad",), {})]
    out = full_box.call("run_scenario", {"name": "broken"})
    assert out == {"result": "Ran Broken. 1 step(s) failed."}
    assert full_box.call("run_scenario", {"name": "zzz"}) == {"error": "There's no scenario called zzz."}


# --------------------------------------------------------------------- plugins
def _plugin(folder, name, body):
    (folder / name).write_text(textwrap.dedent(body), encoding="utf-8")


def test_plugin_registers_tool_and_works(box, tmp_path):
    folder = tmp_path / "plugins"
    folder.mkdir()
    _plugin(folder, "dice.py", """
        from core.hands import ActionError

        def register(toolbox):
            def roll(sides: int = 6):
                if sides < 2:
                    raise ActionError("too few sides")
                return f"rolled {sides}"
            toolbox.add("roll", "Roll a die.", {"type": "object", "properties": {"sides": {"type": "integer"}}}, roll)
    """)
    box.load_plugins(str(folder))
    assert "roll" in box.names()
    assert box.call("roll", {"sides": 20}) == {"result": "rolled 20"}
    assert box.call("roll", {"sides": 1}) == {"error": "too few sides"}
    assert any(d.name == "roll" for d in box.declarations())


def test_broken_plugin_is_skipped_but_others_load(box, tmp_path):
    folder = tmp_path / "plugins"
    folder.mkdir()
    _plugin(folder, "a_syntax.py", "def register(toolbox:\n")
    _plugin(folder, "b_raises_on_import.py", "raise RuntimeError('nope')\n")
    _plugin(folder, "c_register_raises.py", "def register(toolbox):\n    raise ValueError('bad register')\n")
    _plugin(folder, "d_no_register.py", "X = 1\n")
    _plugin(folder, "_private.py", "def register(toolbox):\n    toolbox.add('private', 'x', {'type':'object','properties':{}}, lambda: 1)\n")
    _plugin(folder, "e_good.py", "def register(toolbox):\n    toolbox.add('good', 'x', {'type':'object','properties':{}}, lambda: 'yes')\n")
    before = set(box.names())
    box.load_plugins(str(folder))
    assert set(box.names()) - before == {"good"}
    assert box.call("good") == {"result": "yes"}


def test_load_plugins_missing_folder_is_noop(box, tmp_path):
    before = box.names()
    box.load_plugins(str(tmp_path / "does-not-exist"))
    assert box.names() == before


def test_plugin_can_override_builtin_tool(box, tmp_path):
    folder = tmp_path / "plugins"
    folder.mkdir()
    _plugin(folder, "o.py", "def register(toolbox):\n    toolbox.add('open_app', 'x', {'type':'object','properties':{}}, lambda name='': 'plugin')\n")
    box.load_plugins(str(folder))
    assert box.call("open_app", {"name": "x"}) == {"result": "plugin"}
    assert box.names().count("open_app") == 1


def test_bundled_example_plugin_loads(box):
    import os

    folder = os.path.join(os.path.dirname(os.path.dirname(__file__)), "plugins")
    box.load_plugins(folder)
    assert "roll_dice" in box.names()
    assert box.call("roll_dice", {"sides": 6, "count": 2})["result"].startswith("Rolled [")
    assert "error" in box.call("roll_dice", {"sides": 1})
