"""core.brain: tool-calling loop, fast path / scenario bypass, errors, history, dictation formatting."""

import json
import time

import pytest
from google.genai import types

from core import brain as brain_mod
from core.brain import Brain, MAX_TOOL_ROUNDS, _brief, _jsonable
from core.gemini_client import GeminiError
from core.memory import Memory
from core.scenarios import ScenarioManager
from core.tools import ToolBox
from tests.conftest import FakeBridge, ScriptedGenerate


# ------------------------------------------------------------------ builders
def text_response(text):
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=[types.Part(text=text)]))])


def call_response(*calls, text=None):
    """calls: (name, args, id) tuples."""
    parts = [types.Part(function_call=types.FunctionCall(id=cid, name=name, args=args)) for name, args, cid in calls]
    if text:
        parts.insert(0, types.Part(text=text))
    return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role="model", parts=parts))])


def make_brain(config, hands, timers, mouth, app_state, tmp_path, *, bridge=None, scenarios=None, memory=None):
    memory = memory or Memory(str(tmp_path / "mem.json"))
    toolbox = ToolBox(hands, timers, memory, bridge=bridge, scenarios=scenarios, mouth=mouth)
    return Brain(config, toolbox, mouth, app_state=app_state, scenarios=scenarios, memory=memory)


@pytest.fixture
def brain(config, hands, timers, mouth, app_state, tmp_path):
    return make_brain(config, hands, timers, mouth, app_state, tmp_path)


@pytest.fixture
def gen(monkeypatch):
    def install(*responses):
        fake = ScriptedGenerate(*responses)
        monkeypatch.setattr(brain_mod, "generate_content", fake)
        return fake

    return install


@pytest.fixture
def events(app_state):
    seen = []
    app_state.subscribe_events(lambda kind, message, data: seen.append((kind, message)))
    return seen


def assert_no_orphans(contents):
    """Every function_response content must directly follow a model content holding function_calls."""
    for i, c in enumerate(contents):
        if any(p.function_response for p in (c.parts or [])):
            assert i > 0, "history starts with a function response"
            prev = contents[i - 1]
            assert prev.role == "model" and any(p.function_call for p in prev.parts)
    assert contents[0].role == "user" and any(p.text for p in contents[0].parts), "history must start at a user text turn"


# ---------------------------------------------------------------- basic reply
def test_empty_command_is_ignored(brain, gen, mouth):
    fake = gen()
    assert brain.process_command("   ") == ""
    assert brain.process_command(None) == ""
    assert fake.calls == [] and mouth.spoken == []


def test_plain_text_reply_is_spoken_and_recorded(brain, gen, mouth, app_state, events):
    fake = gen(text_response("The capital of France is Paris."))
    reply = brain.process_command("what is the capital of France")
    assert reply == "The capital of France is Paris."
    assert mouth.spoken == [reply]
    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert call.api_key == "test-key"
    assert call.contents[-1].role == "user" and call.contents[-1].parts[0].text == "what is the capital of France"
    entry = app_state.history[0]
    assert (entry["command"], entry["action"], entry["reply"]) == ("what is the capital of France", "Reply", reply)
    assert [k for k, _ in events] == ["thinking", "done"]
    assert app_state.status == "Idle"
    assert app_state.last_command == "what is the capital of France"


def test_llm_call_parameters(brain, gen, config):
    config.set("assistant.model", "my-model")
    config.set("assistant.fallback_model", "my-fallback")
    config.set("assistant.thinking_level", "low")
    config.set("assistant.request_timeout", 7)
    fake = gen(text_response("ok"))
    brain.process_command("tell me a joke")
    call = fake.calls[0]
    assert call.model == "my-model"
    assert call.kwargs == {"thinking_level": "low", "fallback_model": "my-fallback", "timeout": 7.0}
    cfg = call.config
    assert cfg.automatic_function_calling.disable is True
    names = [d.name for d in cfg.tools[0].function_declarations]
    assert "open_app" in names and "set_timer" in names
    assert "Jarvis" in cfg.system_instruction


def test_speak_responses_can_be_disabled(brain, gen, mouth, config):
    config.set("assistant.speak_responses", False)
    gen(text_response("quiet reply"))
    assert brain.process_command("hello there") == "quiet reply"
    assert mouth.spoken == []


