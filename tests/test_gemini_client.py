"""core.gemini_client: thinking config, error mapping, retries/fallback, response_text."""

from types import SimpleNamespace

import pytest
from google.genai import errors as genai_errors
from google.genai import types

from core import gemini_client as gc
from core.gemini_client import GeminiError, describe_error, generate_content, response_text, thinking_config


# ------------------------------------------------------------- thinking_config
@pytest.mark.parametrize("model", ["gemini-2.5-flash", "gemini-2.5-flash-lite", "models/gemini-2.5-flash"])
def test_thinking_25_flash_uses_zero_budget(model):
    cfg = thinking_config(model, "minimal")
    assert cfg.thinking_budget == 0
    assert cfg.thinking_level is None


def test_thinking_25_pro_is_none():
    assert thinking_config("gemini-2.5-pro", "minimal") is None
    assert thinking_config("models/gemini-2.5-pro", "low") is None


@pytest.mark.parametrize("model", ["gemini-3.6-flash", "gemini-3-pro-preview", "gemini-4-flash", "models/gemini-3.5-flash-lite"])
def test_thinking_3x_and_4_use_level(model):
    cfg = thinking_config(model, "minimal")
    assert cfg is not None
    assert cfg.thinking_budget is None
    assert str(cfg.thinking_level).upper().endswith("MINIMAL")


def test_thinking_unknown_model_is_none():
    assert thinking_config("gemma-3-27b", "minimal") is None
    assert thinking_config("gemini-1.5-flash", "minimal") is None


@pytest.mark.parametrize("level", [None, ""])
def test_thinking_level_none_is_none(level):
    assert thinking_config("gemini-3.6-flash", level) is None
    assert thinking_config("gemini-2.5-flash", level) is None


def test_thinking_skipped_for_blacklisted_model():
    gc._no_thinking_models.add("gemini-3.6-flash")
    assert thinking_config("gemini-3.6-flash", "minimal") is None


# --------------------------------------------------------------- get_client
def test_get_client_requires_key():
    with pytest.raises(GeminiError) as ei:
        gc.get_client("")
    assert "API key" in ei.value.user_message


def test_get_client_is_cached_per_key_and_timeout():
    a = gc.get_client("k1", 5)
    assert gc.get_client("k1", 5) is a
    assert gc.get_client("k1", 6) is not a
    assert gc.get_client("k2", 5) is not a


# ------------------------------------------------------------ describe_error
class CodeError(Exception):
    """Minimal stand-in for exceptions carrying a `.code` attribute."""

    def __init__(self, code, message=""):
        super().__init__(message)
        self.code = code


def _api(code, message="msg", status=""):
    return genai_errors.APIError(code, {"error": {"message": message, "status": status}})


@pytest.mark.parametrize("code,retryable,needle", [
    (401, False, "key was rejected"),
    (403, False, "key was rejected"),
    (404, False, "doesn't exist"),
    (429, True, "rate limit"),
    (500, True, "temporarily unavailable"),
    (502, True, "temporarily unavailable"),
    (503, True, "temporarily unavailable"),
    (504, True, "took too long"),
    (400, False, "rejected the request"),
    (1007, False, "rejected the session settings"),
    (1008, False, "unknown or not available"),
    (1011, True, "server error"),
])
@pytest.mark.parametrize("factory", [_api, CodeError], ids=["APIError", "code-attr"])
def test_describe_error_codes(factory, code, retryable, needle):
    err = describe_error(factory(code, "something"), "gemini-x")
    assert isinstance(err, GeminiError)
    assert needle in err.user_message
    assert err.retryable is retryable
    assert err.cause is not None


def test_describe_error_mentions_model_for_404_and_504():
    assert "gemini-x" in describe_error(_api(404), "gemini-x").user_message
    assert "gemini-x" in describe_error(_api(504), "gemini-x").user_message


def test_describe_error_passthrough_geminierror():
    original = GeminiError("hi", retryable=True)
    assert describe_error(original) is original


def test_describe_error_by_status_text_without_code():
    assert "key was rejected" in describe_error(CodeError(0, "API_KEY_INVALID")).user_message  # code 0 is not None
    assert describe_error(RuntimeError("RESOURCE_EXHAUSTED: quota")).user_message.startswith("Gemini error")  # no code -> generic


