"""
Smart Jarvis - Gemini client helpers
------------------------------------
One place for everything every Gemini caller needs:
- a cached `genai.Client` per API key,
- per-model thinking configuration (Gemini 2.5 uses `thinking_budget`,
  Gemini 3.x uses `thinking_level`, and some models reject either),
- retries with backoff for transient failures (429 / 5xx / network),
- translation of raw API errors into messages a user can act on.
"""

import logging
import threading
import time

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

logger = logging.getLogger(__name__)

# Without an explicit timeout the SDK waits forever on an overloaded model,
# which left v2 stuck in "Processing" indefinitely.
DEFAULT_TIMEOUT_SECONDS = 20.0

_clients: dict[tuple[str, float], genai.Client] = {}
_clients_lock = threading.Lock()

# Models that rejected a thinking config at runtime; we stop sending one to them.
_no_thinking_models: set[str] = set()


class GeminiError(Exception):
    """A Gemini failure with a short, user-facing explanation."""

    def __init__(self, user_message: str, *, retryable: bool = False, cause: Exception | None = None):
        super().__init__(user_message)
        self.user_message = user_message
        self.retryable = retryable
        self.cause = cause


def get_client(api_key: str, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> genai.Client:
    """Returns a cached client for `api_key` (raises GeminiError when the key is missing)."""
    if not api_key:
        raise GeminiError("No Gemini API key is configured. Add it in Settings, on the General tab.")
    cache_key = (api_key, float(timeout))
    with _clients_lock:
        client = _clients.get(cache_key)
        if client is None:
            client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=int(timeout * 1000)))
            _clients[cache_key] = client
        return client


_interaction_resources: dict[tuple[str, float], object] = {}


def get_interactions(api_key: str, timeout: float = DEFAULT_TIMEOUT_SECONDS):
    """
    `client.interactions` with SDK retries turned off and a hard timeout.

    The Interactions client retries 503s by itself, honouring the server's
    `retry-after` (30 s), up to 3 times: one overloaded transcription request
    blocked dictation for ~100 s. Callers do their own fallback instead.
    """
    client = get_client(api_key, timeout)
    cache_key = (api_key, float(timeout))
    with _clients_lock:
        resource = _interaction_resources.get(cache_key)
        if resource is None:
            try:
                # `_client` is private SDK API (google-genai 2.x); fall back to the default resource if it moves.
                resource = client.interactions._client.with_options(max_retries=0, timeout=timeout).interactions
            except AttributeError:
                logger.warning("Couldn't disable Interactions SDK retries; requests may block on 503s.")
                resource = client.interactions
            _interaction_resources[cache_key] = resource
        return resource


def thinking_config(model: str, level: str | None = "minimal") -> types.ThinkingConfig | None:
    """
    Builds the lowest-latency thinking config the model accepts.

    Gemini 2.5 Flash / Flash-Lite: `thinking_budget=0` disables thinking.
    Gemini 2.5 Pro cannot disable thinking, so nothing is sent.
    Gemini 3.x+: `thinking_level`; `thinking_budget=0` is rejected by some of them.
    """
    if not level or model in _no_thinking_models:
        return None
    name = model.removeprefix("models/")
    if name.startswith("gemini-2.5"):
        if "pro" in name:
            return None
        return types.ThinkingConfig(thinking_budget=0)
    if name.startswith(("gemini-3", "gemini-4")):
        return types.ThinkingConfig(thinking_level=level)
    return None