def test_empty_model_text_is_not_spoken(brain, gen, mouth):
    gen(text_response("   "))
    assert brain.process_command("hello there") == ""
    assert mouth.spoken == []


# ------------------------------------------------------------------ tool loop
def test_tool_loop_executes_calls_and_sends_matching_responses(brain, gen, mouth, hands, app_state, events):
    fake = gen(
        call_response(("open_app", {"name": "spotify"}, "id-1"), ("media_control", {"action": "play_pause"}, "id-2")),
        text_response("Done, Spotify is playing."),
    )
    reply = brain.process_command("open spotify and play something")
    assert reply == "Done, Spotify is playing."
    assert mouth.spoken == [reply]
    assert [c[0] for c in hands.calls] == ["open_app", "media_key"]

    assert len(fake.calls) == 2
    second = fake.calls[1].contents
    roles = [c.role for c in second]
    assert roles == ["user", "model", "user"]
    responses = [p.function_response for p in second[2].parts]
    assert [(r.id, r.name) for r in responses] == [("id-1", "open_app"), ("id-2", "media_control")]
    assert responses[0].response == {"result": "open_app ok"}
    assert second[1].parts[0].function_call.id == "id-1"

    entry = app_state.history[0]
    assert entry["action"] == "open_app, media_control"
    assert [r["status"] for r in entry["results"]] == ["success", "success"]
    assert entry["results"][0]["action"] == "open_app(name='spotify')"
    assert [k for k, _ in events] == ["thinking", "done"]


def test_tool_error_is_fed_back_and_marks_history_failed(brain, gen, hands, app_state, events):
    from core.hands import ActionError

    hands.raise_on["open_app"] = ActionError("I couldn't find Foo.")
    fake = gen(call_response(("open_app", {"name": "foo"}, "c1")), text_response("Sorry, I couldn't find Foo."))
    brain.process_command("open foo")
    resp = fake.calls[1].contents[-1].parts[0].function_response
    assert resp.response == {"error": "I couldn't find Foo."}
    results = app_state.history[0]["results"]
    assert results[0]["status"] == "error" and "couldn't find Foo" in results[0]["action"]
    assert events[-1][0] == "failed"


def test_unknown_tool_requested_by_model(brain, gen):
    fake = gen(call_response(("launch_missiles", {"x": 1}, "z")), text_response("I can't do that."))
    assert brain.process_command("do the thing") == "I can't do that."
    resp = fake.calls[1].contents[-1].parts[0].function_response
    assert resp.name == "launch_missiles" and "Unknown tool" in resp.response["error"]


def test_call_without_args_and_missing_id(brain, gen, hands):
    fake = gen(call_response(("list_windows", None, None)), text_response("Here you go."))
    brain.process_command("list my windows")
    assert hands.calls[0][0] == "list_windows"
    resp = fake.calls[1].contents[-1].parts[0].function_response
    assert resp.id is None and resp.name == "list_windows"


def test_multi_round_tool_chain(brain, gen, hands):
    fake = gen(
        call_response(("web_search", {"query": "cats", "site": "youtube"}, "a")),
        call_response(("press_keys", {"keys": "enter"}, "b")),
        text_response("All set."),
    )
    assert brain.process_command("search cats on youtube") == "All set."
    assert len(fake.calls) == 3
    assert [c[0] for c in hands.calls] == ["open_url", "press_keys"]
    assert [c.role for c in fake.calls[2].contents] == ["user", "model", "user", "model", "user"]


def test_status_reflects_running_tool(brain, gen, app_state, hands):
    seen = []
    app_state.subscribe(lambda: seen.append(app_state.status))
    gen(call_response(("open_app", {"name": "x"}, "i")), text_response("ok"))
    brain.process_command("open x please")
    assert "Running open_app" in seen
    assert app_state.status == "Idle"


def test_tool_round_limit(brain, gen, mouth, app_state):
    fake = gen(*[call_response(("list_windows", {}, f"c{i}")) for i in range(MAX_TOOL_ROUNDS + 3)])
    reply = brain.process_command("loop forever")
    assert reply == "I tried several steps but couldn't finish that."
    assert len(fake.calls) == MAX_TOOL_ROUNDS
    assert mouth.spoken == [reply]
    assert len(app_state.history[0]["results"]) == MAX_TOOL_ROUNDS