@pytest.mark.parametrize("message", ["Connection reset by peer", "read timed out", "getaddrinfo failed",
                                     "SSL: CERTIFICATE_VERIFY_FAILED", "Network is unreachable"])
def test_describe_error_network_messages(message):
    err = describe_error(OSError(message))
    assert "internet connection" in err.user_message
    assert err.retryable


def test_describe_error_unknown_is_generic_and_short():
    err = describe_error(ValueError("x" * 500), "m")
    assert err.user_message.startswith("Gemini error (m): ")
    assert len(err.user_message) < 260
    assert not err.retryable


# ------------------------------------------------------------ generate_content
class FakeModels:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def generate_content(self, model, contents, config):
        self.calls.append(SimpleNamespace(model=model, contents=contents, config=config.model_copy()))  # snapshot: caller mutates it
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@pytest.fixture
def fake_client(monkeypatch):
    sleeps = []
    monkeypatch.setattr(gc, "time", SimpleNamespace(sleep=sleeps.append))

    def install(*script):
        models = FakeModels(script)
        monkeypatch.setattr(gc, "get_client", lambda key, timeout=gc.DEFAULT_TIMEOUT_SECONDS: SimpleNamespace(models=models))
        models.sleeps = sleeps
        return models

    return install


def test_success_first_try_sends_thinking_config(fake_client):
    models = fake_client("OK")
    assert generate_content("k", "gemini-3.6-flash", "hi") == "OK"
    assert len(models.calls) == 1
    assert models.calls[0].config.thinking_config is not None
    assert models.sleeps == []


def test_explicit_thinking_config_not_overridden(fake_client):
    models = fake_client("OK")
    explicit = types.ThinkingConfig(thinking_budget=123)
    generate_content("k", "gemini-3.6-flash", "hi", types.GenerateContentConfig(thinking_config=explicit))
    assert models.calls[0].config.thinking_config.thinking_budget == 123


def test_retry_on_retryable_then_success(fake_client):
    models = fake_client(_api(503, "overloaded", "UNAVAILABLE"), "OK")
    assert generate_content("k", "gemini-3.6-flash", "hi", retries=1) == "OK"
    assert [c.model for c in models.calls] == ["gemini-3.6-flash"] * 2
    assert models.sleeps == [0.5]


def test_retries_exhausted_raises_retryable_error(fake_client):
    models = fake_client(_api(503), _api(503))
    with pytest.raises(GeminiError) as ei:
        generate_content("k", "gemini-3.6-flash", "hi", retries=1)
    assert ei.value.retryable
    assert len(models.calls) == 2


def test_zero_retries_means_single_attempt(fake_client):
    models = fake_client(_api(429))
    with pytest.raises(GeminiError):
        generate_content("k", "m", "hi", retries=0)
    assert len(models.calls) == 1


def test_exponential_backoff_delays(fake_client):
    models = fake_client(_api(503), _api(503), _api(503), "OK")
    assert generate_content("k", "m", "hi", retries=3) == "OK"
    assert models.sleeps == [0.5, 1.0, 2.0]


def test_thinking_rejected_retries_without_it_and_remembers(fake_client):
    models = fake_client(_api(400, "Thinking budget is not supported for this model", "INVALID_ARGUMENT"), "OK", "OK2")
    assert generate_content("k", "gemini-3.6-flash", "hi") == "OK"
    assert models.calls[0].config.thinking_config is not None
    assert models.calls[1].config.thinking_config is None
    assert "gemini-3.6-flash" in gc._no_thinking_models
    # later calls skip the thinking config from the start
    assert generate_content("k", "gemini-3.6-flash", "hi") == "OK2"
    assert models.calls[2].config.thinking_config is None


def test_thinking_rejected_on_invalid_argument_text(fake_client):
    models = fake_client(_api(400, "Request contains an invalid argument."), "OK")
    assert generate_content("k", "gemini-3.6-flash", "hi") == "OK"
    assert "gemini-3.6-flash" in gc._no_thinking_models
    assert models.calls[1].config.thinking_config is None


def test_400_for_other_reasons_is_not_a_thinking_problem(fake_client):
    fake_client(_api(400, "Unsupported MIME type"))
    with pytest.raises(GeminiError) as ei:
        generate_content("k", "gemini-3.6-flash", "hi")
    assert "rejected the request" in ei.value.user_message
    assert gc._no_thinking_models == set()


