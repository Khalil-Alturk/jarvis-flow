"""core.config_loader: defaults, dotted access, persistence, key precedence, migration."""

import copy

import pytest
import yaml

from core.config_loader import Config, DEFAULTS, RETIRED_MODELS, migrate_legacy


def _write(path, data):
    path.write_text(yaml.safe_dump(data), encoding="utf-8")


# ------------------------------------------------------------------ defaults
def test_missing_file_gives_defaults(tmp_path):
    cfg = Config(str(tmp_path / "nope.yaml"))
    assert cfg.get("stt.provider") == "gemini"
    assert cfg.get("assistant.max_history_turns") == 12
    assert cfg.get("does.not.exist", "dflt") == "dflt"


def test_deep_merge_keeps_unspecified_defaults(tmp_path):
    p = tmp_path / "s.yaml"
    _write(p, {"stt": {"provider": "deepgram"}, "dictation": {"hotkey": "f9"}})
    cfg = Config(str(p))
    assert cfg.get("stt.provider") == "deepgram"
    assert cfg.get("stt.final_timeout") == DEFAULTS["stt"]["final_timeout"]
    assert cfg.get("dictation.hotkey") == "f9"
    assert cfg.get("dictation.style") == "prose"


def test_defaults_not_mutated_by_set(tmp_path):
    cfg = Config(str(tmp_path / "s.yaml"))
    cfg.set("stt.provider", "deepgram")
    cfg.set("dictation.dictionary", {"a": "b"})
    assert DEFAULTS["stt"]["provider"] == "gemini"
    assert DEFAULTS["dictation"]["dictionary"] == {}


def test_dictionary_section_replaced_not_merged(tmp_path):
    p = tmp_path / "s.yaml"
    _write(p, {"dictation": {"dictionary": {"zac": "Zack"}}})
    cfg = Config(str(p))
    assert cfg.get("dictation.dictionary") == {"zac": "Zack"}