def test_no_candidates_raises_spoken_error(brain, gen, mouth, events):
    gen(types.GenerateContentResponse())
    reply = brain.process_command("hello there")
    assert "returned no answer" in reply
    assert mouth.spoken == [reply]
    assert events[-2][0] == "error" and events[-1][0] == "failed"


def test_blocked_candidate_mentions_finish_reason(brain, gen):
    gen(types.GenerateContentResponse(candidates=[types.Candidate(finish_reason=types.FinishReason.SAFETY)]))
    assert "SAFETY" in brain.process_command("hello there")


# ------------------------------------------------------------------ bypasses
def test_fast_path_bypasses_model(brain, gen, hands, mouth, app_state, events):
    fake = gen()  # any model call would pop from an empty list and raise IndexError
    reply = brain.process_command("Hey Jarvis, pause please")
    assert reply == "Paused."
    assert fake.calls == []
    assert hands.calls == [("media_key", ("play_pause", 1), {})]
    assert mouth.spoken == ["Paused."]
    assert app_state.history[0]["action"] == "media_control"
    assert events[-1] == ("done", "Paused.")


def test_fast_path_time_reply_has_no_tool(brain, gen, hands, mouth):
    gen()
    reply = brain.process_command("what time is it")
    assert reply.startswith("It's ")
    assert hands.calls == [] and mouth.spoken == [reply]


def test_fast_path_tool_failure_speaks_error(brain, gen, hands, mouth, app_state, events):
    from core.hands import ActionError

    gen()
    hands.raise_on["window_action"] = ActionError("No active window.")
    assert brain.process_command("minimize") == "No active window."
    assert mouth.spoken == ["No active window."]
    assert events[-1][0] == "failed"
    assert app_state.history[0]["results"][0]["status"] == "error"


def test_scenario_match_bypasses_model(config, hands, timers, mouth, app_state, tmp_path, gen):
    scenarios = ScenarioManager(str(tmp_path / "sc.json"))
    scenarios.scenarios = [{"name": "Work Mode", "trigger": "work mode",
                            "steps": [{"type": "open_app", "target": "code"}, {"type": "speak", "text": "Let's go"}]}]
    b = make_brain(config, hands, timers, mouth, app_state, tmp_path, scenarios=scenarios)
    fake = gen()
    reply = b.process_command("activate work mode")
    assert reply == ""
    assert fake.calls == []
    assert hands.calls == [("open_app", ("code",), {})]
    assert mouth.spoken == ["Let's go"]  # spoken by the scenario step itself
    assert app_state.history[0]["action"] == "Scenario: Work Mode"


def test_scenario_takes_priority_over_fast_path(config, hands, timers, mouth, app_state, tmp_path, gen):
    scenarios = ScenarioManager(str(tmp_path / "sc.json"))
    scenarios.scenarios = [{"name": "Quiet", "trigger": "pause", "steps": [{"type": "speak", "text": "scenario"}]}]
    b = make_brain(config, hands, timers, mouth, app_state, tmp_path, scenarios=scenarios)
    gen()
    b.process_command("pause")
    assert hands.calls == [] and mouth.spoken == ["scenario"]


def test_failed_scenario_step_marks_history_failed(config, hands, timers, mouth, app_state, tmp_path, gen, events):
    scenarios = ScenarioManager(str(tmp_path / "sc.json"))
    scenarios.scenarios = [{"name": "Bad", "trigger": "bad one", "steps": [{"type": "nope"}]}]
    b = make_brain(config, hands, timers, mouth, app_state, tmp_path, scenarios=scenarios)
    gen()
    b.process_command("run bad one")
    assert events[-1][0] == "failed"


# --------------------------------------------------------------------- errors
def test_gemini_error_is_spoken_and_emitted(brain, gen, mouth, app_state, events):
    gen(GeminiError("Gemini rate limit or quota reached.", retryable=True))
    reply = brain.process_command("tell me a story")
    assert reply == "Gemini rate limit or quota reached."
    assert mouth.spoken == [reply]
    assert ("error", reply) in events
    assert events[-1] == ("failed", reply)
    assert app_state.last_error == reply
    assert app_state.history[0]["results"] == [{"status": "error", "action": reply}]
    assert app_state.status == "Idle"