def describe_error(exc: Exception, model: str | None = None) -> GeminiError:
    """Maps an exception from the SDK to a GeminiError with an actionable message."""
    if isinstance(exc, GeminiError):
        return exc
    text = str(exc)
    code = getattr(exc, "code", None)
    if not isinstance(code, int):
        code = getattr(exc, "status_code", None)  # Interactions API errors use `status_code`
    where = f" ({model})" if model else ""

    if isinstance(exc, genai_errors.APIError) or code is not None:
        if code in (401, 403) or "API_KEY_INVALID" in text or "PERMISSION_DENIED" in text:
            return GeminiError("Your Gemini API key was rejected. Check it in Settings, on the General tab.", cause=exc)
        if code == 404 or "not found" in text.lower():
            return GeminiError(f"The Gemini model{where} doesn't exist or was retired. Pick another model in Settings.", cause=exc)
        if code == 429 or "RESOURCE_EXHAUSTED" in text:
            return GeminiError("Gemini rate limit or quota reached. Wait a moment or check your plan.", retryable=True, cause=exc)
        if code == 503 and "high demand" in text:
            return GeminiError(f"Gemini{where} is overloaded right now (high demand). Try again shortly.",
                               retryable=True, cause=exc)
        if code == 504 or "DEADLINE_EXCEEDED" in text:
            return GeminiError(f"Gemini{where} took too long to answer (it may be overloaded).", retryable=True, cause=exc)
        if code in (500, 502, 503) or "UNAVAILABLE" in text or "INTERNAL" in text:
            return GeminiError("Gemini is temporarily unavailable. Try again in a few seconds.", retryable=True, cause=exc)
        if code == 400:
            return GeminiError(f"Gemini rejected the request{where}: {_short(text)}", cause=exc)
        # Live API websocket close codes
        if code == 1007:
            return GeminiError(f"Gemini Live rejected the session settings{where}: {_short(text)}", cause=exc)
        if code == 1008:
            return GeminiError(f"Gemini Live model{where} is unknown or not available to this key.", cause=exc)
        if code == 1011:
            return GeminiError("Gemini Live hit a server error. Try again.", retryable=True, cause=exc)

    lowered = text.lower()
    if any(s in lowered for s in ("timed out", "timeout", "connection", "getaddrinfo", "ssl", "network")):
        return GeminiError("Couldn't reach Gemini. Check your internet connection.", retryable=True, cause=exc)
    return GeminiError(f"Gemini error{where}: {_short(text)}", cause=exc)


def _short(text: str, limit: int = 180) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _mentions_thinking(exc: Exception) -> bool:
    text = str(exc).lower()
    return "thinking" in text or "budget" in text


def generate_content(api_key: str, model: str, contents, config: types.GenerateContentConfig | None = None,
                     *, retries: int = 1, thinking_level: str | None = "minimal",
                     fallback_model: str | None = None, timeout: float = DEFAULT_TIMEOUT_SECONDS):
    """
    `client.models.generate_content` with thinking config, timeout, retries,
    model fallback and error mapping.

    - If the model rejects the thinking config with a 400, the call is retried
      without it and the model is remembered so later calls skip it.
    - Transient failures (429/5xx/timeouts) are retried with backoff; if they
      persist and `fallback_model` is set, the request is sent there instead.
    """
    client = get_client(api_key, timeout)
    base = config or types.GenerateContentConfig()
    explicit_thinking = base.thinking_config is not None

    models = [model] + ([fallback_model] if fallback_model and fallback_model != model else [])
    last_error: GeminiError | None = None
    for current in models:
        cfg = base.model_copy()
        if not explicit_thinking:
            cfg.thinking_config = thinking_config(current, thinking_level)
        attempt = 0
        while True:
            try:
                return client.models.generate_content(model=current, contents=contents, config=cfg)
            except Exception as exc:
                code = getattr(exc, "code", None)
                if code == 400 and cfg.thinking_config is not None and (
                    _mentions_thinking(exc) or "invalid argument" in str(exc).lower()
                ):
                    logger.warning(f"{current} rejected the thinking config; retrying without it.")
                    _no_thinking_models.add(current)
                    cfg.thinking_config = None
                    continue
                last_error = describe_error(exc, current)
                if last_error.retryable and attempt < retries:
                    delay = 0.5 * (2 ** attempt)
                    logger.warning(f"{last_error.user_message} Retrying in {delay:.1f}s...")
                    time.sleep(delay)
                    attempt += 1
                    continue
                break
        if last_error is not None and not last_error.retryable and last_error.cause is not None                 and getattr(last_error.cause, "code", None) not in (404,):
            break  # bad key / bad request: another model won't help
        if current != models[-1]:
            logger.warning(f"{current} failed ({last_error.user_message}); falling back to {models[-1]}.")
    raise last_error


def response_text(response) -> str:
    """Extracts text from a GenerateContentResponse without raising on empty/blocked replies."""
    try:
        text = response.text
    except Exception:
        text = None
    if text:
        return text.strip()
    try:
        parts = response.candidates[0].content.parts or []
        return "".join(p.text for p in parts if getattr(p, "text", None)).strip()
    except Exception:
        return ""
