"""core.stt (SpeechToText) and core.stt.batch: provider selection, fallback, vocabulary."""

from types import SimpleNamespace

import pytest

import core.stt as stt_mod
from core.stt import MIN_PCM_BYTES, SpeechToText, STTError
from core.stt import batch


PCM = b"\x01\x00" * (MIN_PCM_BYTES)  # comfortably above the minimum


class FakeSession:
    instances = []

    def __init__(self, *args, **kwargs):
        self.args, self.kwargs = args, kwargs
        self.started = False
        type(self).instances.append(self)

    def start(self):
        self.started = True


class FakeGeminiSession(FakeSession):
    instances = []


class FakeDeepgramSession(FakeSession):
    instances = []


@pytest.fixture(autouse=True)
def _fake_sessions(monkeypatch):
    FakeGeminiSession.instances = []
    FakeDeepgramSession.instances = []
    monkeypatch.setattr(stt_mod, "GeminiLiveSession", FakeGeminiSession)
    monkeypatch.setattr(stt_mod, "DeepgramLiveSession", FakeDeepgramSession)


@pytest.fixture
def calls(monkeypatch):
    """Patches both batch functions; `calls.script[provider]` is a result string or exception."""
    rec = SimpleNamespace(order=[], kwargs={}, script={"gemini": "gemini text", "deepgram": "deepgram text"})

    def make(name):
        def fn(pcm, key, **kwargs):
            rec.order.append(name)
            rec.kwargs[name] = dict(kwargs, key=key)
            out = rec.script[name]
            if isinstance(out, Exception):
                raise out
            return out
        return fn

    monkeypatch.setattr(stt_mod, "transcribe_gemini", make("gemini"))
    monkeypatch.setattr(stt_mod, "transcribe_deepgram", make("deepgram"))
    return rec


def make_stt(config, provider="gemini", gemini=True, deepgram=False):
    config.set("stt.provider", provider)
    config.set("gemini.api_key", "gkey" if gemini else "")
    config.set("stt.deepgram_api_key", "dkey" if deepgram else "")
    return SpeechToText(config)


# -------------------------------------------------------------- vocabulary
def test_vocabulary_dedupes_strips_and_adds_assistant_name(config):
    config.custom_dictionary = {"zac": "Zack", "z": " Zack ", "jarvice": "Jarvis", "blank": "", "ws": "   "}
    config.set("assistant.name", "Jarvis")
    assert SpeechToText(config).vocabulary() == ["Zack", "Jarvis"]


def test_vocabulary_without_name_or_dictionary(config):
    config.set("assistant.name", "")
    assert SpeechToText(config).vocabulary() == []
    config.set("assistant.name", "Friday")
    assert SpeechToText(config).vocabulary() == ["Friday"]


# ------------------------------------------------------------ create_stream
def test_provider_property(config):
    assert SpeechToText(config).provider == "gemini"
    config.set("stt.provider", "deepgram")
    assert SpeechToText(config).provider == "deepgram"


def test_create_stream_gemini_without_key(config):
    stt = make_stt(config, gemini=False)
    assert stt.create_stream() is None
    assert "Gemini API key" in stt.last_error
    assert FakeGeminiSession.instances == []


def test_create_stream_deepgram_without_key(config):
    stt = make_stt(config, provider="deepgram", gemini=True, deepgram=False)
    assert stt.create_stream() is None
    assert "Deepgram API key" in stt.last_error
    assert FakeDeepgramSession.instances == []


def test_create_stream_gemini_starts_session(config):
    stt = make_stt(config)
    session = stt.create_stream()
    assert session is FakeGeminiSession.instances[0] and session.started
    assert session.args == ("gkey",)
    assert session.kwargs == {"model": "gemini-3.5-transcribe-live"}


def test_create_stream_deepgram_passes_language_and_keyterms(config):
    config.custom_dictionary = {"zac": "Zack"}
    config.set("stt.language", "en-US")
    stt = make_stt(config, provider="deepgram", deepgram=True)
    session = stt.create_stream()
    assert session.started and session.args == ("dkey",)
    assert session.kwargs == {"model": "nova-3", "language": "en-US", "keyterms": ["Zack", "Jarvis"]}


def test_create_stream_deepgram_auto_language_is_none(config):
    stt = make_stt(config, provider="deepgram", deepgram=True)
    stt.create_stream()
    assert FakeDeepgramSession.instances[0].kwargs["language"] is None


def test_env_keys_are_honoured(config, monkeypatch):
    config.set("gemini.api_key", "")
    monkeypatch.setenv("GEMINI_API_KEY", "envkey")
    assert SpeechToText(config).create_stream().args == ("envkey",)


