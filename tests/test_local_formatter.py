"""core.local_formatter: snippets, dictionary, whitespace, capitalization."""

import json
import os
from types import SimpleNamespace

import pytest

from core.local_formatter import LocalFormatter, apply_dictionary


def _cfg(dictionary=None):
    return SimpleNamespace(custom_dictionary=dictionary or {})


def _fmt(tmp_path, dictionary=None, snippets=None):
    path = tmp_path / "snippets.json"
    if snippets is not None:
        path.write_text(json.dumps(snippets), encoding="utf-8")
    return LocalFormatter(_cfg(dictionary), str(path))


# ------------------------------------------------------------ apply_dictionary
def test_dictionary_whole_word_only():
    assert apply_dictionary("the cat concatenates", {"cat": "dog"}) == "the dog concatenates"


def test_dictionary_case_insensitive():
    assert apply_dictionary("Zac met ZAC and zac", {"zac": "Zack"}) == "Zack met Zack and Zack"


def test_dictionary_symbol_entries_are_literal_and_unbounded():
    assert apply_dictionary("visit example dot com now", {"dot com": ".com"}) == "visit example .com now"
    assert apply_dictionary("a+b and a+b", {"a+b": "sum"}) == "sum and sum"
    # regex metacharacters in the key must not be interpreted
    assert apply_dictionary("what? who", {"what?": "WHAT"}) == "WHAT who"
    assert apply_dictionary("anything", {".*": "X"}) == "anything"


def test_dictionary_replacement_is_literal():
    assert apply_dictionary("path", {"path": r"C:\Users\me"}) == r"C:\Users\me"
    assert apply_dictionary("swap", {"swap": r"\1 and \g<0>"}) == r"\1 and \g<0>"
    assert apply_dictionary("x", {"x": r"\n"}) == r"\n"


def test_dictionary_skips_empty_entries_and_none():
    assert apply_dictionary("hello", {"": "x", "hello": ""}) == "hello"
    assert apply_dictionary("hello", None) == "hello"
    assert apply_dictionary("hello", {}) == "hello"


def test_dictionary_word_with_apostrophe_or_hyphen_uses_literal_match():
    assert apply_dictionary("it's ok", {"it's": "it is"}) == "it is ok"
    assert apply_dictionary("a state-of-the-art b", {"state-of-the-art": "modern"}) == "a modern b"


def test_dictionary_replacement_not_rescanned_for_same_entry():
    assert apply_dictionary("jarvis", {"jarvis": "jarvis jarvis"}) == "jarvis jarvis"


def test_dictionary_unicode_word():
    assert apply_dictionary("caf\u00e9 time", {"caf\u00e9": "coffee"}) == "coffee time"


# --------------------------------------------------------------------- format
def test_empty_input():
    f = LocalFormatter(None, "nonexistent.json")
    assert f.format("") == ""
    assert f.format("   ") == ""
    assert f.format(None) == ""


def test_whitespace_collapsed_and_trimmed():
    f = LocalFormatter(None, "nonexistent.json")
    assert f.format("  hello \n  there\t world  ") == "Hello there world"


@pytest.mark.parametrize("text,expected", [
    ("hello there", "Hello there"),
    ("Hello there", "Hello there"),
    ("http://example.com", "http://example.com"),
    ("www.example.com", "www.example.com"),
    ("git status", "git status"),
    ("cd /tmp", "cd /tmp"),
    ("pip install x", "pip install x"),
    ("npm run build", "npm run build"),
    ("python main.py", "python main.py"),
    ("./run.sh", "./run.sh"),
    ("ls -la", "ls -la"),
    ("123 apples", "123 apples"),
    ("cdn is a word", "Cdn is a word"),  # 'cd ' needs the trailing space
    ("\u00e9t\u00e9 chaud", "\u00c9t\u00e9 chaud"),
])
def test_capitalization_rules(text, expected):
    assert LocalFormatter(None, "nonexistent.json").format(text) == expected


def test_no_hallucination_filter():
    # v2 deleted these as "Whisper hallucinations"; they must now pass through.
    f = LocalFormatter(_cfg(), "nonexistent.json")
    for phrase in ("Thank you.", "yeah", "bye", "Thanks for watching"):
        out = f.format(phrase)
        assert out.lower().rstrip(".") == phrase.lower().rstrip(".")
    assert f.format("Thank you.") == "Thank you."


def test_dictionary_applied_before_capitalization(tmp_path):
    f = _fmt(tmp_path, {"jarvis": "Jarvis"})
    assert f.format("jarvis is here") == "Jarvis is here"
    f = _fmt(tmp_path, {"hi": "hello"})
    assert f.format("hi there") == "Hello there"


def test_format_instant_alias(tmp_path):
    f = _fmt(tmp_path)
    assert LocalFormatter.format_instant is LocalFormatter.format
    assert f.format_instant("ok go") == "Ok go"


def test_format_survives_backslash_replacement(tmp_path):
    f = _fmt(tmp_path, {"home": r"C:\Users\x\1"})
    assert f.format("open home folder") == r"Open C:\Users\x\1 folder"


# -------------------------------------------------------------------- snippets
def test_snippet_expansion_returns_block_verbatim(tmp_path):
    block = "Best regards,\n  Zack\n"
    f = _fmt(tmp_path, snippets={"Sign Off": block})
    assert f.format("sign off") == block
    assert f.format("Sign off.") == block
    assert f.format("  SIGN OFF!!  ") == block


def test_snippet_must_match_whole_utterance(tmp_path):
    f = _fmt(tmp_path, snippets={"sign off": "BLOCK"})
    assert f.format("please sign off now") == "Please sign off now"


def test_snippet_takes_priority_over_dictionary(tmp_path):
    f = _fmt(tmp_path, dictionary={"sig": "signature"}, snippets={"sig": "-- Zack"})
    assert f.format("sig") == "-- Zack"


def test_snippets_reload_when_file_changes(tmp_path):
    path = tmp_path / "snippets.json"
    path.write_text(json.dumps({"a": "one"}), encoding="utf-8")
    f = LocalFormatter(_cfg(), str(path))
    assert f.format("a") == "one"
    path.write_text(json.dumps({"a": "two"}), encoding="utf-8")
    st = path.stat()
    os.utime(path, (st.st_atime, st.st_mtime + 5))
    assert f.format("a") == "two"


def test_missing_or_corrupt_snippets_are_ignored(tmp_path):
    f = LocalFormatter(_cfg(), str(tmp_path / "missing.json"))
    assert f.snippets() == {}
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    f = LocalFormatter(_cfg(), str(bad))
    assert f.format("hello") == "Hello"
