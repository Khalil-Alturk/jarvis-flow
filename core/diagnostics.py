"""
Smart Jarvis - Diagnostics
--------------------------
Runs a quick health check of everything Jarvis depends on and explains each
failure in plain language. Available from Settings ("Run diagnostics") and
from the command line: `python main.py --diagnose`.
"""

import asyncio
import logging
import time
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str
    ms: float | None = None
    warning: bool = False  # not fatal (optional feature)

    def line(self) -> str:
        mark = "OK  " if self.ok else ("WARN" if self.warning else "FAIL")
        timing = f" ({self.ms:.0f} ms)" if self.ms is not None else ""
        return f"[{mark}] {self.name}: {self.detail}{timing}"


def _timed(fn):
    t = time.perf_counter()
    value = fn()
    return value, (time.perf_counter() - t) * 1000


def run_diagnostics(config, audio_hub=None, bridge=None, progress=None) -> list[CheckResult]:
    """Runs all checks. `progress(result)` is called after each one (for live UI updates)."""
    from google.genai import types

    from core.gemini_client import describe_error, generate_content, get_client, response_text

    results: list[CheckResult] = []

    def add(result: CheckResult):
        results.append(result)
        logger.info(result.line())
        if progress:
            try:
                progress(result)
            except Exception:
                pass

    key = config.gemini_api_key
    if not key:
        add(CheckResult("Gemini API key", False, "Not set. Get one at https://aistudio.google.com/apikey and paste it in Settings."))
    else:
        try:
            client = get_client(key)
            available, ms = _timed(lambda: {m.name.removeprefix("models/") for m in client.models.list(config={"page_size": 500})})
            add(CheckResult("Gemini API key", True, f"Valid; {len(available)} models available", ms))
        except Exception as e:
            available = None
            add(CheckResult("Gemini API key", False, describe_error(e).user_message))

        if available is not None:
            wanted = {
                "Assistant model": config.get("assistant.model"),
                "Fallback model": config.get("assistant.fallback_model"),
                "Vision model": config.get("assistant.vision_model"),
                "Live STT model": config.get("stt.gemini_live_model"),
                "Batch STT model": config.get("stt.gemini_batch_model"),
            }
            if config.get("tts.provider") == "gemini":
                wanted["TTS model"] = config.get("tts.gemini_model")
            for label, model in wanted.items():
                if not model:
                    continue
                ok = model in available
                add(CheckResult(label, ok, model if ok else f"'{model}' is not available to this key (retired or misspelled)."))

            model = config.get("assistant.model")
            try:
                resp, ms = _timed(lambda: generate_content(key, model, "Reply with the single word: ready",
                                                           types.GenerateContentConfig(max_output_tokens=20),
                                                           thinking_level=config.get("assistant.thinking_level", "minimal"),
                                                           retries=0, timeout=float(config.get("assistant.request_timeout", 15.0))))
                slow = ms > 4000
                detail = f"{model} answered '{response_text(resp)[:30]}'"
                if slow:
                    detail += " but slowly; the model may be overloaded or rate-limited. Try another model in Settings."
                add(CheckResult("Assistant response", not slow, detail, ms, warning=slow))
            except Exception as e:
                add(CheckResult("Assistant response", False, describe_error(e, model).user_message))

            if config.get("stt.provider", "gemini") == "gemini":
                live_model = config.get("stt.gemini_live_model")

                async def connect():
                    async with client.aio.live.connect(
                        model=live_model,
                        config=types.LiveConnectConfig(response_modalities=["TEXT"],
                                                       input_audio_transcription=types.AudioTranscriptionConfig()),
                    ):
                        return True

                try:
                    _, ms = _timed(lambda: asyncio.run(asyncio.wait_for(connect(), timeout=10)))
                    add(CheckResult("Live transcription", True, f"Connected to {live_model}", ms))
                except Exception as e:
                    add(CheckResult("Live transcription", False, describe_error(e, live_model).user_message))

    if config.get("stt.provider") == "deepgram" or config.deepgram_api_key:
        dkey = config.deepgram_api_key
        if not dkey:
            add(CheckResult("Deepgram API key", False, "Deepgram is selected but no key is set."))
        else:
            import requests

            try:
                resp, ms = _timed(lambda: requests.get("https://api.deepgram.com/v1/projects",
                                                       headers={"Authorization": f"Token {dkey}"}, timeout=10))
                ok = resp.status_code == 200
                add(CheckResult("Deepgram API key", ok, "Valid" if ok else f"Rejected (HTTP {resp.status_code})", ms,
                                warning=config.get("stt.provider") != "deepgram"))
            except Exception as e:
                add(CheckResult("Deepgram API key", False, f"Couldn't reach Deepgram: {e}", warning=True))

    if config.get("tts.provider") == "windows":
        from core.mouth import list_windows_voices

        voices = list_windows_voices()
        add(CheckResult("Windows voices", bool(voices), ", ".join(v.split(" - ")[0] for v in voices) or "No SAPI voices installed."))

    if audio_hub is not None:
        if not audio_hub.is_open:
            add(CheckResult("Microphone", False, "No microphone could be opened. Check Windows Settings > Privacy > Microphone."))
        else:
            peak = 0.0
            end = time.monotonic() + 1.0
            while time.monotonic() < end:
                peak = max(peak, audio_hub.level)
                time.sleep(0.05)
            add(CheckResult("Microphone", True, f"{audio_hub.device_description}; level {peak:.3f}"
                            + (" (silent - is it muted?)" if peak < 0.001 else ""), warning=peak < 0.001))

    try:
        import openwakeword  # noqa: F401

        add(CheckResult("Wake word engine", True, "openWakeWord installed"))
    except ImportError:
        add(CheckResult("Wake word engine", False, "openwakeword is not installed (pip install openwakeword).", warning=True))

    if bridge is not None:
        connected = bridge.is_connected()
        add(CheckResult("Browser extension", connected,
                        "Connected" if connected else "Not connected. Load the 'extension' folder in chrome://extensions (Developer mode).",
                        warning=True))
    return results


def main():
    """CLI entry: prints a report and exits non-zero if any required check failed."""
    from core.config_loader import Config

    config = Config()
    print("Smart Jarvis diagnostics\n")
    results = run_diagnostics(config, progress=lambda r: print(r.line(), flush=True))
    failed = [r for r in results if not r.ok and not r.warning]
    print(f"\n{len(results) - len(failed)}/{len(results)} checks passed.")
    return 1 if failed else 0
