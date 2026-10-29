"""core.memory: facts store."""

import json
import os

from core.memory import MAX_FACTS, Memory


def test_remember_and_list(tmp_path):
    m = Memory(str(tmp_path / "m.json"))
    assert m.facts() == []
    assert m.remember("My dog is named Max") is True
    assert m.remember("I prefer Celsius") is True
    assert m.facts() == ["My dog is named Max", "I prefer Celsius"]


def test_remember_normalizes_whitespace_and_rejects_blank(tmp_path):
    m = Memory(str(tmp_path / "m.json"))
    assert m.remember("  lots   of \n space  ") is True
    assert m.facts() == ["lots of space"]
    assert m.remember("") is False
    assert m.remember("   ") is False
    assert m.remember(None) is False
    assert len(m.facts()) == 1


def test_remember_dedupes_case_and_whitespace_insensitive(tmp_path):
    m = Memory(str(tmp_path / "m.json"))
    assert m.remember("My dog is Max") is True
    assert m.remember("my  DOG is max") is False
    assert m.facts() == ["My dog is Max"]


def test_forget_substring_case_insensitive(tmp_path):
    m = Memory(str(tmp_path / "m.json"))
    for fact in ("My dog is Max", "Max is my favourite name", "I live in Berlin"):
        m.remember(fact)
    removed = m.forget("MAX")
    assert removed == ["My dog is Max", "Max is my favourite name"]
    assert m.facts() == ["I live in Berlin"]
    assert m.forget("nothing") == []
    assert m.forget("") == []
    assert m.forget("   ") == []
    assert m.forget(None) == []
    assert m.facts() == ["I live in Berlin"]


def test_persistence_roundtrip_and_atomic_write(tmp_path):
    path = tmp_path / "sub" / "m.json"
    m = Memory(str(path))
    m.remember("Fact éè مرحبا")
    assert path.exists() and not os.path.exists(str(path) + ".tmp")
    again = Memory(str(path))
    assert again.facts() == ["Fact éè مرحبا"]
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["facts"][0]["created"] > 0
    m.forget("fact")
    assert Memory(str(path)).facts() == []


def test_max_size_keeps_newest(tmp_path):
    m = Memory(str(tmp_path / "m.json"))
    for i in range(MAX_FACTS + 25):
        m.remember(f"fact number {i}")
    facts = m.facts()
    assert len(facts) == MAX_FACTS
    assert facts[0] == "fact number 25" and facts[-1] == f"fact number {MAX_FACTS + 24}"
    assert len(Memory(str(tmp_path / "m.json")).facts()) == MAX_FACTS


def test_corrupt_or_odd_file_is_tolerated(tmp_path):
    p = tmp_path / "m.json"
    p.write_text("{not json", encoding="utf-8")
    assert Memory(str(p)).facts() == []
    p.write_text(json.dumps({"facts": [{"text": "ok"}, {"nope": 1}, "string", {"text": ""}]}), encoding="utf-8")
    assert Memory(str(p)).facts() == ["ok"]


def test_clear(tmp_path):
    path = tmp_path / "m.json"
    m = Memory(str(path))
    m.remember("a fact")
    m.clear()
    assert m.facts() == []
    assert Memory(str(path)).facts() == []


def test_facts_returns_a_copy(tmp_path):
    m = Memory(str(tmp_path / "m.json"))
    m.remember("one")
    m.facts().append("hack")
    assert m.facts() == ["one"]
