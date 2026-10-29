"""
Smart Jarvis - Local fast path
------------------------------
Recognizes short, unambiguous commands locally and maps them to the same
tool calls the LLM would make, skipping a network round trip.

Only exact phrasings are matched on purpose: anything with extra words
("pause the video on my other monitor") goes to the LLM, which understands
nuance. Returns `FastIntent` or None.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class FastIntent:
    tool: str | None  # tool name to call, or None for a pure reply
    args: dict = field(default_factory=dict)
    reply: str = ""


_FILLER = re.compile(r"^(?:(?:hey|ok|okay)[\s,]+)?(?:jarvis(?:[\s,]+|$))?(?:please[\s,]+)?|(?:[\s,]+please)$")
_MEDIA = {
    ("pause", "pause music", "pause the music", "pause video", "pause the video", "stop music", "stop the music"): ("play_pause", "Paused."),
    ("play", "resume", "play music", "resume music", "unpause", "continue playing"): ("play_pause", "Playing."),
    ("next", "next song", "next track", "skip", "skip song", "skip this song", "skip track"): ("next", "Next track."),
    ("previous", "previous song", "previous track", "last song", "go back a song"): ("previous", "Previous track."),
    ("mute", "unmute", "mute audio", "mute sound", "unmute audio", "toggle mute"): ("mute", ""),
}
_VOLUME = {
    ("volume up", "louder", "turn it up", "increase volume", "raise volume", "turn up the volume"): "volume_up",
    ("volume down", "quieter", "softer", "turn it down", "decrease volume", "lower volume", "turn down the volume"): "volume_down",
}
_WINDOW = {
    ("minimize", "minimize window", "minimize this", "minimize this window"): "minimize",
    ("maximize", "maximize window", "maximize this", "maximize this window"): "maximize",
}
_TIME = ("what time is it", "what's the time", "what is the time", "tell me the time", "current time")
_DATE = ("what's the date", "what is the date", "what day is it", "what day is today",
         "what's today's date", "what is today's date", "what's the date today")
_OPEN = re.compile(r"^(?:open|launch|start)\s+(?P<name>[\w .+\-]{2,40})$")
_SITES = {
    "youtube": "https://www.youtube.com",
    "google": "https://www.google.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
    "reddit": "https://www.reddit.com",
    "twitter": "https://x.com",
    "chatgpt": "https://chatgpt.com",
    "whatsapp web": "https://web.whatsapp.com",
}
_LOCAL_APPS = {
    "notepad", "calculator", "calc", "paint", "task manager", "file explorer", "explorer", "settings",
    "terminal", "command prompt", "powershell", "chrome", "edge", "spotify", "vs code", "vscode", "clock",
}


def normalize(text: str) -> str:
    t = text.lower().strip()
    t = re.sub(r"[.!?,]+$", "", t).strip()
    t = _FILLER.sub("", t).strip()
    return re.sub(r"\s+", " ", t)


def match(text: str, now: datetime | None = None) -> FastIntent | None:
    t = normalize(text)
    if not t:
        return None

    for phrases, (action, reply) in _MEDIA.items():
        if t in phrases:
            return FastIntent("media_control", {"action": action}, reply)
    for phrases, action in _VOLUME.items():
        if t in phrases:
            return FastIntent("media_control", {"action": action, "times": 5}, "")
    for phrases, action in _WINDOW.items():
        if t in phrases:
            return FastIntent("window_control", {"action": action}, "")

    now = now or datetime.now()
    if t in _TIME:
        return FastIntent(None, reply=f"It's {now.strftime('%I:%M %p').lstrip('0')}.")
    if t in _DATE:
        return FastIntent(None, reply=f"Today is {now.strftime('%A, %B')} {now.day}, {now.year}.")

    m = _OPEN.match(t)
    if m:
        name = m.group("name").strip()
        if name in _SITES:
            return FastIntent("open_website", {"url": _SITES[name]}, f"Opening {name.title()}.")
        if name in _LOCAL_APPS:
            return FastIntent("open_app", {"name": name}, f"Opening {name}.")
    return None
