"""core.stt.deepgram_live: query building and message handling (no network)."""

import json
import threading
import time
import urllib.parse

import pytest

from core.stt.deepgram_live import DeepgramLiveSession, build_query, deepgram_language


def q(**kw):
    args = dict(model="nova-3", language=None, sample_rate=16000, keyterms=[], streaming=True)
    args.update(kw)
    return urllib.parse.parse_qsl(build_query(args["model"], args["language"], args["sample_rate"], args["keyterms"], args["streaming"]))


# ------------------------------------------------------------------ build_query
def test_language_defaults_to_multi():
    assert deepgram_language(None) == "multi"
    assert deepgram_language("") == "multi"
    assert deepgram_language("fr-FR") == "fr-FR"
    assert ("language", "multi") in q()
    assert ("language", "ar-SA") in q(language="ar-SA")


def test_streaming_parameters_present():
    params = dict(q(sample_rate=48000))
    assert params["encoding"] == "linear16"
    assert params["sample_rate"] == "48000"
    assert params["channels"] == "1"
    assert params["interim_results"] == "true"
    assert params["vad_events"] == "true"
    assert params["endpointing"] == "300"
    assert params["utterance_end_ms"] == "1000"
    assert params["smart_format"] == "true" and params["punctuate"] == "true"
    assert params["model"] == "nova-3"


def test_batch_query_has_no_streaming_params():
    params = dict(q(streaming=False))
    for key in ("encoding", "sample_rate", "channels", "interim_results", "endpointing", "utterance_end_ms", "vad_events"):
        assert key not in params
    assert params["language"] == "multi"


def test_empty_model_defaults_to_nova3():
    assert ("model", "nova-3") in q(model="")


def test_keyterms_repeated_and_encoded():
    terms = ["Zack", "Jarvis", "C++ & Rust"]
    pairs = q(keyterms=terms)
    assert [v for k, v in pairs if k == "keyterm"] == terms
    raw = build_query("nova-3", None, 16000, ["a b"], False)
    assert "keyterm=a+b" in raw


def test_keyterms_capped_at_50():
    pairs = q(keyterms=[f"t{i}" for i in range(80)])
    assert len([1 for k, _ in pairs if k == "keyterm"]) == 50


# ---------------------------------------------------------------- _on_message
def results(text, *, final=False, from_finalize=False, speech_final=False):
    return json.dumps({
        "type": "Results", "is_final": final, "from_finalize": from_finalize, "speech_final": speech_final,
        "channel": {"alternatives": [{"transcript": text}]},
    })


@pytest.fixture
def dg():
    return DeepgramLiveSession("key", keyterms=["Zack"])


def test_interim_then_final_replaces_partial(dg):
    dg._on_message(results("hel"))
    assert dg.transcript() == "hel"
    dg._on_message(results("hello wor"))
    assert dg.transcript() == "hello wor"
    dg._on_message(results("hello world.", final=True))
    assert dg.transcript() == "hello world."
    assert dg.transcript(include_partial=False) == "hello world."
    dg._on_message(results("and more"))
    assert dg.transcript() == "hello world. and more"
    assert dg.transcript(include_partial=False) == "hello world."
    dg._on_message(results("and more text.", final=True))
    assert dg.transcript() == "hello world. and more text."


def test_from_finalize_sets_flag(dg):
    assert not dg._finalized.is_set()
    dg._on_message(results("done", final=True, from_finalize=True))
    assert dg._finalized.is_set()
    assert dg.transcript() == "done"


def test_from_finalize_with_empty_transcript_still_flags(dg):
    dg._on_message(results("", final=True, from_finalize=True))
    assert dg._finalized.is_set()
    assert dg.transcript() == ""


def test_speech_final_triggers_callback_only_with_text(dg):
    calls = []
    dg.on_speech_end = lambda: calls.append(1)
    dg._on_message(results("", speech_final=True, final=True))
    assert calls == []
    dg._on_message(results("hello", speech_final=True, final=True))
    assert calls == [1]
    dg._on_message(results("hello again", final=True))
    assert calls == [1]