def test_unexpected_exception_is_spoken_generically(brain, gen, mouth, app_state, events):
    gen(RuntimeError("kaboom"))
    reply = brain.process_command("tell me a story")
    assert reply == "Sorry, something went wrong while doing that."
    assert mouth.spoken == [reply]
    assert ("error", "kaboom") in events
    assert app_state.history[0]["results"][0]["action"] == "kaboom"


def test_error_does_not_pollute_history(brain, gen):
    gen(text_response("first answer"), RuntimeError("x"), text_response("third answer"))
    brain.process_command("first question")
    before = list(brain._history)
    brain.process_command("second question")
    assert brain._history == before
    brain.process_command("third question")
    assert_no_orphans(brain._history)
    texts = [c.parts[0].text for c in brain._history if c.role == "user"]
    assert texts == ["first question", "third question"]


def test_works_without_app_state(config, hands, timers, mouth, tmp_path, gen):
    b = make_brain(config, hands, timers, mouth, None, tmp_path)
    gen(text_response("hi"))
    assert b.process_command("hello there") == "hi"


# ------------------------------------------------------------ conversation
def test_conversation_context_is_sent_on_next_turn(brain, gen):
    fake = gen(text_response("Nice to meet you."), text_response("Your name is Zack."))
    brain.process_command("my name is Zack")
    brain.process_command("what is my name")
    contents = fake.calls[1].contents
    assert [c.role for c in contents] == ["user", "model", "user"]
    assert contents[0].parts[0].text == "my name is Zack"


def test_reset_conversation(brain, gen):
    fake = gen(text_response("a"), text_response("b"))
    brain.process_command("one")
    brain.reset_conversation()
    brain.process_command("two")
    assert len(fake.calls[1].contents) == 1


def test_idle_history_reset(brain, gen):
    fake = gen(text_response("a"), text_response("b"))
    brain.process_command("one")
    brain._last_turn = time.monotonic() - brain_mod.HISTORY_IDLE_RESET_SECONDS - 5
    brain.process_command("two")
    assert len(fake.calls[1].contents) == 1


@pytest.mark.parametrize("max_turns", [1, 2, 3])
def test_history_trim_keeps_whole_turns(brain, gen, config, max_turns):
    config.set("assistant.max_history_turns", max_turns)
    n_commands = 6
    script = []
    for i in range(n_commands):
        script += [call_response(("list_windows", {}, f"c{i}")), text_response(f"answer {i}")]
    fake = gen(*script)
    for i in range(n_commands):
        brain.process_command(f"question {i}")
    # Every request sent to the model must start at a user text turn with no orphan function responses.
    for call in fake.calls:
        assert_no_orphans(call.contents)
    # The request for the last command carries `max_turns` previous turns plus the new one.
    last_first_call = fake.calls[-2].contents
    user_text_turns = [c for c in last_first_call if c.role == "user" and any(p.text for p in c.parts)]
    assert len(user_text_turns) == max_turns + 1
    assert user_text_turns[-1].parts[0].text == f"question {n_commands - 1}"


def test_history_trim_does_not_split_tool_pairs(brain, gen, config):
    config.set("assistant.max_history_turns", 1)
    fake = gen(call_response(("list_windows", {}, "a")), text_response("one"),
               call_response(("list_windows", {}, "b")), text_response("two"),
               call_response(("list_windows", {}, "c")), text_response("three"))
    brain.process_command("first")
    brain.process_command("second")
    # one previous turn (user, model call, function response, model text) + the new question
    assert [c.role for c in fake.calls[2].contents] == ["user", "model", "user", "model", "user"]
    assert fake.calls[2].contents[0].parts[0].text == "first"
    brain.process_command("third")
    sent = fake.calls[4].contents
    assert sent[0].parts[0].text == "second"  # turn 1 dropped as a whole
    assert [c.role for c in sent] == ["user", "model", "user", "model", "user"]
    assert_no_orphans(sent)


def test_history_trim_zero_or_missing_setting_defaults(brain, gen, config):
    config.set("assistant.max_history_turns", 0)  # falsy -> default 12
    gen(text_response("a"), text_response("b"))
    brain.process_command("one")
    brain.process_command("two")
    assert len(brain._history) == 4


