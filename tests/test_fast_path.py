"""core.fast_path: exact-phrase local command recognition."""

from datetime import datetime

import pytest

from core.fast_path import FastIntent, match, normalize

NOW = datetime(2026, 10, 29, 15, 5, 0)  # Thursday


def _m(text, now=NOW):
    return match(text, now)


@pytest.mark.parametrize("text,action,reply", [
    ("pause", "play_pause", "Paused."),
    ("Pause the music", "play_pause", "Paused."),
    ("stop the music.", "play_pause", "Paused."),
    ("resume", "play_pause", "Playing."),
    ("unpause", "play_pause", "Playing."),
    ("next song", "next", "Next track."),
    ("Skip!", "next", "Next track."),
    ("previous track", "previous", "Previous track."),
    ("go back a song", "previous", "Previous track."),
    ("mute", "mute", ""),
    ("unmute", "mute", ""),
])
def test_media_phrases(text, action, reply):
    intent = _m(text)
    assert intent == FastIntent("media_control", {"action": action}, reply)


@pytest.mark.parametrize("text,action", [
    ("volume up", "volume_up"), ("Louder", "volume_up"), ("turn up the volume", "volume_up"),
    ("volume down", "volume_down"), ("quieter", "volume_down"), ("lower volume", "volume_down"),
])
def test_volume_phrases(text, action):
    intent = _m(text)
    assert intent.tool == "media_control"
    assert intent.args == {"action": action, "times": 5}


@pytest.mark.parametrize("text,action", [
    ("minimize", "minimize"), ("minimize this window", "minimize"),
    ("maximize", "maximize"), ("Maximize window.", "maximize"),
])
def test_window_phrases(text, action):
    assert _m(text) == FastIntent("window_control", {"action": action}, "")


@pytest.mark.parametrize("text", ["what time is it", "What's the time?", "tell me the time", "current time"])
def test_time_phrases(text):
    intent = _m(text)
    assert intent.tool is None
    assert intent.reply == "It's 3:05 PM."


def test_time_formatting_edges():
    assert _m("what time is it", datetime(2026, 1, 1, 0, 5)).reply == "It's 12:05 AM."
    assert _m("what time is it", datetime(2026, 1, 1, 9, 0)).reply == "It's 9:00 AM."
    assert _m("what time is it", datetime(2026, 1, 1, 12, 30)).reply == "It's 12:30 PM."


@pytest.mark.parametrize("text", ["what's the date", "What day is it?", "what is today's date"])
def test_date_phrases(text):
    assert _m(text).reply == "Today is Thursday, October 29, 2026."


def test_date_has_no_zero_padded_day():
    assert _m("what's the date", datetime(2026, 10, 1, 8, 0)).reply == "Today is Thursday, October 1, 2026."


@pytest.mark.parametrize("text", [
    "hey jarvis, pause please",
    "Hey Jarvis pause",
    "ok jarvis pause",
    "jarvis, pause",
    "please pause",
    "pause please.",
    "okay jarvis please pause please",
    "  PAUSE  ",
])
def test_filler_stripping(text):
    assert _m(text) == FastIntent("media_control", {"action": "play_pause"}, "Paused.")


def test_normalize_collapses_whitespace_and_punctuation():
    assert normalize("  Hey   Jarvis,   volume   up!!! ") == "volume up"
    assert normalize("") == ""


@pytest.mark.parametrize("text", ["Okay, pause.", "Hey, Jarvis, pause"])
def test_comma_after_greeting_is_filler(text):
    assert _m(text) is not None


def test_open_website():
    intent = _m("open youtube")
    assert intent == FastIntent("open_website", {"url": "https://www.youtube.com"}, "Opening Youtube.")
    assert _m("Launch GitHub!").args == {"url": "https://github.com"}
    assert _m("start whatsapp web").args == {"url": "https://web.whatsapp.com"}


def test_open_app():
    intent = _m("open notepad")
    assert intent == FastIntent("open_app", {"name": "notepad"}, "Opening notepad.")
    assert _m("open task manager").args == {"name": "task manager"}
    assert _m("please open VS Code").args == {"name": "vs code"}


@pytest.mark.parametrize("text", [
    "open foobar",  # unknown app goes to the LLM (which can search the Start Menu)
    "open",
    "open the pod bay doors",
    "pause the video on my other monitor",
    "play some jazz",
])
def test_non_matches(text):
    assert _m(text) is None


@pytest.mark.parametrize("text", [
    "can you pause the music and then turn the volume up a bit",
    "what time is it in Tokyo",
    "open youtube and search for cats",
    "what's the date of the next full moon",
    "",
    "   ",
    "jarvis",
])
def test_longer_or_empty_sentences_go_to_the_llm(text):
    assert _m(text) is None


def test_default_now_is_used_when_omitted():
    intent = match("what time is it")
    assert intent.reply.startswith("It's ") and intent.reply.endswith(("AM.", "PM."))