def test_utterance_end_triggers_callback_only_with_text(dg):
    calls = []
    dg.on_speech_end = lambda: calls.append(1)
    dg._on_message(json.dumps({"type": "UtteranceEnd"}))
    assert calls == []
    dg._on_message(results("hi", final=True))
    dg._on_message(json.dumps({"type": "UtteranceEnd", "last_word_end": 1.2}))
    assert calls == [1]


def test_error_messages_set_error(dg):
    dg._on_message(json.dumps({"type": "Error", "description": "bad audio"}))
    assert dg.error == "Deepgram error: bad audio"
    other = DeepgramLiveSession("k")
    other._on_message(json.dumps({"err_code": "INVALID_AUTH", "err_msg": "Invalid credentials"}))
    assert other.error == "Deepgram error: Invalid credentials"


@pytest.mark.parametrize("raw", ["not json", "", "{}", json.dumps({"type": "Metadata"}), json.dumps({"type": "SpeechStarted"})])
def test_garbage_and_unknown_messages_are_ignored(dg, raw):
    dg._on_message(raw)
    assert dg.transcript() == "" and dg.error is None


def test_results_without_alternatives(dg):
    dg._on_message(json.dumps({"type": "Results", "is_final": True, "channel": {"alternatives": []}}))
    dg._on_message(json.dumps({"type": "Results", "is_final": False}))
    assert dg.transcript() == ""


def test_callback_exception_is_swallowed(dg):
    def boom():
        raise RuntimeError("x")

    dg.on_speech_end = boom
    dg._on_message(results("hello", speech_final=True, final=True))
    assert dg.transcript() == "hello"


# --------------------------------------------------------------- lifecycle
def test_start_without_key_sets_error_and_does_not_spawn_threads():
    session = DeepgramLiveSession("")
    before = threading.active_count()
    session.start()
    assert session.error == "No Deepgram API key is configured."
    assert session._closed_evt.is_set()
    assert threading.active_count() == before
    assert session.finish(timeout=1.0) == ""


def test_finish_waits_for_finalize_then_returns_text(dg):
    dg._on_message(results("hello", final=True))
    threading.Timer(0.1, lambda: dg._on_message(results("world", final=True, from_finalize=True))).start()
    t0 = time.monotonic()
    assert dg.finish(timeout=3.0) == "hello world"
    assert time.monotonic() - t0 < 1.0
    assert dg._audio.get_nowait() is not None  # the end marker was queued for the sender


def test_finish_timeout_returns_partial(dg):
    dg._on_message(results("so far"))
    t0 = time.monotonic()
    assert dg.finish(timeout=0.2) == "so far"
    assert 0.15 <= time.monotonic() - t0 < 1.0


def test_send_audio_ignored_after_finish_or_close(dg):
    dg.send_audio(b"\x00\x01")
    dg.send_audio(b"")
    assert dg._audio.qsize() == 1
    dg.finish(timeout=0.0)
    dg.send_audio(b"\x02\x03")
    assert dg._audio.qsize() == 2  # chunk + end marker
    other = DeepgramLiveSession("k")
    other.close()
    other.send_audio(b"\x01\x02")
    assert other._audio.qsize() == 1  # only the end marker


def test_close_sends_closestream_and_closes_socket(dg):
    class WS:
        def __init__(self):
            self.sent, self.closed = [], False

        def send(self, data):
            self.sent.append(data)

        def close(self):
            self.closed = True

    dg._ws = WS()
    dg.close()
    assert json.loads(dg._ws.sent[0]) == {"type": "CloseStream"}
    assert dg._ws.closed


def test_close_tolerates_broken_socket(dg):
    class WS:
        def send(self, data):
            raise OSError("gone")

        def close(self):
            raise OSError("gone")

    dg._ws = WS()
    dg.close()  # must not raise