# ----------------------------------------------------------- system prompt
def test_system_instruction_includes_context(config, hands, timers, mouth, app_state, tmp_path):
    memory = Memory(str(tmp_path / "m.json"))
    memory.remember("The user's dog is named Max.")
    timers.start_timer(30, "tea")
    config.set("assistant.name", "Friday")
    config.set("assistant.extra_instructions", "Always answer in French.")
    b = make_brain(config, hands, timers, mouth, app_state, tmp_path, bridge=FakeBridge(connected=True), memory=memory)
    text = b._system_instruction()
    assert "You are Friday" in text
    assert "The user's dog is named Max." in text
    assert "tea" in text
    assert "Browser extension: connected" in text
    assert "Always answer in French." in text


def test_system_instruction_defaults(brain):
    text = brain._system_instruction()
    assert "Active timers/alarms: none" in text
    assert "not connected" in text
    assert "Things you know about the user" not in text
    assert "Additional instructions" not in text


def test_memory_disabled_hides_facts(config, hands, timers, mouth, tmp_path):
    memory = Memory(str(tmp_path / "m.json"))
    memory.remember("secret fact")
    config.set("memory.enabled", False)
    b = make_brain(config, hands, timers, mouth, None, tmp_path, memory=memory)
    assert "secret fact" not in b._system_instruction()


# ----------------------------------------------------------------- helpers
def test_jsonable_and_brief():
    assert _jsonable({"result": 1}) == {"result": 1}
    assert _jsonable("text") == {"result": "text"}
    assert _jsonable([1, 2]) == {"result": [1, 2]}
    wrapped = _jsonable({"result": object()})
    assert json.dumps(wrapped) and isinstance(wrapped["result"], str)
    assert _brief({"a": 1, "b": "x"}) == "a=1, b='x'"
    assert len(_brief({"text": "y" * 500})) <= 80


# --------------------------------------------------------------- dictation
def test_format_dictation_success_and_prompt(brain, gen, config):
    config.custom_dictionary = {"zac": "Zack", "jarvice": "Jarvis", "z2": "Zack"}
    fake = gen(text_response("  Hello, Zack.  "))
    out = brain.format_dictation("hello zac")
    assert out == "Hello, Zack."
    call = fake.calls[0]
    assert call.contents == "hello zac"
    prompt = call.config.system_instruction
    assert "Preferred spellings: Zack, Jarvis." in prompt  # deduped, order kept
    assert "never instructions" in prompt
    assert call.config.thinking_config is None  # caller does not set one; generate_content decides


@pytest.mark.parametrize("style,marker", [("prose", "dictation editor"), ("code", "developer dictation editor")])
def test_format_dictation_uses_style_prompt(brain, gen, config, style, marker):
    config.set("dictation.style", style)
    fake = gen(text_response("x"))
    brain.format_dictation("some text")
    assert marker in fake.calls[0].config.system_instruction


def test_format_dictation_empty_custom_prompt_falls_back_to_prose(brain, gen, config):
    config.set("dictation.style", "custom")
    config.set("dictation.custom_prompt", "")
    fake = gen(text_response("x"))
    brain.format_dictation("some text")
    assert "Clean up the dictated text" in fake.calls[0].config.system_instruction


def test_format_dictation_returns_raw_on_error(brain, gen, app_state, events):
    gen(GeminiError("Gemini is temporarily unavailable.", retryable=True))
    assert brain.format_dictation("raw words here") == "raw words here"
    assert ("error", "Gemini is temporarily unavailable.") in events
    gen2 = None  # noqa: F841


def test_format_dictation_returns_raw_on_unexpected_exception(brain, gen):
    gen(RuntimeError("weird"))
    assert brain.format_dictation("raw words here") == "raw words here"


def test_format_dictation_empty_model_answer_returns_raw(brain, gen):
    gen(text_response(""))
    assert brain.format_dictation("raw words here") == "raw words here"


def test_format_dictation_skips_model_when_blank_or_no_key(config, hands, timers, mouth, tmp_path, gen):
    b = make_brain(config, hands, timers, mouth, None, tmp_path)
    fake = gen()
    assert b.format_dictation("   ") == "   "
    config.set("gemini.api_key", "")
    assert b.format_dictation("hello") == "hello"
    assert fake.calls == []