def test_400_with_thinking_text_but_no_thinking_config_is_not_looped(fake_client):
    # unknown model family -> no thinking config was sent, so the 400 must surface.
    models = fake_client(_api(400, "thinking budget bad"))
    with pytest.raises(GeminiError):
        generate_content("k", "gemma-3", "hi")
    assert len(models.calls) == 1


def test_fallback_used_after_persistent_503(fake_client):
    models = fake_client(_api(503), _api(503), "FALLBACK-OK")
    out = generate_content("k", "primary", "hi", retries=1, fallback_model="backup")
    assert out == "FALLBACK-OK"
    assert [c.model for c in models.calls] == ["primary", "primary", "backup"]


def test_fallback_not_used_when_same_as_primary(fake_client):
    models = fake_client(_api(503), _api(503))
    with pytest.raises(GeminiError):
        generate_content("k", "same", "hi", retries=1, fallback_model="same")
    assert len(models.calls) == 2


def test_fallback_used_after_404(fake_client):
    models = fake_client(_api(404, "model not found"), "OK")
    assert generate_content("k", "retired-model", "hi", fallback_model="backup") == "OK"
    assert [c.model for c in models.calls] == ["retired-model", "backup"]


@pytest.mark.parametrize("code", [401, 403, 400])
def test_non_retryable_does_not_try_fallback(fake_client, code):
    models = fake_client(_api(code, "nope"), "SHOULD-NOT-BE-USED")
    with pytest.raises(GeminiError) as ei:
        generate_content("k", "primary", "hi", fallback_model="backup")
    assert not ei.value.retryable
    assert [c.model for c in models.calls] == ["primary"]


def test_both_models_fail_raises_last_error(fake_client):
    fake_client(_api(503), _api(503), _api(429), _api(429))
    with pytest.raises(GeminiError) as ei:
        generate_content("k", "primary", "hi", retries=1, fallback_model="backup")
    assert "rate limit" in ei.value.user_message


def test_fallback_gets_its_own_thinking_config(fake_client):
    models = fake_client(_api(503), _api(503), "OK")
    generate_content("k", "gemini-3.6-flash", "hi", retries=1, fallback_model="gemini-2.5-flash")
    assert models.calls[0].config.thinking_config.thinking_level is not None
    assert models.calls[2].config.thinking_config.thinking_budget == 0


def test_caller_config_is_not_mutated(fake_client):
    models = fake_client("OK")
    base = types.GenerateContentConfig(temperature=0.1)
    generate_content("k", "gemini-3.6-flash", "hi", base)
    assert base.thinking_config is None
    assert models.calls[0].config.temperature == 0.1


def test_missing_key_raises_geminierror():
    with pytest.raises(GeminiError):
        generate_content("", "m", "hi")


# --------------------------------------------------------------- response_text
def _resp(*texts):
    parts = [types.Part(text=t) for t in texts]
    return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role="model", parts=parts))])


def test_response_text_concatenates_and_strips():
    assert response_text(_resp("  Hello ", "world  ")) == "Hello world"


def test_response_text_empty_responses():
    assert response_text(types.GenerateContentResponse()) == ""
    assert response_text(SimpleNamespace(text=None, candidates=None)) == ""
    assert response_text(None) == ""


def test_response_text_when_text_property_raises():
    class Boom:
        @property
        def text(self):
            raise ValueError("blocked")

        candidates = [SimpleNamespace(content=SimpleNamespace(parts=[SimpleNamespace(text="a"), SimpleNamespace(text=None), SimpleNamespace(text="b")]))]

    assert response_text(Boom()) == "ab"


def test_response_text_ignores_function_call_parts():
    fc = types.Part(function_call=types.FunctionCall(id="1", name="x", args={}))
    resp = types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role="model", parts=[fc]))])
    assert response_text(resp) == ""


def test_interactions_status_code_errors_are_mapped():
    class InteractionsError(Exception):
        status_code = 503

    err = gc.describe_error(InteractionsError("Error code: 503 - gemini-3.5-transcribe is currently experiencing high demand"), "m")
    assert "overloaded" in err.user_message and err.retryable
