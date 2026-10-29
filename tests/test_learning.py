"""core.learning: which user edits are accepted as dictionary corrections."""

import pytest

from core.learning import CorrectionLearner, MAX_CORRECTIONS_PER_SESSION, detect_corrections, plausible_correction


@pytest.mark.parametrize("original,corrected", [
    ("Zac", "Zack"),
    ("jarvice", "Jarvis"),
    ("Jon", "John"),
    ("kubernets", "Kubernetes"),  # near-identical spelling
    ("postgress", "PostgreSQL"),
    ("gemma", "Gemini"),  # same first letter, similar length, ratio >= 0.35
])
def test_plausible_corrections_accepted(original, corrected):
    assert plausible_correction(original, corrected)


@pytest.mark.parametrize("original,corrected", [
    ("new", "nude"),            # v2's real pollution example: common word
    ("Client", "Applied"),      # unrelated rewrite
    ("the", "than"),            # function words
    ("cat", "dog"),             # unrelated
    ("kubernetes", "Kubernetes"),  # case-only change is not a misrecognition
    ("ab", "abc"),              # too short
    ("hello", "hi"),            # too short
    ("123", "456"),             # no letters
    ("this", "thus"),           # common word
    ("three", "tree"),          # 'three' is a number word -> common
])
def test_implausible_corrections_rejected(original, corrected):
    assert not plausible_correction(original, corrected)


def test_detect_single_real_correction():
    pasted = "Hello world this is jarvice speaking today"
    final = "Hello world this is Jarvis speaking today"
    assert detect_corrections(pasted, final) == [("jarvice", "Jarvis")]


def test_detect_ignores_punctuation_around_words():
    pasted = "Please ask jarvice, thanks a lot for the help today"
    final = "Please ask Jarvis, thanks a lot for the help today"
    assert detect_corrections(pasted, final) == [("jarvice", "Jarvis")]


def test_detect_rewrite_rejected():
    pasted = "I want to buy the new phone"
    final = "completely different words here now today"
    assert detect_corrections(pasted, final) == []


def test_detect_large_edit_fraction_rejected_even_if_pairs_plausible():
    # every word changed to a similar-looking word -> that is a rewrite, not a correction.
    pasted = "zac jon kate"
    final = "Zack John Katie"
    assert detect_corrections(pasted, final) == []


def test_detect_identical_and_empty():
    assert detect_corrections("a b c d e f", "a b c d e f") == []
    assert detect_corrections("", "anything") == []


def test_detect_unrelated_word_swap_rejected():
    pasted = "Send the Client the report tomorrow morning at nine thirty sharp please ok"
    final = "Send the Applied the report tomorrow morning at nine thirty sharp please ok"
    assert detect_corrections(pasted, final) == []


def test_detect_insertion_or_deletion_not_a_correction():
    pasted = "meet me at the old station tomorrow morning around nine sharp please ok"
    final = "meet me at the old station tomorrow morning around nine sharp please ok thanks"
    assert detect_corrections(pasted, final) == []


def test_detect_max_corrections_per_session():
    words = "meet zac and jon and kate at noon please today ok yes and ok sure fine good great nice"
    fixed = "meet Zack and John and Katie at noon please today ok yes and ok sure fine good great nice"
    pairs = detect_corrections(words, fixed)
    assert len(pairs) == MAX_CORRECTIONS_PER_SESSION == 2
    assert pairs == [("zac", "Zack"), ("jon", "John")]


class _Cfg:
    def __init__(self):
        self.dictionary = {}
        self.saved = 0
        self.values = {}

    def get(self, key, default=None):
        return self.values.get(key, default)

    @property
    def custom_dictionary(self):
        return dict(self.dictionary)

    @custom_dictionary.setter
    def custom_dictionary(self, v):
        self.dictionary = dict(v)

    def save(self):
        self.saved += 1


def test_learner_learn_persists_and_notifies(app_state):
    events = []
    app_state.subscribe_events(lambda k, m, d: events.append((k, d)))
    cfg = _Cfg()
    learner = CorrectionLearner(cfg, app_state)
    learner._learn("Hello world this is jarvice speaking today", "Hello world this is Jarvis speaking today")
    assert cfg.dictionary == {"jarvice": "Jarvis"}
    assert cfg.saved == 1
    assert events == [("learned", {"original": "jarvice", "corrected": "Jarvis"})]


def test_learner_ignores_already_known_and_undo():
    cfg = _Cfg()
    cfg.dictionary = {"jarvice": "Jarvis"}
    learner = CorrectionLearner(cfg)
    learner._learn("Hello world this is jarvice speaking today", "Hello world this is Jarvis speaking today")
    assert cfg.dictionary == {"jarvice": "Jarvis"}
    learner.undo("jarvice")
    assert cfg.dictionary == {}
    saved = cfg.saved
    learner.undo("nothing-here")
    assert cfg.saved == saved


def test_learner_watch_disabled_or_blank_does_not_start_thread(monkeypatch):
    cfg = _Cfg()
    started = []
    monkeypatch.setattr("core.learning.threading.Thread", lambda *a, **k: started.append(1))
    cfg.values["dictation.learn_corrections"] = False
    CorrectionLearner(cfg).watch("some text")
    cfg.values["dictation.learn_corrections"] = True
    CorrectionLearner(cfg).watch("   ")
    assert started == []