def test_corrupt_yaml_falls_back_to_defaults(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("::: not: [valid yaml", encoding="utf-8")
    cfg = Config(str(p))
    assert cfg.get("stt.provider") == "gemini"


# ---------------------------------------------------------------- get / set
def test_get_set_dotted_creates_nested(tmp_path):
    cfg = Config(str(tmp_path / "s.yaml"))
    cfg.set("brand.new.value", 5)
    assert cfg.get("brand.new.value") == 5
    assert cfg.get("brand.new") == {"value": 5}
    assert cfg.get("brand.new.value.deeper", "x") == "x"


def test_get_returns_copies(tmp_path):
    cfg = Config(str(tmp_path / "s.yaml"))
    cfg.set("dictation.dictionary", {"a": "b"})
    section = cfg.get("dictation.dictionary")
    section["evil"] = "x"
    assert cfg.get("dictation.dictionary") == {"a": "b"}
    whole = cfg.get("dictation")
    whole["style"] = "hacked"
    assert cfg.get("dictation.style") == "prose"
    assert cfg.section("stt") == cfg.get("stt")
    assert cfg.section("missing") == {}


def test_custom_dictionary_property_roundtrip(tmp_path):
    cfg = Config(str(tmp_path / "s.yaml"))
    cfg.custom_dictionary = {"a": "b"}
    assert cfg.custom_dictionary == {"a": "b"}
    cfg.set("dictation.dictionary", "garbage")
    assert cfg.custom_dictionary == {}


def test_stt_language(tmp_path):
    cfg = Config(str(tmp_path / "s.yaml"))
    assert cfg.stt_language is None
    cfg.set("stt.language", "en-US")
    assert cfg.stt_language == "en-US"
    cfg.set("stt.language", " AUTO ")
    assert cfg.stt_language is None


# --------------------------------------------------------------- persistence
def test_save_roundtrip_and_no_temp_left(tmp_path):
    p = tmp_path / "sub" / "settings.yaml"
    cfg = Config(str(p))
    cfg.set("tts.voice_test", "x")
    cfg.set("assistant.name", "Friday")
    cfg.save()
    assert p.exists()
    assert not (tmp_path / "sub" / "settings.yaml.tmp").exists()
    again = Config(str(p))
    assert again.get("assistant.name") == "Friday"
    assert again.get("tts.voice_test") == "x"


def test_save_preserves_unicode(tmp_path):
    p = tmp_path / "s.yaml"
    cfg = Config(str(p))
    text = "Réponds en français — مرحبا"
    cfg.set("assistant.extra_instructions", text)
    cfg.save()
    assert Config(str(p)).get("assistant.extra_instructions") == text


def test_subscriber_notified_on_save_and_unsubscribe(tmp_path):
    cfg = Config(str(tmp_path / "s.yaml"))
    hits = []

    def cb():
        hits.append(1)

    cfg.subscribe(cb)
    cfg.subscribe(cb)  # duplicate ignored
    cfg.save()
    assert hits == [1]
    cfg.unsubscribe(cb)
    cfg.save()
    assert hits == [1]


def test_failing_subscriber_does_not_break_others(tmp_path):
    cfg = Config(str(tmp_path / "s.yaml"))
    seen = []

    def bad():
        raise RuntimeError("boom")

    cfg.subscribe(bad)
    cfg.subscribe(lambda: seen.append(1))
    cfg.save()
    assert seen == [1]


# ----------------------------------------------------------------- API keys
def test_gemini_key_precedence(tmp_path, monkeypatch):
    cfg = Config(str(tmp_path / "s.yaml"))
    assert cfg.gemini_api_key == ""
    monkeypatch.setenv("GOOGLE_API_KEY", "google")
    assert cfg.gemini_api_key == "google"
    monkeypatch.setenv("GEMINI_API_KEY", "  gemini  ")
    assert cfg.gemini_api_key == "gemini"
    cfg.set("gemini.api_key", " settings ")
    assert cfg.gemini_api_key == "settings"
    cfg.set("gemini.api_key", "")
    assert cfg.gemini_api_key == "gemini"
    monkeypatch.delenv("GEMINI_API_KEY")
    assert cfg.gemini_api_key == "google"


def test_deepgram_key_precedence(tmp_path, monkeypatch):
    cfg = Config(str(tmp_path / "s.yaml"))
    assert cfg.deepgram_api_key == ""
    monkeypatch.setenv("DEEPGRAM_API_KEY", "envdg")
    assert cfg.deepgram_api_key == "envdg"
    cfg.set("stt.deepgram_api_key", "setdg")
    assert cfg.deepgram_api_key == "setdg"


# ------------------------------------------------------------ retired models
@pytest.mark.parametrize("path", ["assistant.model", "assistant.fallback_model", "assistant.vision_model", "tts.gemini_model"])
def test_retired_models_upgraded(tmp_path, path):
    section, key = path.split(".")
    old = "gemini-2.0-flash" if section == "assistant" else "gemini-2.5-flash-preview-tts"
    p = tmp_path / "s.yaml"
    _write(p, {section: {key: old}})
    cfg = Config(str(p))
    assert cfg.get(path) == RETIRED_MODELS[old]
    assert cfg.get(path) not in RETIRED_MODELS


def test_retired_table_has_no_chains():
    # A replacement must never itself be retired, or upgrades would need two passes.
    for old, new in RETIRED_MODELS.items():
        assert new not in RETIRED_MODELS, f"{old} -> {new} -> {RETIRED_MODELS.get(new)}"


def test_default_models_not_retired():
    for path in ("assistant.model", "assistant.fallback_model", "assistant.vision_model"):
        section, key = path.split(".")
        assert DEFAULTS[section][key] not in RETIRED_MODELS
    assert DEFAULTS["tts"]["gemini_model"] not in RETIRED_MODELS


def test_current_model_untouched(tmp_path):
    p = tmp_path / "s.yaml"
    _write(p, {"assistant": {"model": "my-custom-model"}})
    assert Config(str(p)).get("assistant.model") == "my-custom-model"


# ------------------------------------------------------------------ migration
V2 = {
    "llm": {"api_key": "", "model": "gemini-3.1-flash-lite", "provider": "gemini"},
    "whisper": {
        "mode": "gemini_transcribe",
        "gemini_api_key": "K",
        "deepgram_api_key": "D",
        "languages": ["english"],
        "final_transcript_timeout": 0.6,
        "custom_dictionary": {"Zac": "Zack", "new": "nude", "Client": "Applied", "zack": "Zack"},
        "auto_dictionary_learning": True,
        "dictation_mode": "Code / Developer",
        "smart_dictation_enabled": True,
        "dictation_processing_mode": "Enhanced",
    },
    "system": {"microphone_device": "X", "ear_enabled": False, "wake_word": "alexa"},
}


def test_migrate_legacy_full_v2():
    out = migrate_legacy(V2)
    assert out["gemini"]["api_key"] == "K"
    assert out["assistant"]["model"] == "gemini-3.1-flash-lite"
    assert out["stt"]["provider"] == "gemini"
    assert out["stt"]["deepgram_api_key"] == "D"
    assert out["stt"]["language"] == "en-US"
    assert out["stt"]["final_timeout"] >= 2.0
    d = out["dictation"]
    assert d["dictionary"] == {"Zac": "Zack", "zack": "Zack"}
    assert d["dictionary_disabled"] == {"new": "nude", "Client": "Applied"}
    assert d["style"] == "code"
    assert d["formatting"] == "smart"
    assert d["learn_corrections"] is True
    assert out["wake_word"] == {"enabled": False, "model": "alexa"}
    assert out["audio"]["microphone"] == "X"


def test_migrate_does_not_mutate_input():
    snapshot = copy.deepcopy(V2)
    migrate_legacy(V2)
    assert V2 == snapshot


def test_migrate_noop_for_new_schema():
    new = {"stt": {"provider": "deepgram"}}
    assert migrate_legacy(new) == new
    assert migrate_legacy({}) == {}
    assert migrate_legacy(None) == {}


def test_migrate_deepgram_mode_and_instant_formatting():
    out = migrate_legacy({"whisper": {"mode": "deepgram_live", "dictation_mode": "Prose",
                                      "smart_dictation_enabled": True, "dictation_processing_mode": "Instant",
                                      "final_transcript_timeout": 5}})
    assert out["stt"]["provider"] == "deepgram"
    assert out["dictation"]["formatting"] == "instant"
    assert out["dictation"]["style"] == "prose"
    assert out["stt"]["final_timeout"] == 5.0


def test_migrate_multiple_languages_means_auto():
    out = migrate_legacy({"whisper": {"languages": ["english", "arabic"]}})
    assert "language" not in out["stt"]


def test_migrate_unknown_language_passes_through_and_custom_style():
    out = migrate_legacy({"whisper": {"languages": ["pt-BR"], "dictation_mode": "Custom",
                                      "dictation_custom_prompt": "be pirate"}})
    assert out["stt"]["language"] == "pt-BR"
    assert out["dictation"]["style"] == "custom"
    assert out["dictation"]["custom_prompt"] == "be pirate"


def test_migrate_llm_key_used_when_whisper_has_none():
    out = migrate_legacy({"llm": {"provider": "gemini", "api_key": "LLMKEY", "model": "m"}})
    assert out["gemini"]["api_key"] == "LLMKEY"
    out = migrate_legacy({"llm": {"provider": "openai", "api_key": "LLMKEY", "model": "gpt"}})
    assert "gemini" not in out
    assert "model" not in out["assistant"]


def test_config_rewrites_legacy_file(tmp_path):
    p = tmp_path / "settings.yaml"
    _write(p, V2)
    cfg = Config(str(p))
    assert cfg.gemini_api_key == "K"
    assert cfg.get("stt.language") == "en-US"
    assert cfg.get("dictation.dictionary_disabled") == {"new": "nude", "Client": "Applied"}
    on_disk = yaml.safe_load(p.read_text(encoding="utf-8"))
    assert not any(k in on_disk for k in ("llm", "whisper", "system"))
    assert on_disk["gemini"]["api_key"] == "K"
    assert on_disk["wake_word"]["enabled"] is False
    assert on_disk["audio"]["microphone"] == "X"
    # gemini-3.1-flash-lite is not in RETIRED_MODELS, so it is carried over untouched
    assert on_disk["assistant"]["model"] == "gemini-3.1-flash-lite"
    # a second load is stable (idempotent)
    cfg2 = Config(str(p))
    assert cfg2.data == cfg.data