# --------------------------------------------------------------- transcribe
def test_short_audio_returns_empty_without_calling_providers(config, calls):
    stt = make_stt(config)
    assert stt.transcribe(b"") == ""
    assert stt.transcribe(b"\x00" * (MIN_PCM_BYTES - 1)) == ""
    assert calls.order == []


def test_min_pcm_is_200ms():
    assert MIN_PCM_BYTES == 6400


def test_gemini_primary(config, calls):
    stt = make_stt(config, deepgram=True)
    assert stt.transcribe(PCM) == "gemini text"
    assert calls.order == ["gemini"]
    kw = calls.kwargs["gemini"]
    assert kw["key"] == "gkey" and kw["model"] == "gemini-3.5-transcribe"
    assert kw["mode"] == "smart" and kw["language"] is None


def test_deepgram_primary(config, calls):
    stt = make_stt(config, provider="deepgram", deepgram=True)
    assert stt.transcribe(PCM) == "deepgram text"
    assert calls.order == ["deepgram"]
    assert calls.kwargs["deepgram"]["model"] == "nova-3"


def test_gemini_failure_falls_back_to_deepgram(config, calls):
    calls.script["gemini"] = STTError("gemini down")
    stt = make_stt(config, deepgram=True)
    assert stt.transcribe(PCM) == "deepgram text"
    assert calls.order == ["gemini", "deepgram"]


def test_deepgram_failure_falls_back_to_gemini(config, calls):
    calls.script["deepgram"] = STTError("dg down")
    stt = make_stt(config, provider="deepgram", deepgram=True)
    assert stt.transcribe(PCM) == "gemini text"
    assert calls.order == ["deepgram", "gemini"]


def test_fallback_skipped_when_other_provider_has_no_key(config, calls):
    calls.script["gemini"] = STTError("gemini down")
    stt = make_stt(config, deepgram=False)
    with pytest.raises(STTError, match="gemini down"):
        stt.transcribe(PCM)
    assert calls.order == ["gemini"]
    assert stt.last_error == "gemini down"


def test_selected_provider_without_key_uses_other(config, calls):
    stt = make_stt(config, provider="deepgram", gemini=True, deepgram=False)
    assert stt.transcribe(PCM) == "gemini text"
    assert calls.order == ["gemini"]


def test_all_providers_fail_reports_first_error(config, calls):
    calls.script["gemini"] = STTError("first")
    calls.script["deepgram"] = STTError("second")
    stt = make_stt(config, deepgram=True)
    with pytest.raises(STTError, match="first"):
        stt.transcribe(PCM)
    assert calls.order == ["gemini", "deepgram"]
    assert stt.last_error == "first"


def test_no_provider_configured(config, calls):
    stt = make_stt(config, gemini=False, deepgram=False)
    with pytest.raises(STTError, match="No speech-to-text provider"):
        stt.transcribe(PCM)
    assert calls.order == []


def test_empty_transcript_is_not_a_failure(config, calls):
    calls.script["gemini"] = ""
    stt = make_stt(config, deepgram=True)
    assert stt.transcribe(PCM) == ""
    assert calls.order == ["gemini"]


def test_batch_passes_language_mode_and_vocabulary(config, calls):
    config.set("stt.language", "fr-FR")
    config.set("dictation.transcribe_mode", "verbatim")
    config.custom_dictionary = {"a": "Alpha"}
    stt = make_stt(config)
    stt.transcribe(PCM)
    kw = calls.kwargs["gemini"]
    assert (kw["language"], kw["mode"], kw["vocabulary"]) == ("fr-FR", "verbatim", ["Alpha", "Jarvis"])


# ------------------------------------------------------------ batch.py
class FakeInteractions:
    def __init__(self, result):
        self.result = result
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        if isinstance(self.result, Exception):
            raise self.result
        return SimpleNamespace(output_text=self.result)


def test_transcribe_gemini_interactions_success(monkeypatch):
    inter = FakeInteractions("  hello there  ")
    monkeypatch.setattr(batch, "get_interactions", lambda key, timeout: inter)
    out = batch.transcribe_gemini(PCM, "k", mode="bogus", language="en-US", vocabulary=["A", "A", "B"])
    assert out == "hello there"
    cfg = inter.kwargs["generation_config"]["transcription_config"]
    assert cfg == {"mode": "smart", "language_codes": ["en-US"], "custom_vocabulary": ["A", "B"]}
    audio = inter.kwargs["input"][0]
    assert audio["type"] == "audio" and audio["mime_type"] == "audio/wav"


