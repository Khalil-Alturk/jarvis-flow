"""
Smart Jarvis - Batch (whole-clip) transcription
-----------------------------------------------
Used when streaming isn't available or returned nothing.

Gemini: `gemini-3.5-transcribe` only answers through the Interactions API
(`client.interactions.create`); through `generate_content` it returns an empty
response. Audio must be passed as `{"type": "audio", "data": <base64>, ...}`.
It supports `mode` (smart | verbatim), `language_codes` and `custom_vocabulary`.
If that model fails, a general Flash model is asked to transcribe instead.
"""

import base64
import logging
import re

import requests
from google.genai import types

from core.audio import pcm_to_wav
from core.gemini_client import describe_error, generate_content, get_interactions, response_text
from core.stt.base import STTError
from core.stt.deepgram_live import build_query

logger = logging.getLogger(__name__)

FALLBACK_TRANSCRIBE_MODEL = "gemini-3.5-flash-lite"
TRANSCRIBE_TIMEOUT_SECONDS = 15.0
# Non-speech markers models emit for noise/music, e.g. "<noise>", "[music]", "(silence)".
_NON_SPEECH_TAG = re.compile(r"<[^<>]{1,24}>|\[[^\[\]]{1,24}\]|\((?:noise|silence|music|inaudible|no speech)\)", re.I)


def clean_transcript(text: str) -> str:
    """Drops non-speech tags so "<noise>" is never pasted or run as a command."""
    return " ".join(_NON_SPEECH_TAG.sub(" ", text or "").split())


def transcribe_gemini(pcm: bytes, api_key: str, model: str = "gemini-3.5-transcribe", mode: str = "smart",
                      language: str | None = None, vocabulary: list[str] | None = None) -> str:
    wav = pcm_to_wav(pcm)
    transcription_config = {"mode": mode if mode in ("smart", "verbatim") else "smart"}
    if language:
        transcription_config["language_codes"] = [language]
    if vocabulary:
        transcription_config["custom_vocabulary"] = list(dict.fromkeys(vocabulary))[:200]
    primary_error = None
    try:
        interaction = get_interactions(api_key, TRANSCRIBE_TIMEOUT_SECONDS).create(
            model=model,
            input=[{"type": "audio", "data": base64.b64encode(wav).decode("ascii"), "mime_type": "audio/wav"}],
            generation_config={"transcription_config": transcription_config},
        )
        # An empty result is trusted: asking a general model to "transcribe" noise makes it
        # invent words ("alarm clock", "call" for a tone or chime in tests, Nov 2026).
        return clean_transcript(getattr(interaction, "output_text", None) or "")
    except Exception as exc:
        primary_error = describe_error(exc, model)
        logger.warning(f"{model} transcription failed ({primary_error.user_message}); trying {FALLBACK_TRANSCRIBE_MODEL}.")

    prompt = ("Transcribe the spoken words in this audio exactly. Output only the transcript. "
              "If there is no human speech (silence, noise, tones, music), output nothing at all.")
    if language:
        prompt += f" The language is {language}."
    if vocabulary:
        prompt += " Spellings to prefer: " + ", ".join(vocabulary[:100]) + "."
    try:
        response = generate_content(
            api_key, FALLBACK_TRANSCRIBE_MODEL,
            [prompt, types.Part.from_bytes(data=wav, mime_type="audio/wav")],
            types.GenerateContentConfig(temperature=0.0),
            retries=0, timeout=TRANSCRIBE_TIMEOUT_SECONDS,
        )
        return clean_transcript(response_text(response))
    except Exception as exc:
        fallback_error = describe_error(exc, FALLBACK_TRANSCRIBE_MODEL).user_message
        if primary_error is not None and primary_error.user_message != fallback_error:
            raise STTError(f"{primary_error.user_message} The backup model failed too: {fallback_error}") from exc
        raise STTError(fallback_error) from exc


def transcribe_deepgram(pcm: bytes, api_key: str, model: str = "nova-3", language: str | None = None,
                        vocabulary: list[str] | None = None) -> str:
    if not api_key:
        raise STTError("No Deepgram API key is configured.")
    url = f"https://api.deepgram.com/v1/listen?{build_query(model, language, 16000, vocabulary or [], False)}"
    try:
        resp = requests.post(
            url,
            headers={"Authorization": f"Token {api_key}", "Content-Type": "audio/wav"},
            data=pcm_to_wav(pcm),
            timeout=20,
        )
    except requests.RequestException as exc:
        raise STTError("Couldn't reach Deepgram. Check your internet connection.") from exc
    if resp.status_code == 401:
        raise STTError("Your Deepgram API key was rejected.")
    if resp.status_code >= 400:
        raise STTError(f"Deepgram error {resp.status_code}: {resp.text[:160]}")
    try:
        return resp.json()["results"]["channels"][0]["alternatives"][0]["transcript"].strip()
    except (KeyError, IndexError, ValueError):
        return ""
