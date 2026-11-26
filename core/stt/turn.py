"""
Smart Jarvis - Finishing one speech turn
----------------------------------------
Dictation and voice commands both end the same way: take the streaming
transcript if the provider confirmed it, otherwise transcribe the whole clip,
and - when there is still no text - say *why*.

Every turn writes one log line (`STT turn ok` / `STT turn FAILED`) with the
audio length, peak level, the streaming session's state and any provider
errors, so a failure can be explained from logs/jarvis.log afterwards.
"""

import logging
from dataclasses import dataclass, field

from core.audio import SAMPLE_RATE, peak_block_rms
from core.stt.base import STTError

logger = logging.getLogger(__name__)

SILENT_PEAK_RMS = 0.002   # loudest 80 ms block below this: the mic delivered (near) digital silence
MIN_HELD_MS_FOR_MIC_CHECK = 600


@dataclass
class TurnResult:
    text: str
    source: str                 # e.g. "gemini streaming", "gemini batch", "none"
    reason: str = ""            # user-facing explanation when `text` is empty
    is_error: bool = False      # a component failed (vs. simply nothing recognised)
    details: dict = field(default_factory=dict)


def finalize_turn(stt, session, pcm: bytes, final_timeout: float, *, held_ms: int | None = None,
                  live_audio_ms: int | None = None, device: str = "", kind: str = "Dictation",
                  extra: dict | None = None) -> TurnResult:
    """
    `stt` needs `.provider` and `.transcribe(pcm)`; `session` may be None.
    `held_ms` / `live_audio_ms` (how long the user spoke vs. how much audio the
    mic delivered) let a dead microphone be told apart from an STT failure.
    """
    provider = getattr(stt, "provider", "stt")
    details: dict = {
        "audio_ms": len(pcm) * 1000 // (SAMPLE_RATE * 2),
        "peak_rms": round(peak_block_rms(pcm), 4),
    }
    if held_ms is not None:
        details["held_ms"] = held_ms
    if live_audio_ms is not None:
        details["live_audio_ms"] = live_audio_ms
    if extra:
        details.update(extra)

    stream_text, stream_timed_out = "", False
    stream_error = (extra or {}).get("stream_error")  # the caller already dropped a failed session
    if session is None:
        if stream_error:
            details["stream"] = f"failed during capture ({stream_error})"
        else:
            details["stream"] = f"not started ({getattr(stt, 'last_error', None) or 'no session'})"
    else:
        try:
            stream_text = session.finish(timeout=final_timeout) or ""
        except Exception as exc:  # a provider bug must not lose the turn
            logger.exception("Streaming finish() failed")
            stream_error = str(exc)
        stream_error = getattr(session, "error", None) or stream_error
        stream_timed_out = bool(getattr(session, "timed_out", False))
        diag = getattr(session, "diagnostics", None)
        details["stream"] = diag() if callable(diag) else {"error": stream_error}
        try:
            session.close()
        except Exception:
            pass
        if stream_text and not stream_timed_out:
            return _done(kind, TurnResult(stream_text, f"{provider} streaming", details=details))

    # Whole-clip transcription. Also used when a timed-out stream returned
    # partial text: the clip contains everything that was said.
    batch_text, batch_error = "", None
    try:
        batch_text = stt.transcribe(pcm) or ""
    except STTError as exc:
        batch_error = str(exc)
    except Exception as exc:
        logger.exception("Batch transcription crashed")
        batch_error = f"Transcription crashed: {exc}"
    if batch_error:
        details["batch_error"] = batch_error
    if batch_text:
        return _done(kind, TurnResult(batch_text, f"{provider} batch", details=details))
    if stream_text:
        return _done(kind, TurnResult(stream_text, f"{provider} streaming (partial)", details=details))

    return _done(kind, _explain_failure(details, stream_error, batch_error, device))


def _explain_failure(details: dict, stream_error: str | None, batch_error: str | None, device: str) -> TurnResult:
    on = f" ({device})" if device else ""
    held, live = details.get("held_ms"), details.get("live_audio_ms")
    if held is not None and live is not None and held >= MIN_HELD_MS_FOR_MIC_CHECK and live < held * 0.5:
        reason = f"The microphone stopped sending audio{on}. Check it in Settings or replug it."
        return TurnResult("", "none", reason, True, details)
    if batch_error:
        return TurnResult("", "none", batch_error, True, details)
    if stream_error:
        return TurnResult("", "none", f"Live transcription failed: {stream_error}", True, details)
    if details.get("peak_rms", 0.0) < SILENT_PEAK_RMS:
        reason = f"The microphone is silent{on}. Is it muted or the wrong device?"
        return TurnResult("", "none", reason, True, details)
    reason = "I didn't catch anything (the transcriber returned no text). Try again a little louder."
    return TurnResult("", "none", reason, False, details)


def _done(kind: str, result: TurnResult) -> TurnResult:
    if result.text:
        logger.info(f"STT turn ok [{kind}] via {result.source}: {result.details}")
    else:
        logger.warning(f"STT turn FAILED [{kind}]: {result.reason} | {result.details}")
    return result