def test_transcribe_gemini_falls_back_to_flash_model(monkeypatch):
    from google.genai import types

    monkeypatch.setattr(batch, "get_interactions", lambda key, timeout: FakeInteractions(RuntimeError("down")))
    seen = {}

    def fake_generate(api_key, model, contents, config=None, **kw):
        seen.update(model=model, contents=contents)
        return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role="model", parts=[types.Part(text="fallback text")]))])

    monkeypatch.setattr(batch, "generate_content", fake_generate)
    assert batch.transcribe_gemini(PCM, "k", language="en-US", vocabulary=["Zack"]) == "fallback text"
    assert seen["model"] == batch.FALLBACK_TRANSCRIBE_MODEL
    assert "en-US" in seen["contents"][0] and "Zack" in seen["contents"][0]


def test_transcribe_gemini_both_fail_raises_stterror(monkeypatch):
    monkeypatch.setattr(batch, "get_interactions", lambda key, timeout: FakeInteractions(RuntimeError("down")))

    def boom(*a, **k):
        raise RuntimeError("Connection reset")

    monkeypatch.setattr(batch, "generate_content", boom)
    with pytest.raises(STTError, match="internet connection"):
        batch.transcribe_gemini(PCM, "k")


def test_transcribe_gemini_empty_text_is_trusted_even_for_loud_audio(monkeypatch):
    import numpy as np

    def never(*a, **k):
        raise AssertionError("a general model must not be asked to transcribe noise")

    monkeypatch.setattr(batch, "get_interactions", lambda key, timeout: FakeInteractions(""))
    monkeypatch.setattr(batch, "generate_content", never)
    assert batch.transcribe_gemini(np.full(16000, 3000, dtype=np.int16).tobytes(), "k") == ""


@pytest.mark.parametrize("raw, clean", [
    ("<noise>", ""), ("[music]", ""), ("(silence)", ""),
    ("hello <noise> world", "hello world"), ("call (Mom) now", "call (Mom) now"),
])
def test_clean_transcript_drops_non_speech_tags(raw, clean):
    assert batch.clean_transcript(raw) == clean


def test_transcribe_gemini_both_fail_mentions_both_errors(monkeypatch):
    monkeypatch.setattr(batch, "get_interactions", lambda key, timeout: FakeInteractions(RuntimeError("quota project missing")))

    def boom(*a, **k):
        raise RuntimeError("Connection reset")

    monkeypatch.setattr(batch, "generate_content", boom)
    with pytest.raises(STTError, match="backup model failed too"):
        batch.transcribe_gemini(PCM, "k")


def test_get_interactions_disables_sdk_retries():
    from core.gemini_client import get_interactions

    resource = get_interactions("test-key", 7.0)
    assert resource._client.max_retries == 0 and resource._client.timeout == 7.0


class FakeResp:
    def __init__(self, status, payload=None, text=""):
        self.status_code, self._payload, self.text = status, payload, text

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def test_transcribe_deepgram_success_and_request_shape(monkeypatch):
    seen = {}

    def fake_post(url, headers, data, timeout):
        seen.update(url=url, headers=headers, data=data)
        return FakeResp(200, {"results": {"channels": [{"alternatives": [{"transcript": " hi there "}]}]}})

    monkeypatch.setattr(batch.requests, "post", fake_post)
    assert batch.transcribe_deepgram(PCM, "dkey", language="en-US", vocabulary=["Zack"]) == "hi there"
    assert seen["headers"]["Authorization"] == "Token dkey"
    assert "language=en-US" in seen["url"] and "keyterm=Zack" in seen["url"] and "encoding" not in seen["url"]
    assert seen["data"][:4] == b"RIFF"


@pytest.mark.parametrize("response,match", [
    (FakeResp(401), "rejected"),
    (FakeResp(500, text="oops"), "Deepgram error 500"),
])
def test_transcribe_deepgram_http_errors(monkeypatch, response, match):
    monkeypatch.setattr(batch.requests, "post", lambda *a, **k: response)
    with pytest.raises(STTError, match=match):
        batch.transcribe_deepgram(PCM, "k")


def test_transcribe_deepgram_network_error_and_bad_payload(monkeypatch):
    def net(*a, **k):
        raise batch.requests.ConnectionError("no route")

    monkeypatch.setattr(batch.requests, "post", net)
    with pytest.raises(STTError, match="internet connection"):
        batch.transcribe_deepgram(PCM, "k")
    monkeypatch.setattr(batch.requests, "post", lambda *a, **k: FakeResp(200, {"results": {"channels": []}}))
    assert batch.transcribe_deepgram(PCM, "k") == ""
    with pytest.raises(STTError, match="No Deepgram API key"):
        batch.transcribe_deepgram(PCM, "")
